# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest
from pydantic import ValidationError

from paroles.domain.entry_format import DEFAULT_MAX_TEXT_CHARS
from paroles.settings import Settings, get_settings

DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_settings_loads_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_ENV", "test")
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    monkeypatch.setenv("PAROLES_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("PAROLES_API_CORS_ORIGINS", '["http://localhost:3000"]')

    settings = Settings(_env_file=None)

    assert settings.env == "test"
    assert settings.database_url is not None
    assert settings.database_url.get_secret_value() == DB_URL
    assert settings.log_level == "DEBUG"
    assert settings.api_cors_origins == ["http://localhost:3000"]


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PAROLES_ENV", "PAROLES_LOG_LEVEL", "PAROLES_API_CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    settings = Settings(_env_file=None)

    assert settings.env == "dev"
    assert settings.log_level == "INFO"
    assert settings.api_cors_origins == []


def test_secret_is_hidden_in_repr_and_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    settings = Settings(_env_file=None)

    assert "not-a-real-password" not in repr(settings)
    assert "not-a-real-password" not in str(settings.database_url)
    assert "not-a-real-password" not in settings.model_dump_json()


def test_invalid_env_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    monkeypatch.setenv("PAROLES_ENV", "staging")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_unprefixed_variables_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.delenv("PAROLES_LOG_LEVEL", raising=False)

    assert Settings(_env_file=None).log_level == "INFO"


def test_tests_never_read_the_developer_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A developer's .env (repository root, or backend/) must not leak into the tests: it once
    # gave the integration tests the real paroles_app password and dev database address.
    (tmp_path / ".env").write_text(
        "PAROLES_LOG_LEVEL=DEBUG\n"
        "PAROLES_APP_DATABASE_URL=postgresql+psycopg://paroles_app:leaked@127.0.0.1:1/dev\n",
        encoding="utf-8",
    )
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / ".env").write_text("PAROLES_ENV=prod\n", encoding="utf-8")
    monkeypatch.chdir(backend)
    for name in ("PAROLES_LOG_LEVEL", "PAROLES_APP_DATABASE_URL", "PAROLES_ENV"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    settings = get_settings()

    assert settings.log_level == "INFO"
    assert settings.app_database_url is None
    assert settings.env == "dev"


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    assert get_settings() is get_settings()


# T7
def test_embedder_revisions_are_pinned_commit_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    settings = Settings(_env_file=None)

    assert settings.qwen3_embedding_revision == "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
    # Bot-converted safetensors of BAAI's main branch (refs/pr/130), see ADR-0013.
    assert settings.bge_m3_revision == "9a0624b896d81da7492a910ffa53731274b6cf3d"
    for field in ("qwen3_embedding_revision", "bge_m3_revision"):
        with pytest.raises(ValidationError, match=field):
            Settings(_env_file=None, **{field: "main"})


# T22
def test_reranker_is_off_by_default_and_revisions_are_pinned_commits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    settings = Settings(_env_file=None)

    assert settings.reranker == "none"
    assert settings.reranker_device == "cpu"
    assert settings.reranker_max_tokens == 512
    assert settings.bge_reranker_revision == "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
    assert settings.qwen3_reranker_revision == "e61197ed45024b0ed8a2d74b80b4d909f1255473"
    for field in ("bge_reranker_revision", "qwen3_reranker_revision"):
        with pytest.raises(ValidationError, match=field):
            Settings(_env_file=None, **{field: "main"})
    with pytest.raises(ValidationError, match="reranker"):
        Settings(_env_file=None, reranker="colbert")


# S10-T13
def test_stance_settings_have_safe_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    settings = Settings(_env_file=None)

    assert settings.mistral_api_key is None
    assert settings.mistral_base_url == "https://api.eu.mistral.ai"  # EU inference guaranteed
    assert settings.stance_model == "mistral-small-2603"
    assert settings.stance_price_input_eur_per_mtok > 0
    assert settings.stance_price_output_eur_per_mtok > 0
    assert settings.llm_monthly_budget_eur == 10.0
    assert settings.mistral_max_attempts >= 1
    assert len(settings.nli_revision) == 40


# R11
def test_claim_search_leaves_out_statements_under_ten_words_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    assert Settings(_env_file=None).claim_min_statement_words == 10
    for wrong in ("-1", "61"):  # 60: the shortest statement the segmenter cuts in two
        monkeypatch.setenv("PAROLES_CLAIM_MIN_STATEMENT_WORDS", wrong)
        with pytest.raises(ValidationError):
            Settings(_env_file=None)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PAROLES_STANCE_MODEL", "mistral-small-latest"),
        ("PAROLES_STANCE_MODEL", "mistral-large"),
        ("PAROLES_LLM_MONTHLY_BUDGET_EUR", "-1"),
        ("PAROLES_STANCE_PRICE_INPUT_EUR_PER_MTOK", "0"),
        ("PAROLES_NLI_REVISION", "main"),
    ],
)
def test_stance_settings_refuse_an_alias_a_negative_budget_a_free_model_or_a_branch(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_the_mistral_key_is_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    monkeypatch.setenv("PAROLES_MISTRAL_API_KEY", "not-a-real-mistral-key")

    settings = Settings(_env_file=None)

    assert "not-a-real-mistral-key" not in repr(settings)
    assert "not-a-real-mistral-key" not in settings.model_dump_json()
    assert settings.mistral_api_key is not None


# R14: in production, a random key per process would reset every client's count at each restart
# (and differ between processes); the API without CORS origins or without the restricted role
# would not serve the site.
PRODUCTION = {
    "env": "prod",
    "database_url": DB_URL,
    "app_database_url": DB_URL,
    "api_cors_origins": ["https://paroles.example"],
    "fingerprint_salt": "a-long-random-key",
    "pii_key": "not-a-real-pii-key",
    "mail_backend": "smtp",
    "smtp_host": "smtp.example.org",
    "mail_from": "ne-pas-repondre@example.org",
    "public_site_url": "https://paroles.example",
    "alert_email": "exploitation@example.org",
    "auth_secret": "a-long-random-account-key",
}


def test_prod_refuses_to_start_without_a_fingerprint_salt() -> None:
    assert Settings(_env_file=None, **PRODUCTION).env == "prod"  # type: ignore[arg-type]  # parsed
    for missing in ("fingerprint_salt", "api_cors_origins", "app_database_url"):
        unset = {name: value for name, value in PRODUCTION.items() if name != missing}
        with pytest.raises(ValidationError, match=missing):
            Settings(_env_file=None, **unset)  # type: ignore[arg-type]  # parsed
    development = {name: value for name, value in PRODUCTION.items() if name == "database_url"}
    assert Settings(_env_file=None, **development).fingerprint_salt is None  # type: ignore[arg-type]  # parsed


# S15-A5: without the key, an e-mail address could not be stored; without a real mail backend,
# no acknowledgment of a notice would ever leave the server.
def test_prod_refuses_to_start_without_the_pii_key_and_the_mail_settings() -> None:
    assert Settings(_env_file=None, **PRODUCTION).mail_backend == "smtp"  # type: ignore[arg-type]  # parsed
    for missing in ("pii_key", "smtp_host", "mail_from"):
        unset = {name: value for name, value in PRODUCTION.items() if name != missing}
        with pytest.raises(ValidationError, match=missing):
            Settings(_env_file=None, **unset)  # type: ignore[arg-type]  # parsed
    for backend in ({"mail_backend": "console"}, {}):
        console = {n: v for n, v in PRODUCTION.items() if n != "mail_backend"} | backend
        with pytest.raises(ValidationError, match="mail_backend"):
            Settings(_env_file=None, **console)  # type: ignore[arg-type]  # parsed


# S15 review: an acknowledgment links to the site. With the development default, a production
# server would mail links to the reader's own machine.
def test_prod_refuses_to_start_without_the_https_address_of_the_site() -> None:
    unset = {name: value for name, value in PRODUCTION.items() if name != "public_site_url"}
    for address in ({}, {"public_site_url": "http://paroles.example"}):
        with pytest.raises(ValidationError, match="public_site_url"):
            Settings(_env_file=None, **(unset | address))  # type: ignore[arg-type]  # parsed
    served = Settings(_env_file=None, **PRODUCTION)  # type: ignore[arg-type]  # parsed
    assert served.public_site_url == "https://paroles.example"


# S15 review: a refused configuration is printed by the server and by every command. Its
# message names what is wrong and never holds a value: pydantic would otherwise append the
# start and the end of what it read, and the end of a Fernet key is enough to use it.
def test_a_refused_configuration_never_prints_a_value(monkeypatch: pytest.MonkeyPatch) -> None:
    secrets = {
        "PAROLES_FINGERPRINT_SALT": "not-a-real-salt-0123456789abcdef",
        "PAROLES_SMTP_PASSWORD": "not-a-real-smtp-password-0123456789",
        "PAROLES_PII_KEY": "not-a-real-pii-key-0123456789abcdefghijklmn=",
        "PAROLES_AUTH_SECRET": "not-a-real-account-key-0123456789abcdef",
    }
    for last in secrets:  # each one in turn is the last value read
        for name in secrets:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("PAROLES_ENV", "prod")
        monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
        for name in [*(name for name in secrets if name != last), last]:
            monkeypatch.setenv(name, secrets[name])

        with pytest.raises(ValidationError) as refused:
            Settings(_env_file=None)

        message = str(refused.value)
        assert "smtp_host" in message  # what is missing is still named
        assert "input_value" not in message
        for value in secrets.values():
            assert value[-8:] not in message
    with pytest.raises(ValidationError) as wrong:
        Settings(_env_file=None, database_url=DB_URL, smtp_port="not-a-real-port-0123456789")  # type: ignore[arg-type]  # parsed
    assert "smtp_port" in str(wrong.value)
    assert "0123456789" not in str(wrong.value)


# S15 review: with an account and without TLS, the password of the mail server and the address
# of every sender would travel in clear.
def test_prod_refuses_a_mail_account_without_tls() -> None:
    account = {"smtp_username": "paroles", "smtp_password": "not-a-real-smtp-password"}
    with pytest.raises(ValidationError, match="smtp_starttls"):
        Settings(_env_file=None, **(PRODUCTION | account | {"smtp_starttls": False}))  # type: ignore[arg-type]  # parsed
    assert Settings(_env_file=None, **(PRODUCTION | account)).smtp_starttls is True  # type: ignore[arg-type]  # parsed


def test_the_settings_of_notices_refuse_values_that_cannot_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    refused: dict[str, tuple[object, ...]] = {
        "public_site_url": ("paroles.example", "ftp://paroles.example", "https://a b"),
        "smtp_port": (0, 65536),
        "mail_timeout_s": (0, -1),
        "report_rate_limit": (0,),
        "report_rate_window_s": (0,),
    }
    for name, values in refused.items():
        for value in values:
            with pytest.raises(ValidationError, match=name):
                Settings(_env_file=None, **{name: value})  # type: ignore[arg-type]  # parsed


def test_mail_settings_have_safe_defaults_and_hide_their_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    monkeypatch.setenv("PAROLES_PII_KEY", "not-a-real-pii-key")
    monkeypatch.setenv("PAROLES_SMTP_PASSWORD", "not-a-real-smtp-password")

    settings = Settings(_env_file=None)

    # Development sends nothing: the console backend logs that a message would leave.
    assert settings.mail_backend == "console"
    assert (settings.smtp_host, settings.smtp_username, settings.mail_from) == (None, None, None)
    assert (settings.smtp_port, settings.smtp_starttls, settings.mail_timeout_s) == (587, True, 10)
    for secret in ("not-a-real-pii-key", "not-a-real-smtp-password"):
        assert secret not in repr(settings)
        assert secret not in settings.model_dump_json()
    with pytest.raises(ValidationError, match="mail_backend"):
        Settings(_env_file=None, mail_backend="sendmail")


# S15-C: the longest reply is a setting (the legal bound is to be confirmed), within what the
# route accepts to read.
def test_a_reply_holds_5000_characters_unless_the_server_says_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    assert Settings(_env_file=None).reply_max_chars == 5000

    monkeypatch.setenv("PAROLES_REPLY_MAX_CHARS", "1200")
    assert Settings(_env_file=None).reply_max_chars == 1200
    assert Settings(_env_file=None, reply_max_chars=20000).reply_max_chars == 20000
    for refused in (0, -1, 20001):
        with pytest.raises(ValidationError, match="reply_max_chars"):
            Settings(_env_file=None, reply_max_chars=refused)


# S16-B5: the address of the error tracker holds its key.
def test_the_error_tracking_address_is_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)
    assert Settings(_env_file=None).sentry_dsn is None  # type: ignore[call-arg]  # read from the environment

    monkeypatch.setenv("PAROLES_SENTRY_DSN", "https://not-a-real-key@errors.example.org/1")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]  # read from the environment

    assert settings.sentry_dsn is not None
    assert "not-a-real-key" not in repr(settings)
    assert "not-a-real-key" not in settings.model_dump_json()


# S16-C8: a key without its project (or a project without its key) would send nothing, silently.
def test_langfuse_needs_its_key_and_its_project_together(monkeypatch: pytest.MonkeyPatch) -> None:
    for alone in ({"langfuse_secret_key": "not-a-real-key"}, {"langfuse_project_id": "a-project"}):
        with pytest.raises(ValidationError, match="langfuse"):
            Settings(_env_file=None, database_url=DB_URL, **alone)  # type: ignore[arg-type]  # parsed
    with pytest.raises(ValidationError, match="langfuse_base_url"):
        Settings(_env_file=None, database_url=DB_URL, langfuse_base_url="http://langfuse.example")  # type: ignore[arg-type]  # parsed

    settings = Settings(
        _env_file=None,
        database_url=DB_URL,  # type: ignore[arg-type]  # parsed
        langfuse_secret_key="not-a-real-key",  # type: ignore[arg-type]  # parsed
        langfuse_project_id="a-project",
    )

    assert settings.langfuse_base_url == "https://cloud.langfuse.com"  # the EU region
    assert "not-a-real-key" not in repr(settings)
    assert "not-a-real-key" not in settings.model_dump_json()


# S16-D8: a budget nobody is warned about stops the classification without notice.
def test_prod_refuses_to_start_without_the_alert_address() -> None:
    unset = {name: value for name, value in PRODUCTION.items() if name != "alert_email"}
    with pytest.raises(ValidationError, match="alert_email"):
        Settings(_env_file=None, **unset)  # type: ignore[arg-type]  # parsed
    assert Settings(_env_file=None, **PRODUCTION).alert_email == "exploitation@example.org"  # type: ignore[arg-type]  # parsed
    assert Settings(_env_file=None, database_url=DB_URL).alert_email is None  # type: ignore[arg-type]  # parsed


# S16-F3: "*" would let any page read the API from a reader's browser, and an origin in plain
# http is a page anyone on the way may rewrite.
def test_prod_refuses_a_wildcard_or_a_plain_http_origin() -> None:
    for origins in (["*"], ["https://paroles.example", "*"], ["http://paroles.example"]):
        with pytest.raises(ValidationError, match="api_cors_origins"):
            Settings(_env_file=None, **(PRODUCTION | {"api_cors_origins": origins}))  # type: ignore[arg-type]  # parsed
    development = Settings(
        _env_file=None,
        database_url=DB_URL,  # type: ignore[arg-type]  # parsed
        api_cors_origins=["http://localhost:3000"],
    )
    assert development.api_cors_origins == ["http://localhost:3000"]


# S16-F4: the limit of a request body must let the longest reply through, whatever its letters
# (4 bytes at most each).
def test_the_body_limit_holds_the_longest_reply() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert settings.max_body_bytes == 131072
    with pytest.raises(ValidationError, match="max_body_bytes"):
        Settings(_env_file=None, database_url=DB_URL, max_body_bytes=19_999)  # type: ignore[arg-type]  # parsed
    small = Settings(
        _env_file=None, database_url=DB_URL, max_body_bytes=20_000, reply_max_chars=1000
    )  # type: ignore[arg-type]  # parsed
    assert small.max_body_bytes == 20_000


# S17: docker-compose.prod.yml passes each optional setting as ${VAR:-}, empty when the server's
# .env leaves it out. Empty is then unset: no error tracker with an empty address, no traces sent
# with an empty key.
def test_an_empty_variable_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "PAROLES_SENTRY_DSN",
        "PAROLES_LANGFUSE_SECRET_KEY",
        "PAROLES_LANGFUSE_PROJECT_ID",
        "PAROLES_MISTRAL_API_KEY",
        "PAROLES_METRICS_TOKEN",
        "PAROLES_STANCE_MIN_CONFIDENCE",
    ):
        monkeypatch.setenv(name, "")

    settings = Settings(_env_file=None)

    assert settings.sentry_dsn is None
    assert settings.langfuse_secret_key is None
    assert settings.langfuse_project_id is None
    assert settings.mistral_api_key is None
    assert settings.metrics_token is None
    assert settings.stance_min_confidence is None


# S19 (ADR-0032): accounts are found by a keyed hash of their address. Without its key, a
# production server could take no sign-up, and a key per process would lose every account at
# the first restart.
def test_prod_refuses_to_start_without_the_account_key() -> None:
    unset = {name: value for name, value in PRODUCTION.items() if name != "auth_secret"}
    with pytest.raises(ValidationError, match="auth_secret"):
        Settings(_env_file=None, **unset)  # type: ignore[arg-type]  # parsed
    development = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert development.auth_secret is None
    keyed = Settings(_env_file=None, database_url=DB_URL, auth_secret="a-long-account-key")  # type: ignore[arg-type]  # parsed
    assert "a-long-account-key" not in repr(keyed)


# S19 (ADR-0032): the API now answers with credentials. With "*" or "null" in the list, Starlette
# would let any page (or a sandboxed frame) read an account from a reader's browser, in every
# environment; a value that is not an origin would never match one.
@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "null",
        "http://localhost:3000/",
        "http://localhost:3000/recherche",
        "localhost:3000",
        "",
        # A browser never sends these spellings: the origin would never match.
        "https://paroles.example:443",
        "http://localhost:80",
        "http://Localhost:3000",
        "http://localhost:03000",
        "http://localhost:0",
        "http://localhost:99999",
        "http://[0:0:0:0:0:0:0:1]:3000",
        "http://lecteur@localhost:3000",
        "https://parôles.example",
        # A browser writes these hosts otherwise, or refuses them (WHATWG URL).
        "http://[::ffff:127.0.0.1]:3000",
        "http://[fe80::1%25en0]:3000",
        "http://%41:3000",
        "http://127.1:3000",
        "http://0x7f.1:3000",
        "http://256.1.1.1:3000",
    ],
)
def test_cors_origins_are_plain_origins_in_every_environment(origin: str) -> None:
    with pytest.raises(ValidationError, match="api_cors_origins"):
        Settings(_env_file=None, database_url=DB_URL, api_cors_origins=[origin])  # type: ignore[arg-type]  # parsed


def test_link_and_session_settings_have_safe_defaults() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed

    assert settings.login_link_ttl_s == 15 * 60
    assert settings.session_ttl_s == 30 * 24 * 3600
    assert settings.link_client_limit == 10
    assert settings.link_client_window_s == 3600
    assert settings.link_address_hourly_limit == 3
    assert settings.link_address_daily_limit == 6


# S19 (ADR-0032): behind https, the session cookie is Secure and bound to the host (__Host-); in
# plain http (the developer's machine), a Secure cookie might not be kept.
def test_the_session_cookie_is_secure_and_host_bound_only_behind_https() -> None:
    served = Settings(_env_file=None, **PRODUCTION)  # type: ignore[arg-type]  # parsed
    local = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed

    assert (served.session_cookie_name, served.session_cookie_secure) == (
        "__Host-paroles_session",
        True,
    )
    assert (local.session_cookie_name, local.session_cookie_secure) == ("paroles_session", False)


# S19 (ADR-0032): the account routes accept a request from the CORS origins and from the site
# the mailed links open, which is the origin of public_site_url (its path and case dropped).
def test_the_trusted_origins_are_the_cors_origins_and_the_public_site() -> None:
    settings = Settings(
        _env_file=None,
        database_url=DB_URL,
        api_cors_origins=["http://localhost:3000"],
        public_site_url="https://Paroles.Example:8443/accueil",
    )  # type: ignore[arg-type]  # parsed

    assert settings.trusted_origins == frozenset(
        {"http://localhost:3000", "https://paroles.example:8443"}
    )


# Review (S19): the Origin a browser sends drops the scheme's default port and writes an IPv6
# host in brackets; the public site's origin must be written the same, or every account request
# from it is refused.
@pytest.mark.parametrize(
    ("site", "origin"),
    [
        ("https://paroles.example:443/", "https://paroles.example"),
        ("http://localhost:80", "http://localhost"),
        ("http://[::1]:3000/compte", "http://[::1]:3000"),
        ("http://[0:0:0:0:0:0:0:1]:3000/", "http://[::1]:3000"),
        ("http://[::ffff:127.0.0.1]:3000/", "http://[::ffff:7f00:1]:3000"),
        ("http://[1:0:0:2:0:0:0:3]/", "http://[1:0:0:2::3]"),
        ("https://Paroles.Example:8443/accueil", "https://paroles.example:8443"),
    ],
)
def test_the_public_site_origin_is_written_as_a_browser_sends_it(site: str, origin: str) -> None:
    settings = Settings(_env_file=None, database_url=DB_URL, public_site_url=site)  # type: ignore[arg-type]  # parsed

    assert settings.trusted_origins == frozenset({origin})


# Review (S19): the link requests a client made are counted from the links, kept a day after
# they expire; a longer window would count fewer than were made.
def test_the_client_link_window_is_at_most_a_day() -> None:
    with pytest.raises(ValidationError, match="link_client_window_s"):
        Settings(_env_file=None, database_url=DB_URL, link_client_window_s=24 * 3600 + 1)  # type: ignore[arg-type]  # parsed
    day = Settings(_env_file=None, database_url=DB_URL, link_client_window_s=24 * 3600)  # type: ignore[arg-type]  # parsed
    assert day.link_client_window_s == 24 * 3600


# Review (S19): an IPv6 host is an origin as any other, written as a browser sends it.
@pytest.mark.parametrize("origin", ["http://[::1]:3000", "http://[::ffff:7f00:1]:3000"])
def test_a_cors_origin_may_be_an_ipv6_host(origin: str) -> None:
    settings = Settings(_env_file=None, database_url=DB_URL, api_cors_origins=[origin])  # type: ignore[arg-type]  # parsed

    assert settings.api_cors_origins == [origin]


# Review (S19): the public site must have an origin a browser can send: else the server would
# start, then refuse every account request (or fail when it builds the trusted origins).
@pytest.mark.parametrize(
    "site",
    [
        "https://paroles.example:99999",
        "https://paroles.example:0",
        "https://parôles.example",
        "http://127.1:3000",
        "http://[fe80::1%25en0]:3000",
        # In brackets but not IPv6: Python reads the name inside, a browser refuses it.
        "http://[v1.abc]/",
        # The links of the mails are built on it: a query, a fragment or credentials would
        # carry their path away, or go into every mail.
        "https://paroles.example?x=1",
        "https://paroles.example/#a",
        "https://paroles.example/?",
        "https://lecteur:secret@paroles.example",
    ],
)
def test_the_public_site_url_names_an_origin(site: str) -> None:
    with pytest.raises(ValidationError, match="public_site_url"):
        Settings(_env_file=None, database_url=DB_URL, public_site_url=site)  # type: ignore[arg-type]  # parsed


# S20-T9: what a contributor may send, and how often: a short quotation, 20 a day by default;
# S21-D23 (ADR-0034 point 5): 100 a day for a regular account.
def test_contribution_settings_have_safe_defaults_and_bounds() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert settings.contribution_max_quote_chars == 3000
    assert settings.contribution_limit == 20
    assert settings.contribution_limit_regular == 100
    assert settings.contribution_window_s == 24 * 3600

    for name, refused in (
        ("contribution_max_quote_chars", 0),
        ("contribution_max_quote_chars", DEFAULT_MAX_TEXT_CHARS + 1),
        ("contribution_limit", 0),
        ("contribution_limit_regular", 0),
        ("contribution_window_s", 0),
    ):
        with pytest.raises(ValidationError, match=name):
            Settings(_env_file=None, database_url=DB_URL, **{name: refused})  # type: ignore[arg-type]  # parsed
    # A body holds the longest quote, as it holds the longest reply.
    with pytest.raises(ValidationError, match="max_body_bytes"):
        Settings(
            _env_file=None,
            database_url=DB_URL,  # type: ignore[arg-type]  # parsed
            max_body_bytes=20_000,
            reply_max_chars=1000,
            contribution_max_quote_chars=5001,
        )


# S21 (ADR-0034 point 16): reading a source page has a deadline, a size, a number of redirects
# and a pace, each with a floor or a ceiling that keeps it a guard.
def test_fetch_settings_have_safe_defaults() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert settings.fetch_timeout_s == 20
    assert settings.fetch_max_bytes == 5_000_000
    assert settings.fetch_max_redirects == 5
    assert settings.fetch_host_interval_s == 2.0
    assert settings.robots_cache_s == 3600

    for name, refused in (
        ("fetch_timeout_s", 0.5),
        ("fetch_timeout_s", 121),
        ("fetch_max_bytes", 99_999),
        ("fetch_max_redirects", -1),
        ("fetch_max_redirects", 11),
        ("fetch_host_interval_s", -0.1),
        ("robots_cache_s", -1),
    ):
        with pytest.raises(ValidationError, match=name):
            Settings(_env_file=None, database_url=DB_URL, **{name: refused})  # type: ignore[arg-type]  # parsed


# S21 (ADR-0034 point 5): when an account is regular. Its thresholds count from zero.
def test_the_regular_account_settings_are_adr_0034() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert settings.contributor_regular_min_age_days == 30
    assert settings.contributor_regular_min_published == 10
    assert settings.contributor_regular_clean_days == 90

    for name in (
        "contributor_regular_min_age_days",
        "contributor_regular_min_published",
        "contributor_regular_clean_days",
    ):
        with pytest.raises(ValidationError, match=name):
            Settings(_env_file=None, database_url=DB_URL, **{name: -1})  # type: ignore[arg-type]  # parsed


# S21 (ADR-0034 point 16): reading a stranger's page in its child process has a time limit.
def test_the_reading_of_a_page_has_a_time_limit() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert settings.extraction_timeout_s == 10

    for refused in (0, 0.5, 61):
        with pytest.raises(ValidationError, match="extraction_timeout_s"):
            Settings(_env_file=None, database_url=DB_URL, extraction_timeout_s=refused)  # type: ignore[arg-type]  # parsed


# S21 (ADR-0034 points 1 and 9): the worker's queue and the private copies of pages. A step taken
# is taken again after its lease; the fifth attempt goes to review; the work outside the
# database has one time limit; the copies live in data/snapshots at the repository's root.
def test_the_worker_settings_are_adr_0034() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert settings.worker_lease_s == 900
    assert settings.worker_max_attempts == 5
    assert settings.worker_work_timeout_s == 20
    assert settings.worker_idle_interval_s == 30
    assert settings.snapshot_dir == Path("../data/snapshots")
    assert settings.snapshot_retention_days == 365

    for name, refused in (
        ("worker_lease_s", 59),
        ("worker_max_attempts", 0),
        ("worker_work_timeout_s", 0),
        ("worker_idle_interval_s", 0),
        ("snapshot_retention_days", 0),
    ):
        with pytest.raises(ValidationError, match=name):
            Settings(_env_file=None, database_url=DB_URL, **{name: refused})  # type: ignore[arg-type]  # parsed


# A worker still at work must keep its claim: the lease outlasts the work and its reading.
def test_the_lease_of_a_claim_outlasts_the_work() -> None:
    with pytest.raises(ValidationError, match="worker_lease_s"):
        Settings(
            _env_file=None,
            database_url=DB_URL,  # type: ignore[arg-type]  # parsed
            worker_lease_s=60,
            worker_work_timeout_s=55,
            extraction_timeout_s=10,
        )


# S37 (ADR-0037): a file of entries holds at most 4 MiB and 5,000 lines; a report lists 100
# errors at most; an importer sends 3 files a day; the worker checks 20 lines of each against
# their sources, each line its own claim, under the lease and the time limit of S21.
def test_the_import_settings_are_adr_0037() -> None:
    settings = Settings(_env_file=None, database_url=DB_URL)  # type: ignore[arg-type]  # parsed
    assert settings.import_upload_max_bytes == 4 * 1024 * 1024
    assert settings.import_upload_max_entries == 5_000
    assert settings.import_upload_max_errors == 100
    assert settings.import_upload_limit == 3
    assert settings.import_upload_window_s == 86_400
    assert settings.import_sample_size == 20

    for name, refused in (
        ("import_upload_max_bytes", 1023),
        ("import_upload_max_entries", 0),
        ("import_upload_max_errors", 0),
        ("import_upload_limit", 0),
        ("import_upload_window_s", 0),
        ("import_sample_size", 0),
        ("import_sample_size", 101),
    ):
        with pytest.raises(ValidationError, match=name):
            Settings(_env_file=None, database_url=DB_URL, **{name: refused})  # type: ignore[arg-type]  # parsed
