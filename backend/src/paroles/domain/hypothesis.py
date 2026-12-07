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

# Right and left single quotes, reversed-9, grave accent, modifier apostrophe. NFKC turns the
# acute accent (and its Greek look-alikes, oxia and tonos) into a space and a combining accent:
# that pair, after any run of spaces, is an apostrophe too.
_APOSTROPHES = str.maketrans(dict.fromkeys("\u2019\u2018\u201b`\u02bc", "'"))
_SPACED_ACUTE = re.compile(r"\s+\u0301")
_OPENING = re.compile(r"[«“„‟]\s*")
_CLOSING = re.compile(r"\s*[»”]")
_SPACES = re.compile(r"\s+")


def normalize_hypothesis(text: str) -> str:
    """The hypothesis as the classifier reads it and the cache keys it."""
    folded = _SPACED_ACUTE.sub("'", unicodedata.normalize("NFKC", text)).translate(_APOSTROPHES)
    folded = _CLOSING.sub('"', _OPENING.sub('"', folded))
    return _SPACES.sub(" ", folded).strip()


def hypothesis_hash(text: str) -> str:
    """SHA-256 of the normalized hypothesis, in hexadecimal: the cache key of its labels."""
    return hashlib.sha256(normalize_hypothesis(text).encode("utf-8")).hexdigest()
