# Voice profiles and prosody diagnostics

Use raw, single-speaker WAVs before edits. Both tools print JSON. They run in the default TTS environment without a synthesis model, ASR inference, or writes to project data.

```bash
"$TTS_PYTHON" "$TTS_SKILL/scripts/prosody.py" take.wav --contour --language en --asr-cache audio/asr_cache
"$TTS_PYTHON" "$TTS_SKILL/scripts/voice_profile.py" build experiment.json > profile.json
"$TTS_PYTHON" "$TTS_SKILL/scripts/voice_profile.py" inspect profile.json take.wav --language en --mood calm
```

## Production selection

Build the profile from earlier projects only. Save it as `profiles/<language>.json` inside the voice library, for example `profiles/en.json`. Use a separate manifest for each language. The film driver reads the exact language tag, checks that candidates share a prompt hash listed under their mood and records the profile hash with the decision. Rebuild the private profile when replacing samples. New moods and languages can start with ordinary word and waveform checks.

`take_selection.choose` discards invalid audio and exact or near duplicates. Only attempts with a correct first word, no word edits and no raw waveform flags compete on prosody. With at least five common measurements including pitch, the smallest mean absolute standardized deviation wins. The held-out evaluator uses the same distance function. Otherwise select the first clean take in generation order. Never require a particular pitch direction, language-specific phrase, pause length or closeness threshold to accept a clean line.

When there is no clean take, the film driver retries the whole line. After the limit it labels the best usable candidate for review in the complete narration. The fallback prioritizes the first word, then word error rate, then fewer waveform flags. It cannot replace an installed choice that failed to get a clean repair.

## Measurements

- `qa` retains raw edge flags. The working signal is mono at 8 kHz, with 50 ms windows at a 10 ms step. For long material, measure individual lines. Times include the original leading silence.
- `pitch_hz` is the voiced median. `pitch_range_st` is the 90th minus 10th percentile in semitones. `pitch_step_p95_st` describes adjacent voiced changes. `largest_pitch_change` locates the strongest difference between consecutive 40 ms medians. `--contour` includes frame times, level and pitch. Unvoiced frames have null pitch.
- The autocorrelation tracker targets about 55–480 Hz. It rechecks estimates more than 11 semitones from the line median and can miss real octave changes. It requires periodic runs of at least four frames and at least 20 voiced frames per line. `ending_delta_st` compares the last 100 ms of voicing to voiced frames 150–450 ms earlier in the final phrase. Missing values indicate insufficient evidence. A rising ending may be intentional.
- `pauses` locate internal low-energy runs of at least 150 ms using a threshold 32 dB below the 95th percentile, floored at −80 dB. `pause_fraction` excludes edge silence. Windowing can shorten measured pauses. `energy_range_db` uses active frames. `voiced_fraction` counts periodic frames among active frames.
- `pulses_per_s` counts prominent energy peaks per second excluding pauses. `pulse_interval_range_ms` measures their 90th–10th percentile spacing spread for gaps up to 400 ms. These are rhythm proxies. `fastest_five_pulses_s` locates a possible rush. Pulse counts need no language-specific syllabifier.
- `high_low_db` measures voiced energy at 1.5–3.8 kHz relative to 0.1–1.5 kHz. Vowels, recording conditions and timbre all affect this ratio. Use listening to evaluate identity.
- Optional ASR evidence comes only from a matching WAV hash and, when provided, language. Inspect the lowest-confidence word, the 10th percentile of word confidence and pause midpoints inside word timestamps. Check the original audio since word timings can extend over silence.

## Reference data

Create one private manifest per voice and language. Resolve the library and project paths relative to it. Each project provides `audio/provenance.json` with take paths relative to the project root. If present, `film.json` must specify the matching language. Use the actual language tag in the manifest and in inspection calls.

```json
{
  "language": "en",
  "library": "../voices",
  "projects": {"episode1": "../one", "episode2": "../two"}
}
```

Choose projects with the same speaker and prompt library. The builder checks bank sample hashes, maps prompts by SHA-256, verifies take hashes and counts each WAV once. A changed bank, missing prompt or changed WAV stops the build. Keep the references representative. Installed takes can include automated choices. Treat the profile as a description of the existing recordings.

Each mood has independent medians and median absolute deviations (MAD). Signed deviations use (value − median) / (1.4826 × MAD). Features with fewer than ten observations or zero MAD have no deviation. Inspect unusual values by ear in their sentence context. Use these distances only for comparing clean candidates.

## Optional listening trials

Add a `trials` list for an offline comparison. Each entry contains `project`, `line`, `source` (listening record), `selected` (unique human choice) and `options` (the complete audition set). Each option contains a unique `label`, project-relative `file`, WAV `sha256` and `prompt_sha256` from the original generation record. Verify the listening history before adding it. Omit ambiguous approvals. The installed take must match the recorded choice.

The experiment excludes the entire tested project and all candidate hashes from its reference data. It evaluates closeness on each shared measurement, then the equal-weight mean absolute deviation across at least five shared measurements including median pitch. ASR confidence is a separate comparison when cache settings agree. A tie splits credit. Chance is the sum of reciprocal candidate counts over eligible trials. Report coverage along with hits. Variation in spelling, mood and acting can influence a choice. Validate any promising rule on fresh independent preferences.
