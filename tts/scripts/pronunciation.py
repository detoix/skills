"""One transcript comparison for free ASR in the TTS skill and film projects."""
from __future__ import annotations

import re
import string
import unicodedata
from difflib import SequenceMatcher
from typing import Any


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    chars: list[str] = []
    for char in text:
        category = unicodedata.category(char)
        if category.startswith("P") or char in string.punctuation:
            chars.append(" ")
        else:
            chars.append(char)
    return re.sub(r"\s+", " ", "".join(chars)).strip()


def tokenize(text: str) -> list[str]:
    normalized = normalize_text(text)
    return normalized.split() if normalized else []


def base_language(language):
    return language.strip().replace("_", "-").split("-")[0].lower()


def pronunciation_key(word: str, language: str) -> str:
    word = unicodedata.normalize("NFC", word).casefold()
    if base_language(language) == "pl":
        from pronunciation_pl import pronunciation_key as polish_key
        return polish_key(word)
    return word


def compare_text(expected: str, actual: str, language: str = "pl") -> dict[str, Any]:
    """Report every unresolved word edit, even in an otherwise identical line.

    A mismatch is a request to review the audio, not proof of bad speech.
    Forced-alignment probabilities and sentence similarity cannot waive it.
    """
    expected_tokens = tokenize(expected)
    actual_tokens = tokenize(actual)
    expected_keys = [pronunciation_key(w, language) for w in expected_tokens]
    actual_keys = [pronunciation_key(w, language) for w in actual_tokens]
    alignment = []
    differences = []
    matcher = SequenceMatcher(None, expected_keys, actual_keys, autojunk=False)
    for tag, i, end_i, j, end_j in matcher.get_opcodes():
        if tag == "equal":
            for a, b in zip(range(i, end_i), range(j, end_j)):
                alignment.append({"kind": "exact" if expected_tokens[a] == actual_tokens[b] else "phonetic",
                                  "expected_index": a + 1, "actual_index": b + 1,
                                  "expected": expected_tokens[a], "actual": actual_tokens[b]})
        elif (tag == "replace" and "".join(expected_tokens[i:end_i]).isalpha()
              and "".join(expected_tokens[i:end_i]) == "".join(actual_tokens[j:end_j])):
            alignment.append({"kind": "word_boundary", "expected_index": i + 1, "actual_index": j + 1,
                              "expected": " ".join(expected_tokens[i:end_i]), "actual": " ".join(actual_tokens[j:end_j])})
        else:
            for offset in range(max(end_i - i, end_j - j)):
                a, b = i + offset, j + offset
                entry = {"kind": "replace" if a < end_i and b < end_j else "missing" if a < end_i else "extra",
                         "expected_index": a + 1 if a < end_i else None,
                         "actual_index": b + 1 if b < end_j else None,
                         "expected": expected_tokens[a] if a < end_i else "",
                         "actual": actual_tokens[b] if b < end_j else ""}
                alignment.append(entry)
                differences.append(entry)
    return {
        "expected_normalized": " ".join(expected_tokens),
        "actual_normalized": " ".join(actual_tokens),
        "expected_word_count": len(expected_tokens),
        "actual_word_count": len(actual_tokens),
        "word_alignment": alignment,
        "word_differences": differences,
        "missing_words": [d["expected"] for d in differences if d["expected"]],
        "extra_words": [d["actual"] for d in differences if d["actual"]],
        "passed": not differences,
    }


def expected_text(line):
    return str(line.get("check_text") or line.get("voice_text") or line.get("say") or "").strip()


def compare_line(line, heard, language):
    """Allow a caption spelling only at its aligned span. Keep the ASR hypothesis intact."""
    expected = expected_text(line)
    notes = []
    spans = line.get("spans")
    if spans and not (line.get("check_text") or line.get("voice_text")):
        spoken = expected.split()
        if sum(n for _, n in spans) != len(spoken):
            raise ValueError(f"Spans do not cover the spoken words of {line.get('id')}")
        display = [t for label, _ in spans for t in tokenize(label)]
        actual = tokenize(heard)
        matches = SequenceMatcher(None, display, actual, autojunk=False).get_matching_blocks()
        aligned = {i+k: j+k for i, j, count in matches for k in range(count)}
        parts = []
        i = j = 0
        for label, count in spans:
            tokens = tokenize(label)
            part = " ".join(spoken[i:i+count])
            if (tokens and tokens != tokenize(part) and j in aligned
                    and all(aligned.get(j+k) == aligned[j]+k for k in range(len(tokens)))):
                kind = "number in digits: inflection not checked" if any(c.isdigit() for c in label) else "caption spelling"
                notes.append({"display": label, "heard": " ".join(tokens), "kind": kind})
                part = label
            parts.append(part)
            j += len(tokens)
            i += count
        expected = " ".join(parts)

    result = compare_text(expected, heard, language)
    for entry in result["word_alignment"]:
        if entry["kind"] == "word_boundary":
            notes.append({"display": entry["expected"], "heard": entry["actual"], "kind": "word boundary"})
    result["display_matches"] = notes
    return result
