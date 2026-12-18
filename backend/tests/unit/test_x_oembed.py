# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tweet is read through oEmbed, and only there (roadmap S21, ADR-0030, ADR-0034 point 14).

The answers are fictional: an invented account and invented words, in the shape X documents for
oEmbed (``author_name``, ``author_url``, ``html`` with the tweet's blockquote). The shapes of the
answer for a retweet and for a quote tweet are not checked online. The network is the fake one of
the page fetcher's tests: nothing reaches a socket.
"""

import importlib.metadata
import json
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from tests.unit.test_safe_fetch import CONTACT, PUBLIC_V4, START, FakeNetwork, FakeResolver, Reply

from paroles.adapters.web import x_oembed
from paroles.adapters.web.extraction import InProcessReader
from paroles.adapters.web.x_oembed import OEMBED_ENDPOINT, XOembedReader, x_oembed_reader
from paroles.ports.fetch import FetchFailure, FetchOutcome
from paroles.ports.tweets import Tweet, TweetUnavailable
from paroles.settings import Settings

TWEET = "1890000000000000001"  # an invented id: its instant is 2025-02-13
OEMBED_HOST = "publish.x.com"
NAMES = {OEMBED_HOST: [PUBLIC_V4]}
WORDS = "Nous ouvrirons douze classes l&#39;été prochain dans le canton &amp; au-delà."
SIGNATURE = (
    "&mdash; Compte Fictif (@compte_fictif) "
    f'<a href="https://twitter.com/compte_fictif/status/{TWEET}?ref_src=twsrc%5Etfw">'
    "February 13, 2025</a>"
)


def blockquote(paragraph: str, signature: str = SIGNATURE) -> str:
    return (
        '<blockquote class="twitter-tweet" data-dnt="true">'
        f'<p lang="fr" dir="ltr">{paragraph}</p>{signature}</blockquote>\n'
    )


TWEET_HTML = blockquote(
    f'{WORDS} <a href="https://twitter.com/hashtag/Ecole?src=hash&amp;ref_src=twsrc%5Etfw">'
    '#Ecole</a> <a href="https://t.co/AbCdEf1234">pic.twitter.com/AbCdEf1234</a>'
)


def answer(html: str | None = TWEET_HTML, **fields: Any) -> dict[str, Any]:
    """An answer of oEmbed, as X documents it."""
    body: dict[str, Any] = {
        "url": f"https://twitter.com/compte_fictif/status/{TWEET}",
        "author_name": "Compte Fictif",
        "author_url": "https://twitter.com/compte_fictif",
        "html": html,
        "width": 550,
        "height": None,
        "type": "rich",
        "cache_age": "3153600000",
        "provider_name": "Twitter",
        "provider_url": "https://twitter.com",
        "version": "1.0",
    }
    if html is None:
        del body["html"]
    body.update(fields)
    return body


def json_reply(body: object, status: int = 200) -> Reply:
    return Reply(
        status=status,
        headers=(("Content-Type", "application/json; charset=utf-8"),),
        body=json.dumps(body).encode(),
    )


class Oembed(FakeNetwork):
    """The endpoint of oEmbed: it answers ``reply`` to any request, and records each one."""

    def __init__(self, reply: Reply) -> None:
        super().__init__()
        self.reply = reply

    def answer(self, stream: Any, head: bytes) -> list[tuple[float, bytes]]:
        super().answer(stream, head)  # records the request
        return self.reply.wire()


def make_reader(
    network: FakeNetwork, names: dict[str, list[str]] = NAMES, **kw: Any
) -> XOembedReader:
    return XOembedReader(
        contact_url=CONTACT,
        timeout_s=kw.get("timeout_s", 10.0),
        max_bytes=kw.get("max_bytes", 100_000),
        resolver=FakeResolver(names),
        network_backend=network,
        clock=network.clock.now,
    )


async def read(
    network: FakeNetwork, url: str, **kw: Any
) -> Tweet | TweetUnavailable | FetchFailure:
    async with make_reader(network, **kw) as reader:
        return await reader.read(url)


async def test_a_tweet_is_read_from_a_fictional_answer() -> None:
    reply = json_reply(answer())
    network = Oembed(reply)

    tweet = await read(network, f"https://x.com/Compte_Fictif/status/{TWEET}/photo/1?s=20")

    assert isinstance(tweet, Tweet)
    assert tweet.status_id == TWEET
    assert tweet.author == "compte_fictif"  # as X writes it, never as the address sent
    assert tweet.day == date(2025, 2, 13)  # the day as written in the answer
    assert tweet.language == "fr"
    assert tweet.is_retweet is False
    assert tweet.html == TWEET_HTML
    assert tweet.answer == reply.body  # kept as received: the copy of the check
    assert tweet.read_at == START
    # The words are read as the page reader reads a tweet: entities decoded, the hashtag kept
    # as a word, the picture's link and the signature left out.
    words = InProcessReader().read_tweet(tweet.html)
    assert [paragraph.text for paragraph in words.paragraphs] == [
        "Nous ouvrirons douze classes l'été prochain dans le canton & au-delà. #Ecole"
    ]


async def test_a_quote_tweet_keeps_only_the_persons_words() -> None:
    # oEmbed shows a quoted tweet as a link at the end of the words (not checked online): the
    # words of the quoted account are never the person's.
    html = blockquote(f'{WORDS} <a href="https://t.co/QuOtE98765">https://t.co/QuOtE98765</a>')
    network = Oembed(json_reply(answer(html)))

    tweet = await read(network, f"https://x.com/compte_fictif/status/{TWEET}")

    assert isinstance(tweet, Tweet)
    assert (tweet.author, tweet.is_retweet) == ("compte_fictif", False)
    words = InProcessReader().read_tweet(tweet.html)
    assert [paragraph.text for paragraph in words.paragraphs] == [
        "Nous ouvrirons douze classes l'été prochain dans le canton & au-delà."
    ]


OTHER = "1890000000000000002"


@pytest.mark.parametrize(
    "body",
    [
        # The answer shows another tweet than the one asked: a retweet shows what it repeats.
        answer(
            blockquote(
                WORDS,
                SIGNATURE.replace(TWEET, OTHER),
            )
        ),
        # The signature names another account than the author's.
        answer(blockquote(WORDS, SIGNATURE.replace("(@compte_fictif)", "(@autre_compte)"))),
        # A retweet written by hand, as older clients did.
        answer(blockquote(f"RT @autre_compte: {WORDS}")),
    ],
    ids=["another-tweet", "another-signature", "rt-by-hand"],
)
async def test_a_retweet_is_said_to_be_one(body: dict[str, Any]) -> None:
    network = Oembed(json_reply(body))

    tweet = await read(network, f"https://x.com/compte_fictif/status/{TWEET}")

    assert isinstance(tweet, Tweet)
    assert tweet.is_retweet is True


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (Reply(status=404, headers=(), body=b""), "not_found"),  # unknown or deleted
        (Reply(status=410, headers=(), body=b""), "not_found"),
        (Reply(status=403, headers=(), body=b""), "forbidden"),  # protected, suspended
        (Reply(status=401, headers=(), body=b""), "forbidden"),
        (json_reply(answer(None)), "no_embed"),
        (json_reply(answer("")), "no_embed"),
        (json_reply(answer("<p>Ce message n'est pas disponible.</p>")), "no_embed"),
        (json_reply(answer(author_url=None)), "no_embed"),
        (json_reply(answer(author_url="https://twitter.com/")), "no_embed"),
        (json_reply(answer(author_url="https://exemple.example/compte_fictif")), "no_embed"),
        (json_reply(["une", "liste"]), "no_embed"),  # not an object
        # JSON nested deeper than a parser goes, well under the cap: no embed, never an error.
        (Reply(headers=(("Content-Type", "application/json"),), body=b"[" * 50_000), "no_embed"),
    ],
)
async def test_an_unknown_or_hidden_tweet_is_unavailable(reply: Reply, code: str) -> None:
    network = Oembed(reply)

    result = await read(network, f"https://x.com/compte_fictif/status/{TWEET}")

    assert isinstance(result, TweetUnavailable)
    assert result.code == code
    # An answer without an embed is kept as received, the evidence of a review (ADR-0034
    # point 8); a status without an answer keeps nothing.
    if code == "no_embed":
        assert (result.answer, result.read_at) == (reply.body, START)
    else:
        assert (result.answer, result.read_at) == (None, None)


@pytest.mark.parametrize(
    "written", ["Févr. 13, 2025", "February 30, 2025", "13 February 2025", "Feb 13, 2025"]
)
async def test_a_day_written_otherwise_is_no_day(written: str) -> None:
    signature = SIGNATURE.replace("February 13, 2025", written)
    network = Oembed(json_reply(answer(blockquote(WORDS, signature))))

    tweet = await read(network, f"https://x.com/compte_fictif/status/{TWEET}")

    assert isinstance(tweet, Tweet)
    assert tweet.day is None


@pytest.mark.parametrize(
    "html",
    [
        '<blockquote class="twitter-tweet">Des mots sans paragraphe.</blockquote>',
        blockquote(WORDS, "&mdash; Compte Fictif (@compte_fictif)"),  # no link to the tweet
        blockquote(WORDS, SIGNATURE.replace("(@compte_fictif)", "")),  # no account signed
    ],
    ids=["no-paragraph", "no-link", "no-signature"],
)
async def test_an_embed_that_does_not_show_whose_words_they_are_is_no_tweet_of_its_own(
    html: str,
) -> None:
    network = Oembed(json_reply(answer(html)))

    tweet = await read(network, f"https://x.com/compte_fictif/status/{TWEET}")

    assert isinstance(tweet, Tweet)
    assert tweet.is_retweet is True


async def test_only_the_documented_endpoint_is_called_through_the_guarded_transport() -> None:
    network = Oembed(json_reply(answer()))

    tweet = await read(network, f"https://mobile.twitter.com/Compte_Fictif/status/{TWEET}?s=20#r")

    assert isinstance(tweet, Tweet)
    # One request, to the endpoint written in the code: no robots.txt, no page of X.
    assert len(network.sent) == 1
    sent = network.sent[0]
    parts = urlsplit(sent.url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == OEMBED_ENDPOINT
    assert OEMBED_ENDPOINT == "https://publish.x.com/oembed"
    assert parse_qs(parts.query, strict_parsing=True) == {
        # The tweet as X's documentation writes its address, without what the address sent
        # added (a query, a fragment, a photo).
        "url": [f"https://twitter.com/Compte_Fictif/status/{TWEET}"],
        "omit_script": ["1"],
        "dnt": ["true"],
        "lang": ["en"],
    }
    version = importlib.metadata.version("paroles")
    assert sent.headers["user-agent"] == f"paroles-oembed/{version} (+{CONTACT})"
    # Through the checked backend: the checked address, TLS for the endpoint's name.
    assert network.connections == [(PUBLIC_V4, 443)]
    assert [stream.tls_name for stream in network.streams] == [OEMBED_HOST]


async def test_the_reader_takes_nothing_from_the_environment() -> None:
    async with make_reader(Oembed(json_reply(answer()))) as reader:
        assert reader._client._http.trust_env is False


@pytest.mark.parametrize(
    "names", [{OEMBED_HOST: ["127.0.0.1"]}, {OEMBED_HOST: ["10.0.0.7"]}, {OEMBED_HOST: ["::1"]}]
)
async def test_the_endpoint_at_a_private_address_is_never_reached(
    names: dict[str, list[str]],
) -> None:
    network = Oembed(json_reply(answer()))

    result = await read(network, f"https://x.com/compte_fictif/status/{TWEET}", names=names)

    assert result == FetchFailure(FetchOutcome.REFUSED, "private_address")
    assert network.connections == []


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (Reply(status=408, headers=(), body=b""), "http_408"),
        (Reply(status=429, headers=(), body=b""), "http_429"),
        (Reply(status=500, headers=(), body=b""), "http_500"),
        (Reply(status=503, headers=(), body=b""), "http_503"),
        # An error page that says 200: no answer of oEmbed, tried again later.
        (Reply(status=200), "not_oembed"),
        (
            Reply(headers=(("Content-Type", "application/json"),), body=b"<html>Erreur</html>"),
            "not_oembed",
        ),
    ],
)
async def test_a_busy_or_broken_endpoint_is_tried_again_later(reply: Reply, code: str) -> None:
    network = Oembed(reply)

    result = await read(network, f"https://x.com/compte_fictif/status/{TWEET}")

    assert result == FetchFailure(FetchOutcome.TRANSIENT, code)


async def test_a_slow_endpoint_ends_at_the_deadline() -> None:
    trickled = json_reply(answer())  # sent a byte at a time: 10 s in all
    network = Oembed(Reply(headers=trickled.headers, body=b" " * 1_000, piece=1, delay=0.01))

    result = await read(network, f"https://x.com/compte_fictif/status/{TWEET}", timeout_s=0.3)

    assert result == FetchFailure(FetchOutcome.TRANSIENT, "timeout")


async def test_an_answer_over_the_cap_is_refused() -> None:
    network = Oembed(json_reply(answer(blockquote("mot " * 30_000))))

    result = await read(network, f"https://x.com/compte_fictif/status/{TWEET}", max_bytes=100_000)

    assert result == FetchFailure(FetchOutcome.REFUSED, "too_large")


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/compte_fictif",
        "https://t.co/AbCdEf1234",
        f"https://nitter.net/compte_fictif/status/{TWEET}",
        f"https://journal-fictif.example/compte_fictif/status/{TWEET}",
    ],
)
async def test_only_a_tweet_is_asked_for(url: str) -> None:
    network = Oembed(json_reply(answer()))

    with pytest.raises(ValueError, match="tweet"):
        await read(network, url)
    assert network.sent == []


async def test_the_reader_of_the_settings_follows_them() -> None:
    settings = Settings(_env_file=None, contact_url="https://contact.example.org/autre")
    network = Oembed(json_reply(answer()))

    async with x_oembed_reader(
        settings, resolver=FakeResolver(NAMES), network_backend=network
    ) as reader:
        tweet = await reader.read(f"https://x.com/compte_fictif/status/{TWEET}")

    assert isinstance(tweet, Tweet)
    assert network.sent[0].headers["user-agent"].endswith(" (+https://contact.example.org/autre)")


# ADR-0034 point 1: the outside work of a tweet holds within the worker's time for it
# (PAROLES_WORKER_WORK_TIMEOUT_S), whatever the time a page fetch may take.
async def test_the_reader_of_the_settings_waits_no_longer_than_the_workers_outside_work() -> None:
    settings = Settings(_env_file=None, fetch_timeout_s=60, worker_work_timeout_s=0.3)
    trickled = json_reply(answer())  # sent a byte at a time: 10 s in all
    network = Oembed(Reply(headers=trickled.headers, body=b" " * 1_000, piece=1, delay=0.01))

    async with x_oembed_reader(
        settings, resolver=FakeResolver(NAMES), network_backend=network
    ) as reader:
        result = await reader.read(f"https://x.com/compte_fictif/status/{TWEET}")

    assert result == FetchFailure(FetchOutcome.TRANSIENT, "timeout")


def test_the_endpoint_is_written_in_this_adapter_only() -> None:
    # The single, documented exception to robots.txt (ADR-0034 point 14): no other module of
    # the application names a host of oEmbed.
    source = Path(x_oembed.__file__).resolve()
    naming = [
        path.name
        for path in source.parents[2].rglob("*.py")
        if any(host in path.read_text() for host in ("publish.x.com", "publish.twitter.com"))
    ]
    assert naming == [source.name]
