# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two tiers of a contributor's account (ADR-0009, ADR-0034 point 5). Pure, no I/O.

A new account has no reliable history yet: what its contributions say that could not be checked
waits for a moderator. A regular account's unverifiable contributions are published with that
label.
"""

from enum import StrEnum


class ContributorTier(StrEnum):
    NEW = "new"
    REGULAR = "regular"
