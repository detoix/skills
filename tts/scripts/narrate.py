#!/usr/bin/env python3
"""Narrate each line from voice.wav and a delivery instruction in the spoken language."""
import argparse
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path

from voxcpm_tts import DEFAULT_CFG_VALUE, DEFAULT_INFERENCE_TIMESTEPS, DEFAULT_ROWS, build_final_text

CFG_VALUE, STEPS, ROWS = DEFAULT_CFG_VALUE, DEFAULT_INFERENCE_TIMESTEPS, DEFAULT_ROWS


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare_run(args, size):
    """Reuse the project's existing manifests as the index of earlier attempts."""
    from take_qa import TakeHistory

    out = Path(args.out).resolve()
    project = out.parent
    manifests = {out / "provenance.json", project / "provenance.json"}
    if args.provenance:
        manifests.add(Path(args.provenance).resolve())
    # Sibling batches share a script directory. Avoid scanning unrelated output roots.
    if project == Path(args.lines).resolve().parent or project.name == "audio":
        manifests.update(project.glob("*/provenance.json"))
    history = TakeHistory()
    used = set()
    for path in sorted(manifests):
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for take in data.get("takes", {}).values():
            seed = (take.get("generation") or {}).get("seed")
            if isinstance(seed, int):
                used.add(seed & 0xffffffff)
            if take.get("text") and take.get("sha256") and take.get("file"):
                recorded = Path(take["file"])
                if path.parent == project:
                    # A project-wide manifest points into e.g. audio/takes/output_001.wav.
                    folder = project / recorded.parent.name if recorded.parent.name else project
                else:
                    folder = path.parent
                history.add(take["text"], folder / recorded.name, take["sha256"])
    if args.seed is None:
        # Reserve a whole range even for --ids. Seeds follow the original list positions.
        limit = 2**31 - size
        start = secrets.randbelow(limit)
        while any(start <= seed < start + size for seed in used):
            start = (start + size) % limit
        args.seed = start
    print(f"Narration base seed {args.seed}", flush=True)
    return history


def generate(a, voice, lines, index):
    import soundfile as sf
    import torch
    from voxcpm import VoxCPM
    from voxcpm_tts import select_backend

    backend = select_backend(torch, a)
    t0 = time.perf_counter()
    device = ("cuda:0" if a.device in ("auto", "cuda") else a.device) if backend == "cuda" else "cpu"
    tts = VoxCPM.from_pretrained("openbmb/VoxCPM2", optimize=False, load_denoiser=False, device=device).tts_model
    fast = None
    if backend != "cuda":
        import voxcpm_fast as fast
        fast.prepare(tts, compile=backend == "cpu" and not a.no_compile)
        if backend == "openvino":
            try:
                import voxcpm_openvino
                voxcpm_openvino.configure(tts, device=a.openvino_device, cache_dir=a.openvino_cache_dir, compile_cpu=not a.no_compile)
            except Exception as exc:
                print(f"OpenVINO setup failed ({type(exc).__name__}: {exc}); continuing on CPU.", file=sys.stderr)
                backend = "cpu"
                if not a.no_compile:
                    tts.feat_decoder.estimator = fast.CompiledOrEager(tts.feat_decoder.estimator)
    print(f"model {time.perf_counter() - t0:.1f}s, backend {backend}", flush=True)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    prov_path = Path(a.provenance) if a.provenance else out / "provenance.json"
    prov_path.parent.mkdir(parents=True, exist_ok=True)
    prov = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {"takes": {}}
    voice_sha = sha(voice)
    cache = tts.build_prompt_cache(reference_wav_path=str(voice))
    texts = [line["input"] for line in lines]
    seeds = [line["seed"] for line in lines]
    done, total = 0, len(lines)
    estimator = tts.feat_decoder.estimator
    started_backend = getattr(estimator, "active_backend", backend)

    def cuda_takes():
        for j in range(len(lines)):
            torch.manual_seed(seeds[j])
            chunks = tts._generate_with_prompt_cache(
                target_text=texts[j], prompt_cache=cache, min_len=2, max_len=4096,
                inference_timesteps=STEPS, cfg_value=CFG_VALUE, retry_badcase=True,
                retry_badcase_max_times=3, retry_badcase_ratio_threshold=6.0, streaming=False)
            for wav, _, _ in chunks:
                yield j, wav.squeeze(0).cpu(), {"attempts": None}

    with torch.inference_mode():
        takes = (cuda_takes() if backend == "cuda" else
                 fast.generate_many(tts, texts, cache, a.seed, rows=a.rows, seeds=seeds,
                                    inference_timesteps=STEPS, cfg_value=CFG_VALUE))
        for j, audio, info in takes:
            line = lines[j]
            path = out / f"output_{index[line['id']]:03d}.wav"
            sf.write(path, audio.numpy(), tts.sample_rate)
            actual_backend = getattr(estimator, "active_backend", backend)
            mixed = started_backend != actual_backend
            done += 1
            print(f"{line['id']} {len(audio) / tts.sample_rate:.2f}s [{done}/{total}] {time.perf_counter() - t0:.0f}s", flush=True)
            prov["takes"][line["id"]] = {
                "file": os.path.relpath(path), "sha256": sha(path), "text": line["say"], "direction": line.get("direction"),
                "source": "narrate.py",
                "generation": {"model": "openbmb/VoxCPM2", "mode": "controllable cloning",
                               "reference_file": str(voice.resolve()), "reference_sha256": voice_sha,
                               "control": line["direction"], "mood": line.get("mood", "all"),
                               "cfg_value": CFG_VALUE, "inference_timesteps": STEPS,
                               "requested_device": a.device, "device": device if actual_backend == "cuda" else actual_backend,
                               "precision": None if mixed else "FP16 diffusion hint; float32 orchestration" if actual_backend == "openvino" else getattr(getattr(tts, "config", None), "dtype", None) if actual_backend == "cuda" else "float32",
                               "mixed_backend_possible": mixed, "fallback_reason": getattr(estimator, "fallback_reason", None),
                               "rows": min(a.rows, len(lines)) if backend != "cuda" else 1, "seed": seeds[j], "attempts": info.get("attempts")},
            }
            take = prov["takes"][line["id"]]
            take["qa"] = a.history.inspect(line["say"], path.resolve(), take["sha256"])
            if take["qa"]["flags"]:
                print(f"REVIEW {line['id']}: {take['qa']}", file=sys.stderr)
            prov_path.write_text(json.dumps(prov, ensure_ascii=False, indent=1), encoding="utf-8")


def default_native_config(runtime: Path) -> Path:
    local = runtime / "narrate.local.json"
    return local if local.is_file() else runtime / "narrate.json"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Narrate a script from a voice library.")
    ap.add_argument("--library", required=True)
    ap.add_argument("--lines", required=True)
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--provenance")
    ap.add_argument("--ids", default="")
    ap.add_argument("--seed", type=int, help="Explicit replay seed (default: fresh range per run)")
    ap.add_argument("--device", help="Python device (auto, cpu, openvino, cuda[:N])")
    ap.add_argument("--openvino-device")
    ap.add_argument("--openvino-cache-dir")
    ap.add_argument("--rows", type=int)
    ap.add_argument("--no-compile", action="store_true")
    ap.add_argument("--engine", choices=("python", "native"), default=None)
    ap.add_argument("--native-config", type=Path)
    a = ap.parse_args(argv)
    native_required = a.native_config is not None or a.engine == "native"
    if a.native_config is None:
        a.native_config = default_native_config(Path(__file__).resolve().parent.parent / ".runtime")
    if native_required and not a.native_config.is_file():
        ap.error(f"--native-config file not found: {a.native_config}")
    python_options = a.no_compile or any(value is not None for value in (
        a.device, a.openvino_device, a.openvino_cache_dir, a.rows,
    ))
    if a.device is None:
        a.device = "auto"
    if a.openvino_device is None:
        a.openvino_device = "GPU"
    if a.rows is None:
        a.rows = ROWS
    voice = Path(a.library) / "voice.wav"
    if a.rows < 1:
        ap.error("--rows must be at least 1")
    lines = json.loads(Path(a.lines).read_text(encoding="utf-8"))
    if not isinstance(lines, list) or not lines:
        ap.error("--lines must contain a nonempty JSON list")
    if any(not isinstance(l, dict) or not isinstance(l.get("id"), str) or not l["id"].strip()
           or not isinstance(l.get("say"), str) or not l["say"].strip() for l in lines):
        ap.error("each line needs a nonempty string id and say")
    all_ids = {l["id"] for l in lines}
    if len(all_ids) != len(lines):
        ap.error("line ids must be unique")
    wanted = {s.strip() for s in a.ids.split(",") if s.strip()} if a.ids else all_ids
    if not wanted or wanted - all_ids:
        ap.error("--ids contains no valid selection or unknown ids: " + ", ".join(sorted(wanted - all_ids)))
    selected = [line for line in lines if line["id"] in wanted]
    for line in selected:
        direction = line.get("direction")
        if (not isinstance(direction, str) or not direction.strip()
                or any(c in direction for c in "()\n\r")):
            ap.error(f"{line['id']}: supply a delivery direction without parentheses in the spoken language")
        if "mood" in line and (not isinstance(line["mood"], str) or not line["mood"].strip()):
            ap.error(f"{line['id']}: expected a nonempty prosody group")
        line["direction"] = direction.strip()
        line["input"] = build_final_text(line["say"], line["direction"])
    if not voice.is_file():
        print(f"MISSING reference: {voice}")
        return 2
    if a.plan:
        print(f"Reference: {voice}, {len(selected)} lines")
        for line in selected:
            print(f"{line['id']} {line['input']}")
        return 0
    if not a.out:
        ap.error("--out is required")
    index = {l["id"]: i + 1 for i, l in enumerate(lines)}
    engine = a.engine or ("native" if not python_options and a.native_config.is_file() else "python")
    if engine == "native" and python_options:
        ap.error("--device, --openvino-device, --openvino-cache-dir, --rows and --no-compile configure the Python backend")
    a.history = prepare_run(a, len(lines))
    for line in selected:
        line["seed"] = a.seed + index[line["id"]] - 1
    if engine == "native":
        from native_narration import generate as generate_native
        generate_native(a, voice, selected, index)
    else:
        generate(a, voice, selected, index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
