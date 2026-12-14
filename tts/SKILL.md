---
name: tts
description: "Generate local speech and voice clones with VoxCPM2: reuse a voice library, create only missing moods, then narrate scripts, check speech and select full-line retakes."
---

# VoxCPM2 TTS

Direct narration to fit the text, audience, and timing: choose how each passage should sound, generate it, and evaluate the result.

## Runtime

The [native Vulkan runtime](references/native-vulkan.md) supports GGUF voice design and continuation cloning. The Python synthesis commands use `voxcpm_tts.py`.

Run the TTS scripts with this skill's own `$TTS_SKILL/.venv/bin/python`. Resolve `TTS_SKILL` to the directory containing this file. Use `scripts/setup_runtime.sh` to install NumPy, SciPy and SoundFile into that environment. Follow the [native Vulkan guide](references/native-vulkan.md) to configure the VoxCPM2 CLI and GGUF weights. With `.runtime/narrate.json` configured, `scripts/narrate.py` selects Vulkan narration for whole scripts by default.

For the Python synthesis backend, run `scripts/setup_runtime.sh --python`. It installs VoxCPM2 and PyTorch, using CUDA when an NVIDIA GPU is available and CPU otherwise. `TORCH_BACKEND=cpu|cu128|...` overrides this choice. On Linux the installer adds OpenVINO when it detects an Intel GPU. Use `OPENVINO=1` to request it or `OPENVINO=0` to skip it. Intel GPU execution requires a working OpenCL driver. The Python backend supports Linux and macOS. On Windows, use WSL.

Python synthesis downloads the `openbmb/VoxCPM2` weights on first use. Its default `--device auto` prefers CUDA, then OpenVINO on a compatible Intel GPU, then CPU. Use `--device cpu`, `--device openvino`, or `--device cuda:N` to select a backend. `--openvino-device GPU.0` can choose an Intel GPU when several are present.

The OpenVINO path (`scripts/voxcpm_openvino.py`) runs the diffusion estimator on the Intel GPU with an FP16 precision hint while the rest of the model uses CPU float32. It caches exports locally under the user cache directory (`--openvino-cache-dir` overrides it), keyed by model weights, configuration, runtime versions and input shapes; do not add exports, cache data, audio or local timing reports to the public skill. First use exports and compiles each required batch shape. GPU conversion, compilation or inference failure falls back to CPU with a diagnostic. Missing dependencies or a GPU in automatic mode also select CPU; an unavailable explicitly requested OpenVINO device raises an actionable error. Prefer this Intel GPU path over CPU whenever available; its actual performance depends on the device and workload. FP16 can change the generated take: verify diction and speaker identity on a representative passage and record the selected backend with the seed.

CPU orchestration uses float32 weights (about 14 GB of RAM), a compiled CPU diffusion head when needed, and up to `--rows` lines (default 4) decoded together. Each new CPU batch size compiles once per run, a fixed cost that a very short single line may not earn back (`--no-compile` skips CPU compilation, including fallback). Run one voice job at a time: parallel processes compete for cores and memory bandwidth, so put every line in one `--input` file instead, including retakes and every variant of a test, since each run pays the model load and compilation again. The diffusion head pads a batch to the next power of two (`--rows 3` costs as much as 4); a larger batch helps only up to a machine-dependent size, so measure once with `scripts/voxcpm_bench.py` for CPU row-size tuning. Changing batch size within the same backend preserves each line's seeded noise; changing backend or precision can change the take. Direct API calls on CPU support `device="cpu"`, `optimize=False`, without these speedups.

## Clone in two stages

Narration takes two passes. The first gives it a mood, the second gives it quality and reads the script.

| Stage | Inputs | Mode | Result |
|---|---|---|---|
| 1. Mood | `--reference-audio` + delivery instruction | Controllable Cloning: clones the timbre, steers expression and pace | Mood samples of 8–15 s, chosen by ear |
| 2. Quality | `--prompt-audio` + its exact transcript (`--prompt-text` / `--prompt-file`) + `--reference-audio` | Ultimate Cloning: continues the sample's rhythm and emotion; style instructions are ignored | The final takes |

Keep the approved samples with their transcripts in a voice library next to the reference, one per mood. Stage 1 runs only for a mood the library lacks, and an approved final take can also become a sample. At stage 2 no instruction comes before the text, so first words follow the rules of their own language. A take inherits its sample's pace: measure the sample's syllables per second and choose one near the pace you want, since a slow sample slows every line made from it.

Start with a clean, representative 5–30-second reference and keep it the same across the piece and the library. Clone only a voice whose owner agreed to it, and label the result as AI-generated: VoxCPM2's terms forbid impersonation, fraud and disinformation. To create a new voice instead, use Voice Design: text with a parenthetical voice description.

## Stage 1: direct the mood

Infer the listener, speaker's intent, and emotional progression from the request. Choose a mood for each kind of passage and concrete delivery qualities for it: curiosity, a smile, intimacy, emphasis, pace. Use punctuation and natural pauses to support them.

Put English instructions in parentheses immediately before the spoken text; `--control` supplies one shared instruction. Keep the spoken language unchanged. Example of a conversational opening, cheerful middle, and gentle close:

```text
(conversational, curious, slightly smiling)Masz chwilę dla siebie? Wyobraź sobie pierwszy kawałek.
(warm, cheerful, clear diction)Ależ to jest dobre! Ten smak od razu poprawia mi humor.
(warm, intimate, unhurried)A teraz zwolnij. Ta chwila jest tylko twoja.
```

The instruction is plain text joined to the spoken text, so its language carries into the first word: after an English (or Chinese) instruction, the first word of other languages can come out with English rules, as Polish "Co" read "Ko" or "Pylos" read "Pailos". Instructions written in the spoken language avoid that but steer the style only weakly, so keep them in English, listen to the start of every sample and take another seed when it is wrong.

Keep each original mood candidate. Prepare the listening copy with `narrate.py --preview-mood` below, compare it with the original and let the listener choose before registration. Check identity, diction, pace, emotional contrast and clarity of consonants. Refine the direction or seed for weak candidates. Preserve approved copy; when wording is editable, conversational phrasing can help.

## Settings

Use CFG `2.0`, `20` inference steps at stage 1 and `30` at stage 2, denoiser disabled; adjust for observed issues. For direct `voxcpm_tts.py` calls, batch line N uses `S + N − 1`. Omit `--seed` for a fresh draw. Reproduce a take using the same backend and precision as well as its seed. For repeatable direct API calls, use the installed API's supported seed mechanism, such as a `seed` argument or `torch.manual_seed(seed)` before generation. Prepare digits, dates, abbreviations, and mixed-language tokens using `--normalize` or explicit spoken wording as appropriate; spell foreign names and words that also exist in English the way they should sound, apply the [known misreadings](references/misreadings.md) for the spoken language before the first run, and keep the written form for captions.

## Generate with the Python backend

With `TTS_SKILL` set to this skill directory and `TTS_PYTHON` to `$TTS_SKILL/.venv/bin/python`:

```bash
"$TTS_PYTHON" "$TTS_SKILL/scripts/voxcpm_tts.py" \
  --text "Mała chwila. Wielka przyjemność." \
  --reference-audio "voice.wav" \
  --control "warm, intimate, gently smiling" \
  --cfg-value 2 --inference-timesteps 20 --output "close.wav"
```

That is stage 1. At stage 2, batch one utterance per nonempty UTF-8 line, without instructions. A batch shares one sample, so group the lines by mood. Batch mode loads the model and reference cache once; CPU/OpenVINO decoding processes `--rows` lines together and saves each as it finishes:

```bash
"$TTS_PYTHON" "$TTS_SKILL/scripts/voxcpm_tts.py" \
  --input "takes.txt" --output-dir "takes" --reference-audio "voice.wav" \
  --prompt-audio "mood.wav" --prompt-file "mood.txt" \
  --cfg-value 2 --inference-timesteps 30
```

Outputs `output_001.wav`, etc. follow input-line order. Regenerate individual takes in single-output mode using the original backend (`--device openvino` when the batch used it); `--seed S + N − 1` reuses batch line N's noise, another seed gives a new take. Preserve native 48 kHz sources and record reference, text, direction, parameters, actual backend/precision (including any CPU fallback), controlled seed, and duration in the project's existing audio manifest.

## Narrate a script from the library

`scripts/narrate.py` is this skill's interface for whole scripts: it takes the lines and a voice library, and the generator used by the paper-theatre automatic workflow.

An ignored `.runtime/narrate.json` selects the native CLI when present. Explicit Python device or batching options select Python when `--engine` is omitted. Use `--engine python|native` to choose the engine or `--native-config` to select a native configuration. The [native runtime guide](references/native-vulkan.md) covers filtered 16 kHz prompt preparation, two-line LocDiT batching and selective Q8_0 weights.

- Library: `voice.wav`, `bank/bank.json` (mood → sample, exact transcript, direction, measured pace), optional `bank/rules.json` mapping a line's direction to a mood.
- Lines: a JSON list of `{"id", "say", "direction", "mood"}`, `mood` optional. A take is `output_NNN.wav` by its place in the list.

```bash
"$TTS_PYTHON" "$TTS_SKILL/scripts/narrate.py" --lines lines.json --library voices --plan
"$TTS_PYTHON" "$TTS_SKILL/scripts/narrate.py" --lines lines.json --library voices --out takes --provenance provenance.json
"$TTS_PYTHON" "$TTS_SKILL/scripts/narrate.py" --library voices --preview-mood --sample clip.wav
"$TTS_PYTHON" "$TTS_SKILL/scripts/narrate.py" --library voices --add-mood NAME --sample clip.wav --text "exact transcript" --direction "..."
```

Use the original mood WAV as `--sample` for both commands. The default `--soften-harshness` applies a narrow dip around 7.8 kHz (up to 4.5 dB). Preview prints the listening path. Registration prepares the same audio from the original, saves the original under `bank/originals/` and records both hashes. If the listener prefers the original, register with `--no-soften-harshness`. Keep the raw candidate outside the target bank path.

The filter is confined to mood preparation. Keep the base reference `voice.wav`, existing moods, Voice Design outputs and final takes unchanged. Both engines use the stored mood directly. The native engine's 16 kHz conversion is a separate step.

`--plan` lists each mood's lines, checks that the reference exists and validates sample files against their recorded hashes, and generates nothing. It exits with 2 for a missing reference, an uncovered mood or an unusable sample; repair a changed sample instead of treating a hash mismatch as approval to regenerate it. Make a mood only when the plan reports it missing: run stage 1, let the listener choose by ear, and `--add-mood` keeps the clip for all later work. For retakes, `--ids` picks the lines and `--mood` forces another sample. Use a fresh output directory and omit `--seed` for new takes. Reserve explicit seeds for deliberate comparisons and replays. `--device`, `--openvino-device`, `--openvino-cache-dir`, `--rows` and `--no-compile` have the same meaning as in the generator above. Output numbering always follows the original list, including retakes; unknown IDs are rejected. Provenance records the seed actually used, rather than deriving it later from line order.

For each run, `narrate.py` draws a seed range that avoids recorded seeds in the output, specified manifest, and project provenance. Keep the script and batch directories together under the same audio directory so it can also check sibling batches. Save every batch manifest. For native paired replays retain the partner and lane.

## Verify and assemble

Both narration backends record raw waveform measurements and warnings under `takes[id].qa` in the provenance file. Review these before picking a take.

- Exclude `invalid_audio`, `identical` and `near_duplicate` from independent attempts. For `same_start` compare the endings separately and use another seed when the opening needs a fix.
- `short_start` flags activity within 10 ms of the start. Check the first word against the raw audio before fades. The end margin is informational only. Review `peak_at_limit` for clipping.
- Apply these checks in every language. For ASR use the spoken language, the line's `check_text` if provided, or its spoken form and caption spans. Only Polish uses `pronunciation_pl.py`. A pure word split or join is logged for context. Check ambiguous splits by ear, and review inflection when numbers come back as digits.

Check words, duration, finite samples, and clipping. Listen when audio inspection is available to judge expression and speaker identity; otherwise report the technical/content checks and leave listening judgment to the user.

Compare the literal free ASR transcript word by word with the intended spoken text. Use the calling project's recogniser or the [standalone checks](README.md#optional-transcript-tools). For paper-theatre projects use the project's `tools/auto_voice.py` with its audio interpreter. It runs `narrate.py` in the TTS environment. Generate one take per new line and retry failed word, waveform or calibrated prosody checks together in a single extra batch of three variants per failed line. Preserve the wording and mood. Keep the prior choice when a requested replacement fails.

Run the same [measurements and profile checks](references/prosody.md) on the first attempt and every retake. A calibrated mood profile may request alternatives. Keep the original in the pool. Check held-out films and listener feedback before activating new limits. Keep channel data private. For a review of the narration, present one assembled file with times of residual issues. The user can request fixes by time. Do not ask them to pick individual variants by default.

Place phrases at visual beats, cut grouped takes at pauses, and add silence for intentional spacing. Apply music ducking and playback gain in the mix. Direct emotion during generation; pitch/tempo processing is a separate editorial choice. Check boundaries, overlaps, final peaks, and exported media.

[Official cloning modes](https://github.com/OpenBMB/VoxCPM#python-api) · [Maintainer explanation of style control](https://github.com/OpenBMB/VoxCPM/issues/210)
