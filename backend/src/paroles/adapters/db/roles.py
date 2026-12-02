# SPDX-License-Identifier: AGPL-3.0-or-later
"""The restricted role the application connects as.

Migration 0002 creates ``paroles_app`` without the right to log in. An operator lets it log in
once per server with ``paroles admin enable-app-role``, connected as the owner. The password is
hashed on the client (SCRAM-SHA-256, as ``psql``'s ``\\password`` does), so it never travels to
the server or into its logs in clear.
"""

import psycopg
from psycopg import sql
from sqlalchemy import make_url, text
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncEngine

from paroles.domain.errors import ConfigurationError

APP_ROLE = "paroles_app"
_SETTING = "PAROLES_APP_DATABASE_URL"
_SCRAM = b"scram-sha-256"


def app_role_password(app_database_url: str) -> str:
    """Return the password of the application role from its connection URL.

    Raises:
        ConfigurationError: If the URL cannot be read, names another role or has no password.
            The message never contains the URL.
    """
    try:
        url = make_url(app_database_url)
    except ArgumentError:
        raise ConfigurationError(f"{_SETTING} is not a database URL") from None
    if url.username != APP_ROLE:
        raise ConfigurationError(f"{_SETTING} must connect as the role {APP_ROLE}")
    if not url.password:
        raise ConfigurationError(f"{_SETTING} has no password")
    return url.password


async def enable_app_role(engine: AsyncEngine, password: str) -> None:
    """Let the application role log in with ``password``. Safe to run again.

    Args:
        engine: An engine connected as the database owner.
        password: The password the application will use.

    Raises:
        ConfigurationError: If the role does not exist yet, or the owner may not change it.
    """
    async with engine.begin() as connection:
        exists = await connection.scalar(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": APP_ROLE}
        )
        if not exists:
            raise ConfigurationError(
                f"the role {APP_ROLE} does not exist: apply the migrations first"
            )
        driver = (await connection.get_raw_connection()).driver_connection
        if not isinstance(driver, psycopg.AsyncConnection):  # pragma: no cover (one driver)
            raise ConfigurationError("enabling the application role needs the psycopg driver")
        verifier = driver.pgconn.encrypt_password(password.encode(), APP_ROLE.encode(), _SCRAM)
        statement = sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
            sql.Identifier(APP_ROLE), sql.Literal(verifier.decode())
        )
        try:
            await driver.execute(statement)
        except psycopg.errors.InsufficientPrivilege:
            raise ConfigurationError(
                f"the owner may not change the role {APP_ROLE}: ask the database administrator "
                f"to run ALTER ROLE {APP_ROLE} LOGIN PASSWORD ..."
            ) from None
        except psycopg.Error as exc:
            # The server's message could quote the statement: report the kind of error only.
            raise ConfigurationError(
                f"the database refused to change the role {APP_ROLE} ({type(exc).__name__})"
            ) from None
