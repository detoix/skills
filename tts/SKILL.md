---
name: tts
description: "Generate local VoxCPM2 speech from one approved voice, direct each line in its spoken language, verify the audio and choose full-line retakes."
---

# VoxCPM2 TTS

Direct narration to fit the text, audience, and timing: choose how each passage should sound, generate it, and evaluate the result.

## Runtime

Resolve `TTS_SKILL` to the directory containing this file. Run the scripts with `$TTS_SKILL/.venv/bin/python`. Use `scripts/setup_runtime.sh` to install NumPy, SciPy and SoundFile into that environment.

Use `scripts/narrate.py` for single lines and scripts. For native narration, check `--native-config` first, then `.runtime/narrate.local.json`, then `.runtime/narrate.json`. Use the first applicable configuration. On Strix Halo with a separately installed `gufo-batch` worker and model, prefer [Gufo Q8](README.md#gufo-q8-batch-narration). One invocation loads the model and encodes the reference once per batch. For an explicit switch to [Vulkan](references/native-vulkan.md), use `--engine native --native-config "$TTS_SKILL/.runtime/narrate-vulkan.json"`.

For the Python synthesis backend, run `scripts/setup_runtime.sh --python`. It installs VoxCPM2 and PyTorch, using CUDA when an NVIDIA GPU is available and CPU otherwise. `TORCH_BACKEND=cpu|cu128|...` overrides this choice. On Linux the installer adds OpenVINO when it detects an Intel GPU. Use `OPENVINO=1` to request it or `OPENVINO=0` to skip it. Intel GPU execution requires a working OpenCL driver. The Python backend supports Linux and macOS. On Windows, use WSL.

Python synthesis downloads the `openbmb/VoxCPM2` weights on first use. Its default `--device auto` prefers CUDA, then OpenVINO on a compatible Intel GPU, then CPU. Use `--device cpu`, `--device openvino`, or `--device cuda:N` to select a backend. `--openvino-device GPU.0` can choose an Intel GPU when several are present.

The OpenVINO path (`scripts/voxcpm_openvino.py`) runs the diffusion estimator on the Intel GPU with an FP16 precision hint while the rest of the model uses CPU float32. It caches exports locally under the user cache directory (`--openvino-cache-dir` overrides it), keyed by model weights, configuration, runtime versions and input shapes; do not add exports, cache data, audio or local timing reports to the public skill. First use exports and compiles each required batch shape. GPU conversion, compilation or inference failure falls back to CPU with a diagnostic. Missing dependencies or a GPU in automatic mode also select CPU; an unavailable explicitly requested OpenVINO device raises an actionable error. Prefer this Intel GPU path over CPU whenever available; its actual performance depends on the device and workload. FP16 can change the generated take: verify diction and speaker identity on a representative passage and record the selected backend with the seed.

CPU orchestration uses float32 weights (about 14 GB of RAM), a compiled CPU diffusion head when needed, and up to `--rows` lines (default 4) decoded together. Each new CPU batch size compiles once per run, a fixed cost that a very short single line may not earn back (`--no-compile` skips CPU compilation, including fallback). Run one voice job at a time: parallel processes compete for cores and memory bandwidth, so put every line in one `--input` file instead, including retakes and every variant of a test, since each run pays the model load and compilation again. The diffusion head pads a batch to the next power of two (`--rows 3` costs as much as 4); a larger batch helps only up to a machine-dependent size, so measure once with `scripts/voxcpm_bench.py` for CPU row-size tuning. Changing batch size within the same backend preserves each line's seeded noise; changing backend or precision can change the take. Direct API calls on CPU support `device="cpu"`, `optimize=False`, without these speedups.

## Direct narration

Use one approved, clean 5–30 second recording named `voice.wav` in the voice library. Use it directly for every line and every retake. Keep the master unchanged. For a new synthetic speaker, use Voice Design with a description and a short natural passage in the target language. Have the listener approve the reference before narration. Clone only with consent and label the result as AI-generated.

Write a short delivery instruction for each line in the **language of the spoken text**. Use Polish for Polish, English for English, and the same principle for other languages. Choose concrete cues for intent, pace and emphasis. Vary them with the story. When adapting existing material, translate the instructions before synthesis and preserve the approved words. Check the first words by ear when pronunciation is uncertain.

`scripts/narrate.py` takes a JSON list. Write the direction without parentheses. The generator sends `(direction)say` to VoxCPM2. Captions and speech recognition use only the words of the line.

```json
[
  {"id":"opening","direction":"cicho, z ciekawością","say":"Słyszysz ten szum?"},
  {"id":"answer","direction":"ciepło, z lekkim uśmiechem","say":"To wiatr w koronach drzew."}
]
```

Expand numbers, dates and abbreviations for speech. Apply the [known misreadings](references/misreadings.md) for the language before the first take. Keep the written form for captions. Keep project-specific spellings in the project. Get explicit user approval before changing the shared pronunciation dictionary.

## Run a script

Use 30 inference steps, CFG 2.2 and no denoiser. Gufo and Python reuse the reference encoding for a batch. Vulkan launches a separate process for each line. A configured native runtime is selected automatically. Explicit Python device or batching options select Python. Use `--engine native` or `--engine python` to choose explicitly.

```bash
TTS_PYTHON="$TTS_SKILL/.venv/bin/python"
"$TTS_PYTHON" "$TTS_SKILL/scripts/narrate.py" --lines lines.json --library voices --plan
"$TTS_PYTHON" "$TTS_SKILL/scripts/narrate.py" --lines lines.json --library voices --out takes
```

Inspect the read-only plan for the language, exact wording and delivery of each selected line. It checks the reference path and inputs without loading the model. The optional `mood` field labels a prosody group for measurement only. The default group is `all`.

Outputs follow the original list positions, starting with `output_001.wav`, including for `--ids opening,answer`. Save `provenance.json` with each batch or set `--provenance` to its path. Keep sibling batch directories under the project's audio directory so the generator can check earlier attempts. Omit `--seed` for fresh takes. Line N uses the base seed plus N minus one. For a repeat run, use the same base seed, backend, precision, model and reference. Gufo output can vary across restarts even with these settings. Keep the approved WAV and its provenance for exact reuse.

For one line with the Python runtime, use the same reference and delivery convention.

```bash
"$TTS_PYTHON" "$TTS_SKILL/scripts/voxcpm_tts.py" \
  --text "Słyszysz ten szum?" --control "cicho, z ciekawością" \
  --reference-audio voices/voice.wav --output opening.wav
```

## Verify and assemble

All narration backends record raw waveform measurements and warnings under `takes[id].qa` in the provenance file. Review these before picking a take.

- Exclude `invalid_audio`, `identical` and `near_duplicate` from independent attempts. For `same_start` compare the endings separately and use another seed when the opening needs a fix.
- `short_start` flags activity within 10 ms of the start. Check the first word against the raw audio before fades. The end margin is informational only. Review `peak_at_limit` for clipping.
- Apply these checks in every language. For ASR use the spoken language, the line's `check_text` if provided, or its spoken form and caption spans. Only Polish uses `pronunciation_pl.py`. A pure word split or join is logged for context. Check ambiguous splits by ear, and review inflection when numbers come back as digits.

Check words, duration, finite samples, and clipping. Listen when audio inspection is available to judge expression and speaker identity; otherwise report the technical/content checks and leave listening judgment to the user.

Compare the literal free ASR transcript word by word with the intended spoken text. Use the calling project's recogniser or the [standalone checks](README.md#optional-transcript-tools). For paper-theatre projects use the project's `tools/auto_voice.py` with its audio interpreter. It runs `narrate.py` in the TTS environment. Generate one take per new line and retry failed word, waveform or calibrated prosody checks together in a single extra batch of three variants per failed line. Preserve the wording and direction. After this round, flag unresolved lines for listening with timestamps. Keep the prior choice when a requested replacement fails.

Run the same [measurements and profile checks](references/prosody.md) on the first attempt and every retake. Only a profile calibrated on direct takes from the same reference and language may request alternatives. Keep the original in the pool. Check held-out films and listener feedback before activating new limits. Keep channel data private. For a review of the narration, present one assembled file with times of residual issues. The user can request fixes by time. Do not ask them to pick individual variants by default.

Place phrases at visual beats, cut grouped takes at pauses, and add silence for intentional spacing. Apply music ducking and playback gain in the mix. Direct emotion during generation; pitch/tempo processing is a separate editorial choice. Check boundaries, overlaps, final peaks, and exported media.

[Official VoxCPM2 API](https://github.com/OpenBMB/VoxCPM#python-api) · [Maintainer explanation of style control](https://github.com/OpenBMB/VoxCPM/issues/210)
