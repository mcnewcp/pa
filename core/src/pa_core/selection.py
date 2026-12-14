"""Episode selection: which episodes a layer derived from L0 reads, decided from L0 alone.

- Mail by its Gmail category (`category`). Promotions and Social are bulk mail to skip; Updates
  and Forums need a check before they are read; Primary, no category, or one this module doesn't
  know is read, so nothing personal is ever skipped by accident.
- Of a daily note's versions, only the latest by capture time (`latest_versions`, ADR-0002),
  and so of a check-off's: the owner's latest mark on an item of the action items page.
- Of a chat, only the owner's turns (`pa_core.normalizers.assistant_chat.owner_turns`).

A message's category is read from its labels by name (`Category Promotions`, as a Gmail Takeout
export spells it), so a collector that sees Gmail's API label ids only has to map them onto the
same names.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum

from pa_core.envelope import Envelope, Kind

_LABEL_PREFIX = "category "


class Category(StrEnum):
    PRIMARY = "primary"
    PROMOTIONS = "promotions"
    SOCIAL = "social"
    UPDATES = "updates"
    FORUMS = "forums"


# Gmail Takeout labels Primary mail `Category Personal`.
_BY_NAME = {"personal": Category.PRIMARY, **{c.value: c for c in Category}}

SKIPPED = frozenset({Category.PROMOTIONS, Category.SOCIAL})
"""Bulk mail, skipped without reading it."""
CHECKED = frozenset({Category.UPDATES, Category.FORUMS})
"""Mail that may or may not bear on the owner's own dealings, so it needs a check."""


def category(envelope: Envelope) -> Category:
    """The message's Gmail category, by name; Primary when it has none or an unknown one."""
    for label in envelope.labels:
        name = " ".join(label.split()).lower()
        if name.startswith(_LABEL_PREFIX):
            found = _BY_NAME.get(name.removeprefix(_LABEL_PREFIX))
            if found is not None and found is not Category.PRIMARY:
                return found
    return Category.PRIMARY


def versioned_item(envelope: Envelope) -> tuple[Kind, str] | None:
    """What `envelope` is a version of, or None for an episode that has no versions: a daily
    note is a version of the note at its vault path, and a check-off of the owner's mark on
    its item. Both carry it as their `native_id`."""
    if envelope.kind in (Kind.NOTE, Kind.CHECK_OFF):
        return envelope.kind, envelope.native_id
    return None


def latest_versions(envelopes: Sequence[Envelope]) -> list[Envelope]:
    """`envelopes` without the versions a later version of the same item supersedes: a daily
    note's, and a check-off's.

    An item's versions are ordered by when each was captured, which the capture header records
    (ADR-0002), then by episode id.
    """
    latest: dict[tuple[Kind, str], Envelope] = {}
    for envelope in envelopes:
        item = versioned_item(envelope)
        if item is None:
            continue
        known = latest.get(item)
        if known is None or version_order(envelope) > version_order(known):
            latest[item] = envelope
    return [e for e in envelopes if (item := versioned_item(e)) is None or latest[item] is e]


def version_order(envelope: Envelope) -> tuple[datetime, str]:
    """Where `envelope` comes among the versions of its item: later is greater."""
    return (envelope.captured_at, envelope.episode_id)
