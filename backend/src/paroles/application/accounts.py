# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounts (roadmap S19, ADR-0032): sign-up and sign-in by a link sent by mail.

Nothing a request answers tells whether an address has an account: every refusal that does
not depend on the address comes before the address is looked for; every accepted request is
kept, with a link or without one, so that the limits count it alike; and the mail leaves after
the answer (``deliver``). A link only ever goes to the address an account stored.
"""

import hashlib
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog

from paroles.application.appeals import withdraw_appeals
from paroles.application.contributions import own_checks, withdraw_waiting
from paroles.application.intake import ClientLimit
from paroles.application.moderate_statement import is_moderator
from paroles.domain.accounts import (
    TERMS_VERSION,
    LoginLink,
    UserSession,
    account_email,
    anonymized,
    email_lookup_hash,
    new_anonymous_handle,
    new_handle,
    retired_handle_fingerprint,
)
from paroles.domain.entities import AppUser, VerificationCheck
from paroles.domain.enums import DecisionTarget, LinkPurpose, UserKind
from paroles.domain.errors import (
    AccountGoneError,
    ConflictError,
    HandleTakenError,
    InvariantViolationError,
    LinkUnusableError,
    MailError,
    ModerationRefusedError,
    NotAContributorError,
    NotFoundError,
    PiiCipherError,
    StaleTermsError,
)
from paroles.domain.ids import ContributionId, LoginLinkId, SessionId, UserId, uuid7
from paroles.domain.moderation import ModerationAction
from paroles.ports.auth import (
    AccountExport,
    AccountView,
    ExportedContribution,
    OpenedSession,
    PendingMail,
    SignedIn,
)
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mail, Mailer
from paroles.ports.repositories import AuditEntry, UnitOfWork

logger = structlog.get_logger(__name__)

# 32 random bytes, written in 43 URL-safe characters.
_TOKEN_BYTES = 32
_DAY_S = 24 * 3600


def token_hash(token: str) -> str:
    """What is stored of a token: its SHA-256, in hexadecimal. Never the token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# The audit target of every account event.
AUDIT_TARGET = "app_user"
# The log line that lets an operator replay a deletion after a backup is restored
# (docs/ops/restore.md): the id of the account, nothing more.
ACCOUNT_DELETED = "account_deleted"


@dataclass(frozen=True, slots=True)
class Deletion:
    """The account a deletion was about, and whether it deleted it (False: deleted already)."""

    account_id: UserId
    done: bool


class DeleteAccount:
    """The deletion of an account: an anonymization, never a ``DELETE`` (ADR-0032, 12).

    The account keeps its row, its kind and its roles: its contributions, their history and
    the audit still point to it, shown under a random handle; the edits of a moderator stay
    signed by the moderation. Its address, the hash of it, its sessions and its links are
    gone in the same transaction; the CGU it accepted stay, as the proof of the licence it
    gave.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        *,
        secret: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._secret = secret  # the key of retired handles is drawn from it (ADR-0034, 10)
        self._clock = clock

    async def run(self, account_id: UserId, *, by: UserId) -> Deletion:
        """Delete the account; ``by`` is the account that asks (itself, or an operator).

        Raises:
            NotFoundError: If there is no such account.
            InvariantViolationError: If it is an import bot's.
        """
        async with self._uow_factory() as uow:
            user = await uow.users.get(account_id)
            if user is None:
                raise NotFoundError("no such account")
            if user.kind is UserKind.BOT:
                raise InvariantViolationError("The account of an import bot is not deleted.")
            email_hash = await uow.users.email_hash_of(user.id)
            # The locks in the order the link requests and openings take theirs: the address
            # (a request for it waits, then finds no account), the links (an opening in
            # progress ends first, its session is erased below), then the account (a second
            # deletion waits, then finds it deleted). No deletion waits for what waits for it.
            if email_hash is not None:
                await uow.link_addresses.lock_client(email_hash)
            await uow.login_links.erase(user_id=user.id, email_hash=email_hash)
            user = await uow.users.lock(account_id) or user
            if user.deleted_at is not None:
                return Deletion(user.id, done=False)
            now = self._clock()
            # Its handle is never given again; only its fingerprint is kept (ADR-0034, 10).
            await uow.retired_handles.retire(
                retired_handle_fingerprint(user.handle, secret=self._secret)
            )
            await uow.users.anonymize(anonymized(user, handle=new_anonymous_handle(), now=now))
            # Then its open appeals, by id (S25c), and the contributions it changes, as every
            # change of them: after the account (ADR-0033). A change that waited for the account
            # then finds it deleted.
            await withdraw_appeals(uow, user.id, now=now, by=by)
            await withdraw_waiting(uow, user.id, now=now, by=by)
            await uow.sessions.erase(user.id)
            await uow.audit.record(
                "app_user.deleted", actor_id=by, target_type=AUDIT_TARGET, target_id=user.id
            )
            await uow.commit()
        logger.info(ACCOUNT_DELETED, account=str(user.id))
        return Deletion(user.id, done=True)

    async def by_operator(self, account: str, *, operator: str) -> Deletion:
        """Delete the account of this handle or id, at the request of a moderator (a request
        received by mail; the replay of a deletion after a restore).

        Raises:
            ModerationRefusedError: If ``operator`` is not a moderator's handle.
            NotFoundError: If no account has this handle or id.
            InvariantViolationError: If it is an import bot's.
        """
        # Handles are stored trimmed and in lower case: as their owner may have typed them.
        operator, account = operator.strip().lower(), account.strip().lower()
        async with self._uow_factory() as uow:
            asking = await uow.users.get_by_handle(operator)
            if asking is None or not is_moderator(asking):
                raise ModerationRefusedError(f"{operator} is not a moderator account")
            target = await uow.users.get_by_handle(account)
            if target is None:
                target = await _by_id(uow, account)
        if target is None:
            raise NotFoundError("no account has this handle or id")
        return await self.run(target.id, by=asking.id)


async def _contributions_of(uow: UnitOfWork, user: AppUser) -> list[ExportedContribution]:
    """Every contribution of the account, oldest first, with the checks of its last decision
    (none for a batch: those of its sample, S37)."""
    found = await uow.contributions.all_of_contributor(user.id)
    checks: dict[ContributionId, list[VerificationCheck]] = {}
    for check in await uow.checks.of_contributions([each.id for each in found]):
        checks.setdefault(check.contribution_id, []).append(check)
    return [ExportedContribution(each, own_checks(each, checks.get(each.id, ()))) for each in found]


async def _decisions_on(
    uow: UnitOfWork, contributions: Sequence[ExportedContribution]
) -> list[ModerationAction]:
    """The decisions taken on these contributions and on the statements they published, oldest
    first (S25c)."""
    ids = [kept.contribution.id for kept in contributions]
    found: list[ModerationAction] = []
    for contribution_id in ids:
        found += await uow.moderation_actions.on_target(
            DecisionTarget.CONTRIBUTION, contribution_id
        )
    for statement_id in (await uow.statements.written_by(ids)).values():
        found += await uow.moderation_actions.on_target(DecisionTarget.STATEMENT, statement_id)
    return sorted(found, key=lambda decision: (decision.created_at or _NEVER, decision.id))


_NEVER = datetime.min.replace(tzinfo=UTC)  # a decision read from the database has its time


def _events(user: AppUser, events: Sequence[AuditEntry]) -> list[AuditEntry]:
    """The events of the account as its export holds them: an administrator's without their
    details, which may hold reasons written about others (S25c)."""
    if user.kind is not UserKind.ADMIN:
        return list(events)
    return [replace(event, details={}) for event in events]


async def _by_id(uow: UnitOfWork, account: str) -> AppUser | None:
    try:
        account_id = UserId(UUID(account))
    except ValueError:
        return None
    return await uow.users.get(account_id)


class Accounts:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        cipher: PiiCipher,
        mailer: Mailer,
        *,
        lookup_key: str,
        site_url: str,
        link_ttl_s: int,
        session_ttl_s: int,
        client_limit: int,
        client_window_s: int,
        address_hourly_limit: int,
        address_daily_limit: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._mailer = mailer
        self._lookup_key = lookup_key
        self._site_url = site_url.rstrip("/")
        self._link_ttl = timedelta(seconds=link_ttl_s)
        self._session_ttl = timedelta(seconds=session_ttl_s)
        self._client_limit = ClientLimit(client_limit, client_window_s)
        self._address_limits = (
            ClientLimit(address_hourly_limit, 3600),
            ClientLimit(address_daily_limit, _DAY_S),
        )
        self._clock = clock
        self._deletion = DeleteAccount(uow_factory, secret=lookup_key, clock=clock)

    @property
    def link_ttl_s(self) -> int:
        return int(self._link_ttl.total_seconds())

    async def request_sign_up(
        self, *, email: str, handle: str, terms_version: str, fingerprint: str
    ) -> PendingMail | None:
        address = account_email(email)
        chosen = new_handle(handle)
        if terms_version != TERMS_VERSION:
            raise StaleTermsError("The CGU changed since they were shown.")
        email_hash = email_lookup_hash(address, key=self._lookup_key)
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        now = self._clock()
        async with self._uow_factory() as uow:
            if await uow.users.get_by_handle(chosen) is not None or await self._retired(
                uow, chosen
            ):
                raise HandleTakenError("This handle is taken.")
            if not await self._within_limits(uow, fingerprint, email_hash, now=now):
                await self._keep_dropped(uow, fingerprint, now=now)
                return None
            owner = await uow.users.get_by_email_hash(email_hash)
            if owner is None:
                stored: bytes | None = self._cipher.encrypt(address)
                link = self._link(
                    LinkPurpose.SIGN_UP,
                    email_hash,
                    fingerprint,
                    now=now,
                    token=token,
                    email_encrypted=stored,
                    handle=chosen,
                    terms_version=TERMS_VERSION,
                )
            else:
                # The owner gets a sign-in link, at the address the account stored.
                stored = await uow.users.address_of(owner.id)
                link = self._link(
                    LinkPurpose.LOGIN,
                    email_hash,
                    fingerprint,
                    now=now,
                    token=None if stored is None else token,
                    user_id=None if stored is None else owner.id,
                )
            await uow.login_links.add(link)
            await uow.commit()
        return _pending(link, stored, token)

    async def request_login_link(self, *, email: str, fingerprint: str) -> PendingMail | None:
        email_hash = email_lookup_hash(account_email(email), key=self._lookup_key)
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        now = self._clock()
        async with self._uow_factory() as uow:
            if not await self._within_limits(uow, fingerprint, email_hash, now=now):
                await self._keep_dropped(uow, fingerprint, now=now)
                return None
            owner = await uow.users.get_by_email_hash(email_hash)
            stored = None if owner is None else await uow.users.address_of(owner.id)
            # Without an account, the request is kept without a link: it counts all the same.
            link = self._link(
                LinkPurpose.LOGIN,
                email_hash,
                fingerprint,
                now=now,
                token=None if stored is None else token,
                user_id=None if owner is None or stored is None else owner.id,
            )
            await uow.login_links.add(link)
            await uow.commit()
        return _pending(link, stored, token)

    async def open_session(self, token: str) -> OpenedSession:
        now = self._clock()
        session_token = secrets.token_urlsafe(_TOKEN_BYTES)
        async with self._uow_factory() as uow:
            link = await uow.login_links.use(token_hash(token), now=now)
            if link is None:
                raise LinkUnusableError("unknown, used or expired link")
            if link.purpose is LinkPurpose.SIGN_UP:
                user = await self._create_account(uow, link, now=now)
            else:
                found = None if link.user_id is None else await uow.users.get(link.user_id)
                if found is None or found.deleted_at is not None:
                    raise LinkUnusableError("the account of the link is gone")
                user = found
                if is_moderator(user):
                    # Who could take decisions, and when (S25): the account's id only.
                    await uow.audit.record(
                        "app_user.signed_in",
                        actor_id=user.id,
                        target_type="app_user",
                        target_id=user.id,
                    )
            await uow.sessions.add(
                UserSession(
                    id=SessionId(uuid7()),
                    user_id=user.id,
                    token_hash=token_hash(session_token),
                    created_at=now,
                    expires_at=now + self._session_ttl,
                )
            )
            await uow.commit()
        return OpenedSession(token=session_token, user=user)

    async def signed_in(self, session_token: str) -> SignedIn | None:
        async with self._uow_factory() as uow:
            found = await uow.sessions.active(token_hash(session_token), now=self._clock())
        if found is None:
            return None
        session, user = found
        return SignedIn(user=user, session_id=session.id)

    async def close_session(self, session_token: str) -> None:
        now = self._clock()
        async with self._uow_factory() as uow:
            found = await uow.sessions.active(token_hash(session_token), now=now)
            if found is not None:
                await uow.sessions.revoke(found[0].id, at=now)
                await uow.commit()

    async def _retired(self, uow: UnitOfWork, handle: str) -> bool:
        fingerprint = retired_handle_fingerprint(handle, secret=self._lookup_key)
        return await uow.retired_handles.is_retired(fingerprint)

    async def _create_account(self, uow: UnitOfWork, link: LoginLink, *, now: datetime) -> AppUser:
        """The account a sign-up link kept, with its address and the CGU it accepted.

        Raises:
            LinkUnusableError: If the address got an account since the link was asked for.
            HandleTakenError: If the handle was taken since.
        """
        if link.handle is None or link.email_encrypted is None or link.terms_version is None:
            raise LinkUnusableError("a sign-up link without its account")  # the CHECKs forbid it
        if await uow.users.get_by_email_hash(link.email_hash) is not None:
            raise LinkUnusableError("the address got an account since")
        if await uow.users.get_by_handle(link.handle) is not None:
            raise HandleTakenError("This handle is taken.")
        user = AppUser(id=UserId(uuid7()), kind=UserKind.HUMAN, handle=link.handle, created_at=now)
        try:
            await uow.users.add_with_address(
                user, email_hash=link.email_hash, email_encrypted=link.email_encrypted
            )
        except ConflictError:
            # Another link made this account, or took the handle, at the same instant: a new
            # link says which.
            raise LinkUnusableError("the account was made at the same instant") from None
        # Checked once the account is written: a deletion of the handle's former owner that
        # commits meanwhile is seen here, or made the insert wait for it (ADR-0034, 10).
        if await self._retired(uow, link.handle):
            raise HandleTakenError("This handle is taken.")
        await uow.terms.accept(user.id, link.terms_version, at=now)
        # The account only: never the handle of a person, nor anything about the address.
        await uow.audit.record(
            "app_user.created",
            actor_id=user.id,
            target_type=AUDIT_TARGET,
            target_id=user.id,
            details={"kind": UserKind.HUMAN.value, "origin": "sign-up"},
        )
        return user

    async def account(self, user: AppUser) -> AccountView:
        async with self._uow_factory() as uow:
            stored = await uow.users.address_of(user.id)
            terms = await uow.terms.of_user(user.id)
        return AccountView(
            user=user,
            email=None if stored is None else self._cipher.decrypt(stored),
            terms_version=terms[-1][0] if terms else None,
        )

    async def set_public_profile(self, user: AppUser, *, public: bool) -> None:
        if user.kind is not UserKind.HUMAN:
            raise NotAContributorError("A moderator account has no public profile.")
        async with self._uow_factory() as uow:
            account = await uow.users.hold(user.id)
            if account is None or account.deleted_at is not None:
                raise AccountGoneError("the account was deleted")
            await uow.users.set_public_profile(user.id, public=public)
            await uow.audit.record(
                "app_user.profile_changed",
                actor_id=user.id,
                target_type=AUDIT_TARGET,
                target_id=user.id,
                details={"public_profile": public},
            )
            await uow.commit()

    async def accept_terms(self, user: AppUser, *, version: str) -> None:
        if user.kind is not UserKind.HUMAN:
            # The CGU are a contributor's: a moderator's account does not contribute (S25).
            raise NotAContributorError("A moderator account does not contribute.")
        if version != TERMS_VERSION:
            raise StaleTermsError("The CGU changed since they were shown.")
        async with self._uow_factory() as uow:
            # As a change of its contributions, which the CGU it accepted allow (ADR-0033).
            account = await uow.users.hold(user.id)
            if account is None or account.deleted_at is not None:
                raise AccountGoneError("the account was deleted")
            await uow.terms.accept(user.id, TERMS_VERSION, at=self._clock())
            await uow.commit()

    async def export(self, user: AppUser) -> AccountExport:
        async with self._uow_factory() as uow:
            # Recorded first: the file lists its own export.
            await uow.audit.record(
                "app_user.exported", actor_id=user.id, target_type=AUDIT_TARGET, target_id=user.id
            )
            stored = await uow.users.address_of(user.id)
            email_hash = await uow.users.email_hash_of(user.id)
            # The links of the account, and those asked for its address (its sign-up).
            found = {link.id: link for link in await uow.login_links.of_user(user.id)}
            if email_hash is not None:
                found |= {link.id: link for link in await uow.login_links.of_address(email_hash)}
            contributions = await _contributions_of(uow, user)
            exported = AccountExport(
                user=user,
                email=None if stored is None else self._cipher.decrypt(stored),
                terms=await uow.terms.of_user(user.id),
                sessions=await uow.sessions.of_user(user.id),
                links=sorted(found.values(), key=lambda link: (link.created_at, link.id)),
                events=_events(user, await uow.audit.of_actor(user.id)),
                contributions=contributions,
                decisions=await _decisions_on(uow, contributions),
                appeals=await uow.appeals.of_appellant(user.id),
            )
            await uow.commit()
        return exported

    async def delete(self, user: AppUser, *, handle_typed: str) -> None:
        if handle_typed.strip().lower() != user.handle:
            raise InvariantViolationError("The handle typed is not the one of this account.")
        await self._deletion.run(user.id, by=user.id)

    async def deliver(self, mail: PendingMail) -> None:
        async with self._uow_factory() as uow:
            # Its account was deleted since it was asked for: the address is not written to.
            if not await uow.login_links.exists(mail.link_id):
                return
        link = f"{self._site_url}/connexion/lien#{mail.token}"
        minutes = self.link_ttl_s // 60
        try:
            to = self._cipher.decrypt(mail.address_encrypted)
        except PiiCipherError:
            # The key of the addresses changed without its former one: ops rotate-pii-key.
            logger.exception("sign_in_mail_unreadable", link=str(mail.link_id))
            return
        message = (
            _sign_up_mail(to, link=link, minutes=minutes)
            if mail.purpose is LinkPurpose.SIGN_UP
            else _login_mail(to, link=link, minutes=minutes)
        )
        try:
            await self._mailer.send(message)
        except MailError:
            logger.warning("sign_in_mail_failed", link=str(mail.link_id))

    async def _within_limits(
        self, uow: UnitOfWork, fingerprint: str, email_hash: str, *, now: datetime
    ) -> bool:
        """Count the client's requests, then the address's, each under its lock (always in
        this order: two requests never wait for each other's lock). False when the address
        had its links: the request is then answered as any other, and dropped. A 429 there
        would tell anyone that links were asked for the address lately, and when.

        Raises:
            RateLimitedError: If the client asked for too many links (its own count).
        """
        await self._client_limit.enforce(uow.link_clients, fingerprint, now=now)
        for limit in self._address_limits:
            if await limit.reached(uow.link_addresses, email_hash, now=now):
                return False
        return True

    async def _keep_dropped(self, uow: UnitOfWork, fingerprint: str, *, now: datetime) -> None:
        """Keep a request dropped over its address's limits for its client's count: else a
        client could ask without end, and its count would tell which requests were dropped.
        Kept under a digest drawn at random, which names no address: the address's own count
        stays where it was, and its owner's next try is not pushed back."""
        unnamed = secrets.token_hex(32)
        await uow.login_links.add(
            self._link(LinkPurpose.LOGIN, unnamed, fingerprint, now=now, token=None)
        )
        await uow.commit()

    def _link(
        self,
        purpose: LinkPurpose,
        email_hash: str,
        fingerprint: str,
        *,
        now: datetime,
        token: str | None,
        user_id: UserId | None = None,
        email_encrypted: bytes | None = None,
        handle: str | None = None,
        terms_version: str | None = None,
    ) -> LoginLink:
        return LoginLink(
            id=LoginLinkId(uuid7()),
            purpose=purpose,
            email_hash=email_hash,
            created_at=now,
            expires_at=now + self._link_ttl,
            token_hash=None if token is None else token_hash(token),
            user_id=user_id,
            email_encrypted=email_encrypted,
            handle=handle,
            terms_version=terms_version,
            client_fingerprint_hash=fingerprint,
        )


def _pending(link: LoginLink, stored: bytes | None, token: str) -> PendingMail | None:
    """The mail of a link that has one: None for a request kept without a link."""
    if link.token_hash is None or stored is None:
        return None
    return PendingMail(link_id=link.id, purpose=link.purpose, address_encrypted=stored, token=token)


def _sign_up_mail(to: str, *, link: str, minutes: int) -> Mail:
    """The mail that creates an account: the link and fixed words, nothing the sender typed
    but the address it goes to."""
    body = f"""Bonjour,

Pour créer votre compte, ouvrez ce lien dans les {minutes} minutes :
{link}

Le lien ne sert qu'une fois. Votre compte n'existera qu'une fois le lien ouvert.

Si vous n'avez rien demandé, ignorez ce message : aucun compte ne sera créé.
"""
    return Mail(to=to, subject="Créer votre compte", body=body, console_link=link)


def _login_mail(to: str, *, link: str, minutes: int) -> Mail:
    """The mail that signs an account in."""
    body = f"""Bonjour,

Pour vous connecter à votre compte, ouvrez ce lien dans les {minutes} minutes :
{link}

Le lien ne sert qu'une fois.

Si vous n'avez rien demandé, ignorez ce message : personne ne peut se connecter sans ce lien.
"""
    return Mail(to=to, subject="Votre lien de connexion", body=body, console_link=link)
