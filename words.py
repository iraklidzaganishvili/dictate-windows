# What happens to the words between Whisper and your window: the word list, the fixes and the send word.
# No Windows calls in here, so tests/test_words.py runs anywhere.
import re


def lines(path):
    """The lines of a list file, without comments and empty lines. A missing file is an empty list."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:   # Notepad may save a BOM
            return [line.strip() for line in f if line.strip() and not line.lstrip().startswith("#")]
    except FileNotFoundError:
        return []


def prompt(path):
    """The word list as Whisper's prompt. It reads only the last ~224 tokens, so the list has to stay short."""
    terms = lines(path)
    return ", ".join(terms) + "." if terms else ""


def apply_fixes(text, path):
    """`wrong => right` for each line: whole words only, upper or lower case."""
    for line in lines(path):
        wrong, arrow, right = (part.strip() for part in line.partition("=>"))
        if arrow and wrong:
            text = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", lambda _: right, text, flags=re.IGNORECASE)
    return text


def is_junk(text):
    """Silence comes back as "", ".", "[BLANK_AUDIO]", "(music)", "*sighs*" and the like."""
    return not re.search(r"\w", text) or bool(re.fullmatch(r"\*.*\*|\[.*\]|\(.*\)", text, re.DOTALL))


def split_send(text, word):
    """Returns (text without the send word, True if Enter should be pressed).

    The word counts only at the very end and as its own sentence or after a comma. "Tell me when you're done." and
    "Is it done?" are ordinary text.
    """
    if word:
        match = re.fullmatch(rf"(?:(.*[.!?,…])\s+)?{re.escape(word)}[.!,…]*", text, re.IGNORECASE | re.DOTALL)
        if match:
            return (match[1] or "").removesuffix(","), True
    return text, False
