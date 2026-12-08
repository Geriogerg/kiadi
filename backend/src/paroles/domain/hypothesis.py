# SPDX-License-Identifier: AGPL-3.0-or-later
"""The hypothesis a user tests, normalized (roadmap S10, docs/03-architecture.md §3.3.5).

Two spellings of one hypothesis share their stance labels: the cache key of ``stance_judgment``
is the hash of the normalized text, and the classifier reads that same text. Normalizing folds
compatibility characters (NFKC: full-width digits, ligatures, no-break spaces), French and curly
quotes, apostrophes and runs of spaces. It keeps the case: "Les Républicains" is a party, "les
républicains" are not.
"""

import hashlib
import re
import unicodedata

# Right and left single quotes, reversed-9, grave accent, modifier apostrophe, and the spacing
# acute accent with its Greek look-alikes (oxia, tonos), all typed as apostrophes. They fold before
# NFKC, which would turn the acute accents into a space and a combining acute; a combining acute
# typed after a space is the same apostrophe, and that space goes with it (only that one).
_APOSTROPHES = str.maketrans(dict.fromkeys("\u2019\u2018\u201b`\u02bc\u00b4\u1ffd\u0384", "'"))
_SPACED_ACUTE = re.compile(r"\s\u0301")
# An opening mark eats the spaces after it, a closing one the spaces before it ("« non »"), when its
# outer side is free. Before an opening mark: anything but a word, closing punctuation or the end
# of a quantity ("%", "€", "°"): "l'«", ":«", "—«", "/«". After a closing mark: closing punctuation
# ("»,", "»."; not an ellipsis that opens a word), or any punctuation up to a space or the end
# ("»… à", "»» à", "»/« oui", "»- à"). A mark glued to text on its outer side and spaced on its
# inner side is typed the other way round ("“non !“ à", "”(sic) non”"): it keeps its spaces.
# Without pairing the marks, a reversed one after a dash, a colon or a slash, or before an
# ellipsis and a space ("”… non”"), is taken the usual way round: rare, and only a cache miss.
_OPENING = re.compile(r"(?<![\w!?.,;%€$£¥°‰)\]»”])[«“„‟]\s+")
_CLOSING = re.compile(r"\s+[»”](?=[,;:!?)\]]|\.(?!\.)|[^\w\s]*(?:\s|$))")
_QUOTES = str.maketrans(dict.fromkeys("«»“”„‟", '"'))
_SPACES = re.compile(r"\s+")


def normalize_hypothesis(text: str) -> str:
    """The hypothesis as the classifier reads it and the cache keys it."""
    folded = unicodedata.normalize("NFKC", text.translate(_APOSTROPHES))
    folded = _SPACED_ACUTE.sub("'", folded).translate(_APOSTROPHES)
    folded = _OPENING.sub('"', _CLOSING.sub('"', folded)).translate(_QUOTES)
    return _SPACES.sub(" ", folded).strip()


# Format characters (zero-width spaces, bidirectional overrides, tag characters), private use,
# unassigned code points, lone surrogates, and controls other than whitespace: invisible to the
# reader, yet read by the classifier and echoed by a share link (roadmap R03).
_HIDDEN = frozenset({"Cf", "Co", "Cn", "Cs", "Cc"})


def has_hidden_characters(text: str) -> bool:
    """Whether ``text`` holds a character nobody sees: such a hypothesis is refused."""
    return any(unicodedata.category(char) in _HIDDEN and not char.isspace() for char in text)


def hypothesis_hash(text: str) -> str:
    """SHA-256 of the normalized hypothesis, in hexadecimal: the cache key of its labels."""
    return hashlib.sha256(normalize_hypothesis(text).encode("utf-8")).hexdigest()
