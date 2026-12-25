# Runtime setup, low-level tuning, and request details

## Self-contained installation

The skill bundles pinned upstream identities, download/verification logic, CMake build commands, generation launching, and audio inspection. Source checkouts, compiled binaries, and GGUF weights live inside the ignored `.runtime/` directory and do not ship in Git. The workflow needs a host Python 3.9+ interpreter (standard library only) and native build/audio tools.

Set `ACE_SKILL` to the skill's actual directory. Native prerequisites are Git, CMake 3.20+, a C++17 compiler (GCC 13+ on Linux, Xcode CLT on macOS, MSVC 2022+ on Windows), curl, FFmpeg, and ffprobe. Typical host package sets:

- Debian/Ubuntu: `build-essential cmake git curl pkg-config ffmpeg`.
- Fedora: `gcc gcc-c++ make cmake git curl pkgconf-pkg-config ffmpeg-free`.
- Arch: `base-devel cmake git curl pkgconf ffmpeg`.
- macOS: Xcode command line tools, then Homebrew packages `cmake git curl pkg-config ffmpeg`.
- Windows: native 64-bit Python, Git, CMake, MSVC Build Tools 2022+ with the C++ desktop workload and Windows SDK, curl, FFmpeg, and ffprobe. Follow the [Windows procedure](windows.md).

Select a build backend with `setup --backend` (`cpu`, `vulkan`, `cuda`, `hip`, or `metal`) and optionally a GGUF package from [assets/models.json](../assets/models.json) with `--model`:

```bash
python3 "$ACE_SKILL/scripts/ace.py" setup --backend vulkan --jobs 4
python3 "$ACE_SKILL/scripts/ace.py" check --hash
python3 "$ACE_SKILL/scripts/ace.py" devices
```

`setup --build-only` compiles `audiocpp_cli` and `audiocpp_server` without downloading weights. `check --binaries-only` checks executables and verifies the `ace_music` loader is compiled in without requiring model files. Repeat `setup` with the same backend and omit `--build-only` to add verified weights.

Pinned engine: [0xShug0/audio.cpp](https://github.com/0xShug0/audio.cpp), revision `1692050aba69c346a5a63dc021e6c73566fccabc` (Apache-2.0). The installer configures `-DAUDIOCPP_DEPLOYMENT_BUILD=ON -DAUDIOCPP_MODEL_SET=custom -DAUDIOCPP_MODELS=ace_music` so only the `ace_music` family and core runtime compile, with embedded model specs for standalone execution from `.runtime/bin/`.

Pinned weights: [audio-cpp/ACE-Music-V1-Flash-GGUF](https://huggingface.co/audio-cpp/ACE-Music-V1-Flash-GGUF), revision `64e7b49ec800af688b0c7d7670d9274eb51fd8ec`:

| Package | Size | Trade-off |
| --- | ---: | --- |
| `ace-music-v1-flash-q8_0.gguf` (default) | 6.77 GB | Recommended default; stronger lyric coverage than `q4_0`. |
| `ace-music-v1-flash-q4_0.gguf` | 4.89 GB | Smaller memory footprint and faster bandwidth-bound runs; can drop occasional lyric lines compared to `q8_0`. |
| `ace-music-v1-flash-f16.gguf` | 10.30 GB | Highest weight precision for reference comparisons and ablation checks. |

Each GGUF bundles the looped language model, text encoders, diffusion transformer, stereo waveform decoder, tokenizers, and lyric-language classifier. The optional upstream speculative drafter is not included in `audio.cpp`.

The installer also downloads `LICENSE`, `LICENSE-py3langid`, and `NOTICE` into `.runtime/models/`. Do not infer weight rights from the engine's Apache-2.0 license.

## Backends and hardware tuning

### Vulkan

Vulkan works across AMD, Intel, and NVIDIA GPUs with Vulkan headers, `glslc`, SPIR-V headers, and a hardware Vulkan driver (a software renderer such as `llvmpipe` is not GPU acceleration):

```bash
python3 "$ACE_SKILL/scripts/ace.py" setup --backend vulkan --jobs 4
python3 "$ACE_SKILL/scripts/ace.py" devices
python3 "$ACE_SKILL/scripts/ace.py" generate \
  --request "audio/prompt.json" --backend vulkan --device Vulkan0 --threads 4 \
  --out-dir "audio/take-vulkan"
```

Confirm the actual device in `devices` and in `generation.log`.

### HIP / ROCm (AMD GPUs and Strix Halo)

Requires a ROCm compiler toolchain (`clang`/`clang++` under `ROCM_PATH` or `/opt/rocm/bin`, plus ROCm HIP/rocBLAS dev libraries). `ENGINE_ENABLE_HIP` and `ENGINE_ENABLE_CUDA` are mutually exclusive.

For AMD Strix Halo (`gfx1151`), `audio.cpp` provides an opt-in rocBLAS optimization flag (`ENGINE_HIP_STRIX_HALO_OPTIMIZATIONS=ON`) that avoids a known hipBLASLt decoder regression on `gfx1151`:

```bash
python3 "$ACE_SKILL/scripts/ace.py" setup --backend hip --gpu-targets gfx1151 --strix-halo-opt --jobs 4
python3 "$ACE_SKILL/scripts/ace.py" generate \
  --request "audio/prompt.json" --backend hip --threads 4 \
  --out-dir "audio/take-hip"
```

With automatic HIP selection, setup compares the detected GPU targets with the installed targets before deciding to rebuild. Use `--gpu-targets` to specify them explicitly.

`--hip-vmm on|off` controls `-DGGML_HIP_NO_VMM` when experimenting with HIP virtual memory management.

### CUDA

Requires CUDA Toolkit 12.0+ and a matching driver. Add `--cudnn-conv2d` during `setup` only when cuDNN dev headers/libraries are installed and you want the cuDNN waveform decoder path (`GGML_CUDA_CUDNN_CONV2D=ON`). Without it, CUDA uses the standard GGML decoder; `--decoder-direct-output-conv on` opts into CUDA's direct output convolution on the GGML decoder path.

### CPU and Metal

`setup --backend cpu` builds native host-ISA CPU kernels (`ENGINE_ENABLE_NATIVE_CPU=ON`) with OpenMP. On macOS, `setup --backend metal` enables Metal acceleration (and ANE decoder selection via `exec_plan` on arm64 macOS when built with ANE support).

## Request JSON and session tuning options

Native request JSON fields accepted by `ace.py generate --request`:

| Field | Default | Meaning |
| --- | --- | --- |
| `caption` | required | Musical description (genre, instruments, mood, production, ending). |
| `lyrics` | `""` | Song lyrics with optional section tags (`[Verse]`, `[Chorus]`). Empty selects `[Instrumental]`. |
| `duration_sec` | `30.0` | Upper duration budget in seconds (`0.08`–`600`). The model may stop earlier on end-of-song. |
| `language` | `"auto"` | Lyric language code or `"auto"` (uses the plan + bundled `py3langid` classifier). |
| `num_inference_steps` | `15` | Diffusion solver intervals (`>= 1`). Fewer steps are faster; verify audible trade-off. |
| `sampler_mode` | `"ab3"` | Diffusion solver: `"ab3"` (default) or `"euler"`. |
| `loop_depth` | `2` | Recurrence passes through the looped LM core (`1`, `2`, or `3`). Lower is faster; higher adds LM depth. |
| `generate_score` | `false` | Generate an intermediate `<abc>...</abc>` score before music tokens. The log keeps it as `ace_music.score`. |
| `score` | | ABC score to follow, or `--score-file`. Its tempo, key and metre go into the plan. |
| `plan_caption` | | Description that replaces the one the model writes in its plan, up to 2,048 characters. |
| `bpm`, `keyscale`, `timesignature` | | Tempo, key (`D minor`, `Bb major`) and beats per bar written into the plan. |
| `music_temperature` | `1.0` | Variety of the music tokens, `0.05`–`2`. Lower values repeat more, and much below `0.85` a take can get stuck on one sound. |
| `music_penalty` | `1.2` | Penalty on sounds heard in the last two seconds, `1`–`2`. `1` lets them be held and repeated. |
| `seed` | `42` | Sampling seed (`0`–`4294967295`). |
| `mode` | `"offline"` | `"offline"` or `"streaming"` (both write the final WAV to `--out`; streaming renders windows incrementally). |
| `out_format` | `"pcm24"` | WAV sample format: `"pcm24"` (default), `"pcm16"`, or `"float32"`. |
| `session` | `{}` | Optional object holding low-level session controls below. |

Supply `session` as a JSON object. Use `--dry-run` to validate the effective settings after CLI overrides. The text encoder can use CPU or the model backend. The decoder uses the model backend. cuDNN requires CUDA, and ANE requires Metal. With `--backend best`, the native engine checks the selected device and build capabilities at runtime. Direct output convolution and F32 VAE weights select GGML when the decoder implementation is unspecified.

Low-level `session` options are also available as CLI flags on `generate`.

| Option | Values | Default | Effect |
| --- | --- | --- | --- |
| `mem_saver` | `true` / `false` | `false` | Runs text encoders on CPU and caps decoder tiles at 64 latent frames. |
| `decoder_tile_frames` | `33`–`128` | `128` | Decoder tile length including its 32-frame overlap. Larger tiles repeat less overlap compute; smaller tiles lower peak VRAM. |
| `decoder_direct_output_conv` | `true` / `false` | `false` | CUDA + GGML decoder direct output convolution (faster decode, slightly higher peak VRAM). |
| `llm_weight_type` | `native`, `f32`, `f16`, `bf16`, `q8_0` | `native` | Override LM weight storage precision on load. |
| `dit_weight_type` | `native`, `f32`, `f16`, `bf16`, `q8_0` | `native` | Override DiT weight storage precision on load. |
| `text_encoder_weight_type` | `native`, `f32`, `f16`, `bf16`, `q8_0` | `native` | Override caption/lyric encoder storage precision independently. |
| `vae_weight_type` | `native`, `f16`, `f32` | `native` | Override waveform decoder storage (`f32` requires `exec_plan.decoder.impl="ggml"`). |
| `exec_plan` | JSON object | `{}` | Placement/implementation overrides, e.g. `{"text_encoder":{"backend":"cpu"},"decoder":{"impl":"ggml"}}`. |

Example request JSON:

```json
{
  "caption": "An instrumental piano trio with warm upright bass, brushed drums and a relaxed flowing piano melody, studio recording",
  "lyrics": "",
  "duration_sec": 30,
  "language": "auto",
  "num_inference_steps": 15,
  "sampler_mode": "ab3",
  "loop_depth": 2,
  "generate_score": false,
  "seed": 42,
  "mode": "offline",
  "out_format": "pcm24",
  "session": {
    "decoder_tile_frames": 128
  }
}
```

## Plan, score and repetition

Before any music the language model writes a plan with the fields `bpm`, `caption`, `duration`, `keyscale`, `language` and `timesignature`. The music tokens and the diffusion transformer follow the plan rather than the caption. Fields set in the request are written into the plan and the model continues from there. The finished plan is logged as `ace_music.plan`.

A score uses the layout the model writes itself: a `Vocal` voice that carries the chord names over rests in an instrumental, and an `Ins` voice with the notes, in alternating blocks of up to four bars.

```abc
X:1
T:
M:4/4
L:1/32
Q:1/4=66
V: Vocal clef=treble name="Vocal Melody" snm="Vocal"
V: Ins clef=treble name="Ins Melody" snm="Inst."
K:Dm
% intro
V: Vocal
"Dm"z32|"Dm"z32|"Gm"z32|"Dm"z32|
V: Ins
D8A8d16|D8A8d16|D8G8d16|D8A8d16|
```

Ask for a duration that fits the written bars. These controls match the [upstream program](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/docs/PROMPTING.md). `setup` adds them to the pinned engine with [plan-controls.patch](../assets/plan-controls.patch) and rebuilds it when the patch changes.

## Measure equivalent work

When benchmarking backends, quantizations or session options, keep the engine revision fixed.

- Keep the exact same caption, lyrics, `duration_sec`, `seed`, `num_inference_steps`, `sampler_mode`, `loop_depth`, `generate_score`, `mode`, and `threads`.
- Run configurations sequentially on an idle machine and separate cold startup / shader-cache compilation from warm steady-state runs.
- Record wall time, TTFA (`session.ttfa_ms`), native RTF, actual decoded audio duration (since early EOS changes total work!), selected physical device and build configuration.
- Verify technical audio pass (`quality-check.json`) and listen to confirm speed optimizations did not introduce artifacts or drop lyrics. Keep host-specific benchmarks and recordings in the user's project, outside the public skill.

Use a fresh or empty directory per take. The launcher creates `request-input.json` exclusively to reserve the directory across runtimes. Keep `audio.wav`, `generation.log` and the JSON reports together.

In `run-info.json`, `complete` means the process succeeded and `quality-check.json` passed. For `failed`, check `failed_stage` (`generation` or `inspection`). A missing or unreadable WAV can prevent a quality report. `wall_seconds` measures generation time and excludes inspection. A technical pass still requires listening.
