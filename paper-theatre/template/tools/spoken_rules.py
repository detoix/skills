#!/usr/bin/env python3
"""Spell for the voice what it would misread, while the captions keep the script's spelling.

    python3 tools/spoken_rules.py          # rewrite film.json "spoken_by_line", print the changed lines

Three sources, in this order, each marked as a {display|spoken} span:
- film.json "spoken": whole phrases, e.g. {"W 1952 roku": "W {1952|tysiąc dziewięćset pięćdziesiątym drugim} roku"}
- film.json "spoken_stems": names of this film in every inflected form, e.g. {"Matteus": "Mateus"}
- for Polish, the known misreadings of the tts skill: "ch" becomes the Cyrillic "х" (U+0445), "nich" becomes "nih",
  "-ewsk-" becomes "-efsk-", a word opening with "Daw"/"Drew" opens with "Dav"/"Drev"
New lines of the vertical stories go through the same rules.
"""
import json
import re
from pathlib import Path

from pronunciation import base_language
from script import MARK, split

ROOT = Path(__file__).resolve().parent.parent
FILM = ROOT / "film.json"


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


def speller(film):
    """The spelling of one word for the voice."""
    say_word = lambda w: w
    if base_language(film.get("language", "")) == "pl":
        from pronunciation_pl import say_word
    stems = sorted(film.get("spoken_stems", {}).items(), key=lambda s: -len(s[0]))

    def spell(word):
        core = word.lstrip("„”“\"'«»(–—")
        stem = next(((k, v) for k, v in stems if core.lower().startswith(k.lower())), None)
        if stem:
            new = stem[1] + core[len(stem[0]):]
            new = (new[:1].upper() if core[:1].isupper() else new[:1].lower()) + new[1:]
            word = word[:len(word) - len(core)] + new
        return say_word(word)
    return spell


def phrases(text, film):
    for k, v in film.get("spoken", {}).items():
        text = text.replace(k, v)
    return text


def mark(text, film):
    """The text with a {display|spoken} span around everything the voice should read differently."""
    spell, out = speller(film), []
    for part in re.split(r"(\{[^}]+\})", phrases(text, film)):
        q = MARK.fullmatch(part)
        if q:
            out.append("{" + q.group(1) + "|" + " ".join(map(spell, q.group(2).split())) + "}")
        else:
            out.append(re.sub(r"\S+", lambda m: m[0] if spell(m[0]) == m[0] else "{" + m[0] + "|" + spell(m[0]) + "}", part))
    return "".join(out)


def spoken(entry, film):
    """Spoken text and caption spans of a line written in film.json. Its own "say" and "spans" come first."""
    if "say" in entry or "spans" in entry:
        return entry.get("say", entry["text"]), entry.get("spans", [[w, 1] for w in entry["text"].split()])
    return split(mark(entry["text"], film))


def main():
    film = json.loads(FILM.read_text(encoding="utf-8"))
    if base_language(film.get("language", "")) != "pl" and not film.get("spoken_stems"):
        print("No spellings for this language or film.")
        return
    by_line = {}
    for line_id, text in lines():
        marked = mark(text, film)
        if marked != phrases(text, film):
            by_line[line_id] = marked
            print(line_id, MARK.sub(lambda q: q.group(2), marked))
    film["spoken_by_line"] = by_line
    FILM.write_text(json.dumps(film, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(by_line)} lines with spoken spellings")


if __name__ == "__main__":
    main()
