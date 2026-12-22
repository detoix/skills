# Native VoxCPM2 with Vulkan

Use the [llama.cpp-omni VoxCPM2 runtime](https://github.com/tc-mb/llama.cpp-omni/tree/master/tools/omni/voxcpm2) at revision `e1047e121ee83cfa70865c0e4d7ebfb858c2cc69`. Keep its checkout in this skill's ignored `.runtime/engine` and weights under `.runtime/models`. Keep outputs and voice libraries in the user's project.

Build with `-DGGML_VULKAN=ON -DGGML_CUDA=OFF -DGGML_NATIVE=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_BUILD_RPATH_USE_ORIGIN=ON`, targeting `voxcpm2-cli` and `llama-quantize`. Follow the upstream converter instructions to make the F32 BaseLM quantization input, the Q8_0 BaseLM used for synthesis, and the F16 acoustic baseline. Retain model and engine revisions and checksums locally.

The narration adapter prepares temporary **16 kHz PCM16 WAV** references for the VoxCPM2 audio encoder. For other input rates it uses band-limited polyphase resampling with a Kaiser window (beta 8.6). This avoids aliasing from the CLI’s linear decimation of 48 kHz inputs. Library masters and synthesis output can use 48 kHz. Provenance records the original and prepared hashes, sample rates and resampling parameters.

For `scripts/narrate.py`, put `executable`, `base_model` and `acoustic_model` in `.runtime/narrate-vulkan.json`. Select it with `--engine native --native-config "$TTS_SKILL/.runtime/narrate-vulkan.json"`. On a Vulkan-only installation, use `.runtime/narrate.json` as the default configuration. Paths can be absolute or relative to that file. Optional fields are `timesteps` (30), `cfg` (2.2), `max_steps` (1000) and `backend_marker` (an exact log substring). Run `scripts/setup_runtime.sh` to install NumPy, SciPy and SoundFile. Invoke `scripts/narrate.py` with the skill's `.venv/bin/python`. Each CLI call receives one directed line and the prepared reference via `-r`. The adapter checks the backend, WAV contents and decode cap, then records the direction, seed and hashes before starting the next line.

## Selective LocDiT Q8_0

Generate a separate acoustic model with Q8_0 weights for the attention and MLP projections in the 12 LocDiT transformer blocks. The converter preserves the other acoustic tensors and metadata. Keep the F16 acoustic model for reproducing F16 takes. Narration uses 30 solver steps and CFG 2.2.

```bash
uv pip install --python "$TTS_SKILL/.venv/bin/python" gguf
"$TTS_SKILL/.venv/bin/python" "$TTS_SKILL/scripts/quantize_native_locdit.py" \
  "$TTS_SKILL/.runtime/models/gguf/VoxCPM2-Acoustic-F16.gguf" \
  "$TTS_SKILL/.runtime/models/gguf/VoxCPM2-Acoustic-LocDiT-Q8_0.gguf"
```

The converter uses the `gguf` package from native model conversion. Set `acoustic_model` to the new file in the runtime JSON and keep the BaseLM at Q8_0. Confirm Vulkan offload and compare with the F16 configuration on the same lines, references, seeds, and solver settings. Quantization can change timing, pronunciation, and speaker likeness. Review the intended voice and wording on representative takes before using the variant on a new voice library. Use `--native-config` to select the F16 configuration for existing F16 projects.

## Standalone CLI examples

For direct cloning calls, use a band-limited 16 kHz PCM16 copy of the reference. FFmpeg can prepare one with `ffmpeg -i voice.wav -ar 16000 -c:a pcm_s16le voice-16k.wav`.

```bash
TTS_NATIVE="$TTS_SKILL/.runtime/engine/build-vulkan-local/bin"
TTS_MODELS="$TTS_SKILL/.runtime/models/gguf"

"$TTS_NATIVE/voxcpm2-cli" \
  -t "(ciepły głos dorosłego mężczyzny, wyraźnie, przyjaźnie)Dzień dobry! To jest nowy, syntetyczny głos." \
  --timesteps 30 --cfg 2.2 --seed 42 -o voice.wav \
  "$TTS_MODELS/VoxCPM2-BaseLM-Q8_0.gguf" "$TTS_MODELS/VoxCPM2-Acoustic-F16.gguf"

"$TTS_NATIVE/voxcpm2-cli" \
  -t "(ciepło, z ciekawością)Słyszysz ten szum?" -r voice-16k.wav \
  --timesteps 30 --cfg 2.2 --seed 43 -o clone.wav \
  "$TTS_MODELS/VoxCPM2-BaseLM-Q8_0.gguf" "$TTS_MODELS/VoxCPM2-Acoustic-F16.gguf"
```

Verify the Vulkan device, `custom component backend=Vulkan0`, and BaseLM GPU offload in the log when targeting Vulkan. The CLI's `--steps` caps acoustic patches and `--timesteps` sets the CFM solver steps. A 200-patch cap is about 32 seconds for VoxCPM2. Check for cap truncation before delivery.

Compare engines using equivalent text, references and timesteps before making speed claims. See the [official on-device guide](https://github.com/OpenBMB/VoxCPM#-on-device-inference-llamacpp-omni) for upstream scope.
