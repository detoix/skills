# From script to lines

Write `script.md` in the audience's language. Choose the duration and structure for the story. Use `## 1. Heading`, `## 2. Heading` in sequence for production modules. Use `###` and ordinary prose or block quotes for notes, shots and source references. Only a single line beginning with a parenthesized performance direction followed by words is spoken. Write the direction in the narration language.

```md
# The missing minute

## 1. The dial

(quietly, inviting a closer look)Look at the clock above the door.

> Hold on the minute hand. Let the room go quiet.

### The second clock

(with surprise)The station clock tells a different time.
```

Read from beginning to end with only the information the viewer has at each instant. What question are they following? When a detail is revealed, did they have enough context to notice? Does the next thought follow? Repair the writing itself. Read it aloud if possible.

Run `"$FILM_PYTHON" tools/script.py`. It assigns `s1_01`, `s1_02` and so on in `audio/narration.json`. Renumbering changes anchors. Keep written captions in the script. For numbers and pronunciation use `film.json` with exact replacements, for example `"spoken":{"12":"{12|twelve}"}`. A `spoken_by_line` entry contains the entire line with the same marking. The written side must still match. See [audio](audio.md) for the existing voice plan, repairs and alignment.

Actions inside a scene can start at any word. A production module can contain many shots. Public chapter titles may follow a different structure. By default `tools/chapters.py` uses scene headings. Set `"chapters":[]` to omit them or use an ordered list such as `[{"line":"s1_01","title":"The dial"},{"line":"s1_08","title":"Two clocks","lead":0.4}]` to mark chosen lines. The first public chapter starts at zero. Lead is measured in seconds before a line. Check chapter placement after the final mix.
