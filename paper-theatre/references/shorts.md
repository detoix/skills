# Vertical stories

Choose the short stories while writing the film. Read each as a viewer encountering it for the first time. What do you see immediately, why stay, and what answer do you get? Keep the source's qualifications. Give the short a payoff of its own before the platform ending.

## One story, two endings

Set `shorts` in `film.json`. Use the project's language throughout. The following example illustrates the fields. Replace the sample words, source IDs, assets and recordings.

```json
{
  "shorts_source": "out/film_v2.mp4",
  "shorts": {
    "letter": {
      "title": "Who wrote the letter?",
      "open": {"text": "The envelope had no return address.", "direction": "quietly, turning it over in your hands",
               "take": "audio/shorts/letter_open.wav"},
      "parts": [["s2_03", null, null], ["s2_05", "Inside", "signature"]],
      "cover": "shorts/letter.jpg",
      "endings": {
        "youtube": {"text": "See the full film for the reply.", "direction": "warmly, to one person",
                    "take": "audio/shorts/letter_film.wav", "banner": "Full film on the channel", "banner_word": "full"},
        "social": {"text": "The reply never came.", "direction": "calmly, letting it settle",
                   "take": "audio/shorts/letter_reply.wav"}
      }
    }
  }
}
```

- `shorts_source` optionally pins the approved MP4 for provenance. Audio comes from the current `film/audio/vo.wav` and word times from `film/timeline.json`. Each entry of `parts` can be a new line with the same fields as `open` or a cut from the film expressed as `[lineId, firstWordPrefix, lastWordPrefix]` inclusive. Mix them freely or write a completely original narration. For a fresh line in position 2, the animation anchor is `<story>_body_2`. A story using only new lines needs no feature film master. Choose its `mood` or leave the score silent. Choose clean sentence boundaries and check the cuts.
- `open` is optional. Write the `direction` of a new line in the language of the narration and name the `take` where its recording belongs. The file name is the ID of the line. `"$FILM_PYTHON" tools/auto_voice.py --shorts` records every new line whose words have no recording yet, checks it like the rest of the [narration](audio.md) and keeps its provenance in `audio/shorts/`. `--plan`, `--redo letter_open` and `--scenes letter` work here too. The film's spoken spellings apply. `say` and `spans` as `[[displayToken, spokenWordCount], …]` override them for one line.
- YouTube's last sentence leads to a specific reason to watch the full film. Its banner appears with the closing line or at `banner_word`. Give TikTok and Reels one shared ending that stands alone. An empty ending `{}` closes on the last part. Draw the story's cover in `cover()` of `film/shorts/shorts.js`. `tools/covers.py letter` saves it as the 1080×1920 JPG named in `cover`, a path under `film/`. A project for only one destination can supply just its ending.
- Optional per-story `phrases` maps a line ID to an array of exact caption phrases. `title_seconds` limits the opening title (default 2.2 s, zero hides it). `lead`, `gap` and `outro` set seconds before speech, between lines and after the last words. Use `"gaps": {"open": 0.8, "2": 0.4}` to override the pause after the opening and after the second part. The social cover follows this tail. `mood` defaults to the first selected line's active mood, with `null` for silence. Use the film's [music and sound sources](audio.md).

## Compose and render

1. Run `"$FILM_PYTHON" tools/build_shorts.py --only letter` to derive the voices, stems, mixes, captions and timings. Read `film/short_letter/timeline.json` and `film/short_letter_social/timeline.json`.
2. Stage the story in `film/shorts/shorts.js`. Replace the starter scene, font and cards with the film's own design. Both versions use `FIGURES[story]` and `createShort(story, tl, img, tex)`. Compose for the whole portrait frame. Anchor [shots and motion](animation.md), captions and `soundCues(tl)` to the same words. Keep the shared action independent of total duration. Branch on `tl.variant` at `tl.close_start`. Check legibility against the destination's current controls at phone size.
3. Run `"$FILM_PYTHON" tools/vertical.py --resume` for all stories or add `--only letter`. For a single ending use `--only letter --variant social` or `--only letter --variant youtube`. This checks the selected export and writes a separate report such as `out/short_letter.social.json`. Finish with `make exports` to verify both endings together and refresh the full release. Use `--verify-only` to recheck saved exports. The renderer accepts `--gpu off`, `--workers N` and `--encoder x264` here too.

For each story find `out/short_letter.mp4` and `out/short_letter_social.mp4` with matching `.<language>.srt` files, `out/short_letter_thumb.jpg` and `out/short_letter.json`. The social picture moves into the cover over seven frames, then holds it for 25. The report's `social.thumbnailOffset` is **milliseconds from the start**, at zero-based frame `frames - 14`. The renderer forces a keyframe there. Verification checks the actual keyframe, transition and hold against the JPG.

## Review

The report covers full decoding, 1080×1920 at 30 fps, timestamps, shared picture and narration, caption text, hashes, loudness and true peak. Alternating repeated frames in moving shots can indicate a 15 fps source. Automated comparisons cannot judge staging or direction.

Read each `film/short_<export>/asr.json` against the intended words, especially cuts, new lines and names. Inspect successive finished frames at action beats, title and caption changes, and both endings. Check facing, ground contact, direction and whether the action follows the story. Watch at normal speed and listen to the finished mixes when those capabilities are available. Record any unresolved issue with its file and time.
