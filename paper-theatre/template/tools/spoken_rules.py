#!/usr/bin/env python3
"""Write film.json "spoken_by_line" from the tts skill's known Polish misreadings.

The script keeps its spelling for captions. Every word the voice is known to misread gets a {display|spoken}
span in the line's spoken form: the digraph "ch" becomes the Cyrillic "х" (U+0445), "nich" becomes "nih",
"-ewsk-" becomes "-efsk-", and a word opening with "Daw"/"Drew" opens with "Dav"/"Drev". Numbers and other
explicit forms come from film.json "spoken" first, exactly as tools/script.py applies them.

    python3 tools/spoken_rules.py          # rewrite spoken_by_line, print the changed lines
"""
import json
import re
from pathlib import Path

from pronunciation import base_language

ROOT = Path(__file__).resolve().parent.parent
FILM = ROOT / "film.json"
MARK = re.compile(r"\{([^|}]+)\|([^}]+)\}")


def lines():
    scene, n = 0, 0
    for raw in (ROOT / "script.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (\d+)\. (.+)", raw)
        if m:
            scene, n = int(m.group(1)), 0
            continue
        m = re.match(r"^\(([^)]*)\)(.+)$", raw.strip())
        if not m or not scene:
            continue
        n += 1
        yield f"s{scene}_{n:02d}", m.group(2).strip()


def main():
    film = json.loads(FILM.read_text(encoding="utf-8"))
    if base_language(film.get("language", "")) != "pl":
        print("Skipping Polish spellings for this language.")
        return
    from pronunciation_pl import say_word
    spoken = film.get("spoken", {})
    by_line = {}
    for line_id, text in lines():
        marked = text
        for k, v in spoken.items():
            marked = marked.replace(k, v)
        out = []
        for part in re.split(r"(\{[^}]+\})", marked):
            q = MARK.fullmatch(part)
            if q:
                out.append("{" + q.group(1) + "|" + say_word(q.group(2)) + "}")
                continue

            def repl(m):
                w = m.group(0)
                s = say_word(w)
                return w if s == w else "{" + w + "|" + s + "}"

            out.append(re.sub(r"\S+", repl, part))
        new = "".join(out)
        if new != marked:
            by_line[line_id] = new
            print(line_id, MARK.sub(lambda q: q.group(2), new))
    film["spoken_by_line"] = by_line
    FILM.write_text(json.dumps(film, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(by_line)} lines with spoken spellings")


if __name__ == "__main__":
    main()
