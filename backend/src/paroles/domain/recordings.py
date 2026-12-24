# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recordings: the hosts of videos and sounds (roadmap S22, ADR-0031). Pure functions, no I/O.

The server never reads a recording: no check downloads one, nor reads the page of one of these
hosts for words it does not hold. Words heard in a recording are proposed as an audio or a video,
with their moment, and a moderator listens to it there until a transcription is connected.
"""

from urllib.parse import urlsplit

# The hosts of recordings best known as of December 2026, with their other names and short
# links; their subdomains are theirs too. A site that mixes articles and recordings (a
# broadcaster's) is not one: its pages are read as any page.
RECORDING_HOSTS = frozenset(
    {
        # Videos.
        "youtube.com",
        "youtu.be",
        "youtube-nocookie.com",
        "youtube.fr",
        "youtube.be",
        "youtube.ch",
        "youtube.ca",
        "youtube.de",
        "youtube.es",
        "youtube.it",
        "youtube.co.uk",
        "videos.assemblee-nationale.fr",
        "videos.senat.fr",
        "france.tv",
        "dailymotion.com",
        "dai.ly",
        "vimeo.com",
        "twitch.tv",
        "rumble.com",
        "tiktok.com",
        # Sounds.
        "soundcloud.com",
        "spotify.com",
        "deezer.com",
        "podcasts.apple.com",
        "music.apple.com",
        "spoti.fi",
        "ausha.co",
        "acast.com",
    }
)


def on_hosts(url: str, hosts: frozenset[str]) -> bool:
    """Whether the host of ``url`` is one of ``hosts``, or a subdomain of one."""
    host = (urlsplit(url).hostname or "").rstrip(".")
    labels = host.split(".")
    return any(".".join(labels[at:]) in hosts for at in range(len(labels)))


def is_recording_address(url: str) -> bool:
    """Whether ``url`` is on a host of recordings."""
    return on_hosts(url, RECORDING_HOSTS)
