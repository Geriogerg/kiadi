# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounts (roadmap S19, ADR-0032): sign-up and sign-in by a link sent by mail.

Nothing a request answers tells whether an address has an account: every refusal that does
not depend on the address comes before the address is looked for; every accepted request is
kept, with a link or without one, so that the limits count it alike; and the mail leaves after
the answer (``deliver``). A link only ever goes to the address an account stored.
"""

import hashlib
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import structlog

from paroles.application.intake import ClientLimit
from paroles.domain.accounts import (
    TERMS_VERSION,
    LoginLink,
    UserSession,
    account_email,
    email_lookup_hash,
    new_handle,
)
from paroles.domain.entities import AppUser
from paroles.domain.enums import LinkPurpose, UserKind
from paroles.domain.errors import (
    ConflictError,
    HandleTakenError,
    LinkUnusableError,
    MailError,
    PiiCipherError,
    StaleTermsError,
)
from paroles.domain.ids import LoginLinkId, SessionId, UserId, uuid7
from paroles.ports.auth import OpenedSession, PendingMail, SignedIn
from paroles.ports.crypto import PiiCipher
from paroles.ports.mail import Mail, Mailer
from paroles.ports.repositories import UnitOfWork

logger = structlog.get_logger(__name__)

# 32 random bytes, written in 43 URL-safe characters.
_TOKEN_BYTES = 32
_DAY_S = 24 * 3600


def token_hash(token: str) -> str:
    """What is stored of a token: its SHA-256, in hexadecimal. Never the token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
            if await uow.users.get_by_handle(chosen) is not None:
                raise HandleTakenError("This handle is taken.")
            await self._enforce_limits(uow, fingerprint, email_hash, now=now)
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
            await self._enforce_limits(uow, fingerprint, email_hash, now=now)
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
        await uow.terms.accept(user.id, link.terms_version, at=now)
        # The account only: never the handle of a person, nor anything about the address.
        await uow.audit.record(
            "app_user.created",
            actor_id=user.id,
            target_type="app_user",
            target_id=user.id,
            details={"kind": UserKind.HUMAN.value, "origin": "sign-up"},
        )
        return user

    async def deliver(self, mail: PendingMail) -> None:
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

    async def _enforce_limits(
        self, uow: UnitOfWork, fingerprint: str, email_hash: str, *, now: datetime
    ) -> None:
        """Count the client's requests, then the address's, each under its lock (always in
        this order: two requests never wait for each other's lock).

        Raises:
            RateLimitedError: If one of them asked for too many links.
        """
        await self._client_limit.enforce(uow.link_clients, fingerprint, now=now)
        for limit in self._address_limits:
            await limit.enforce(uow.link_addresses, email_hash, now=now)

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
