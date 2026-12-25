# Narration, music, mix

## Narration (`tts` skill)

1. Set `film.json` → `voice_library` to the directory containing the approved `voice.wav`. Use that reference directly for every line. Optional `voice_moods` entries map line IDs to prosody groups for measurement only.
2. Write each parenthetical delivery instruction in the language of the narration. For Polish narration use Polish directions. Apply the TTS pronunciation dictionary to the spoken text, keep local exceptions in the project and run `python3 tools/script.py`. Check the exact directions and words in the plan before generation.
3. Run the automatic driver with the paper-theatre audio interpreter described below. Set `TTS_SKILL` if the TTS skill lives outside `~/.codex/skills/tts`. Its interpreter defaults to `$TTS_SKILL/.venv/bin/python`; override with `TTS_PYTHON` if needed. From the film root, use the same scene selection for planning and generation.

```bash
"$FILM_PYTHON" tools/auto_voice.py --plan
"$FILM_PYTHON" tools/clock.py run narration -- "$FILM_PYTHON" tools/auto_voice.py
```

For a pilot add `--scenes 1` to both driver calls. For a full production the default processes all scenes and keeps previously installed takes with matching hashes, words and directions. A stale selection needs inspection before a deliberate repair. Set `--variants 3` for several initial takes when desired.

4. One attempt per new line goes into a numbered `audio/auto_NNN/` folder with its lines, provenance and checks. Lines without a take passing word, signal and calibrated prosody checks get one extra batch of three independent full-line attempts each. Use `--retries 0` to skip this round. The same checks run on the first take and all alternatives. A calibrated profile in `profiles/direct/<language>.json` can flag unusual delivery or an unexpected pause. Keep the original eligible alongside retakes. Without sufficient reference data use word and signal checks. Review the reasons in each candidate’s `prosody` record.

5. The driver creates `audio/review.wav` and `audio/review.json` with line times, hashes and review flags. Parakeet supplies the automatic transcript even when the agent cannot hear audio. If listening is available, check uncertain readings, first and last words and delivery in context. Otherwise describe the checks actually performed. Point to any unresolved lines in that one listening file by time and leave them marked for review. A failed repair or missing usable audio makes the command fail. Rebuild without `--reuse` after a voice change.

Keep `audio/variants_check.json`, `audio/takes/selection.json`, `audio/provenance.json` and batch inputs with the project. Include the listening WAV in the project's review files. The film owns the ASR cache, installation, reports and listening copy. The TTS skill owns the common checks, ranking and measurements. `new_film.sh` snapshots these modules from `tts/scripts/` into the film for reproducibility. Keep channel data in the voice library.

Use the actual narration language in `film.json`. Spell for the voice what it would misread: whole phrases in `spoken`, names in every inflected form in `spoken_stems`, e.g. `{"Matteus":"Mateus"}`. `tools/spoken_rules.py` applies both, adds the known Polish misreadings for a Polish film and rebuilds `spoken_by_line`. Run it before adding manual line overrides, then run `tools/script.py`. The script verifies that the caption text has not changed.

## Retakes

- For feedback by time, identify the line in `audio/review.json`. Run `"$FILM_PYTHON" tools/auto_voice.py --redo s1_01,s1_03` after any script or spoken spelling corrections. This targets only those IDs, defaults to three fresh takes each and preserves old audio and provenance. A failed repair leaves the prior recording in place. For a partial project select the same scenes as the pilot.
- To prefer another take over the installed one, name it as in `audio/variants_check.json`: `"$FILM_PYTHON" tools/check_variants.py --pick s2_06=auto003_1`. The replaced take stays beside it.
- To inspect imported batches use `tools/check_variants.py --batch audio/batch.json:audio/voice_raw`. This is a separate manual import path. Protect existing choices with `--keep id1,id2` and use `--install` only for intentional replacements. Use `tools/check_takes.py` for a standalone word, waveform and prosody report.
- For optional diagnostics use `tools/stress_check.py lines.json takes_dir --word DNA` on a three-syllable acronym. Only Polish accepts the split Polish letter names.

## Timeline and mix (`tools/build_audio.py`)

- Set `FILM_PYTHON` to an interpreter such as `$HOME/.codex/skills/paper-theatre/.venv/bin/python`. Run the project's audio tools in a Python environment with `numpy`, `soundfile`, `scipy` and `transcribe-cpp` (transcribe.cpp with its native library, using Vulkan where available), with FFmpeg and Node on `PATH`. The recogniser is the same model file Superwhisper uses for offline dictation, `parakeet-tdt-0.6b-v3-Q4_K_M.gguf`: `superwhisper models download transcription` puts it in `~/.local/share/superwhisper/models`; `film.json` → `asr.model` or `$PARAKEET_GGUF` points elsewhere. This environment belongs to the film tools.
- Recognition (`tools/asr.py`, Parakeet TDT 0.6B v3) is cached per take in `audio/asr_cache/`: an entry is keyed by the file's SHA-256, the model file's SHA-256 and settings, the film language and the tool version, so a retake or a changed setting is recognised again and nothing else is. Word times are stored against the raw file, so trim and pause settings can change without new recognition. The take check fills the cache and the timing reads it.
- Trims and levels every take, maps its cached word times through the trim and pause edits (a take not yet recognised is recognised here), lays lines out with `film.json` → `gaps` (pause before a line, by default 0.55 s within a scene and 4.8 s between scenes), the title card (`tail_first`) and the optional end screen (`tail_last`, default 14 s) → `film/timeline.json`, `film/audio/vo.wav`.
- Run `"$FILM_PYTHON" tools/build_audio.py --scenes 1` for the pilot or `--scenes all` for the film. The mix uses cues from `film/film.js` and the score from `tools/music.py`. It targets -14 LUFS with a -2 dBTP limiter.
- Missing takes become provisional silence of the expected length, so scenes can be built before the voice exists.
- `--reuse` keeps the timeline and voice and only rebuilds effects and music.

## Reading the check

- Read the selected candidate’s `heard` in `audio/variants_check.json` by SHA-256, or the selected take’s `asr` in `audio/manifest.json` after the mix. The standalone `audio/check.json` keeps caption text, spoken text and literal free recognition. Keep the actual hypothesis intact.
- The automatic driver retries unresolved substitutions, omissions, insertions and repetitions within its budget. Pure word splits and joins stay visible in `display_matches`. If you can listen, resolve ambiguous boundaries and numbers recognised as digits in context.
- Check `qa.flags` alongside the transcript. Discard invalid audio and duplicate attempts. A shared opening may have a different ending. Check short onset margins in the raw take before editing. A warning alone does not establish a cut. Prefer a complete independent take with the same words.
- Report what to hear with the version and time in the full film, tied to the selected audio hashes; rebuild the times after an edit changes the timeline.
- Alignment can start a word inside silence after a pause: check those onsets before deriving captions and scene cues.

## Selected-take provenance

- After selecting audio, write `audio/provenance.json` with a `takes` object keyed by stable line ID. Each record identifies the selected file with `sha256`, the spoken `text`, the `direction`, its `source`, and a `generation` object containing the actual known model, reference identity, parameters and seed. Record trimming or other edits connecting the source to the selected file.
- Identify reference audio and raw source recordings by hash as well as path. Preserve enough information to trace a processed take back to its source; a numbered filename alone is not identity.
- Unknown generation values remain null or absent. Do not reconstruct parameters or seeds from defaults, filenames or current line numbers.
- `tools/build_audio.py` records the current selected-file hash, raw duration and trim interval in `audio/manifest.json`. It attaches a generation record only when its hash, spoken text and direction match the current selection; otherwise it records the provenance as unverified with unknown generation settings.
- Refresh provenance after a replacement or edit. Use stable line IDs to select source audio for derived exports, checking hashes against the current manifest before reuse.

## Directing the score

Choose the music for what changes in the story. It carries the mood of a chapter and leaves the foreground to the narrator. Compose it for the film from a corrected plan or use a piece from the bank that fits. The project's rules decide what goes into the shared bank. The mixer only reads WAVs and never runs a music generator.

Compose in `audio/music/score.json` and use `"$FILM_PYTHON" tools/score.py`. Give each mood a finished `plan` as in `ace-music`, [Beds under a narrator](../../ace-music/SKILL.md#beds-under-a-narrator). `generate` records it, `measure` finds the bars and any singing, `cut` turns the chosen takes into phrases that join on the bar line and enters them in `film.json`. With `like` naming a cut that sits well under the voice, `cut` also sets the others to sound as loud, in `mood_db`.

An example of fields inside `film.json` → `music` follows. Keep the rest of the template settings.

```json
{
  "package": "../music",
  "palette": "A",
  "borrow": {"calm": "B"},
  "plan": {"1": "suspense", "s1_04": null, "2": "calm", "s2_06": "suspense"},
  "modules": {"suspense/petla": "audio/music/phrase.wav", "motyw/sygnal": "audio/music/mark.wav"},
  "opening_signal": true,
  "opening_signal_palette": null,
  "transitions": [],
  "outro": false
}
```

- Give each scene a starting mood. Line IDs can change it at a spoken beat. A bed plays through the pauses until the next one takes over. `null` holds silence until the next cue. A scored opening starts at zero on the phrase itself. Choose a loop that is audible immediately under narration.
- Set a beat within a spoken line with `"s1_04+0.6": null` in `plan`. Use `"cut_fades": {"s1_04+0.6": 0.3}` to fade into that silence. Times are seconds. Set `"entry_lead": {"2": 0.4}` to start the new mood before scene 2, or `"through": [2]` to carry the previous music across that boundary. Put mood names in `once` to play their phrase a single time.
- `modules` maps a mood and part to a project-relative stereo 48 kHz WAV. A project override wins over the bank. `Pack.path` defines the bank layout. A basic mood uses a four-bar `petla`. Keep borrowed phrases compatible in key and tempo.
- For moods in `variants_safe`, the mixer uses a one-bar `wejscie`, where there is one, on later entries and a `wariant` every third phrase. Set `variant_every` per mood or specify `phrase_order`, e.g. `{"calm":["A","C","B"]}`. A means `petla`, B means `wariant`, further letters name additional four-bar modules such as `calm/C`.
- With `opening_signal` enabled, leave the signal its own space after the last word of the first scene. `opening_signal_palette` explicitly selects a bank signal instead of a project override. If the cue is too long it fades to fit. Adjust the top-level `tail_first` to allow a longer title card. A pilot stops here. The full film can use `transitions` for later chapter changes, where the bed ends early to make room, and `outro` for the end screen. The outro uses `motyw/tytul`, the length of `motyw/sygnal` and `motyw/ekran`.
- Run `"$FILM_PYTHON" tools/music.py` independently of voice generation. It reports missing or invalid modules, quiet starts and phrases that may disappear under speech. Inspect those against the narration. The score records used module hashes and cue times in `audio/music_manifest.json`.

## Scene sound

Choose the events that gain from a sound. The music holds the background, pauses included. Search online for a suitable recording first. Check the individual recording's licence for editing and all intended destinations. List what the film uses in `audio/effects/effects.json`. `tools/effects.py fetch` saves Freesound previews under CC0 or CC BY, `tools/effects.py cut` takes out single events, sets their level, enters them in `sounds` and writes the source, author and licence to `research/effects.md`. Include required attribution at publication. If no suitable recording is available with clear rights, consider original Foley or [generate the sound with Codex](#sounds-from-codex). Keep the chosen WAV and its provenance locally. The mixer accepts mono and stereo and resamples to 48 kHz.

### Sounds from Codex

The Sound plugin of Codex CLI (`audiogen:generate-audio`) makes effects from a description on the user's ChatGPT account. In Codex ask for it directly, elsewhere run:

```bash
codex exec -s workspace-write -c sandbox_workspace_write.network_access=true --skip-git-repo-check -C audio/effects/codex \
  'Use the Sound plugin skill audiogen:generate-audio. Make one generate_audio call per clip and save each WAV here under the given name. Save by running the save_track.py of the plugin in the shell, not in node_repl, with the link through stdin. Do not print links. No music, no voices.
  latch.wav, 1.5 seconds: "Close-up Foley recording of an old iron door latch falling shut on wood, one firm click."' < /dev/null
```

Create the folder first and allow several minutes. If the run stops before the file is saved, continue it with `codex exec … resume SESSION_ID` and ask for the finished clip, so it is not generated twice. Name one source, the surface, the distance and one or two events per clip. Long lists of timed details get lost. Results are 48 kHz stereo WAV. Check the terms of the account for the intended use and never present a generated effect as an original recording.

### Cues

Review `audio/cues.json` and `film/short_*/sound_cues.json`. The mixer flags the third use of a sound and a voice margin below 18 dB in any 250 ms window with speech. `voice_over_cue_min_db` measures one effect after ducking, before mastering. Listen around `review_at` in the finished mix. Check overlapping sounds, sustained ambience and recurring noises by ear. Lower or remove distracting cues.

```json
{
  "sounds": {
    "shore": {"file":"audio/effects/shore.wav", "bus":"ambience", "offset":0.4, "duration":4.2, "gain_db":-5, "fade_out":0.6},
    "latch": {"file":["audio/effects/latch_1.wav", "audio/effects/latch_2.wav"], "pan":-0.3}
  }
}
```

Use the same anchors as the picture in `soundCues(tl)`, e.g. `{t: A.door, name: "latch", gain: 0.8}`. Several files of one sound play in turn. A cue can override the file’s mix settings. `offset`, `duration`, `fade_in` and `fade_out` are seconds. `duration` is the most to play, and a recording cut short fades out. `gain` multiplies the level set by `gain_db`. Pan runs from -1 left to +1 right. The default bus is `effects`. The film records the resolved cues and file hashes in `audio/cues.json`.

## Mix review

- Compare levels during speech with `"$FILM_PYTHON" tools/voice_snr.py film/audio/mix.wav`. Start around 18–20 dB over music and at least 18 dB over effects. Adjust `voice_over_bed_db`, `pause_db`, `end_db` for the bed after the last line, the foreground levels and sound cues as needed. `music_mix` controls how far and how quickly the bed recedes under a cue between chapters.
- Inspect the opening, changes of mood, transitions and ending. The mix folder contains `vo.wav`, `mix.wav`, `mix_music_bed.wav`, `mix_music_foreground.wav`, `mix_effects.wav` and `mix_ambience.wav`. The four mixed stems include master gain before limiting. `mix_music.wav` combines both music buses. `mix_music_solo.wav` preserves their arrangement before voice-dependent leveling.
- Measure the encoded file with `ffmpeg -i out/<file>.mp4 -af ebur128=peak=true -f null -`. Aim for about -14 LUFS and true peak below -1 dBTP. If you can listen, judge the balance in the finished film as well. Measurements alone cannot establish that the music fits the scene.
