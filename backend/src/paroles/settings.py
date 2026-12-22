# SPDX-License-Identifier: AGPL-3.0-or-later
"""Application configuration, the only place where environment variables are read."""

import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from paroles.domain.contributor_tier import TierRule
from paroles.domain.entry_format import DEFAULT_MAX_TEXT_CHARS
from paroles.domain.moderation import REPLY_MAX_CHARS_LIMIT
from paroles.domain.segmentation import MIN_WORDS
from paroles.domain.stance import check_pinned_model

Environment = Literal["dev", "test", "prod"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
EmbedderName = Literal["qwen3-embedding-0.6b", "bge-m3"]
EmbeddingDevice = Literal["cpu", "mps", "cuda", "auto"]
RerankerName = Literal["none", "bge-reranker-v2-m3", "qwen3-reranker-0.6b"]
MailBackend = Literal["console", "smtp"]
# What classifies the passages of a search (ADR-0030): the local NLI model, Mistral (paid, the
# LLM layer) or nothing (passages shown unclassified). What writes the summary: nothing, or
# Mistral (paid, the LLM layer).
StanceEngine = Literal["nli", "mistral", "none"]
SummaryEngine = Literal["none", "mistral"]
_COMMIT = r"^[0-9a-f]{40}$"
# The port a browser leaves out of an origin, by scheme.
_DEFAULT_PORTS = {"http": 80, "https": 443}
# A host name a browser sends as it is written: no percent-encoding, no space, nothing the URL
# standard forbids or rewrites (a narrower set than it allows).
_HOST_NAME = re.compile(r"[a-z0-9_.-]+")
# A last label the URL standard reads as a number: the host is then an IPv4 address.
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")
# The 16-bit pieces of an IPv6 address, and the fewest zero pieces written "::".
_IPV6_PIECES = 8
_IPV6_SHORTEST_RUN = 2
# The most bytes one character takes in UTF-8.
_BYTES_PER_CHAR = 4


def browser_origin(url: str) -> str:
    """The origin of ``url`` as a browser sends it in an ``Origin`` header: the scheme and the
    host in lower case, an IPv6 host shortened and in brackets, the port unless it is the
    scheme's own.

    Raises:
        ValueError: If ``url`` is not in http(s), has no host, a port outside 1-65535, or a
            host outside ASCII (a browser sends its punycode, ``xn--…``).
    """
    parts = urlsplit(url)
    default = _DEFAULT_PORTS.get(parts.scheme)
    host = parts.hostname
    if default is None or not host or not host.isascii():
        raise ValueError("not an http(s) address with an ASCII host")
    try:
        port = parts.port
    except ValueError:
        port = 0
    if port == 0:
        raise ValueError("a port outside 1-65535")
    if "[" in parts.netloc and ":" not in host:
        raise ValueError("a name in brackets (only an IPv6 address goes there)")
    return f"{parts.scheme}://{_browser_host(host)}" + (
        "" if port in (None, default) else f":{port}"
    )


def _browser_host(host: str) -> str:
    """``host`` (lower case) as a browser writes it in an origin.

    Raises:
        ValueError: If a browser would write it otherwise (``127.1``, ``%41``) or refuse it
            (an IPv6 zone, ``256.1.1.1``).
    """
    if ":" in host:
        address = ipaddress.IPv6Address(host)
        if address.scope_id is not None:
            raise ValueError("an IPv6 host with a zone")
        return f"[{_ipv6_text(address)}]"
    if _HOST_NAME.fullmatch(host) is None:
        raise ValueError("a host a browser would rewrite")
    labels = host.split(".")
    last = labels[-1] or (labels[-2] if len(labels) > 1 else "")
    if _NUMERIC_LABEL.fullmatch(last):
        ipaddress.IPv4Address(host)  # only the four decimal numbers a browser writes
    return host


def _ipv6_text(address: ipaddress.IPv6Address) -> str:
    """An IPv6 address as the URL standard writes it: eight hex pieces, the first longest run of
    two zero pieces or more written ``::``. Python writes an IPv4-mapped one dotted."""
    pieces = [(int(address) >> shift) & 0xFFFF for shift in range(112, -16, -16)]
    start = length = 0
    for index in range(_IPV6_PIECES):
        run = 0
        while index + run < _IPV6_PIECES and pieces[index + run] == 0:
            run += 1
        if run > length:
            start, length = index, run
    written = [f"{piece:x}" for piece in pieces]
    if length < _IPV6_SHORTEST_RUN:
        return ":".join(written)
    return ":".join(written[:start]) + "::" + ":".join(written[start + length :])


def _is_browser_origin(origin: str) -> bool:
    try:
        return browser_origin(origin) == origin
    except ValueError:
        return False


def _plain_origins(origins: list[str]) -> list[str]:
    """Origins the API answers with credentials (ADR-0032): each one a plain origin, spelled as
    a browser sends it, else it would never match one."""
    if not all(_is_browser_origin(origin) for origin in origins):
        raise ValueError(
            "api_cors_origins must hold plain origins as a browser sends them "
            "(scheme://host[:port] in lower case, no default port, no path, no * and no null)"
        )
    return origins


def _site_with_origin(url: str) -> str:
    """The public site must have an origin a browser can send (the account routes trust it),
    and no query, fragment nor credentials: the links of the mails are built on it."""
    try:
        browser_origin(url)
        bare = not ("?" in url or "#" in url or urlsplit(url).username is not None)
    except ValueError:
        bare = False
    if not bare:
        raise ValueError(
            "public_site_url must be an http(s) address (a path at most: no query, fragment "
            "nor credentials) whose host a browser writes as it is (lower-case ASCII or "
            "punycode, an IPv4 address in four numbers) and whose port is 1-65535"
        )
    return url


class Settings(BaseSettings):
    """Typed settings loaded from ``PAROLES_*`` environment variables, then from a ``.env`` file.

    The ``.env`` file lives at the repository root; it is looked up from the current directory
    and from its parent, so commands work from both the root and ``backend/``.
    """

    model_config = SettingsConfigDict(
        env_prefix="PAROLES_",
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        # A refused configuration names what is wrong, never what it read: the message is
        # printed and logged, and what was read holds the keys in clear.
        hide_input_in_errors=True,
        # An empty variable is unset: docker-compose.prod.yml passes each optional setting as
        # ${VAR:-}, empty when the server leaves it out (roadmap S17).
        env_ignore_empty=True,
    )

    env: Environment = "dev"
    # The database owner: migrations, `paroles admin seed` and `paroles admin enable-app-role`.
    # Only they need it: the API, the worker and the daily jobs never hold it (S17).
    database_url: SecretStr | None = None
    # The restricted role `paroles_app`: the API, the worker and the imports. Needed by all of
    # them (there is no fallback to the owner); not needed to migrate or to validate files.
    app_database_url: SecretStr | None = None
    log_level: LogLevel = "INFO"
    # The origins of the site, the only pages that may call the API from a browser, with the
    # session cookie (S19, ADR-0032): plain origins only, in every environment.
    api_cors_origins: Annotated[list[str], AfterValidator(_plain_origins)] = []
    # The longest request body, in bytes; over it, 413 (roadmap S16). It must let the longest
    # reply through (reply_max_chars, 4 bytes a character at most). The reverse proxy sets
    # the same limit (deploy/security.caddy).
    max_body_bytes: int = Field(default=128 * 1024, ge=1024)
    # Folder of persons.yaml and publishers.yaml, relative to the current directory (backend/).
    registry_dir: Path = Path("../data/registry")
    # Raw responses of external services (Wikidata), relative to the current directory.
    cache_dir: Path = Path("../data/cache")
    # Public page where an external service can reach the maintainers; sent in the User-Agent
    # of outgoing requests. Never an e-mail address: the repository is public.
    contact_url: str = "https://github.com/Geriogerg/kiadi"
    wikidata_endpoint: str = "https://query.wikidata.org/sparql"
    # A cached Wikidata response is reused for this long; 0 always asks Wikidata.
    wikidata_cache_ttl_hours: int = Field(default=24, ge=0)
    # Limits of an entry file read by `paroles import` (docs/11-format-entree.md §11.2).
    import_max_line_bytes: int = Field(default=1_000_000, ge=1)
    import_max_text_chars: int = Field(default=100_000, ge=1)
    import_max_depth: int = Field(default=5, ge=2)
    import_max_file_bytes: int = Field(default=2 * 1024**3, ge=1)
    # Embedding models (S07, ADR-0013): which one embeds queries, and the exact weights of each,
    # pinned to a Hugging Face commit (never a branch). A vector names its model and revision.
    embedder: EmbedderName = "qwen3-embedding-0.6b"
    qwen3_embedding_revision: str = Field(
        default="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3", pattern=_COMMIT
    )
    bge_m3_revision: str = Field(
        default="9a0624b896d81da7492a910ffa53731274b6cf3d", pattern=_COMMIT
    )
    # Where embedding models run: queries on the CPU; batches may use "auto" (GPU if any).
    embedding_device: EmbeddingDevice = "cpu"
    # Longer texts are cut: passages have at most 250 words, about 400 tokens.
    embedding_max_tokens: int = Field(default=512, ge=16)
    # Rerankers (S09): off until the evaluation shows one is worth it (ADR-0004). Pinned like
    # the embedders; they run on the CPU and read at most 512 tokens per (query, passage) pair.
    reranker: RerankerName = "none"
    bge_reranker_revision: str = Field(
        default="953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e", pattern=_COMMIT
    )
    qwen3_reranker_revision: str = Field(
        default="e61197ed45024b0ed8a2d74b80b4d909f1255473", pattern=_COMMIT
    )
    reranker_device: EmbeddingDevice = "cpu"
    reranker_max_tokens: int = Field(default=512, ge=16)
    # The engines of a search (S32, ADR-0030): the local NLI model classifies, no summary is
    # written. Mistral is named here to be used, never turned on by its key alone.
    stance_engine: StanceEngine = "nli"
    summary_engine: SummaryEngine = "none"
    # Stance classification by Mistral (S10, ADR-0017). The key is needed for live calls and for
    # recording cassettes only; replaying cassettes needs none. The EU endpoint guarantees that
    # inference runs in the EU (10 % dearer than api.mistral.ai, which promises no location).
    mistral_api_key: SecretStr | None = None
    mistral_base_url: str = "https://api.eu.mistral.ai"
    mistral_timeout_s: float = Field(default=30.0, gt=0)
    # Attempts on a rate limit, a server error or a network error, with exponential backoff.
    mistral_max_attempts: int = Field(default=4, ge=1)
    # A versioned model, never an alias: every judgment names the model that made it.
    stance_model: Annotated[str, AfterValidator(check_pinned_model)] = "mistral-small-2603"
    # Euros per million tokens of stance_model on the EU endpoint (docs/ops/eval-stance.md).
    stance_price_input_eur_per_mtok: float = Field(default=0.17, gt=0)
    stance_price_output_eur_per_mtok: float = Field(default=0.66, gt=0)
    # Monthly ceiling of LLM spending, for the Mistral engines; over it, their passages stay
    # unclassified (0: none). The local NLI model has no budget: it costs nothing.
    llm_monthly_budget_eur: float = Field(default=10.0, ge=0)
    # Classifications in flight at once: keep it under the rate limit of the Mistral account.
    stance_concurrency: int = Field(default=5, ge=1)
    # A strong label under this confidence is shown as nuanced; unset: every label as given.
    stance_min_confidence: float | None = Field(default=None, ge=0, le=1)

    # Themes of passages (S14, ADR-0025). A passage has a theme from this cosine to the theme's
    # centroid. Provisional, read from the scores of the dev corpus (docs/ops/eval-topics.md):
    # to set on the dev half of evals/datasets/topics_v1 (S08b).
    topic_threshold: float = Field(default=0.55, ge=-1, le=1)
    # With an arbiter (`paroles topics assign --arbitrate`), the themes this close to the
    # threshold are left to it.
    topic_margin: float = Field(default=0.05, gt=0, le=1)

    # Claim search (S11, ADR-0018): the passages a search examines, best first, and how many
    # are classified before the stream sends them.
    claim_passages: int = Field(default=20, ge=1, le=100)
    claim_batch_size: int = Field(default=5, ge=1)
    # Strong passages ("pour" and "contre") a conclusion needs.
    conclusion_min_passages: int = Field(default=3, ge=1)
    # Statements of fewer words are left out of the claim search ("Défavorable.", "Même avis.":
    # their meaning is in an amendment no context gives); 0 keeps them (R11, ADR-0021).
    # Up to MIN_WORDS: no shorter statement is cut, so the minimum is read on each passage.
    claim_min_statement_words: int = Field(default=10, ge=0, le=MIN_WORDS)
    # Searches a client address may start in the window; over it, 429.
    claim_rate_limit: int = Field(default=30, ge=1)
    claim_rate_window_s: int = Field(default=3600, ge=1)
    # Streams of results a client address may have open at once in one process; over it, 429.
    claim_concurrent_streams: int = Field(default=2, ge=1)
    # Feedbacks one stance label may hold ("Ce classement me semble faux", S12); over it, 429.
    # Nothing about the sender is kept, so the limit is the label's, not a client's.
    feedback_per_label_limit: int = Field(default=50, ge=1)
    # Key of the hash of client addresses (the only trace of an address that is kept). Unset: a
    # random key per process, so a restart starts every client's count again.
    fingerprint_salt: SecretStr | None = None
    # The longest hypothesis, in characters once normalized.
    hypothesis_max_chars: int = Field(default=300, ge=3, le=2000)
    # The NLI model (stance_engine "nli", ADR-0030; the baseline of the evaluation, ADR-0017):
    # mDeBERTa-v3 XNLI, pinned like the embedders, run on this device ("auto": a GPU if any).
    nli_revision: str = Field(default="b5113eb38ab63efdd7f280f8c144ea8b13f978ce", pattern=_COMMIT)
    nli_device: EmbeddingDevice = "cpu"

    # Notices and replies (S15). The Fernet key that encrypts e-mail addresses at rest; without
    # it the server takes no notice (503) and the moderation commands that read one stop.
    pii_key: SecretStr | None = None
    # The keys PAROLES_PII_KEY replaced: they still read what they wrote, and write nothing.
    # `paroles ops rotate-pii-key` rewrites it under the current key; then empty this list.
    pii_old_keys: list[SecretStr] = []
    # Mail (acknowledgments of notices and of requests for a right of reply). "console" sends
    # nothing and logs that a message would leave, without its address nor its body; "smtp"
    # needs smtp_host and mail_from.
    mail_backend: MailBackend = "console"
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    # The sender of every message: an address of the site, never committed.
    mail_from: str | None = None
    mail_timeout_s: float = Field(default=10.0, gt=0)
    # Notices a client address may send in the window, and as many requests for a right of
    # reply, counted apart; over it, 429.
    report_rate_limit: int = Field(default=5, ge=1)
    report_rate_window_s: int = Field(default=3600, ge=1)
    # The longest text of a reply, in characters once trimmed (the legal bound is to be
    # confirmed by a lawyer).
    reply_max_chars: int = Field(default=5000, ge=1, le=REPLY_MAX_CHARS_LIMIT)
    # Where the site is served: the links of the messages it sends lead there.
    public_site_url: Annotated[str, AfterValidator(_site_with_origin)] = Field(
        default="http://localhost:3000", pattern=r"^https?://\S+$"
    )

    # Accounts (S19, ADR-0032). The key of the hash an account is found by (its address is
    # never searched in clear). Without it, no sign-up nor sign-in (503). Changing it loses
    # every account until the hashes are computed again from the decrypted addresses.
    auth_secret: SecretStr | None = None
    # How long a link sent by mail opens a session, and how long a session lasts.
    login_link_ttl_s: int = Field(default=15 * 60, ge=60, le=24 * 3600)
    session_ttl_s: int = Field(default=30 * 24 * 3600, ge=3600)
    # Links a client address may ask for in its window; links one address may receive in an
    # hour and in a day (counted the same whether it has an account or not); over it, 429.
    link_client_limit: int = Field(default=10, ge=1)
    # At most a day: the requests are counted from the links, kept a day after they expire.
    link_client_window_s: int = Field(default=3600, ge=1, le=24 * 3600)
    link_address_hourly_limit: int = Field(default=3, ge=1)
    link_address_daily_limit: int = Field(default=6, ge=1)

    # Contributions (S20, ADR-0033). The longest quote a contributor may send, in characters once
    # trimmed: a short quotation, which keeps the rights of its source. Contributions an account
    # may send in its window (withdrawn ones count), a new account and a regular one (S21,
    # ADR-0034 point 5); over it, 429.
    contribution_max_quote_chars: int = Field(default=3000, ge=1, le=DEFAULT_MAX_TEXT_CHARS)
    contribution_limit: int = Field(default=20, ge=1)
    contribution_limit_regular: int = Field(default=100, ge=1)
    contribution_window_s: int = Field(default=24 * 3600, ge=1)
    # Files of entries uploaded on the site by an importer (S37, ADR-0037): the largest file, in
    # bytes (this route alone takes a body this large: the API and the proxy, deploy/
    # security.caddy); the most entries a file holds; the errors its report tells at most; the
    # files an account may upload in its window (withdrawn ones count); over it, 429.
    import_upload_max_bytes: int = Field(default=4 * 1024 * 1024, ge=1024)
    import_upload_max_entries: int = Field(default=5_000, ge=1)
    import_upload_max_errors: int = Field(default=100, ge=1)
    import_upload_limit: int = Field(default=3, ge=1)
    import_upload_window_s: int = Field(default=24 * 3600, ge=1)
    # The lines of each batch the worker checks against their sources before a moderator
    # decides it (ADR-0037): each its own claim, under ``worker_*`` as a contribution is.
    import_sample_size: int = Field(default=20, ge=1, le=100)
    # When an account is regular (ADR-0034 point 5): at least this many days old, this many
    # contributions that published a new statement, nothing hidden or removed by moderation, and
    # no contradiction nor refusal in the last clean days. A new account's unverifiable
    # contributions wait for review; a regular one's are published unverifiable.
    contributor_regular_min_age_days: int = Field(default=30, ge=0)
    contributor_regular_min_published: int = Field(default=10, ge=0)
    contributor_regular_clean_days: int = Field(default=90, ge=0)

    # Reading a source page (S21, ADR-0034 point 16). One deadline for the whole fetch (robots.txt,
    # redirects, body); the most bytes received, and once decompressed; the redirections followed
    # within the site; the pause between two requests to one host; how long robots.txt is kept.
    fetch_timeout_s: float = Field(default=20, ge=1, le=120)
    fetch_max_bytes: int = Field(default=5_000_000, ge=100_000)
    fetch_max_redirects: int = Field(default=5, ge=0, le=10)
    fetch_host_interval_s: float = Field(default=2.0, ge=0)
    robots_cache_s: int = Field(default=3600, ge=0)
    # How long the child process that reads a fetched page may take; past it, the page is not
    # read (an error of the check, ADR-0034 point 3).
    extraction_timeout_s: float = Field(default=10, ge=1, le=60)
    # The worker that checks the contributions (S21, ADR-0034 point 1). A step taken is taken
    # again once its lease is over (the worker was killed); at its last attempt a contribution
    # goes to review without being read; the work outside the database (the fetch, the copy set
    # aside, the reading) has one time limit, plus the reading's own; an idle worker looks for
    # work again after this pause.
    worker_lease_s: int = Field(default=15 * 60, ge=60)
    worker_max_attempts: int = Field(default=5, ge=1, le=20)
    worker_work_timeout_s: float = Field(default=20, gt=0, le=300)
    worker_idle_interval_s: float = Field(default=30, gt=0, le=3600)
    # The private copies of checked pages (ADR-0034 point 9), relative to the current directory
    # (backend/): never served, ignored by git. How many days a copy is kept (to confirm with a
    # lawyer, docs/legal/retention.md); `paroles ops purge` deletes older ones.
    snapshot_dir: Path = Path("../data/snapshots")
    snapshot_retention_days: int = Field(default=365, ge=1)

    # Where `paroles ops budget-alert` writes when the month's LLM spending reaches 80 % of
    # llm_monthly_budget_eur: an address of the operator, never committed.
    alert_email: str | None = None

    # Observability (S16, ADR-0028). The address (DSN) of the project in the error tracker
    # (GlitchTip, which speaks the protocol of Sentry); it holds a key. Unset: nothing is sent.
    sentry_dsn: SecretStr | None = None
    # LLM traces (Langfuse, EU region by default): one trace per search, each call with its
    # model, prompt version, tokens, cost and outcome; never a hypothesis, a passage nor an
    # answer. The secret key and the id of the project go together; unset: nothing is sent.
    langfuse_secret_key: SecretStr | None = None
    langfuse_project_id: str | None = None
    langfuse_base_url: str = Field(default="https://cloud.langfuse.com", pattern=r"^https://\S+$")
    # GET /metrics (counts and durations of the requests, for a Prometheus scraper) answers
    # only to this bearer token; unset: the page does not exist (404).
    metrics_token: SecretStr | None = None

    @model_validator(mode="after")
    def _a_body_holds_the_longest_text(self) -> Self:
        for longest in ("reply_max_chars", "contribution_max_quote_chars"):
            needed = _BYTES_PER_CHAR * getattr(self, longest)
            if self.max_body_bytes < needed:
                raise ValueError(
                    f"max_body_bytes must be at least {needed}: a text of {longest} "
                    "characters would be refused (PAROLES_MAX_BODY_BYTES)"
                )
        return self

    @model_validator(mode="after")
    def _the_lease_outlasts_the_work(self) -> Self:
        """A worker still at work keeps its claim: no other takes the contribution meanwhile."""
        work_s = self.worker_work_timeout_s + self.extraction_timeout_s
        if self.worker_lease_s <= work_s:
            raise ValueError(
                f"worker_lease_s must be longer than the work it covers ({work_s:g} s: "
                "worker_work_timeout_s and extraction_timeout_s) (PAROLES_WORKER_LEASE_S)"
            )
        return self

    @model_validator(mode="after")
    def _langfuse_is_whole(self) -> Self:
        """A key without its project, or a project without its key, would trace nothing."""
        if (self.langfuse_secret_key is None) != (self.langfuse_project_id is None):
            raise ValueError(
                "langfuse needs both its secret key and its project id "
                "(PAROLES_LANGFUSE_SECRET_KEY, PAROLES_LANGFUSE_PROJECT_ID)"
            )
        return self

    @model_validator(mode="after")
    def _production_needs_its_keys(self) -> Self:
        """In production, a key per process would reset every client's count at each restart;
        the site needs its CORS origin and the restricted role (roadmap R14); a notice needs
        the key that encrypts its address, a mail server for its acknowledgment and the address
        of the site its links lead to (S15); the operator is warned of the LLM budget (S16)."""
        if self.env != "prod":
            return self
        missing = [
            name
            for name, value in (
                ("fingerprint_salt", self.fingerprint_salt),
                ("api_cors_origins", self.api_cors_origins),
                ("app_database_url", self.app_database_url),
                ("pii_key", self.pii_key),
                ("smtp_host", self.smtp_host),
                ("mail_from", self.mail_from),
                ("alert_email", self.alert_email),
                ("auth_secret", self.auth_secret),
            )
            if not value
        ]
        problems = [f"{name} (PAROLES_{name.upper()})" for name in missing]
        if self.mail_backend != "smtp":
            problems.append("mail_backend=smtp (PAROLES_MAIL_BACKEND)")
        # With an account and without TLS, its password and every address travel in clear.
        if self.smtp_password is not None and not self.smtp_starttls:
            problems.append("smtp_starttls with an account (PAROLES_SMTP_STARTTLS)")
        # "*" lets any page read the API from a reader's browser; a page in plain http may be
        # rewritten on its way.
        if not all(origin.startswith("https://") for origin in self.api_cors_origins):
            problems.append("api_cors_origins in https, none being * (PAROLES_API_CORS_ORIGINS)")
        # The development default would mail links to the reader's own machine.
        if not self.public_site_url.startswith("https://"):
            problems.append("public_site_url in https (PAROLES_PUBLIC_SITE_URL)")
        if problems:
            raise ValueError(f"production (env=prod) needs {', '.join(problems)}")
        return self

    @property
    def session_cookie_secure(self) -> bool:
        """Behind https the session cookie is Secure; over plain http (a developer's machine)
        it could not be kept."""
        return self.public_site_url.startswith("https://")

    @property
    def session_cookie_name(self) -> str:
        """The name of the session cookie: bound to the host (no Domain, Path=/) behind https."""
        return "__Host-paroles_session" if self.session_cookie_secure else "paroles_session"

    @property
    def trusted_origins(self) -> frozenset[str]:
        """The origins a request to the account routes may come from (ADR-0032): the CORS
        origins, and the site the mailed links open (the origin of ``public_site_url``, spelled
        as a browser sends it)."""
        return frozenset(self.api_cors_origins) | {browser_origin(self.public_site_url)}

    @property
    def tier_rule(self) -> TierRule:
        """When an account is regular (ADR-0034 point 5): for its quota and for the worker."""
        return TierRule(
            min_age_days=self.contributor_regular_min_age_days,
            min_published=self.contributor_regular_min_published,
            clean_days=self.contributor_regular_clean_days,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, built once."""
    return Settings()
