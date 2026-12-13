# Voice profiles and prosody diagnostics

Use raw, single-speaker WAVs before edits. Both tools print JSON. They run in the default TTS environment without a synthesis model, ASR inference, or writes to project data.

```bash
"$TTS_PYTHON" "$TTS_SKILL/scripts/prosody.py" take.wav --contour --language en --asr-cache audio/asr_cache
"$TTS_PYTHON" "$TTS_SKILL/scripts/voice_profile.py" build experiment.json > profile.json
"$TTS_PYTHON" "$TTS_SKILL/scripts/voice_profile.py" inspect profile.json take.wav --language en --mood calm
```

## Production selection

Build the profile from earlier projects only. Save it as `profiles/<language>.json` inside the voice library, for example `profiles/en.json`. Use a separate manifest for each language. The film driver reads the exact language tag, checks that candidates share a prompt hash listed under their mood and records the profile hash with the decision. Rebuild the private profile when replacing samples. New moods and languages can start with ordinary word and waveform checks.

Every readable candidate gets the same measurements, including ones with word edits. Inspect `prosody.status`, per-feature deviations, distance, limit and reasons. A compatible sample and at least five supported features including pitch are required for a distance. With an uncalibrated profile the score is diagnostic for a single take and still ranks comparable attempts.

### Calibrating retries

In a private manifest, optionally set `retry_mad` to a positive multiplier. Use `exclude_sha256` for hashes of installed takes the listener rejected. Keep the manifest, audio, generated profiles, trial data and reports outside the skills repository. Build a candidate profile separately before replacing the active file.

For each mood, score each reference against all the others. With at least ten such scores and positive median absolute deviation, the upper limit is the median score plus the chosen multiplier times 1.4826 times that deviation. One outlying feature does not independently trigger a retry. The combined score uses all supported measurements.

A second check uses the median pulse rate of that mood. A pause longer than one typical pulse interval after an unpunctuated word of up to three letters may interrupt a phrase. Require equal script and ASR token counts, a matching word, a midpoint within 120 ms of its estimated boundary and an onset before the silence. Skip uncertain alignments. These are heuristics. Neither rule establishes whether acting or emphasis was intentional.

Validate by holding out one entire project at a time. Use only other projects and exclude all candidate hashes from training. Compare retry counts on approved originals, first attempts and listener-labelled errors separately. Report missing audio and insufficient profile coverage. Tuning against the same films is exploratory. Confirm the settings on unseen material.

### Choosing a take

`take_selection.choose` excludes invalid audio and exact or near duplicates. Independent takes passing the word and signal checks compete on common features. Rank by mean absolute standardized deviation plus any excess pause duration expressed in typical pulse intervals. A prosody warning keeps the original eligible. Without comparable scores prefer the first clean take.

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

Each mood has independent medians and median absolute deviations (MAD). Signed deviations use (value − median) / (1.4826 × MAD). Features with fewer than ten observations or zero MAD have no deviation. Inspect unusual values by ear in their sentence context. Check the calibrated limit for individual attempts and compare shared features for ranking.

## Optional listening trials

Add a `trials` list for an offline comparison. Each entry contains `project`, `line`, `source` (listening record), `selected` (unique human choice) and `options` (the complete audition set). Each option contains a unique `label`, project-relative `file`, WAV `sha256` and `prompt_sha256` from the original generation record. Verify the listening history before adding it. Omit ambiguous approvals. The installed take must match the recorded choice.

The experiment excludes the entire tested project and all candidate hashes from its reference data. It evaluates closeness on each shared measurement, then the equal-weight mean absolute deviation across at least five shared measurements including median pitch. ASR confidence is a separate comparison when cache settings agree. A tie splits credit. Chance is the sum of reciprocal candidate counts over eligible trials. Report coverage along with hits. Variation in spelling, mood and acting can influence a choice. Validate any promising rule on fresh independent preferences.
