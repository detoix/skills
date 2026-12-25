---
name: ace-music
description: Generate local music, instrumental underscores, jingles, and songs with ACE Music V1 Flash via audio.cpp. Set up the self-contained GGUF model and native C++/GGML runtime, tune backend speed and memory options, render prompts, and verify audio files. Use for ACE Music V1 Flash generation; speech narration belongs to a TTS workflow.
---

# ACE Music

Use ACE Music V1 Flash through its portable C++/GGML runtime (`0xShug0/audio.cpp`) to make 48 kHz stereo music and songs from a caption and optional lyrics. Each GGUF package is self-contained (looped language model, text encoders, diffusion transformer, waveform decoder, tokenizers, and lyric-language classifier) with no Python inference stack. Resolve every bundled resource relative to this skill directory.

## Prepare the runtime

Set `ACE_SKILL` to this skill's resolved directory. Keep downloads, source checkouts, compiled programs, and installation metadata in its ignored `.runtime/` directory. Keep prompts, generated audio, logs, and listening decisions in the user's project.

Check an existing installation without loading a model:

```bash
python3 "$ACE_SKILL/scripts/ace.py" check
```

Inspect available backend devices without loading weights:

```bash
python3 "$ACE_SKILL/scripts/ace.py" devices
```

`setup --backend` selects the build backend (`cpu`, `vulkan`, `cuda`, `hip`, or `metal`). `generate` accepts `--backend` and an optional `--device` (index like `0`, or ggml device name like `Vulkan0`). The native log records the actual backend, device, TTFA, wall time, and RTF. See the [runtime reference](references/runtime.md) and the [native Windows setup](references/windows.md).

Select a GGUF package from `assets/models.json` with `--model FILENAME` before the subcommand (`ace-music-v1-flash-q8_0.gguf` is the default during `setup`; `q4_0` and `f16` are also pinned). `--model` may be omitted on `check` and `generate` when exactly one package is installed. The installer checks out the pinned `audio.cpp` revision, links only the `ace_music` family for faster builds, downloads the selected GGUF plus its license and notices, verifies SHA-256, and compiles `audiocpp_cli` and `audiocpp_server`.

`setup` installs without generating audio. `check`, `devices`, and `--dry-run` perform no inference. Honor requests to prepare only, defer generation, or limit CPU use. Reuse a valid installation instead of downloading another copy.

## Direct and generate a take

Infer instrumentation, mood, pace, duration, and space for narration from the brief. Write a clear caption describing genre, instruments, production feel, and whether a complete ending is desired. Distinguish an attention-grabbing song or theme from a neutral background underscore: sustained textures, stable harmony, restrained dynamics, and smooth timbral movement suit speech beds far better than prominent vocal hooks or busy drums.

For instrumental output, leave lyrics empty (the runtime automatically injects `[Instrumental]`). Empty lyrics strongly condition instrumental output, but still verify by ear that no humming, vocal chops, or choir appeared.

For lyrics stored in a file, pass `generate --lyrics-file path/to/lyrics.txt` to read UTF-8 directly in Python instead of passing text through shell decoding. Combined `# Caption` and `# Lyric` input must fit within 4096 Unicode characters. JSON artifacts escape non-ASCII characters without changing the decoded lyrics. Before inference, compare the dry-run lyrics with the source text, including diacritics.

Match the requested duration and musical form; use a short audition when that is what the user requested. `duration_sec` is an upper budget (0.08–600 s; the model may finish earlier when it emits an end token). Keep default `num_inference_steps=15`, `sampler_mode="ab3"`, and `loop_depth=2` when judging a standard render; adjust them intentionally for speed or quality experiments. Use a JSON request file for reproducible takes or low-level session tuning:

```bash
python3 "$ACE_SKILL/scripts/ace.py" generate \
  --request "audio/prompt.json" --backend "$ACE_BACKEND" --device "$ACE_DEVICE" --threads 4 \
  --out-dir "audio/take-01"
```

Or generate directly from CLI arguments:

```bash
python3 "$ACE_SKILL/scripts/ace.py" generate \
  --caption "An instrumental piano trio with warm upright bass, brushed drums, and a relaxed melody" \
  --duration 30 --seed 42 --backend "$ACE_BACKEND" --threads 4 \
  --out-dir "audio/take-01"
```

`--dry-run` validates the request, prompt length, and session options without creating output, downloading anything, or loading weights. The launcher uses low process priority, bounds CPU/OpenMP threads, and permits one generation per runtime at a time.

Read the [runtime reference](references/runtime.md) for GGUF package trade-offs (`q8_0` vs `q4_0` vs `f16`), memory/speed session controls (`mem_saver`, `decoder_tile_frames`, `exec_plan`, weight storage types), HIP Strix Halo optimizations, and equivalent-work benchmarking.

### Beds under a narrator

The model first writes a plan: tempo, key, length and its own description. The music follows that plan rather than the caption. A quiet caption can still get a plan with a soloist, a hypnotic drum groove and an intense climax, and "no melody" in the caption does not stop it. Read the plan in `generation.log` (`ace_music.plan`), correct it and record again:

```bash
python3 "$ACE_SKILL/scripts/ace.py" generate \
  --caption "$PLAN" --plan-caption "$PLAN" --bpm 72 --keyscale "D minor" \
  --duration 96 --seed 1 --backend "$ACE_BACKEND" --out-dir "audio/bed-01"
```

Start from the plan of a piece that already worked in a film. The same request and seed write the same plan again, so the plan of an older take can be recovered from its `request-input.json`. Keep the ensemble, the harmony and the way the parts move. Replace the lead, the groove and the climax with what the instruments should do instead, such as short phrases with space between them. Leave the notes to the model: a bed written as a few notes repeated in every bar sounds empty. A [score of your own](references/runtime.md#plan-score-and-repetition) is for music whose notes matter.

## Verify and deliver

Use a fresh take directory. Check `run-info.json` for `complete` and inspect `quality-check.json` before listening. On failure, `failed_stage` identifies generation or inspection. Inspection can also run independently:

```bash
python3 "$ACE_SKILL/scripts/inspect_audio.py" "audio/take-01/audio.wav" \
  --output "audio/take-01/quality-check.json"
```

Check duration, successful decoding, finite samples, signal level, and sustained near-full-scale runs. A single full-scale sample can be normal peak normalization. Technical checks cannot establish musical quality, lyric accuracy, prompt adherence, natural endings, or the absence of singing. Listen when audio inspection is available; otherwise state which technical checks passed and give the user playable audio without inventing a listening judgment.

Deliver the audio, its prompt and settings, actual duration and generation time, and any material limitation. Keep native source audio and `request-input.json` / `run-info.json` in the user's project. Do not copy runtime files, personal paths, hardware reports, project material, or generated recordings into the public skill package.

## License and attribution

`0xShug0/audio.cpp` source code is Apache-2.0, while ACE Music V1 Flash model weights and GGUF conversions use the **ACE Music V1 Flash Community License Agreement** (and BSD-3-Clause for the bundled `py3langid` classifier). Read `.runtime/models/LICENSE` and `.runtime/models/NOTICE` before commercial deployment, redistribution, or hosted-service use.
