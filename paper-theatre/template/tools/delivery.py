"""Checkpoints of completed stages. The release still verifies every encoded file."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def owner():
    project = Path(os.environ.get("PAPER_RELEASE_PROJECT", ROOT)).resolve()
    if project != ROOT and not (ROOT.parent == project / "work" and ROOT.name.startswith("release-")):
        raise ValueError("Unexpected release workspace")
    return project


def cache_dir(name):
    folder = owner() / "out" / ".chunks" / "finished" / name
    if folder.resolve() != folder:
        raise ValueError("Unsafe checkpoint directory")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def copy(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    # A private copy also protects the checkpoint from later edits to the export.
    shutil.copyfile(source, dest)


def checkpoint(name, inputs, outputs, action, *, dependencies=None):
    """Reuse only after checking generated files AND every discovered dependency."""
    folder = cache_dir(name)
    receipt = folder / "done.json"
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    outputs = list(outputs)
    try:
        prior = json.loads(receipt.read_text())
        if (prior["key"] == key and len(prior["products"]) == len(outputs)
                and all(digest(ROOT / p) == h for p, h in prior["dependencies"].items())
                and all(digest(folder / str(i)) == h for i, h in enumerate(prior["products"]))):
            for i, dest in enumerate(outputs):
                copy(folder / str(i), dest)
            print(f"Reused {name}", flush=True)
            return
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        pass
    print(f"Building {name}", flush=True)
    action()
    files = dependencies() if dependencies else []
    record = dict(key=key, dependencies={str(p): digest(ROOT / p) for p in files},
                  products=[digest(p) for p in outputs])
    with TemporaryDirectory(dir=folder) as temp:
        for i, src in enumerate(outputs):
            file = Path(temp) / str(i)
            copy(src, file)
            file.replace(folder / str(i))
        tmp = Path(temp) / "done.json"
        tmp.write_text(json.dumps(record))
        tmp.replace(receipt)


def movie(name, video, mix, args):
    cmd = ["node", "tools/render.mjs", *args, "--out", video]
    if "--resume" not in args:
        subprocess.run(cmd, cwd=ROOT, check=True)
        return
    # The local server records the files fetched by this page, including its
    # own resolved timeline. The soundtrack affects muxing, never the frames.
    tools = [ROOT / "tools" / f for f in ("render.mjs", "preview.mjs", "chunks.mjs", "delivery.py")]
    versions = subprocess.check_output(["node", "--input-type=module", "-e",
        "import {findChrome} from './tools/preview.mjs';import {execFileSync} from 'node:child_process';"
        "console.log(process.version,execFileSync(findChrome(),['--version']).toString(),"
        "execFileSync('ffmpeg',['-version']).toString().split('\\n')[0]);"], cwd=ROOT, text=True)
    options = [str(x) for x in args]
    if "--workers" in options:
        pos = options.index("--workers")
        del options[pos:pos+2]
    with TemporaryDirectory(dir=video.parent) as temp:
        manifest = Path(temp) / "picture.json"

        def run():
            subprocess.run([*cmd, "--picture-inputs", manifest], cwd=ROOT, check=True)

        checkpoint("video-" + name, [options, versions, digest(mix), *map(digest, tools)], [video],
                   run, dependencies=lambda: json.loads(manifest.read_text()))


def audio_stage(name, settings, files, outputs, action, manifest):
    if "PAPER_RELEASE_PROJECT" not in os.environ:
        action()
        return

    def bank():
        score = json.loads(manifest.read_text())
        return [Path(score["package"]) / p for p in score["sources_sha256"] if not p.startswith("project:")]

    checkpoint("audio-" + name, [settings, files], outputs, action, dependencies=bank)


def shared_audio(cfg):
    """Audio settings and shared mix code. Never use release numbers as dependencies."""
    cfg = {k: v for k, v in cfg.items() if k not in ("release", "shorts", "shorts_source")}
    files = {}
    for folder in ("tools", "film", "audio/music", "audio/effects"):
        for p in (ROOT / folder).rglob("*"):
            if p.is_file() and (folder.startswith("audio/") or p.suffix in (".js", ".mjs", ".py")):
                files[str(p.relative_to(ROOT))] = digest(p)
    for sound in cfg.get("sounds", {}).values():
        names = sound.get("file", [])
        for name in [names] if isinstance(names, str) else names:
            files[name] = digest(ROOT / name)
    for path in cfg.get("music", {}).get("modules", {}).values():
        files[path] = digest(ROOT / path)
    return cfg, files


def main():
    import sys
    cfg = json.loads((ROOT / "film.json").read_text())
    settings, files = shared_audio(cfg)
    for p in [ROOT / "audio/narration.json", ROOT / "audio/provenance.json",
              *(ROOT / "audio/takes").rglob("*")]:
        if p.is_file():
            files[str(p.relative_to(ROOT))] = digest(p)
    paths = ["audio/manifest.json", "audio/music_manifest.json", "audio/cues.json", "film/timeline.json"]
    paths += ["film/audio/" + x + ".wav" for x in ("vo", "mix", "mix_music", "mix_music_solo",
              "mix_music_bed", "mix_music_foreground", "mix_effects", "mix_ambience")]
    audio_stage("feature", settings, files, [ROOT / p for p in paths],
                lambda: subprocess.run([sys.executable, "-B", "tools/build_audio.py", "--scenes", "all"],
                                       cwd=ROOT, check=True), ROOT / "audio/music_manifest.json")
    subprocess.run(["node", "tools/check_film.mjs"], cwd=ROOT, check=True)
    movie("feature", ROOT / sys.argv[1], ROOT / "film/audio/mix.wav", sys.argv[2:])


if __name__ == "__main__":
    main()
