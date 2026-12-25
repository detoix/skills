#!/usr/bin/env python3
"""Build a verified edition from retained inputs. Clean only known products after publication."""
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = Path("release.json")
SOURCES = Path("sources.sha256")
SCRATCH = ("work", "out/review", "out/stills", "out/.chunks", "audio/asr_cache")
REVIEW = {"audio/review.wav", "audio/review.json", "out/sheet.png", "out/raw_sheet.png",
          "out/ref_sheet.png", "out/grid.png", "out/thumb/thumb_000.00.png"}
GENERATED = {"audio/narration.json", "audio/manifest.json", "audio/music_manifest.json",
             "audio/cues.json", "film/timeline.json"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return Path(path).read_text(encoding="utf-8")


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, text):
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as f:
        f.write(text)
    Path(f.name).replace(path)


def tree(folder):
    """Only real files inside this project. Never traverse links or mounts."""
    for p in sorted(folder.iterdir()):
        # A killed Chromium may leave these links in its disposable profile.
        # List only the links themselves. Never stat, open or traverse their targets.
        if (p.is_symlink() and p.name in {"SingletonLock", "SingletonCookie", "SingletonSocket"}
                and (re.fullmatch(r"\.chrome-[a-zA-Z0-9]{6}", p.parent.name) or p.parent.name == "profil-chromium")
                and (p.is_relative_to("work") or p.is_relative_to("out"))):
            yield p
            continue
        require(not p.is_symlink() and not p.is_mount(), f"Linked path or mount: {p}")
        if p.is_dir():
            yield from tree(p)
        else:
            require(p.is_file(), f"Special file: {p}")
            yield p


def check_roots():
    for item in ["tools", "film", "raw", "audio", "work", "out", "Makefile", "script.md",
                 "film.json", "sources.sha256", "release.json"]:
        path = Path(item)
        require(not path.is_symlink() and not path.is_mount(), f"Unsafe root: {path}")


def disposable(path, slug):
    name = path.as_posix()
    if path.parts[:1] == ("out",) and len(path.parts) > 1 and re.fullmatch(r"\.chrome-[a-zA-Z0-9]{6}", path.parts[1]):
        return True
    if name in REVIEW or any(path.is_relative_to(d) for d in SCRATCH):
        return True
    if "__pycache__" in path.parts and path.suffix == ".pyc":
        return True
    return bool(re.fullmatch(
        rf"out/(?:{re.escape(slug)}_v[1-9]\d*|short_[\w-]+)\.mp4(?:\.\d+\.tmp\.mp4)?"
        r"|audio/auto_\d+/output_\d+\.wav|audio/takes/output_\d+_v\d+\.wav"
        r"|film/audio/(?:vo|mix(?:_music(?:_solo|_bed|_foreground)?|_effects|_ambience)?)\.wav"
        r"|film/short_[\w-]+/(?:lines/\d+|vo|mix|mix_next|music_bed|music_foreground|effects|ambience)\.wav",
        name))


def inputs(slug):
    paths = [Path(f) for f in ("Makefile", "film.json", "script.md")]
    cover = json.loads(read("film.json")).get("release", {}).get("cover")
    if cover:
        path = Path(cover)
        require(re.fullmatch(r"out/[\w.-]+\.(?:jpe?g|png)", cover, re.I) and not path.is_symlink(),
                "Expected a retained cover under out/")
        paths.append(path)
    for folder in map(Path, ("raw", "film", "tools", "audio")):
        if not folder.exists():
            continue
        for path in tree(folder):
            if disposable(path, slug) or path.as_posix() in GENERATED:
                continue
            if re.fullmatch(r"film/short_[\w-]+/(?:timeline|asr|music_manifest|sound_cues|provenance)\.json", str(path)):
                continue
            if re.fullmatch(r"audio/auto_\d+/.*", str(path)):
                continue
            paths.append(path)
    return {str(p): sha(p) for p in sorted(paths)}


def targets(cfg):
    name = cfg["slug"]
    opt = cfg["release"]
    num = opt["version"]
    require(re.fullmatch(r"[\w-]+", name) and re.fullmatch(r"[\w-]+", cfg["language"])
            and type(num) is int and num > 0, "Invalid release name or version")
    stories = cfg["shorts"]
    if "pairs" in opt:
        require(len(stories) == opt["pairs"] and all(set(s["endings"]) == {"youtube", "social"}
                for s in stories.values()), "Missing story or delivery variant")
    master = f"out/{name}_v{num}.mp4"
    videos = [master]
    for key, story in stories.items():
        require(re.fullmatch(r"[\w-]+", key), "Invalid story ID")
        for ending in story["endings"]:
            videos.append("out/short_" + key + ("_social" if ending == "social" else "") + ".mp4")
    require(len(set(videos)) == len(videos), "Duplicate export path")
    if cfg.get("shorts_source"):
        require(cfg["shorts_source"] == master, "shorts_source must match the feature number")
    return videos


def bank_sources(stage):
    used = {}
    for manifest in [stage/"audio/music_manifest.json", *(stage/"film").glob("short_*/music_manifest.json")]:
        data = json.loads(read(manifest))
        for key, digest in data["sources_sha256"].items():
            if key.startswith("project:"):
                continue
            path = (Path(data["package"]) / key).resolve()
            if path.is_relative_to(ROOT):
                rel = path.relative_to(ROOT)
                require(not disposable(rel, json.loads(read("film.json"))["slug"]),
                        f"Move music out of scratch space: {path}")
            require(sha(path) == digest, f"Music changed: {path}")
            used[os.path.relpath(path, ROOT)] = digest
    return used


def differences(state, slug):
    """Inputs and bank music that are missing, new or changed since the recorded release."""
    recorded = {**state["inputs"], **state["music"]}
    current = {**inputs(slug), **{p: sha(p) for p in state["music"] if Path(p).is_file()}}
    return sorted(p for p in recorded.keys() | current.keys() if recorded.get(p) != current.get(p))


def check_sources(state, slug):
    require(sha(SOURCES) == state["index"], "Changed source index")
    changed = differences(state, slug)
    require(not changed, "Sources differ from the release: " + ", ".join(changed))
    print("Source hashes verified.")


def render(stage, cfg, master, film):
    def run(*cmd):
        env = dict(os.environ, PAPER_RELEASE_PROJECT=str(ROOT))
        print("Release:", cmd[1] if cmd[0] == "node" else cmd[2], flush=True)
        subprocess.run(cmd, cwd=stage, check=True, env=env)

    def tool(name, *args):
        run(sys.executable, "-B", "tools/" + name + ".py", *args)

    opt = cfg["release"]
    args = ["--resume", "--gpu", opt["gpu"], "--encoder", opt["encoder"]]
    if "workers" in opt:
        args += ["--workers", str(opt["workers"])]
    tool("script")
    tool("delivery", master, *args)
    # The number belongs to the feature. Stories can change under it, the feature cannot.
    require(film in (None, sha(stage/master)),
            "The feature changed. Raise release.version and run the command again, finished stages are reused.")
    tool("srt")
    tool("chapters")
    tool("verify", master)
    if cfg["shorts"]:
        tool("vertical", *args)
    # Changing captions in the stories would fill the list, so it covers the feature.
    run("node", "tools/check_film.mjs", "--jumps", master)


def exports(cfg, videos):
    slug, number = cfg["slug"], cfg["release"]["version"]
    film = None
    if RECEIPT.exists():
        state = json.loads(read(RECEIPT))
        require(number >= state["version"], "The feature number cannot go back")
        if number == state["version"]:
            if changed := differences(state, slug):
                print("Changed since the release:", *changed)
                film = state["videos"].get(videos[0])
            elif all(Path(p).is_file() and sha(p) == h
                     for p, h in {**state["products"], SOURCES: state["index"]}.items()):
                print("Release ready:", *videos)
                return
    original = inputs(slug)
    Path("work").mkdir(exist_ok=True)
    Path("out/.chunks").mkdir(exist_ok=True, parents=True)
    require(not Path("out/.chunks").is_symlink(), "Unsafe cache")
    # Prove the source boundary on each build. No pilot, old mix, review or previous output is visible.
    with TemporaryDirectory(prefix="release-", dir="work") as tmp:
        stage = Path(tmp).resolve()
        for name in original:
            dest = stage/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(name, dest)
        (stage/"out").mkdir(exist_ok=True)
        staged = json.loads(read(stage/"film.json"))
        package = staged["music"]["package"]
        if package:
            staged["music"]["package"] = str(Path(package).resolve())
        (stage/"film.json").write_text(json.dumps(staged, ensure_ascii=False, indent=1))
        render(stage, cfg, videos[0], film)
        require(inputs(slug) == original, "Project changed during render")
        music = bank_sources(stage)
        products = {}
        for folder in ("out", "film", "audio"):
            for file in tree(stage/folder):
                rel = file.relative_to(stage)
                name = str(rel)
                if name in original or "__pycache__" in rel.parts or rel.is_relative_to("audio/asr_cache"):
                    continue
                require(name in GENERATED or rel.parts[0] == "out" or disposable(rel, slug)
                        or re.fullmatch(r"film/short_[\w-]+/[\w-]+\.json", name), f"Unexpected product: {name}")
                products[name] = sha(file)
        require(set(videos) <= products.keys(), "Incomplete release")
        records = {**original, **music}
        require(not any(set(p) & set("\n\r\\") for p in records), "Unsupported filename in source index")
        for name in products:
            dest = Path(name)
            dest.parent.mkdir(exist_ok=True, parents=True)
            if not dest.is_file() or sha(dest) != products[name]:
                (stage/name).replace(dest)
        write(SOURCES, "".join(f"{h}  {p}\n" for p, h in sorted(records.items())))
        state = dict(version=number, inputs=original, music=music, index=sha(SOURCES),
                     videos={p: products[p] for p in videos}, products=products)
        write(RECEIPT, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        print("Release ready:", *videos)


def clean(cfg, videos, apply):
    if apply:
        require(os.environ.get("PUBLISHED") == "1", "Confirm the complete release is public with PUBLISHED=1.")
    state = json.loads(read(RECEIPT))
    slug = cfg["slug"]
    check_sources(state, slug)
    require(set(state["videos"]) == set(videos) and all(state["products"].get(p) == h
            for p, h in state["videos"].items()), "Incomplete delivery record")
    for path, digest in state["products"].items():
        file = Path(path)
        if file.exists():
            require(sha(file) == digest, f"Changed output: {file}")
        else:
            require(disposable(file, slug), f"Missing retained output: {file}")
    files = []
    for folder in map(Path, ("work", "out", "film", "audio", "tools", "raw")):
        if folder.exists():
            files.extend(p for p in tree(folder) if disposable(p, slug))
    require(all(str(p) not in state["inputs"] and str(p) not in state["music"] for p in files),
            "A release source was classified as disposable")
    size = sum(p.lstat().st_size for p in files)
    for path in files:
        print(path)
    print(f"{'Removing' if apply else 'Preview'}: {len(files)} files, {size / 1024**2:.1f} MiB")
    if apply:
        for path in files:
            path.unlink()
        for folder in sorted({p for f in files for p in f.parents if p != Path(".")}, key=lambda p: -len(p.parts)):
            if not any(folder.iterdir()):
                folder.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["exports", "clean-plan", "clean-after-publication", "check-sources"])
    parser.add_argument("--project", type=Path, help="check or clean a previous release with this tool")
    args = parser.parse_args()
    if args.project and args.action == "exports":
        parser.error("Use the project's own tool for exports")
    os.chdir(args.project or ROOT)
    check_roots()
    with Path("Makefile").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cfg = json.loads(read("film.json"))
        videos = targets(cfg)
        if args.action == "exports":
            exports(cfg, videos)
        elif args.action == "check-sources":
            check_sources(json.loads(read(RECEIPT)), cfg["slug"])
        else:
            clean(cfg, videos, args.action == "clean-after-publication")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f"Release stopped: {error}")
