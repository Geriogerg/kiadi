# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files of entries uploaded on the site: one batch each (roadmap S37, ADR-0037, route B of
ADR-0031).

An account with the importer's role sends a file of ``paroles.statement/1`` entries under one
declared licence. Every line passes the format (read by the import's own reader, in the API),
the rules of a contribution (``domain.import_batch.checked_line``), the persons of the site and
what the site shows; one error refuses the whole file. A valid file becomes ONE contribution of
kind ``import_batch`` that holds its validated entries, never the file. Nothing is published
before a moderator accepts the batch, after the worker checked a sample of it.

The answer never tells what is not public: a person absent, proposed or refused is the same
unknown person; words already there are told only when a public statement shows them, a
source's address and licence only when a public statement shows the source. Lines that overlap
words hidden, removed or held are kept, and left out at acceptance like any line not published.
"""

import asyncio
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from paroles.application.contributions import hold_contributor, on_current_terms
from paroles.application.intake import ClientLimit
from paroles.domain.accounts import is_importer
from paroles.domain.duplicates import ALREADY_PRESENT, find_duplicates
from paroles.domain.entities import AppUser, Contribution, Person, Source
from paroles.domain.entry_format import EntryError, EntryErrorCode, EntryV1, Licence
from paroles.domain.enums import ContributionKind, PersonStatus, SourceKind
from paroles.domain.errors import AccountGoneError, BatchRefusedError, NotAnImporterError
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.import_batch import (
    BatchLine,
    BatchPayload,
    checked_line,
    ids_at_two_addresses,
    repeated_lines,
)
from paroles.domain.publishers import RegisteredPublishers
from paroles.ports.repositories import UnitOfWork

C = EntryErrorCode
# The version of the batch payload (``domain.import_batch.BATCH_FORMAT``).
BATCH_PAYLOAD_VERSION = 1
# One answer for a person absent, proposed or refused: the file tells nothing of who is not
# on the site.
UNKNOWN_PERSON = "no person of the site has this Wikidata ID"
_QID = "person.wikidata_qid"


@dataclass(frozen=True, slots=True)
class UploadedBatch:
    """The batch stored, how many of its lines it keeps, and the lines left out because a
    public statement already shows their words."""

    contribution: Contribution
    entries: int
    skipped: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _Checked:
    lines: tuple[BatchLine, ...]
    errors: tuple[EntryError, ...]


def _whole_file(message: str, code: EntryErrorCode) -> BatchRefusedError:
    return BatchRefusedError([EntryError(0, None, message, code)])


def _external(entry: EntryV1) -> tuple[SourceKind, str] | None:
    ref = entry.source
    return None if ref.external_id is None else (ref.kind, ref.external_id)


class ImportBatches:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        publishers: RegisteredPublishers,
        max_quote_chars: int,
        max_entries: int,
        max_errors: int = 100,
        limit: int = 3,
        window_s: int = 24 * 3600,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._publishers = publishers
        self._max_quote_chars = max_quote_chars
        self._max_entries = max_entries
        self._max_errors = max_errors
        # Per account, whatever became of its batches: withdrawing one frees no room.
        self._limit = ClientLimit(limit, window_s)
        self._clock = clock

    async def may_upload(self, importer: AppUser) -> None:
        """Whether the account may send a file now, read before its file is: the role, the
        account, the CGU of today and the files of the window. Holds nothing; ``upload``
        checks them again under the account's lock.

        Raises:
            NotAnImporterError: If the account does not have the importer's role.
            AccountGoneError: If the account was deleted.
            OutdatedTermsError: If the account has not accepted the current CGU.
            RateLimitedError: If the account already sent its batches of the window.
        """
        if not is_importer(importer):
            raise NotAnImporterError("only an importer's account uploads a file of entries")
        now = self._clock()
        async with self._uow_factory() as uow:
            account = await uow.users.get(importer.id)
            if account is None or account.deleted_at is not None:
                raise AccountGoneError("the account was deleted")
            await on_current_terms(uow, account)
            count, oldest = await uow.contributions.recent_batches(
                account.id, since=self._limit.since(now)
            )
        self._limit.check(count, oldest, now=now)

    async def upload(
        self, importer: AppUser, *, licence: Licence, lines: Sequence[tuple[int, EntryV1]]
    ) -> UploadedBatch:
        """Store the entries of a file ``importer`` sent under ``licence`` as one batch,
        waiting for its sample; ``lines`` are its entries with their line, as the import's
        reader read them.

        Raises:
            NotAnImporterError: If the account does not have the importer's role.
            BatchRefusedError: If a line breaks a rule, or the file holds no entry to keep or
                too many; nothing is stored.
            RateLimitedError: If the account already sent its batches of the window.
            AccountGoneError: If the account was deleted while the upload waited for it.
            OutdatedTermsError: If the account has not accepted the current CGU.
        """
        if not is_importer(importer):
            raise NotAnImporterError("only an importer's account uploads a file of entries")
        if not lines:
            raise _whole_file("the file holds no entry", C.NO_ENTRY)
        if len(lines) > self._max_entries:
            raise _whole_file(
                f"a file holds at most {self._max_entries} entries", C.TOO_MANY_ENTRIES
            )
        # Thousands of lines: their rules are checked off the event loop.
        checked = await asyncio.to_thread(self._checked, lines, licence)
        now = self._clock()
        async with self._uow_factory() as uow:
            account = await hold_contributor(uow, importer)
            await on_current_terms(uow, account)
            count, oldest = await uow.contributions.recent_batches(
                account.id, since=self._limit.since(now)
            )
            self._limit.check(count, oldest, now=now)
            persons = await uow.persons.by_wikidata_qids(
                {entry.person.wikidata_qid for _, entry in lines}
            )
            errors = [*checked.errors, *_unknown_persons(lines, persons)]
            valid = [line for line in checked.lines if _active(persons, line.entry) is not None]
            shown = await uow.sources.shown_at(
                {line.entry.source.url for line in valid},
                {external for line in valid if (external := _external(line.entry))},
            )
            errors.extend(_source_errors(valid, shown, licence))
            skipped = await _already_public(uow, valid, shown, persons)
            self._refuse_if_any(errors)
            kept = tuple(line for line in checked.lines if line.line not in skipped)
            if not kept:
                raise _whole_file("every line is already on the site", C.NO_ENTRY)
            batch = Contribution(
                id=ContributionId(uuid7()),
                contributor_id=account.id,
                kind=ContributionKind.IMPORT_BATCH,
                payload=BatchPayload(licence, kept, tuple(sorted(skipped))).payload(),
                created_at=now,
                payload_schema_version=BATCH_PAYLOAD_VERSION,
            )
            await uow.contributions.add(batch)
            await uow.commit()
        return UploadedBatch(batch, len(kept), tuple(sorted(skipped)))

    def _checked(self, lines: Sequence[tuple[int, EntryV1]], licence: Licence) -> _Checked:
        """The rules of a batch that need nothing but the line (``checked_line``), and the
        lines that repeat an earlier one or give its source's ID to another address."""
        errors: list[EntryError] = []
        kept: list[BatchLine] = []
        for number, entry in lines:
            result = checked_line(
                number,
                entry,
                licence=licence,
                publisher_of=self._publisher_of,
                max_quote_chars=self._max_quote_chars,
            )
            if isinstance(result, list):
                errors.extend(result)
            else:
                kept.append(BatchLine(number, result))
        repeated = [*repeated_lines(kept), *ids_at_two_addresses(kept)]
        again = {error.line for error in repeated}
        return _Checked(
            tuple(line for line in kept if line.line not in again), (*errors, *repeated)
        )

    def _publisher_of(self, url: str) -> str | None:
        match = self._publishers.for_url(url)
        return None if match is None or not match.over_https else match.publisher.domain

    def _refuse_if_any(self, errors: Iterable[EntryError]) -> None:
        found = sorted(errors, key=lambda error: error.line)
        if found:
            raise BatchRefusedError(
                found[: self._max_errors], truncated=len(found) > self._max_errors
            )


async def source_conflicts(
    uow: UnitOfWork, lines: Sequence[BatchLine], licence: Licence
) -> set[int]:
    """The lines whose page the site shows, as committed now, at another address or under
    another licence than ``licence`` (the rules of the upload, read again at the acceptance)."""
    shown = await uow.sources.shown_at(
        {line.entry.source.url for line in lines},
        {external for line in lines if (external := _external(line.entry))},
    )
    return {error.line for error in _source_errors(lines, shown, licence)}


def _active(persons: Mapping[str, Person], entry: EntryV1) -> Person | None:
    person = persons.get(entry.person.wikidata_qid)
    return person if person is not None and person.status is PersonStatus.ACTIVE else None


def _unknown_persons(
    lines: Iterable[tuple[int, EntryV1]], persons: Mapping[str, Person]
) -> list[EntryError]:
    return [
        EntryError(number, _QID, UNKNOWN_PERSON, C.UNKNOWN_PERSON)
        for number, entry in lines
        if _active(persons, entry) is None
    ]


def _on_the_page(entry: EntryV1, shown: Sequence[Source]) -> list[Source]:
    """The sources a public statement shows at the line's address or under its external ID."""
    external = _external(entry)
    return [
        source
        for source in shown
        if source.canonical_url == entry.source.url
        or (external is not None and (source.kind, source.external_id) == external)
    ]


def _source_errors(
    lines: Iterable[BatchLine], shown: Sequence[Source], licence: Licence
) -> list[EntryError]:
    """An external ID that names a source of the site at another address; a page the site
    shows as another kind of source (a recording, a tweet), or under another licence. Only
    sources a public statement shows are compared."""
    errors: list[EntryError] = []
    for line in lines:
        entry = line.entry
        sources = _on_the_page(entry, shown)
        if any(source.canonical_url != entry.source.url for source in sources):
            errors.append(
                EntryError(
                    line.line,
                    "source.external_id",
                    "this ID names a source of the site at another address",
                    C.SOURCE_ELSEWHERE,
                )
            )
        elif any(source.kind is not entry.source.kind for source in sources):
            errors.append(
                EntryError(
                    line.line,
                    "source.kind",
                    "the site shows this page as another kind of source",
                    C.SOURCE_KIND_DIFFERS,
                )
            )
        elif any(source.license not in {None, licence.value} for source in sources):
            errors.append(
                EntryError(
                    line.line,
                    "source.license",
                    "the site shows this page under another licence",
                    C.SOURCE_LICENCE_DIFFERS,
                )
            )
    return errors


async def _already_public(
    uow: UnitOfWork,
    lines: Sequence[BatchLine],
    shown: Sequence[Source],
    persons: Mapping[str, Person],
) -> set[int]:
    """The lines whose words a public statement of their person already shows on their page
    (whatever their typography, case or accents): they are left out and told."""
    statements = await uow.statements.public_in_sources([source.id for source in shown])
    skipped: set[int] = set()
    for line in lines:
        entry = line.entry
        person = _active(persons, entry)
        on_the_page = {source.id for source in _on_the_page(entry, shown)}
        if person is None or not on_the_page:
            continue
        verdict = find_duplicates(
            entry.text,
            person_id=person.id,
            on_the_source=[each for each in statements if each.source_id in on_the_page],
            moderated=(),
        )
        if verdict.code == ALREADY_PRESENT:
            skipped.add(line.line)
    return skipped
