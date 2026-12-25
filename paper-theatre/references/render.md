# Render and delivery

From the project directory use Node 22+, Chromium or Chrome (`CHROME` can select a binary), FFmpeg and ffprobe. Use the Python environment described in [audio](audio.md). Work from a complete timeline, matching `film/audio/mix.wav` and local assets.

## Inspect a cut

```sh
node tools/render.mjs --from 3 --to 9 --out out/review/test.mp4
node tools/render.mjs --stills 3.2,5,8
node tools/qa_layout.mjs
```

`node tools/preview.mjs` serves the local stage for interactive playback when requested. Use `?t=3` to seek. Layout sampling also accepts `--from`, `--to` and `--step`. Inspect flagged frames. Transparent margins and overlays can cause false positives. Compare consecutive decoded frames for direction, continuous motion, contact, holds and readability at phone size. Frame rate metadata alone cannot prove motion.

## Direct renders and recovery

```sh
node tools/render.mjs --resume --out out/example_v1.mp4
"$FILM_PYTHON" tools/srt.py
"$FILM_PYTHON" tools/chapters.py
"$FILM_PYTHON" tools/verify.py out/example_v1.mp4
```

- Each worker draws at timeline time. `--workers 4` and `--chunk 2` are defaults. WebCodecs uses `--bitrate` in Mb/s. Other options include `--encoder x264 --crf 19` and `--encoder vaapi --qp 18`. Try `--gpu off` for software drawing. Choose settings by testing a passage.
- Each worker uses a separate headless window so Chromium can decode images on every page. After a browser update, run `TEST_CHROMIUM=1 node --test tests/test_render_workers.mjs` from the skill directory to check simultaneous decoding and encoding with four workers.
- With `--resume` repeat the same command after interruption. Completed chunks in `out/.chunks/` are stored atomically and checked by content. Load all visual dependencies before resolving `__ready`. The picture key tracks the resources fetched for that page, renderer, browser and encoding settings. Audio is handled separately. Keep inputs stable while rendering. Changing the mix alone allows picture reuse. A final MP4 replaces the destination only after muxing and a frame and duration check. Keep versioned outputs.
- For a local picture change on a fixed timeline use `node tools/render.mjs --patch out/example_v1.mp4 --from 83 --to 86 --out out/example_v2.mp4`. Supply a complete render with the same chunking, encoder, size and timing. Cover the full changed action and both sides of a transition. A changed timeline or a page with explicit keyframes needs a full render. `--no-audio` creates picture only.
- For a mix change with identical timing, use `ffmpeg -i out/example_v1.mp4 -i film/audio/mix.wav -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 256k -af apad -shortest -movflags +faststart out/example_v2.mp4` and verify the new MP4. For a retake rebuild word times and all dependent exports.
- For an alternate page use `--page` and its `--audio`. Pages expose `window.__ready`, `__draw(t)`, `__frame(i,type,quality)`, canvas `#c` and `__info` with fps, frames, duration, width, height. Optional `__info.keyframes` is an array of zero-based frame numbers. See [portrait exports](shorts.md).

## Release and cleanup

Keep each film idempotent. Put original art in `raw/`, prepared artwork, backdrops, fonts, covers and scene code in `film/`, and project audio in `audio/`. Keep selected full lines in `audio/takes/`, original short recordings in `audio/shorts/` and their provenance with them. Keep research, rights, prompts and publishing receipts outside scratch directories. Use `work/` for pilots, prototypes, rejected experiments, alternate exports and throwaway edits. Put listening copies, contact sheets and review clips in `out/review/`. Clear one-off trials when no longer needed. Move chosen inputs to permanent locations before using them.

1. Once the cut is ready, set `release.version` (the number of the feature, a positive integer), `gpu`, `encoder` and optionally `workers` in `film.json`. Set `release.pairs` only if a fixed number of paired stories is required. If specified, `shorts_source` must match this number. Record every production-specific operation in the project build. Set `release.cover` to the retained path of the main cover, e.g. `out/thumb.jpg`, to include it in source verification.
2. Run `make exports` with `FILM_PYTHON` set to the film interpreter. The build stages the Makefile, script, configuration, local tools, retained art and recordings in a clean workspace. It uses only selected recordings, with no voice or illustration generation. It builds timing, mixes, captions, chapter copy, the feature and every configured short, then validates the encoded outputs. The release is complete when the last line starts with `Release ready:`. After `Release stopped:` fix the named cause and run the same command, as after an interruption. Checksums in `out/.chunks/finished/` let the build reuse completed stages for individual outputs, even under a new number. A different worker count alone does not require redrawing frames. Keep `release.json` and `sources.sha256`. These record the verified products and inputs, including the actual music library files used. Inspect the final exports. A repeat with matching products is a no-op. Stories can change under the same number. Raise it when the feature changes. Keep the release fixed through distribution.
3. When all intended releases are confirmed public and no upload is pending, run `make clean-plan`. Inspect the file list and size. Then run `make clean-after-publication PUBLISHED=1`. This is a local assertion by the agent who verified public visibility. The command never contacts accounts. It removes the edition videos, earlier numbered renders, mixes, stems, work folders, review files, discarded take copies, recognition and render caches. It preserves source files, selected takes, code, provenance, metadata, SRTs, covers and receipts. Keep originals out of generated paths, including `out/short_*.mp4`, `out/<slug>_v*.mp4`, `out/stills/`, `out/.chunks/` and `film/short_<edit>/lines/`. Finish other renders before cleanup.
4. A failed check stops cleanup. Investigate discrepancies without bypassing the hashes. Run `make check-sources` to inspect retained inputs and `make exports` to regenerate the complete edition in the same environment. Keep the original publishing receipts separately. Encoder and runtime versions can affect output bytes.

For an older project whose local cleanup stops on a leftover Chromium profile, finish all renders. From that project run `python3 -B ~/.codex/skills/paper-theatre/template/tools/release.py clean-plan --project .`. Inspect the plan. Only after confirming the complete public release, use `PUBLISHED=1 python3 -B ~/.codex/skills/paper-theatre/template/tools/release.py clean-after-publication --project .`. This retains the project's original tools and verifies the recorded hashes. Only the known Chromium singleton links in disposable profiles can be unlinked. Their targets are left alone.

## Deliver

Compose the cover in `film/thumb.html`. `tools/covers.py` saves it as a 1280 × 720 JPEG at `release.cover`, together with the covers of the stories. Check the small images against their titles. Use `out/<slug>.<language>.srt` and the final chapters in `out/youtube.txt`.

`verify.py` checks the final 1920 × 1080, 30 fps movie against its timeline, measures the encoded mix and writes a JSON report beside it. Aim for about −14 LUFS and true peak below −1 dBTP. Examine decoded frames from actual deliverables. Listen and watch in motion when available, including the opening, changes of scene and the ending. State what was checked, any uncertainty and the exact delivered version.
