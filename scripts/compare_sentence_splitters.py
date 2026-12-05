# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compare French sentence splitters on the 50 tricky cases (roadmap S06, ADR-0012).

Neither spaCy nor pysbd is a dependency of the project: uv adds them for this run only.

    MODEL=https://github.com/explosion/spacy-models/releases/download/fr_core_news_sm-3.8.0
    uv run --project backend --with pysbd --with spacy \
      --with "fr_core_news_sm @ $MODEL/fr_core_news_sm-3.8.0-py3-none-any.whl" \
      python scripts/compare_sentence_splitters.py [data/seed/an-17.jsonl [--show]]

Prints, for each splitter, the cases split exactly as expected, the precision and recall of the
sentence boundaries, and the speed on the first 300 statements of the seed set when given. With
the seed set, it also counts the boundaries that only paroles or only pysbd finds on all of it;
``--show`` prints every boundary only pysbd finds and every tenth only paroles finds, to read.
"""

import json
import re
import sys
import time
import warnings
from collections.abc import Callable
from pathlib import Path

warnings.simplefilter("ignore", SyntaxWarning)  # pysbd 0.3.4 on Python 3.13

import pysbd
import spacy
from paroles.domain.sentences import split_sentences

CASES = (
    Path(__file__).resolve().parents[1]
    / "backend/tests/fixtures/sentences/sentences_fr.txt"
)


def load_cases() -> list[list[str]]:
    cases: list[list[str]] = []
    current: list[str] = []
    for raw in [*CASES.read_text(encoding="utf-8").splitlines(), ""]:
        if raw.startswith("#"):
            continue
        if raw.strip():
            current.append(raw)
        elif current:
            cases.append(current)
            current = []
    return cases


def boundaries(sentences: list[str]) -> set[int]:
    """Boundaries counted in non-space characters, so whitespace handling does not matter."""
    found, position = set(), 0
    for sentence in sentences[:-1]:
        position += len(re.sub(r"\s", "", sentence))
        found.add(position)
    return found


def splitters() -> dict[str, Callable[[str], list[str]]]:
    parser = spacy.load(
        "fr_core_news_sm", exclude=["ner", "lemmatizer", "attribute_ruler"]
    )
    rules = spacy.blank("fr")
    rules.add_pipe("sentencizer")
    sbd = pysbd.Segmenter(language="fr", clean=False)
    return {
        "paroles (rules, ADR-0012)": lambda text: [
            text[span.start : span.end] for span in split_sentences(text)
        ],
        "spaCy fr_core_news_sm (parser)": lambda text: [
            s.text for s in parser(text).sents
        ],
        "spaCy sentencizer (rules)": lambda text: [s.text for s in rules(text).sents],
        "pysbd fr": lambda text: list(sbd.segment(text)),
    }


def cuts(text: str, sentences: list[str]) -> set[int]:
    """Where each sentence but the first starts in ``text``, in characters."""
    found, position = set(), 0
    for sentence in sentences:
        start = text.find(sentence.strip(), position)
        if start < 0:
            continue
        if start > len(text) - len(text.lstrip()):
            found.add(start)
        position = start + len(sentence.strip())
    return found


def disagreements(
    texts: list[str], split: dict[str, Callable[[str], list[str]]], *, show: bool
) -> None:
    ours, theirs = split["paroles (rules, ADR-0012)"], split["pysbd fr"]
    total, only_ours, only_theirs = 0, [], []
    for text in texts:
        for line in filter(str.strip, text.split("\n")):
            a, b = cuts(line, ours(line)), cuts(line, theirs(line))
            total += len(a)
            only_ours += [(line, cut) for cut in sorted(a - b)]
            only_theirs += [(line, cut) for cut in sorted(b - a)]
    print(
        f"\n{len(texts)} statements, {total} paroles boundaries; "
        f"paroles only: {len(only_ours)}, pysbd only: {len(only_theirs)}"
    )
    if show:
        for title, items in (
            ("pysbd only", only_theirs),
            ("paroles only", only_ours[::10]),
        ):
            print(f"--- {title} ---")
            for line, cut in items:
                print(f"{line[max(0, cut - 45) : cut]!r} | {line[cut : cut + 30]!r}")


def main() -> None:
    cases = load_cases()
    seed = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    texts: list[str] = []
    if seed is not None:
        with seed.open(encoding="utf-8") as lines:
            texts = [json.loads(line)["text"] for line in lines]
    split_with = splitters()
    print(f"{'splitter':32} exact  precision  recall  words/s   failed cases")
    for name, split in split_with.items():
        exact = true = false = missed = 0
        failed: list[int] = []
        for number, expected in enumerate(cases, start=1):
            got = [piece for piece in split(" ".join(expected)) if piece.strip()]
            want, have = boundaries(expected), boundaries(got)
            true += len(want & have)
            false += len(have - want)
            missed += len(want - have)
            if want == have:
                exact += 1
            else:
                failed.append(number)
        speed = "-"
        if texts:
            sample = texts[:300]
            began = time.perf_counter()
            for text in sample:
                split(text)
            speed = f"{sum(len(t.split()) for t in sample) / (time.perf_counter() - began):,.0f}"
        print(
            f"{name:32} {exact:2}/{len(cases)}  {true / (true + false):9.3f}  "
            f"{true / (true + missed):6.3f}  {speed:>9}   {failed}"
        )
    if texts:
        disagreements(texts, split_with, show="--show" in sys.argv)


if __name__ == "__main__":
    main()
