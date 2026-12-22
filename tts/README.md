# tts: VoxCPM2 narration skill

An agent skill (Claude Code, or any agent that reads `SKILL.md`) for local text-to-speech with
[VoxCPM2](https://github.com/OpenBMB/VoxCPM) by OpenBMB: voice cloning from a short reference clip and
narration directed phrase by phrase. It grew out of months of Polish narration work (documentaries and
reels). The model speaks 30 languages. Waveform checks are language-independent and Polish spelling rules are isolated in `scripts/pronunciation_pl.py`.

## What it adds to VoxCPM2

- **Direct voice cloning.** Each line uses one approved reference and a short instruction
  in the language of the narration. The same setup applies to retakes.
- **Script planning.** `scripts/narrate.py --plan` shows the exact input for each line
  and checks that the reference exists without loading the model.
- **Generation settings.** 30 steps, CFG 2.2 and no denoiser. Each take records
  the actual seed, reference, direction and backend.
- **A faster CPU path:** float32, a compiled diffusion head and several lines decoded together
  (`scripts/voxcpm_fast.py`); same takes as the upstream sampler.
- **Intel GPU acceleration:** an optional OpenVINO diffusion head with CPU orchestration.
  Automatic selection prefers a compatible Intel GPU over CPU for both single lines and batches.
  GPU runtime failures fall back to CPU.
- **Gufo Q8 batch narration.** Load the model and voice once per script on AMD Strix Halo.
- **Native Vulkan inference.** The GGUF runtime supports voice design and reference-only cloning.

## Install

Use [uv](https://docs.astral.sh/uv/) to install the Python dependencies for narration into the skill's own `.venv`.
The default installer sets up the Python adapter. Install a native engine and its weights separately.
For a fresh installation, follow the [Vulkan guide](references/native-vulkan.md).
If you already have a compatible batch worker, see [Gufo Q8](#gufo-q8-batch-narration).

An explicit `--native-config` must point to an existing file, even for `--plan`.
When the option is omitted,
`scripts/narrate.py` selects `.runtime/narrate.local.json` when present, then
`.runtime/narrate.json`. Each file is a complete configuration. Both stay outside Git.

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

Place the approved reference at `voices/voice.wav`. Write `lines.json` as a list of objects such as
`[{"id":"intro","direction":"spokojnie, z ciekawością","say":"Co tam widzisz?"}]`.
Use the spoken language for the direction. Each line goes to VoxCPM2 as `(direction)say`.
The optional `mood` label groups measurements for prosody calibration. See [SKILL.md](SKILL.md) for details.

## Gufo Q8 batch narration

On a host with the local Gufo VoxCPM2 batch worker installed, use this
configuration in `.runtime/narrate.json`. All relative paths start in the
configuration file's directory.

```json
{
  "backend": "gufo",
  "executable": "gufo/bin/gufo-batch",
  "model": "gufo/models/voxcpm2-q8_0.gguf",
  "timesteps": 30,
  "cfg": 2.2
}
```

The local `gufo-batch` helper uses Gufo's VoxCPM2 extension with an audio.cpp
Q8_0 GGUF. Supply the executable and model separately. This repository includes the Python adapter only.
It accepts the model path, prepared reference WAV, solver steps and CFG as
arguments. Each request contains four NUL-terminated UTF-8 fields in order
(spoken text, direction, seed, output WAV path). For each completed mono
48 kHz WAV it replies with `gufo-ok` and the synthesis time in seconds on
one line. The adapter verifies the result and records each take as it
finishes. Closing the input stream releases the model.

Use the same `scripts/narrate.py` commands as above. Keep an existing
[Vulkan configuration](references/native-vulkan.md) in
`.runtime/narrate-vulkan.json` and add
`--engine native --native-config "$TTS_SKILL/.runtime/narrate-vulkan.json"`
only when selecting it explicitly. Keep approved WAVs with their metadata.
A new Gufo process may produce a different waveform with the same seed.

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

The [optional per-language voice profile](references/prosody.md) scores each attempt for the same reference and delivery group. Calibrated profiles can request alternatives. The original remains eligible. Without matching statistics the first clean candidate wins. Archive the checks, original takes and selection provenance with the project.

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
