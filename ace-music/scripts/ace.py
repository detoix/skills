#!/usr/bin/env python3
"""Install, check, and run a self-contained ACE Music V1 Flash C++ runtime."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time

from runtime_support import (BINARIES, IS_WINDOWS, binary_path, collect_build_artifacts, lock,
                             process_options, runtime_env, stop_process)

SKILL = Path(__file__).resolve().parent.parent
ENGINE_REPO = "https://github.com/0xShug0/audio.cpp.git"
ENGINE_REV = "1692050aba69c346a5a63dc021e6c73566fccabc"
INSTALLER_VERSION = 1
PATCHES = ("plan-controls.patch",)
FAMILY = "ace_music"
TASK = "gen"
PROMPT_MAX_CODEPOINTS = 4096
PLAN_CAPTION_MAX_CODEPOINTS = 2048
MAX_SEED = 4294967295
WEIGHT_TYPES = ("native", "f32", "f16", "bf16", "q8_0")
VAE_WEIGHT_TYPES = ("native", "f16", "f32")
SAMPLERS = ("ab3", "euler")
MODES = ("offline", "streaming")
OUT_FORMATS = ("pcm24", "pcm16", "float32")
BUILD_BACKENDS = ("cpu", "vulkan", "cuda", "hip", "metal")
RUN_BACKENDS = ("cpu", "vulkan", "cuda", "hip", "metal", "best")
# Passed on only when the request sets them.
CONTROL_KEYS = ("score", "plan_caption", "bpm", "keyscale", "timesignature", "music_temperature", "music_penalty")
REQUEST_KEYS = frozenset({
    "caption", "lyrics", "duration_sec", "language", "num_inference_steps",
    "sampler_mode", "loop_depth", "generate_score", "seed", "mode", "out_format", "session", *CONTROL_KEYS,
})
SESSION_KEYS = frozenset({
    "llm_weight_type", "dit_weight_type", "text_encoder_weight_type", "vae_weight_type",
    "mem_saver", "decoder_direct_output_conv", "decoder_tile_frames", "exec_plan",
})


def read_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path: str | Path, data) -> None:
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def run(command, **kwargs):
    print("Running:", " ".join(map(str, command)), flush=True)
    return subprocess.run(list(map(str, command)), check=True, **kwargs)


def patch_fingerprints() -> dict:
    return {name: hashlib.sha256((SKILL / "assets" / name).read_bytes()).hexdigest() for name in PATCHES}


def installed_patches(root: Path) -> dict:
    metadata = root / "install.json"
    return read_json(metadata).get("runtime_patches", {}) if metadata.is_file() else {}


def apply_patches(engine: Path) -> None:
    for name in PATCHES:
        patch = SKILL / "assets" / name
        apply = ["git", "-C", str(engine), "apply"]
        if subprocess.run([*apply, "--check", str(patch)], capture_output=True).returncode == 0:
            run([*apply, patch])
        elif subprocess.run([*apply, "--reverse", "--check", str(patch)], capture_output=True).returncode:
            raise ValueError(f"Bundled patch {name} does not match this checkout; preserve it and inspect its diff.")


def format_duration(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{float(value):.6f}".rstrip("0").rstrip(".")


def model_manifest() -> dict:
    return read_json(SKILL / "assets/models.json")


def model_entry(root: Path, model: str | None = None, *, default_if_missing: bool = False) -> dict:
    manifest = model_manifest()
    files = manifest["files"]
    if model is not None:
        selected = next((entry for entry in files if entry["name"] == model), None)
        if selected is None:
            raise ValueError(f"Unknown model: {model}. See assets/models.json.")
        return selected
    installed = [entry for entry in files if (root / "models" / entry["name"]).is_file()]
    if len(installed) == 1:
        return installed[0]
    if not installed and default_if_missing:
        default_name = manifest.get("default_model")
        selected = next((entry for entry in files if entry["name"] == default_name), None)
        if selected is not None:
            return selected
    raise ValueError("Select --model before the subcommand: " + ", ".join(entry["name"] for entry in files))


def verify_models(root: Path, full: bool = False, model: str | None = None) -> dict:
    entry = model_entry(root, model)
    path = root / "models" / entry["name"]
    if not path.is_file() or path.stat().st_size != entry["size"]:
        raise ValueError(f"Missing or incomplete model: {entry['name']}. Run setup.")
    with path.open("rb") as stream:
        if stream.read(4) != b"GGUF":
            raise ValueError(f"Invalid GGUF: {entry['name']}")
        if full:
            stream.seek(0)
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                digest.update(chunk)
            if digest.hexdigest() != entry["sha256"]:
                raise ValueError(f"SHA-256 mismatch: {entry['name']}. Remove the incomplete file and rerun setup.")
            print("SHA-256 OK:", entry["name"], flush=True)
    return entry


def ensure_models(root: Path, model: str | None = None) -> dict:
    models = root / "models"
    models.mkdir(parents=True, exist_ok=True)
    manifest = model_manifest()
    entry = model_entry(root, model, default_if_missing=True)
    base = f"https://huggingface.co/{manifest['repo']}/resolve/{manifest['revision']}"
    target = models / entry["name"]
    if not target.exists() or target.stat().st_size != entry["size"]:
        run(["curl", "--fail", "--location", "--retry", "3", "--continue-at", "-", "--output", target,
             f"{base}/{entry['name']}"])
    for notice in manifest.get("notices", ()):
        notice_path = models / notice
        if not notice_path.is_file():
            run(["curl", "--fail", "--location", "--retry", "3", "--output", notice_path, f"{base}/{notice}"])
    return verify_models(root, full=True, model=entry["name"])


def check(root: Path, full: bool = False, binaries_only: bool = False, model: str | None = None) -> None:
    if not binaries_only:
        verify_models(root, full, model)
    env = runtime_env(root)
    for name in BINARIES:
        path = binary_path(root, name)
        if not path.is_file() or (not IS_WINDOWS and not os.access(path, os.X_OK)):
            raise ValueError(f"Missing executable {path.name}. Run setup.")
        result = subprocess.run([str(path), "--version"], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", env=env)
        if result.returncode != 0 or not result.stdout.strip():
            detail = (result.stderr or result.stdout).strip()
            raise ValueError(f"Executable or dependency check failed: {name}: {detail}")
    cli = binary_path(root, "audiocpp_cli")
    loaders = subprocess.run([str(cli), "--list-loaders"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", env=env)
    if loaders.returncode != 0 or FAMILY not in loaders.stdout:
        detail = (loaders.stderr or loaders.stdout).strip()
        raise ValueError(f"Runtime does not expose {FAMILY} loader: {detail}")
    message = "Native binaries ready." if binaries_only else "Runtime ready."
    print(message, "No model inference was performed.")


def list_devices(root: Path, as_json: bool = False) -> None:
    cli = binary_path(root, "audiocpp_cli")
    if not cli.is_file() or (not IS_WINDOWS and not os.access(cli, os.X_OK)):
        raise ValueError(f"Missing executable {cli.name}. Run setup.")
    command = [str(cli), "--list-devices"]
    if as_json:
        command.append("--json")
    result = subprocess.run(command, env=runtime_env(root))
    if result.returncode != 0:
        raise ValueError(f"Device listing failed with exit code {result.returncode}.")


def _normalize_gpu_targets(raw: str | None) -> str | None:
    if raw is None:
        return None
    parts = [item.strip() for item in raw.replace(",", ";").split(";") if item.strip()]
    if not parts:
        raise ValueError("--gpu-targets must name at least one AMD gfx target (for example gfx1151).")
    if any(not re.fullmatch(r"gfx[0-9a-f]{3,}(?::(?:sramecc|xnack)[+-])*", item) for item in parts):
        raise ValueError("Expected AMD GPU targets such as gfx1151 or gfx90a.")
    return ";".join(sorted(set(parts)))


def _resolve_rocm_compilers() -> tuple[str, str]:
    rocm_home = Path(os.environ.get("ROCM_PATH") or os.environ.get("HIP_PATH") or "/opt/rocm")
    clang_c = rocm_home / "bin" / "clang"
    clang_cxx = rocm_home / "bin" / "clang++"
    if not (clang_c.is_file() and os.access(clang_c, os.X_OK) and clang_cxx.is_file() and os.access(clang_cxx, os.X_OK)):
        hipconfig = shutil.which("hipconfig")
        if hipconfig:
            llvm_dir = Path(subprocess.check_output([hipconfig, "-l"], text=True).strip())
            clang_c = llvm_dir / "clang"
            clang_cxx = llvm_dir / "clang++"
    if not (clang_c.is_file() and os.access(clang_c, os.X_OK) and clang_cxx.is_file() and os.access(clang_cxx, os.X_OK)):
        raise ValueError(f"ROCm clang/clang++ not found under {rocm_home}/bin or hipconfig -l. Install ROCm compiler packages or set ROCM_PATH.")
    return str(clang_c), str(clang_cxx)


def _detect_hip_targets() -> str:
    rocm_home = Path(os.environ.get("ROCM_PATH") or os.environ.get("HIP_PATH") or "/opt/rocm")
    for candidate in (rocm_home / "bin" / "amdgpu-arch", shutil.which("amdgpu-arch")):
        if candidate and Path(candidate).is_file():
            out = subprocess.run([str(candidate)], capture_output=True, text=True)
            targets = sorted({line.strip() for line in out.stdout.splitlines() if re.fullmatch(r"gfx[0-9a-f]{3,}", line.strip())})
            if targets:
                return ";".join(targets)
    for candidate in (rocm_home / "bin" / "rocminfo", shutil.which("rocminfo")):
        if candidate and Path(candidate).is_file():
            out = subprocess.run([str(candidate)], capture_output=True, text=True)
            targets = sorted({
                match.group(1)
                for line in out.stdout.splitlines()
                if (match := re.match(r"^\s+Name:\s+(gfx[0-9a-f]{3,})\s*$", line))
            })
            if targets:
                return ";".join(targets)
    raise ValueError("Could not detect AMD GPU target. Pass --gpu-targets (for example --gpu-targets gfx1151).")


def setup(args, root: Path) -> None:
    gpu_targets = _normalize_gpu_targets(args.gpu_targets)
    if gpu_targets and args.backend != "hip":
        raise ValueError("--gpu-targets is only valid with --backend hip.")
    if args.hip_vmm and args.backend != "hip":
        raise ValueError("--hip-vmm is only valid with --backend hip.")
    if args.strix_halo_opt:
        if args.backend != "hip":
            raise ValueError("--strix-halo-opt requires --backend hip.")
        if gpu_targets is None:
            gpu_targets = "gfx1151"
        elif gpu_targets != "gfx1151":
            raise ValueError("--strix-halo-opt requires --gpu-targets gfx1151.")
    if args.cudnn_conv2d and args.backend != "cuda":
        raise ValueError("--cudnn-conv2d requires --backend cuda.")
    if args.backend == "metal" and sys.platform != "darwin":
        raise ValueError("--backend metal is supported on macOS only.")

    if args.backend == "hip" and gpu_targets is None:
        gpu_targets = _detect_hip_targets()

    configuration = {
        "installer_version": INSTALLER_VERSION,
        "engine_revision": ENGINE_REV,
        "platform": sys.platform,
        "architecture": platform.machine(),
        "backend": args.backend,
        "gpu_targets": gpu_targets,
        "strix_halo_opt": bool(args.strix_halo_opt),
        "hip_vmm": args.hip_vmm,
        "cudnn_conv2d": bool(args.cudnn_conv2d),
        "model_set": "custom",
        "models": FAMILY,
        "runtime_patches": patch_fingerprints(),
    }
    installed = read_json(root / "install.json") if (root / "install.json").is_file() else {}
    reuse = (
        not args.rebuild
        and all(binary_path(root, name).exists() for name in BINARIES)
        and all(installed.get(key) == value for key, value in configuration.items())
    )

    tools: list[str] = [] if reuse else ["git", "cmake"]
    if not reuse and not IS_WINDOWS and args.backend != "hip":
        tools.append("c++")
    if not args.build_only:
        tools.extend(("curl", "ffmpeg", "ffprobe"))
    needed = [name for name in tools if not shutil.which(name)]
    if needed:
        raise ValueError("Missing native tools: " + ", ".join(needed) + ". See references/runtime.md for installation.")

    hip_compilers = _resolve_rocm_compilers() if not reuse and args.backend == "hip" and not IS_WINDOWS else None

    if reuse:
        with lock(root):
            selected_model = getattr(args, "model", None)
            if not args.build_only:
                selected_model = ensure_models(root, model=selected_model)["name"]
            check(root, binaries_only=args.build_only, model=selected_model)
        return

    with lock(root):
        engine = root / "engine"
        if not engine.exists():
            engine.mkdir(parents=True)
            run(["git", "-C", engine, "init"])
            run(["git", "-C", engine, "remote", "add", "origin", ENGINE_REPO])
            run(["git", "-C", engine, "config", "core.autocrlf", "false"])
            run(["git", "-C", engine, "fetch", "--depth", "1", "origin", ENGINE_REV])
            run(["git", "-C", engine, "checkout", "--detach", "FETCH_HEAD"])
        revision = subprocess.check_output(["git", "-C", str(engine), "rev-parse", "HEAD"], text=True).strip()
        if revision != ENGINE_REV:
            raise ValueError("Existing engine has a different revision. Use a new --runtime directory to preserve it.")
        apply_patches(engine)
        selected_model = getattr(args, "model", None)
        if not args.build_only:
            selected_model = ensure_models(root, model=selected_model)["name"]

        profile = args.backend
        if args.backend == "hip" and args.strix_halo_opt:
            profile = "hip-strix-halo"
        elif args.backend == "cuda" and args.cudnn_conv2d:
            profile = "cuda-cudnn"
        build = root / "build" / profile
        options = [
            "cmake", "-S", engine, "-B", build,
            "-DCMAKE_BUILD_TYPE=Release",
            "-DAUDIOCPP_DEPLOYMENT_BUILD=ON",
            "-DAUDIOCPP_MODEL_SET=custom",
            f"-DAUDIOCPP_MODELS={FAMILY}",
            "-DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=OFF",
            "-DENGINE_BUILD_TESTS=OFF",
            "-DENGINE_BUILD_EXAMPLES=OFF",
            "-DENGINE_ENABLE_NATIVE_CPU=ON",
            f"-DENGINE_ENABLE_CUDA={'ON' if args.backend == 'cuda' else 'OFF'}",
            f"-DENGINE_ENABLE_VULKAN={'ON' if args.backend == 'vulkan' else 'OFF'}",
            f"-DENGINE_ENABLE_HIP={'ON' if args.backend == 'hip' else 'OFF'}",
            f"-DENGINE_ENABLE_METAL={'ON' if args.backend == 'metal' else 'OFF'}",
            "-DENGINE_ENABLE_WEBGPU=OFF",
            "-DENGINE_ENABLE_SYCL=OFF",
            "-DCMAKE_BUILD_RPATH_USE_ORIGIN=ON",
        ]
        if args.backend == "hip":
            if hip_compilers:
                options += [f"-DCMAKE_C_COMPILER={hip_compilers[0]}", f"-DCMAKE_CXX_COMPILER={hip_compilers[1]}"]
            options += ["-UGPU_BUILD_TARGETS", "-UAMDGPU_TARGETS", f"-DGPU_TARGETS={gpu_targets}"]
            if args.strix_halo_opt:
                options.append("-DENGINE_HIP_STRIX_HALO_OPTIMIZATIONS=ON")
            if args.hip_vmm:
                options.append(f"-DGGML_HIP_NO_VMM={'OFF' if args.hip_vmm == 'on' else 'ON'}")
        if args.backend == "cuda" and args.cudnn_conv2d:
            options.append("-DGGML_CUDA_CUDNN_CONV2D=ON")

        run(options)
        run(["cmake", "--build", build, "--config", "Release", "--target", *BINARIES, "--parallel", str(args.jobs)])

        destination = root / "bin"
        pending = root / ".bin-pending"
        if pending.exists():
            shutil.rmtree(pending)
        pending.mkdir()
        for path in collect_build_artifacts(build):
            shutil.copy2(path, pending / path.name, follow_symlinks=False)
        backup = None
        if destination.exists():
            backups = root / "backups"
            backups.mkdir(exist_ok=True)
            backup = backups / f"bin-{time.time_ns()}"
            destination.rename(backup)
        metadata = root / ".install-pending.json"
        try:
            pending.rename(destination)
            check(root, binaries_only=args.build_only, model=selected_model)
            write_json(metadata, {
                **configuration,
                "installed_at": datetime.now(timezone.utc).isoformat(),
            })
            os.replace(metadata, root / "install.json")
        except BaseException:
            if destination.exists():
                shutil.rmtree(destination)
            if backup:
                backup.rename(destination)
            metadata.unlink(missing_ok=True)
            raise


def _validate_execution(session: dict, backend: str) -> None:
    plan = session.get("exec_plan", {})
    allowed = {"text_encoder": ("default", "ggml"), "decoder": ("default", "ggml", "cudnn", "ane")}
    # "best" leaves the device choice to the engine. Explicit constraints must still agree.
    possible = set(BUILD_BACKENDS) if backend == "best" else {backend}
    for name, config in plan.items():
        if name not in allowed or not isinstance(config, dict):
            raise ValueError(f"Invalid exec_plan component: {name}. Expected text_encoder or decoder settings.")
        if set(config) - {"impl", "backend", "params", "artifacts"} or any(
                config.get(k, {}) != {} for k in ("params", "artifacts")):
            raise ValueError(f"Unsupported option in exec_plan.{name}. Use impl or backend.")
        if config.get("impl", "default") not in allowed[name]:
            raise ValueError(f"Unsupported exec_plan.{name}.impl. Choose from {', '.join(allowed[name])}.")
        if "backend" in config:
            device = config["backend"]
            if device == "rocm":
                device = "hip"
            if device not in BUILD_BACKENDS:
                raise ValueError(f"Unsupported exec_plan.{name}.backend.")
            if name != "text_encoder" or device != "cpu":
                possible.intersection_update({device})

    decoder = plan.get("decoder", {}).get("impl", "default")
    if decoder in ("cudnn", "ane"):
        possible.intersection_update({"cuda" if decoder == "cudnn" else "metal"})
        if session.get("vae_weight_type") == "f32":
            raise ValueError("vae_weight_type=f32 requires the ggml decoder.")
    direct = session.get("decoder_direct_output_conv")
    if direct and (decoder not in ("ggml", "default") or "cuda" not in possible):
        raise ValueError("decoder_direct_output_conv requires CUDA and the ggml decoder.")
    if not possible:
        raise ValueError("exec_plan conflicts with the selected backend or decoder.")
    # A cuDNN build defaults to cuDNN. These options require GGML on every build.
    if decoder == "default" and (direct or session.get("vae_weight_type") == "f32"):
        session["exec_plan"] = {**plan, "decoder": {**plan.get("decoder", {}), "impl": "ggml"}}


def _validate_session_options(raw_session: dict, backend: str) -> dict:
    unknown = sorted(set(raw_session) - SESSION_KEYS)
    if unknown:
        raise ValueError("Unknown session option(s): " + ", ".join(unknown))
    session = {}
    for key in ("llm_weight_type", "dit_weight_type", "text_encoder_weight_type"):
        if key in raw_session:
            value = raw_session[key]
            if value not in WEIGHT_TYPES:
                raise ValueError(f"{key} must be one of: {', '.join(WEIGHT_TYPES)}.")
            session[key] = value
    if "vae_weight_type" in raw_session:
        value = raw_session["vae_weight_type"]
        if value not in VAE_WEIGHT_TYPES:
            raise ValueError(f"vae_weight_type must be one of: {', '.join(VAE_WEIGHT_TYPES)}.")
        session["vae_weight_type"] = value
    for key in ("mem_saver", "decoder_direct_output_conv"):
        if key in raw_session:
            value = raw_session[key]
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be a boolean.")
            session[key] = value
    if "decoder_tile_frames" in raw_session:
        value = raw_session["decoder_tile_frames"]
        if not isinstance(value, int) or isinstance(value, bool) or not 33 <= value <= 128:
            raise ValueError("decoder_tile_frames must be an integer between 33 and 128.")
        session["decoder_tile_frames"] = value
    if "exec_plan" in raw_session:
        value = raw_session["exec_plan"]
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError as exc:
                raise ValueError(f"exec_plan must be valid JSON: {exc}") from None
        if not isinstance(value, dict):
            raise ValueError("exec_plan must be a JSON object.")
        session["exec_plan"] = value
    _validate_execution(session, backend)
    return session


def _validate_controls(request: dict) -> None:
    for key in ("score", "plan_caption", "keyscale"):
        if key in request and (not isinstance(request[key], str) or not request[key].strip() or "\0" in request[key]):
            raise ValueError(f"{key} must be nonempty text.")
    if "score" in request and not re.search(r"^K:\s*[A-G]", request["score"], re.MULTILINE):
        raise ValueError("score must be ABC notation with a K: header.")
    if "plan_caption" in request:
        request["plan_caption"] = " ".join(request["plan_caption"].split())
        if len(request["plan_caption"]) > PLAN_CAPTION_MAX_CODEPOINTS:
            raise ValueError(f"plan_caption must fit {PLAN_CAPTION_MAX_CODEPOINTS} characters.")
    if "keyscale" in request:
        match = re.fullmatch(r"([A-G])([#b♯♭]?) (major|minor)", request["keyscale"].strip())
        if not match:
            raise ValueError("keyscale must name a key such as D minor, F# minor or Bb major.")
        request["keyscale"] = f"{match[1]}{ {'b': '♭', '♯': '#'}.get(match[2], match[2]) } {match[3]}"
    for key, low, high in (("bpm", 20, 300), ("music_temperature", 0.05, 2), ("music_penalty", 1, 2)):
        value = request.get(key, low)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key} must be a number between {low} and {high}.")
    metre = request.get("timesignature", 4)
    if isinstance(metre, bool) or not isinstance(metre, int) or not 1 <= metre <= 12:
        raise ValueError("timesignature must be the number of beats in a bar, 1 to 12.")


def request_data(args) -> tuple[dict, dict]:
    if args.request:
        loaded = read_json(args.request)
        if not isinstance(loaded, dict):
            raise ValueError("Request must be a JSON object.")
        unknown = sorted(set(loaded) - REQUEST_KEYS)
        if unknown:
            raise ValueError("Unknown request field(s): " + ", ".join(unknown))
        request = dict(loaded)
    else:
        request = {"caption": args.caption}

    session = request.pop("session", {})
    if not isinstance(session, dict):
        raise ValueError("session must be a JSON object.")

    if args.lyrics_file is not None:
        request["lyrics"] = args.lyrics_file.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    elif args.lyrics is not None:
        request["lyrics"] = args.lyrics

    if args.duration is not None:
        request["duration_sec"] = args.duration
    if args.language is not None:
        request["language"] = args.language
    if args.steps is not None:
        request["num_inference_steps"] = args.steps
    if args.sampler is not None:
        request["sampler_mode"] = args.sampler
    if args.loop_depth is not None:
        request["loop_depth"] = args.loop_depth
    if args.generate_score is not None:
        request["generate_score"] = args.generate_score == "on"
    if args.seed is not None:
        request["seed"] = args.seed
    if args.mode is not None:
        request["mode"] = args.mode
    if args.out_format is not None:
        request["out_format"] = args.out_format
    if args.score_file is not None:
        request["score"] = args.score_file.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    for key in CONTROL_KEYS[1:]:
        if getattr(args, key) is not None:
            request[key] = getattr(args, key)
    _validate_controls(request)

    caption = request.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        raise ValueError("Supply a nonempty caption via --caption or request JSON 'caption'.")
    lyrics = request.setdefault("lyrics", "")
    if not isinstance(lyrics, str):
        raise ValueError("lyrics must be a string.")
    if "\0" in caption or "\0" in lyrics:
        raise ValueError("Caption and lyrics cannot contain NUL characters.")
    effective_lyrics = lyrics if lyrics else "[Instrumental]"
    prompt_text = f"# Caption\n{caption}\n\n# Lyric\n{effective_lyrics}\n"
    if len(prompt_text) > PROMPT_MAX_CODEPOINTS:
        raise ValueError(
            f"Combined caption and lyrics prompt is {len(prompt_text)} characters; limit is {PROMPT_MAX_CODEPOINTS}."
        )

    duration = request.setdefault("duration_sec", 30.0)
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or not 0.08 <= duration <= 600.0:
        raise ValueError("duration_sec must be finite and between 0.08 and 600 seconds.")
    language = request.setdefault("language", "auto")
    if not isinstance(language, str) or not language.strip() or "\0" in language:
        raise ValueError("language must be a nonempty string.")
    steps = request.setdefault("num_inference_steps", 15)
    if not isinstance(steps, int) or isinstance(steps, bool) or steps < 1:
        raise ValueError("num_inference_steps must be a positive integer.")
    sampler = request.setdefault("sampler_mode", "ab3")
    if sampler not in SAMPLERS:
        raise ValueError(f"sampler_mode must be one of: {', '.join(SAMPLERS)}.")
    loop_depth = request.setdefault("loop_depth", 2)
    if not isinstance(loop_depth, int) or isinstance(loop_depth, bool) or loop_depth not in (1, 2, 3):
        raise ValueError("loop_depth must be 1, 2, or 3.")
    generate_score = request.setdefault("generate_score", False)
    if not isinstance(generate_score, bool):
        raise ValueError("generate_score must be a boolean.")
    seed = request.setdefault("seed", 42)
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed <= MAX_SEED:
        raise ValueError(f"seed must be an integer between 0 and {MAX_SEED}.")
    mode = request.setdefault("mode", "offline")
    if mode not in MODES:
        raise ValueError(f"mode must be one of: {', '.join(MODES)}.")
    out_format = request.setdefault("out_format", "pcm24")
    if out_format not in OUT_FORMATS:
        raise ValueError(f"out_format must be one of: {', '.join(OUT_FORMATS)}.")

    if args.mem_saver is not None:
        session["mem_saver"] = args.mem_saver == "on"
    if args.decoder_tile_frames is not None:
        session["decoder_tile_frames"] = args.decoder_tile_frames
    if args.decoder_direct_output_conv is not None:
        session["decoder_direct_output_conv"] = args.decoder_direct_output_conv == "on"
    if args.llm_weight_type is not None:
        session["llm_weight_type"] = args.llm_weight_type
    if args.dit_weight_type is not None:
        session["dit_weight_type"] = args.dit_weight_type
    if args.text_encoder_weight_type is not None:
        session["text_encoder_weight_type"] = args.text_encoder_weight_type
    if args.vae_weight_type is not None:
        session["vae_weight_type"] = args.vae_weight_type
    if args.exec_plan is not None:
        session["exec_plan"] = args.exec_plan

    validated_session = _validate_session_options(session, args.backend)
    return request, validated_session


def build_cli_command(root: Path, model_name: str, out: Path, request: dict, session: dict,
                      *, backend: str, device: str | None, threads: int) -> list[str]:
    command = [
        str(binary_path(root, "audiocpp_cli")),
        "--task", TASK,
        "--family", FAMILY,
        "--model", str(root / "models" / model_name),
        "--backend", backend,
        "--mode", request["mode"],
        "--threads", str(threads),
        "--text", request["caption"],
        "--seed", str(request["seed"]),
        "--out", str(out / "audio.wav"),
        "--out-format", request["out_format"],
        "--log",
        "--metrics",
    ]
    if device is not None:
        if device.isdigit():
            command += ["--device", device]
        else:
            command += ["--device-name", device]
    if request["lyrics"]:
        command += ["--request-option", f"lyrics={request['lyrics']}"]
    command += [
        "--request-option", f"duration_sec={format_duration(request['duration_sec'])}",
        "--request-option", f"language={request['language']}",
        "--request-option", f"num_inference_steps={request['num_inference_steps']}",
        "--request-option", f"sampler_mode={request['sampler_mode']}",
        "--request-option", f"loop_depth={request['loop_depth']}",
        "--request-option", f"generate_score={'true' if request['generate_score'] else 'false'}",
    ]
    for key in CONTROL_KEYS:
        if key in request:
            value = request[key]
            command += ["--request-option", f"{key}={value if isinstance(value, str) else format(value, 'g')}"]
    for key in sorted(session):
        value = session[key]
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif isinstance(value, dict):
            rendered = json.dumps(value, separators=(",", ":"), sort_keys=True)
        else:
            rendered = str(value)
        command += ["--session-option", f"{key}={rendered}"]
    return command


def generate(args, root: Path) -> None:
    request, session = request_data(args)
    out = Path(args.out_dir).expanduser().resolve()
    # Dry runs have no filesystem, network, model-loading, or runtime-check side effects.
    if args.dry_run:
        if args.model is not None:
            model_entry(root, args.model)
        print(json.dumps({
            "runtime": str(root),
            "out_dir": str(out),
            "backend": args.backend,
            "device": args.device,
            "threads": args.threads,
            "model": args.model,
            "request": request,
            "session": session,
        }, indent=2))
        return
    with lock(root):
        model = model_entry(root, args.model)["name"]
        check(root, model=model)
        out.mkdir(parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise ValueError("Output directory is not empty. Choose a new take directory.")
        # Different runtimes can share an output path. Only one can claim this take.
        saved_request = {**request, **({"session": session} if session else {})}
        with (out / "request-input.json").open("x", encoding="utf-8") as stream:
            json.dump(saved_request, stream, indent=2, ensure_ascii=True)
            stream.write("\n")
        command = build_cli_command(root, model, out, request, session,
                                    backend=args.backend, device=args.device, threads=args.threads)
        if not IS_WINDOWS and shutil.which("nice"):
            command = ["nice", "-n", "19", *command]
        if not IS_WINDOWS and shutil.which("ionice"):
            command = ["ionice", "-c", "3", *command]
        start = time.monotonic()
        status = "failed"
        stage = "generation"
        elapsed = None
        returncode = None
        try:
            with (out / "generation.log").open("w", encoding="utf-8") as log:
                env = runtime_env(root, args.threads)
                process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                           **process_options())
                try:
                    assert process.stdout is not None
                    for line in process.stdout:
                        print(line, end="", flush=True)
                        log.write(line)
                        log.flush()
                    returncode = process.wait()
                except BaseException:
                    stop_process(process)
                    raise
            if returncode:
                raise ValueError(f"Generation exited with {returncode}; inspect generation.log.")
            elapsed = time.monotonic() - start
            stage = "inspection"
            from inspect_audio import inspect_audio
            report = inspect_audio(out / "audio.wav")
            write_json(out / "quality-check.json", report)
            if not report["technical_pass"]:
                raise ValueError("Audio was saved but technical checks failed; inspect quality-check.json.")
            status = "complete"
        finally:
            write_json(out / "run-info.json", {
                "status": status,
                "returncode": returncode,
                "failed_stage": stage if status == "failed" else None,
                "wall_seconds": round(elapsed if elapsed is not None else time.monotonic() - start, 3),
                "threads": args.threads,
                "backend": args.backend,
                "device": args.device,
                "model": model,
                "request": request,
                "session": session,
                "engine_revision": ENGINE_REV,
                "runtime_patches": installed_patches(root),
                "model_revision": model_manifest()["revision"],
                "listening_review": "not performed",
            })
        print("Saved:", out / "audio.wav")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=None, help="Override the skill's ignored .runtime directory")
    parser.add_argument("--model", help="GGUF filename from assets/models.json; defaults to the single installed package")
    commands = parser.add_subparsers(dest="command", required=True)

    install = commands.add_parser("setup", help="Download and build; never generate audio")
    install.add_argument("--backend", choices=BUILD_BACKENDS, default="cpu")
    install.add_argument("--jobs", type=int, default=1)
    install.add_argument("--gpu-targets", help="AMD gfx target(s) for --backend hip (for example gfx1151)")
    install.add_argument("--strix-halo-opt", action="store_true",
                         help="Enable Strix Halo (gfx1151) HIP rocBLAS optimizations")
    install.add_argument("--hip-vmm", choices=("on", "off"), help="Control GGML_HIP_NO_VMM for --backend hip")
    install.add_argument("--cudnn-conv2d", action="store_true",
                         help="Enable GGML_CUDA_CUDNN_CONV2D for --backend cuda")
    install.add_argument("--build-only", action="store_true", help="Build native tools without downloading model weights")
    install.add_argument("--rebuild", action="store_true")

    ready = commands.add_parser("check", help="Verify runtime without inference")
    ready.add_argument("--hash", action="store_true")
    ready.add_argument("--binaries-only", action="store_true", help="Check native tools without requiring model weights")

    dev = commands.add_parser("devices", help="List available backend devices without loading a model")
    dev.add_argument("--json", action="store_true", dest="as_json")

    gen = commands.add_parser("generate", help="Generate music or song audio")
    sources = gen.add_mutually_exclusive_group(required=True)
    sources.add_argument("--request", type=Path)
    sources.add_argument("--caption")
    lyrics = gen.add_mutually_exclusive_group()
    lyrics.add_argument("--lyrics")
    lyrics.add_argument("--lyrics-file", type=Path, help="Read lyrics directly from a UTF-8 text file")
    gen.add_argument("--duration", type=float)
    gen.add_argument("--language")
    gen.add_argument("--steps", type=int)
    gen.add_argument("--sampler", choices=SAMPLERS)
    gen.add_argument("--loop-depth", type=int, choices=(1, 2, 3))
    gen.add_argument("--generate-score", choices=("on", "off"))
    gen.add_argument("--score-file", type=Path, help="Follow this ABC score instead of a composed one")
    gen.add_argument("--plan-caption", help="Replace the description the model writes in its plan")
    gen.add_argument("--bpm", type=float, help="Write this tempo into the plan")
    gen.add_argument("--keyscale", help="Write this key into the plan, for example 'D minor'")
    gen.add_argument("--timesignature", type=int, help="Write these beats per bar into the plan")
    gen.add_argument("--music-temperature", type=float, help="Below 1 the music varies less")
    gen.add_argument("--music-penalty", type=float, help="Below 1.2 sounds may be held and repeated")
    gen.add_argument("--seed", type=int)
    gen.add_argument("--mode", choices=MODES)
    gen.add_argument("--out-format", choices=OUT_FORMATS)
    gen.add_argument("--backend", choices=RUN_BACKENDS, default="cpu")
    gen.add_argument("--device", help="Backend device index (0) or ggml device name (for example Vulkan0)")
    gen.add_argument("--threads", type=int, default=4)
    gen.add_argument("--mem-saver", choices=("on", "off"))
    gen.add_argument("--decoder-tile-frames", type=int)
    gen.add_argument("--decoder-direct-output-conv", choices=("on", "off"))
    gen.add_argument("--llm-weight-type", choices=WEIGHT_TYPES)
    gen.add_argument("--dit-weight-type", choices=WEIGHT_TYPES)
    gen.add_argument("--text-encoder-weight-type", choices=WEIGHT_TYPES)
    gen.add_argument("--vae-weight-type", choices=VAE_WEIGHT_TYPES)
    gen.add_argument("--exec-plan", help="JSON execution plan for text_encoder/decoder")
    gen.add_argument("--out-dir", required=True, type=Path)
    gen.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()
    root = (args.runtime or SKILL / ".runtime").expanduser().resolve()
    if hasattr(args, "threads") and not 1 <= args.threads <= 256:
        parser.error("threads must be between 1 and 256")
    if hasattr(args, "jobs") and args.jobs < 1:
        parser.error("jobs must be positive")
    if args.command == "setup":
        if hasattr(os, "nice"):
            os.nice(19)
        setup(args, root)
    elif args.command == "check":
        check(root, args.hash, args.binaries_only, model=args.model)
    elif args.command == "devices":
        list_devices(root, args.as_json)
    else:
        generate(args, root)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Error: {exc}")
    except KeyboardInterrupt:
        sys.exit("Interrupted; completed files and logs were preserved.")
