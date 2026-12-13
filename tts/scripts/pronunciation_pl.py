"""Polish-only synthesis spellings and conservative ASR equivalents."""
import re


def say_word(w):
    s = w
    s = re.sub(r"(?<![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])nich(?=\W|$)", "nih", s)
    s = s.replace("CH", "Х").replace("Ch", "Х").replace("ch", "х")
    s = re.sub(r"ewsk", "efsk", s)
    s = re.sub(r"^(\W*)(D)(aw|rew)", lambda m: m.group(1) + m.group(2) + m.group(3).replace("w", "v"), s)
    s = re.sub(r"^(\W*)(d)(aw|rew)", lambda m: m.group(1) + m.group(2) + m.group(3).replace("w", "v"), s)
    return s


def pronunciation_key(word: str) -> str:
    """Conservative Polish spelling equivalences, not a full phoneme converter.

    Keep c/k, s/sz, n/ń and other articulation differences distinct. Nasal
    vowels split only before stops/affricates; final ą stays nasal.
    """
    word = word.replace("ó", "u").replace("ch", "h").replace("х", "h").replace("ы", "y")
    word = re.sub(r"([ąę])(?=ć|dź|ci|dzi)", lambda m: "oń" if m[1] == "ą" else "eń", word)
    word = re.sub(r"([ąę])(?=[pb])", lambda m: "om" if m[1] == "ą" else "em", word)
    word = re.sub(r"([ąę])(?=[tdkgc])", lambda m: "on" if m[1] == "ą" else "en", word)
    word = re.sub(r"([ąę])(?=[lł])", lambda m: "o" if m[1] == "ą" else "e", word)
    word = re.sub(r"ę$", "e", word)
    word = re.sub(r"n(?=ć|dź|ci|dzi)", "ń", word)
    if len(word) == 1:
        return word
    # Single symbols keep affricates intact when devoicing a final cluster.
    for spelling, symbol in (("dż", "J"), ("dź", "Q"), ("dz", "D"), ("cz", "C"), ("sz", "S")):
        word = word.replace(spelling, symbol)
    devoicing = str.maketrans({"b": "p", "d": "t", "g": "k", "w": "f", "z": "s", "ż": "S", "ź": "ś", "J": "C", "Q": "ć", "D": "c"})
    return re.sub(r"[bdgwzżźJQDptkfsścćCSh]+$", lambda m: m[0].translate(devoicing), word)
