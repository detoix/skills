# tts: VoxCPM2 narration skill

An agent skill (Claude Code, or any agent that reads `SKILL.md`) for local text-to-speech with
[VoxCPM2](https://github.com/OpenBMB/VoxCPM) by OpenBMB: voice cloning from a short reference clip and
narration directed phrase by phrase. It grew out of months of Polish narration work (documentaries and
reels). The model speaks 30 languages. Waveform checks are language-independent and Polish spelling rules are isolated in `scripts/pronunciation_pl.py`.

## What it adds to VoxCPM2

- **Two-stage cloning.** Direct an 8–15-second mood sample, choose it by ear, then read the final
  script from that sample and its exact transcript. Final takes use the sample's expression and pace.
- **A reusable voice library.** `scripts/narrate.py --plan` checks the script against approved samples
  without loading the model or generating audio. Make a sample only for a missing mood; keep it for
  future scripts. Whole-script narration loads the model once and groups lines by mood.
- **Settings that hold up:** CFG 2.0, 20 steps for mood samples, 30 for final takes, no denoiser;
  provenance records each take's actual seed, reference, sample, backend and precision.
- **A faster CPU path:** float32, a compiled diffusion head and several lines decoded together
  (`scripts/voxcpm_fast.py`); same takes as the upstream sampler.
- **Intel GPU acceleration:** an optional OpenVINO diffusion head with CPU orchestration.
  Automatic selection prefers a compatible Intel GPU over CPU for both single lines and batches.
  GPU runtime failures fall back to CPU.
- **Native Vulkan inference.** The GGUF runtime supports voice design and continuation cloning,
  with optional two-line diffusion batching for whole-script narration.

## Install

Use [uv](https://docs.astral.sh/uv/) and the [Vulkan runtime guide](references/native-vulkan.md) to set up the
native VoxCPM2 CLI and GGUF models. The default setup installs the Python dependencies for the
narration adapter into the skill's own `.venv`.

```bash
git clone https://github.com/detoix/skills.git
mkdir -p ~/.claude/skills && cp -r skills/tts ~/.claude/skills/tts
~/.claude/skills/tts/scripts/setup_runtime.sh
```

Then ask the agent for a voiceover; it reads `SKILL.md` and drives the scripts. To run them yourself:

```bash
TTS_SKILL=~/.claude/skills/tts
"$TTS_SKILL/.venv/bin/python" "$TTS_SKILL/scripts/narrate.py" \
  --lines lines.json --library voices --plan
"$TTS_SKILL/.venv/bin/python" "$TTS_SKILL/scripts/narrate.py" \
  --lines lines.json --library voices --out takes --provenance provenance.json
```

`lines.json` is a list of `{"id", "say", "direction", "mood"}` objects (`mood` is optional).
The library holds `voice.wav`, approved mood samples and transcripts in `bank/bank.json`, and optional
mood-selection rules in `bank/rules.json`. `--plan` exits with 2 when the reference or any required
sample is missing or unusable. Follow `SKILL.md` to create and approve a missing mood; narration does
not generate mood samples itself. Every option is in `SKILL.md` and `--help`.

### Preparing mood samples

```bash
"$TTS_SKILL/.venv/bin/python" "$TTS_SKILL/scripts/narrate.py" \
  --library voices --preview-mood --sample calm.wav
# After listening approval, use the same original recording.
"$TTS_SKILL/.venv/bin/python" "$TTS_SKILL/scripts/narrate.py" \
  --library voices --add-mood calm --sample calm.wav --text "Exact spoken text"
```

By default, both commands soften harshness near 7.8 kHz with a narrow cut of up to 4.5 dB.
Use a 48 kHz WAV for the original. The filtered PCM24 WAV keeps its rate and length.
At 17.5 kHz and below the filter band cannot fit, so the commands report that the sample
is unchanged. Use `--no-soften-harshness` to keep the original at any rate.

A preview lives under `previews/`. Registration saves the raw source under `bank/originals/`,
records source and installed hashes, and uses the installed file for future narration.
The default filter rejects byte copies of known previews and corrected moods in the same library.
The base reference, previously registered moods and generated narration are left untouched.

## Python synthesis backend

Run `scripts/setup_runtime.sh --python` to install Python VoxCPM2. The Python backend runs on Linux
or macOS. On Windows, use WSL. It downloads about 5 GB of model weights on first use. Use an NVIDIA GPU
or a CPU with about 14 GB of free RAM. A C++ compiler enables the compiled CPU path.

`--device auto` chooses CUDA first, then OpenVINO on an available Intel GPU, then CPU.
`OPENVINO=1 scripts/setup_runtime.sh --python` installs OpenVINO explicitly, and `OPENVINO=0` skips it.
Install Intel's GPU OpenCL driver separately. Use `--device cpu` to force CPU or `--device openvino`
to request the Intel GPU path explicitly.

OpenVINO exports are generated locally and cached outside the skill folder; first use includes export and
compilation time. FP16 execution can change a take, so keep the backend and precision with its seed and
review a representative sample. Performance depends on the device and batch size; no universal speedup
is assumed. Do not publish model caches, reference voices, generated recordings or local benchmark logs.

## Automatic narration in paper-theatre

Use the generated film's `tools/auto_voice.py --plan` and then `tools/auto_voice.py` with the film audio interpreter. This driver calls this skill for synthesis, checks the literal recognition and raw signal, batches retries and builds one listening WAV. The default is one initial take plus three alternatives only for failed lines. Existing verified selections are retained. The standalone `narrate.py` command still produces raw batches.

The [optional per-language voice profile](references/prosody.md) scores each attempt for the same mood and prompt. Calibrated profiles can request alternatives. The original remains eligible. Without matching statistics the first clean candidate wins. Archive the checks, original takes and selection provenance with the project.

## Checking retakes

Omit `--seed` for a fresh narration. Keep lines and batch directories together with their provenance files.
Each take records its actual seed and a `qa` object. The checks run locally on the original WAV. They never trim or modify it.
The 10 ms RMS envelope estimates activity above −36 dB relative to its maximum. Activity within the first
10 ms triggers a warning. The end margin is recorded for diagnostics only. Always listen before concluding a syllable is missing.

An identical SHA-256 indicates a byte copy. For the same spoken text at the same sample rate, a waveform
correlation of at least 0.995 over the first two seconds triggers a full comparison. With full correlation
at least 0.995 and duration difference up to 20 ms, the result is `near_duplicate`. Otherwise it is
`same_start`. These checks target aligned raw retakes. Offsets and postprocessing can hide repeats.

## Optional transcript tools

If the calling workflow uses the standalone Whisper checks, run `scripts/setup_runtime.sh --asr`
and make FFmpeg available on `PATH`. Run the tools with the TTS skill's own interpreter.

- `scripts/tts_pronunciation_qa.py --script lines.json --tts-dir takes --language pl` reports word
  differences and waveform warnings. Add `--against old_takes` to check a prior batch. Use `check_text` for pronunciation spellings and set `--language` to the actual spoken language. The tool also accepts a project
  `script.json` with `metadata.language` and `tts_chunks`, and writes a JSON report. Exit 1 flags takes for
  listening. Exit 2 indicates the check could not complete.
- `scripts/compare_takes.py --lines lines.json --old takes --new retakes --language pl` uses Faster
  Whisper to compare free transcription, word confidence and tempo, and writes `comparison.wav`.
  Cache the `small` model before running this comparison. `scripts/word_confidence.py` ranks multiple
  takes of one line. Compare scores for the same line and confirm suspected mistakes by ear.

## Responsible use

Clone only your own voice, or a voice whose owner agreed to it. VoxCPM2's model card forbids impersonation,
fraud and disinformation and asks that AI-generated speech be labelled as such.

## License

The skill (this folder) is MIT-licensed, see [LICENSE](LICENSE). VoxCPM2 and its weights are Apache-2.0,
by OpenBMB.
