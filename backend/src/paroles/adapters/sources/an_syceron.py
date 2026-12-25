# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adapter of the Assemblée nationale plenary records (Syceron XML) to ``paroles.statement/1``.

Roadmap S04, ADR-0011. The adapter only produces entries; ``paroles import`` writes them. A
statement is the consecutive paragraphs of one speaker (never the chair) on one agenda point,
whatever their code: a speech, the defence of an amendment, a question, a point of order (R09).
A paragraph is a speaker's when it carries an ``id_acteur`` and names its speaker; one that names
nobody is the record's own note (a suspension, a vote). Other speakers' interruptions and
paragraphs holding only a stage direction are skipped and do not end a statement; any other
paragraph does. Interruptions, the chair and procedure never become statements. Speakers are
found by their official ID (``id_acteur`` = ``an_actor_ref``), never by name; the name the record
gives them is then checked against their attribution names (R09): a speech whose speaker is named
otherwise gives no entry, and is counted.

The XML is parsed with defusedxml: external entities and entity expansion are refused.
"""

import re
import zipfile
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Protocol
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from paroles.domain.entry_format import FORMAT_V1, EntryV1
from paroles.domain.errors import SourceReadError

ADAPTER = "an-syceron"
ADAPTER_VERSION = "7"  # 2 (S06): stage directions spread around the italics are removed;
# 3 (S06): the spaces on both sides of a removed stage direction become one; 4 (S06 review):
# reactions without their ")", the record's formulas, stage directions later in an italic run;
# 5 (second review): the formulas only where italics are, "L’orateur…", "Madame…", reactions
# without their "("; 6 (R09): every speech of a named deputy, whatever its code (amendments,
# questions, points of order), not only PAROLE_GENERIQUE; italics opened inside the first word
# of a stage direction; 7 (S35): a sitting dated outside its legislature gives no entry, and the
# shapes of the 15th legislature's stage directions
_NS = "{http://schemas.assemblee-nationale.fr/referentiel}"
_INTERRUPTION = "INTERRUPTION"
_CHAIR = "president"
# The chair is often marked only by its title in the record, without roledebat (about 55 000
# paragraphs of the 17th legislature): "Mme la présidente", "M. le président".
_CHAIR_TITLE = re.compile(r"^(M\.|Mme)\s+(le|la)\s+président(e)?$", re.IGNORECASE)
_RECORD_URL = "https://www.assemblee-nationale.fr/dyn/{legislature}/comptes-rendus/seance/{uid}"
# The dates of each legislature: the Assemblée's own statistics for the 16th (which ended with the
# dissolution), the eve of the 16th for the end of the 15th, and the opening of the 17th. The 16th's
# archive holds a sitting of 1 February 2021 filed under its own number: its page does not exist,
# and the 15th's archive holds the same words under their true one. To add with each legislature.
_TERMS: Mapping[str, tuple[date, date | None]] = {
    "15": (date(2017, 6, 21), date(2022, 6, 21)),
    "16": (date(2022, 6, 22), date(2024, 6, 9)),
    "17": (date(2024, 7, 18), None),
}
_ORDINALS = {1: "première", 2: "deuxième", 3: "troisième", 4: "quatrième"}
# Layout whitespace of the XML (never the non-breaking spaces of French typography).
_LAYOUT = re.compile(r"[ \t\r\n]+")
# Stage directions (reactions of the chamber) are in parentheses and in italics, but the record
# often puts the parentheses outside the italics or splits the italics: the words are read with
# the italics marked by two private-use characters, and the marks are dropped afterwards.
_ITALIC_START = "\ue000"
_ITALIC_END = "\ue001"
# Where a stage direction was removed, until the spaces on both sides of it are merged.
_REMOVED = "\ue002"
_MARKS = str.maketrans("", "", _ITALIC_START + _ITALIC_END + _REMOVED)
_AROUND = re.compile(
    f"[\\s{_ITALIC_START}{_ITALIC_END}]*{_REMOVED}[\\s{_ITALIC_START}{_ITALIC_END}{_REMOVED}]*"
)
# Punctuation glued to the word before it once a stage direction between them is removed.
_GLUED = ",.…)"
# Reactions of the chamber: a parenthesis that opens with one of them is a stage direction wherever
# the italics are (the record sometimes leaves part of it, or all of it, in roman type).
_CHAMBER = (
    "Applaudissements|Vifs applaudissements|Exclamations|Vives exclamations|Protestations"
    "|Vives protestations|Mêmes mouvements|Mouvements divers|Sourires|Rires|Murmures|Huées"
    "|Brouhaha|Dénégations|Le temps de parole"
    "|Nouvelles (?:exclamations|protestations)|Nouveaux (?:applaudissements|rires|sourires)"
)
_CHAMBER_REACTION = re.compile(rf"\s*(?:{_CHAMBER})\b")
# Formulas of the record, stage directions when the parenthesis is inside an italic run or
# holds italics, wherever they fall: an interjection "« Oh ! » sur les bancs du groupe…", named
# deputies who applaud, exclaim, protest, stand or show something, and the speaker's gestures
# ("L’orateur montre…"). In roman type, the parenthesis is the speaker's.
_FORMULA = re.compile(
    r"\s*(?:«[^«»()]{1,100}»\s*,?\s*sur\s+(?:les|des|plusieurs|quelques|divers|de nombreux)\s+bancs"
    r"|(?:MM?\.|Mmes?)\s[^()]{0,120}?"
    r"\b(?:applaudi(?:t|ssent)|s’exclam(?:e|ent)|protest(?:e|ent)|se lèv(?:e|ent)"
    r"|montre(?:nt)?\s+(?:un|une|des))\b"
    r"|L’orat(?:eur|rice)\s)"
)
# The record's words even all in roman type (the 15th legislature): a reaction, or an interjection
# that opens the parenthesis, on the benches of a political group...
_GROUP_BENCHES = (
    r"\s*sur\s+(?:les|plusieurs|quelques|divers|de nombreux|certains)\s+bancs\s+"
    r"(?:du\s+groupe|des\s+groupes)\b"
)
_GROUP_REACTION = re.compile(
    r"\b(?:applaudissements|exclamations|protestations|rires|sourires|murmures|huées)\b"
    rf"[^()]{{0,60}}?{_GROUP_BENCHES}",
    re.IGNORECASE,
)
_GROUP_INTERJECTION = re.compile(rf"\s*«[^«»()]{{1,100}}»\s*,?{_GROUP_BENCHES}")
# ... or named deputies who applaud, when that is its whole sentence, full stop included. The only
# role they are given is that of rapporteur.
_NAMED_APPLAUSE = re.compile(
    r"\s*(?:MM?\.|Mmes?)(?:\s+(?:(?:d’)?[A-ZÀ-Ý][^\s(),;:]*|et|de|du|des|la|le"
    r"|rapporteure?s?|d’information),?){1,40}"
    r"\s+applaudi(?:t|ssent)\.\s*$"
)
# The record's note that the chamber does the same again. Its full stop ends it when the record left
# out the ")", even in roman type.
_SAME_AGAIN = re.compile(r"\(Mêmes mouvements\.")
# Words that open a stage direction whose two parentheses are outside the italics. Without one of
# them, "(<italique>European Currency Unit</italique>)" is the speaker's own words.
_REACTION = re.compile(
    rf"\s*(?:{_CHAMBER}|Mouvements|Mmes?\s|MM?\.|Madame\s|Monsieur\s|Plusieurs députés|Le vote"
    r"|L’orat)"
)
# The record sometimes opens the italics inside the first word of a stage direction, after a space
# it adds: "(A<italique> pplaudissements…". The letter goes back into the word, in the italics.
_SPLIT_FIRST_LETTER = re.compile(rf"\(([A-ZÉ]){_ITALIC_START}\s+(?=[a-zé])")
# What may stand between the start of an italic run and a stage direction that starts it.
_LEADING = ".,;:!?…»" + _REMOVED
# Invisible characters the entry format refuses (docs/11-format-entree.md §11.6).
_INVISIBLE = frozenset(
    {
        *range(0x00, 0x09),
        *range(0x0B, 0x20),
        *range(0x7F, 0xA0),
        0x061C,
        0x200B,
        0x200C,
        0x200D,
        0x200E,
        0x200F,
        *range(0x202A, 0x202F),
        *range(0x2066, 0x206A),
        0xFEFF,
    }
)
_SHORT_WORDS = 10


@dataclass(slots=True)
class AdapterReport:
    sittings: int = 0
    # The uid of the sittings dated outside their legislature, or of an unknown one: no entry (S35).
    misfiled_sittings: list[str] = field(default_factory=list)
    entries_by_person: Counter[str] = field(default_factory=Counter)
    skipped_speakers: Counter[str] = field(default_factory=Counter)
    # (id_acteur, the record's label): speeches left out, the name not one of the person's.
    name_mismatches: Counter[tuple[str, str]] = field(default_factory=Counter)
    removed_characters: int = 0
    short_statements: int = 0  # fewer than 10 words: kept, counted to decide later


@dataclass(slots=True)
class _Speech:
    actor: str
    point: str
    record_id: str
    start: float | None
    parts: list[str] = field(default_factory=list)
    labels: set[str] = field(default_factory=set)


class Speaker(Protocol):
    """A person of the registry, as the adapter reads it (``paroles.domain.entities.Person``)."""

    @property
    def wikidata_qid(self) -> str | None: ...

    def is_named(self, label: str) -> bool: ...


def _tag(element: Element) -> str:
    return element.tag.removeprefix(_NS)


def _flat(text: str | None) -> str:
    return "" if text is None else _LAYOUT.sub(" ", text.translate(_MARKS))


def _collect(element: Element, out: list[str]) -> None:
    """The words of an element with its italics marked; ``br`` is a line break."""
    out.append(_flat(element.text))
    for child in element:
        tag = _tag(child)
        if tag == "br":
            out.append("\n")
        elif tag == "italique":
            out.append(_ITALIC_START)
            _collect(child, out)
            out.append(_ITALIC_END)
        else:
            _collect(child, out)
        out.append(_flat(child.tail))


def _skip_spaces(text: Sequence[str], index: int, step: int, extra: str = "") -> int:
    while 0 <= index < len(text) and (text[index].isspace() or text[index] in extra):
        index += step
    return index


def _closing(text: str, start: int) -> int | None:
    """Index of the parenthesis that closes the one at ``start``, on the same line."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "\n":
            return None
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return index
    return None


def _stage_direction_end(
    marked: str, start: int, *, in_italics: bool, starts_italics: bool
) -> int | None:
    """End (exclusive) of the stage direction opened by the parenthesis at ``start``, if it is one.

    A parenthesis that opens with a reaction of the chamber, holds one of a political group or says
    only that named deputies applaud is one, and so is one of the record's formulas (``_FORMULA``)
    inside an italic run or holding italics; a reaction or a formula whose ``)`` the record left out
    ends with its italics. Otherwise the opening parenthesis starts an italic run (just inside it,
    or after nothing but spaces, punctuation or other stage directions: ``starts_italics``) and the
    closing one is in the italics or just after them; when both parentheses are outside the italics,
    the words in between must open like a stage direction (a reaction, a civility).
    """
    close = _closing(marked, start)
    after = _skip_spaces(marked, start + 1, 1)
    opens_italics = after < len(marked) and marked[after] == _ITALIC_START
    if close is None:
        return _unclosed_end(marked, start, in_italics=in_italics, opens_italics=opens_italics)
    content = marked[start + 1 : close].translate(_MARKS)
    inside = marked[start:close]
    italics = in_italics or _ITALIC_START in inside or _ITALIC_END in inside
    if (
        _CHAMBER_REACTION.match(content)
        or _GROUP_REACTION.search(content)
        or _GROUP_INTERJECTION.match(content)
        or _NAMED_APPLAUSE.match(content)
        or (italics and _FORMULA.match(content))
    ):
        return close + 1
    if not (opens_italics or starts_italics):
        return None
    depth = int(in_italics) + marked.count(_ITALIC_START, start, close)
    closes_inside = depth - marked.count(_ITALIC_END, start, close) > 0
    last = _skip_spaces(marked, close - 1, -1, ".")
    if not (closes_inside or (last >= 0 and marked[last] == _ITALIC_END)):
        return None
    if not (starts_italics or closes_inside) and not _REACTION.match(
        marked[start + 1 : close].translate(_MARKS)
    ):
        return None
    return close + 1


def _unclosed_end(marked: str, start: int, *, in_italics: bool, opens_italics: bool) -> int | None:
    """A reaction of the chamber in italics whose ``)`` the record left out ends with them, and so
    does a formula all in italics (S35). "(Mêmes mouvements." ends with its full stop."""
    if same_again := _SAME_AGAIN.match(marked, start):
        return same_again.end()
    if not (in_italics or opens_italics):
        return None
    end = _end_of_italics(marked, start, in_italics=in_italics)
    line = marked[start + 1 :].split("\n", 1)[0].translate(_MARKS)
    in_them = marked[start + 1 : end].translate(_MARKS)
    return end if _CHAMBER_REACTION.match(line) or _FORMULA.match(in_them) else None


def _end_of_italics(marked: str, start: int, *, in_italics: bool) -> int:
    """End of the italic text from ``start``: italic runs that only spaces or punctuation
    separate, up to the first word in roman type or the end of the line."""
    depth = int(in_italics)
    end = len(marked)
    for index in range(start + 1, len(marked)):
        char = marked[index]
        if char == "\n":
            return end if depth == 0 else index
        if char == _ITALIC_START:
            depth += 1
        elif char == _ITALIC_END:
            depth = max(0, depth - 1)
            if depth == 0:
                end = index + 1
        elif depth == 0 and not (char.isspace() or char in _LEADING):
            return end
    return end


def _starts_italics(out: list[str]) -> bool:
    """Whether only spaces, punctuation or removed stage directions follow the last italic start."""
    for char in reversed(out):
        if char == _ITALIC_START:
            return True
        if not (char.isspace() or char in _LEADING):
            return False
    return False


def _without_stage_directions(marked: str) -> str:
    marked = _SPLIT_FIRST_LETTER.sub(rf"({_ITALIC_START}\1", marked)
    out: list[str] = []
    depth = 0
    index = 0
    while index < len(marked):
        char = marked[index]
        if char == "(":
            end = _stage_direction_end(
                marked,
                index,
                in_italics=depth > 0,
                starts_italics=depth > 0 and _starts_italics(out),
            )
            if end is not None:
                depth += marked.count(_ITALIC_START, index, end)
                depth -= marked.count(_ITALIC_END, index, end)
                out.append(_REMOVED)
                index = end
                continue
        elif char == ")" and depth > 0 and (begin := _orphan_reaction_start(out)) is not None:
            del out[begin:]
            out.append(_REMOVED)
            index += 1
            continue
        elif char == _ITALIC_START:
            depth += 1
        elif char == _ITALIC_END:
            depth = max(0, depth - 1)
        out.append(char)
        index += 1
    return _AROUND.sub(_merge_spaces, "".join(out)).translate(_MARKS)


def _orphan_reaction_start(out: list[str]) -> int | None:
    """Where the reaction closed by a ``)`` whose ``(`` the record left out starts: just inside
    its italic run, when the run holds nothing but that reaction, after removed stage directions,
    spaces, dashes or full stops ("<italique> – Exclamations sur les bancs du groupe EX.)"). A
    reaction may be split over italic runs that follow one another (S35)."""
    for index in range(len(out) - 1, -1, -1):
        if out[index] in "()\n":
            return None
        if out[index] == _ITALIC_START:
            words = "".join(out[index + 1 :]).translate(_MARKS).lstrip(" \t\xa0\u202f–-.")
            if _CHAMBER_REACTION.match(words):
                return index + 1
            before = _skip_spaces(out, index - 1, -1)
            if before < 0 or out[before] != _ITALIC_END:
                return None
    return None


def _merge_spaces(around: re.Match[str]) -> str:
    """One space for the spaces around a removed stage direction: the last, the record's own
    spacing before the next word; a line break if there is one; none before glued punctuation."""
    spaces = [char for char in around.group() if char.isspace()]
    following = around.string[around.end() : around.end() + 1]
    if not spaces or (following and following in _GLUED):
        return ""
    return "\n" if "\n" in spaces else spaces[-1]


def _spoken(element: Element) -> str:
    """The words of an element without its stage directions."""
    out: list[str] = []
    _collect(element, out)
    return _without_stage_directions("".join(out))


def _within_legislature(legislature: str, day: str) -> bool:
    """Whether a sitting of ``day`` (YYYYMMDD) is of ``legislature``, whose dates are known."""
    term = _TERMS.get(legislature)
    if term is None:
        return False
    first, last = term
    held = date(int(day[:4]), int(day[4:6]), int(day[6:]))
    return first <= held and (last is None or held <= last)


def _clean_lines(raw: str) -> str:
    lines = (_LAYOUT.sub(" ", line).strip() for line in raw.split("\n"))
    return "\n".join(line for line in lines if line)


class SyceronAdapter:
    """Turns Syceron sittings into entries for the persons of ``speakers`` (by ``id_acteur``)."""

    def __init__(self, speakers: Mapping[str, Speaker], *, retrieved_at: datetime) -> None:
        self._speakers = speakers
        self._retrieved_at = retrieved_at
        self.report = AdapterReport()

    def archive(self, path: Path) -> Iterator[EntryV1]:
        """Every sitting of a ``syseron.xml.zip``, in the order of the archive."""
        try:
            archive = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile) as exc:
            raise SourceReadError(f"{path} is not a readable zip archive") from exc
        with archive:
            for info in archive.infolist():
                if info.filename.endswith(".xml"):
                    yield from self.sitting(archive.read(info))

    def sitting(self, xml: bytes) -> list[EntryV1]:
        try:
            root = fromstring(xml)
        except (DefusedXmlException, ParseError) as exc:
            raise SourceReadError(f"unsafe or malformed sitting XML: {exc}") from exc
        uid = self._text(root, "uid")
        meta = root.find(f"{_NS}metadonnees")
        if meta is None:
            raise SourceReadError(f"sitting {uid} has no metadonnees")
        self.report.sittings += 1
        context = {
            "uid": uid,
            "day": self._text(meta, "dateSeance")[:8],
            "legislature": self._text(meta, "legislature"),
            "title": self._title(meta),
        }
        if not _within_legislature(context["legislature"], context["day"]):
            self.report.misfiled_sittings.append(uid)
            return []
        entries: list[EntryV1] = []
        current: _Speech | None = None
        for paragraph in root.iter(f"{_NS}paragraphe"):
            text_element = paragraph.find(f"{_NS}texte")
            stime = None if text_element is None else text_element.get("stime")
            if self._skipped(paragraph, text_element):
                continue
            actor = paragraph.get("id_acteur", "")
            point = paragraph.get("valeur_ptsodj", "")
            # Whatever its code (a speech, an amendment's defence, a question, a point of
            # order): interruptions were skipped above, the chair is never a speaker, and a
            # paragraph that names no speaker is the record's own note (a suspension, a vote).
            is_speech = (
                bool(actor) and bool(self._label(paragraph)) and not self._is_chair(paragraph)
            )
            if (
                current is not None
                and is_speech
                and (actor, point) == (current.actor, current.point)
            ):
                current.parts.append(self._words(text_element))
                current.labels.add(self._label(paragraph))
                continue
            if current is not None:
                entries.extend(self._entry(current, end=stime, **context))
                current = None
            if is_speech:
                current = _Speech(
                    actor=actor,
                    point=point,
                    record_id=paragraph.get("id_syceron", ""),
                    start=None if stime is None else float(stime),
                    parts=[self._words(text_element)],
                    labels={self._label(paragraph)},
                )
        if current is not None:
            entries.extend(self._entry(current, end=None, **context))
        return entries

    # --- Paragraphs ----------------------------------------------------------------------------

    @staticmethod
    def _label(paragraph: Element) -> str:
        """How the record names the speaker: ``Mme Alice Exemple (EX)``, ``M. le président``."""
        return (paragraph.findtext(f"{_NS}orateurs/{_NS}orateur/{_NS}nom") or "").strip()

    @classmethod
    def _is_chair(cls, paragraph: Element) -> bool:
        if paragraph.get("roledebat") == _CHAIR:
            return True
        return bool(_CHAIR_TITLE.match(cls._label(paragraph)))

    @staticmethod
    def _skipped(paragraph: Element, text_element: Element | None) -> bool:
        """Interruptions and paragraphs holding only a stage direction do not end a speech."""
        if paragraph.get("code_grammaire", "").startswith(_INTERRUPTION):
            return True
        if paragraph.get("id_acteur") or text_element is None:
            return False
        children = list(text_element)
        return (
            bool(children)
            and all(_tag(child) == "italique" for child in children)
            and not _spoken(text_element).strip()
        )

    def _words(self, text_element: Element | None) -> str:
        if text_element is None:
            return ""
        raw = _spoken(text_element)
        kept = "".join(ch for ch in raw if ord(ch) not in _INVISIBLE or ch == "\n")
        self.report.removed_characters += len(raw) - len(kept)
        return _clean_lines(kept)

    # --- Entries -------------------------------------------------------------------------------

    def _entry(
        self, speech: _Speech, *, end: str | None, uid: str, day: str, legislature: str, title: str
    ) -> list[EntryV1]:
        speaker = self._speakers.get(speech.actor)
        qid = None if speaker is None else speaker.wikidata_qid
        if speaker is None or qid is None:
            self.report.skipped_speakers[speech.actor] += 1
            return []
        # The record names the speaker: a name that is not one of the person's means the ID is
        # wrong somewhere (review m-07). Better no entry than words given to another person.
        mismatches = sorted(label for label in speech.labels if not speaker.is_named(label))
        if mismatches:
            for label in mismatches:
                self.report.name_mismatches[(speech.actor, label)] += 1
            return []
        text = "\n".join(part for part in speech.parts if part)
        if not text:
            return []
        locator = None
        if speech.start is not None and end is not None and float(end) > speech.start:
            locator = {"start_ms": round(speech.start * 1000), "end_ms": round(float(end) * 1000)}
        entry = EntryV1.model_validate(
            {
                "format": FORMAT_V1,
                "person": {"wikidata_qid": qid},
                "text": text,
                "language": "fr",
                "spoken_at": f"{day[:4]}-{day[4:6]}-{day[6:8]}",
                "source": {
                    "url": _RECORD_URL.format(legislature=legislature, uid=uid),
                    "kind": "parliament_record",
                    "external_id": uid,
                    "title": title,
                    "publisher_domain": "assemblee-nationale.fr",
                    "license": "etalab-2.0",
                },
                "locator": locator,
                "attribution": {"method": "metadata", "evidence": f"id_acteur={speech.actor}"},
                "provenance": {
                    "adapter": ADAPTER,
                    "adapter_version": ADAPTER_VERSION,
                    "source_record_id": speech.record_id,
                    "retrieved_at": self._retrieved_at,
                },
            }
        )
        self.report.entries_by_person[qid] += 1
        if len(text.split()) < _SHORT_WORDS:
            self.report.short_statements += 1
        return [entry]

    @staticmethod
    def _text(parent: Element, tag: str) -> str:
        value = parent.findtext(f"{_NS}{tag}")
        if not value:
            raise SourceReadError(f"the sitting has no {tag}")
        return value.strip()

    @classmethod
    def _title(cls, meta: Element) -> str:
        number = cls._text(meta, "numSeanceJour")  # 1, 2, 3... or "Unique"
        day = cls._text(meta, "dateSeanceJour")
        if not number.isdigit():
            return f"Compte rendu de la séance {number.lower()} du {day}"
        ordinal = _ORDINALS.get(int(number), f"{number}e")
        return f"Compte rendu de la {ordinal} séance du {day}"
