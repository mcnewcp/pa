"""L0's metadata: what the host reads from the episodes' envelopes, and never from a model.

`L0Metadata` is every episode's id, its participants' addresses, and whose doing it is. Lint
checks the wiki's citations and identifiers against it, and engagement (`engagement.py`) is
read from it: an episode is someone's own doing when they sent, wrote, organized, or attend
it (`engagers`).

It also counts the unticked checkboxes of each daily note's latest version (`DailyNote`), for
the candidate that catches a task the librarian missed (`candidates.py`). The count is all
that leaves a note here: none of its text does.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from pa_core.envelope import Envelope, Kind, Role
from pa_core.librarian.identity import arrived_by_mail
from pa_core.owner import Owner
from pa_core.selection import version_order

ENGAGING_ROLES = frozenset({Role.SENDER, Role.AUTHOR, Role.ORGANIZER, Role.ATTENDEE})
"""The parts in an episode that make it someone's own doing."""


def engagers(envelope: Envelope) -> frozenset[str]:
    """The addresses, in lowercase, that `envelope` is the doing of: its sender, author,
    organizers, and attendees.

    L0 is the owner's own mailbox, so the only sender it can vouch for is its own: mail that
    arrived from outside has no sender here, whatever its From line claims.
    """
    return frozenset(
        participant.identifier.strip().lower()
        for participant in envelope.participants
        if participant.role in ENGAGING_ROLES
        and not (participant.role is Role.SENDER and arrived_by_mail(envelope))
    )


@dataclass(frozen=True)
class DailyNote:
    """A daily note as L0 holds it: its versions, and how many checkboxes the latest of them
    leaves unticked."""

    day: date
    """The day it is named for."""
    versions: tuple[str, ...]
    """The episode of each of its versions, by capture time: the latest is last (ADR-0002)."""
    unticked: int
    """How many unticked checkboxes its latest version holds (`unticked_checkboxes`)."""

    @property
    def latest(self) -> str:
        """The episode of its latest version: what the owner last wrote."""
        return self.versions[-1]


_FENCE = re.compile(r"\s*(?:>\s*)*(```|~~~)")
_UNTICKED = re.compile(r"\s*(?:>\s*)*(?:[-*+]|\d+[.)])\s+\[ \]\s+\S")
"""A list item, bulleted or numbered, indented or quoted, that opens with an empty box and has
text after it."""


def unticked_checkboxes(text: str) -> int:
    """How many unticked checkboxes the Markdown `text` holds: the list items that open with
    `[ ]` and say something. A ticked box (`[x]`, or any other mark in it) isn't one, and
    neither is a line of a fenced code block."""
    count, fenced = 0, None
    for line in text.splitlines():
        fence = _FENCE.match(line)
        if fence is not None and fenced in (None, fence[1]):
            fenced = None if fenced else fence[1]
        elif fenced is None and _UNTICKED.match(line):
            count += 1
    return count


@dataclass(frozen=True)
class L0Metadata:
    """What the host checks the wiki's evidence and identifiers against: L0's episodes and
    the addresses of their participants, every episode included, even those never offered."""

    episode_ids: frozenset[str]
    addresses: frozenset[str]
    """Every participant's address, in lowercase."""
    engagers: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """For each episode that is someone's own doing, the addresses it's the doing of, in
    lowercase (`engagers`): what engagement is read from."""
    exchanges: frozenset[str] = frozenset()
    """The episodes that are chat exchanges with the assistant."""
    participants: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """For each episode that lists anyone, every participant's address, in lowercase, in
    whatever part: who the episode is to, from, or with, as its source says."""
    notes: frozenset[str] = frozenset()
    """The episodes that are notes."""
    daily_notes: tuple[DailyNote, ...] = ()
    """Every daily note, by day: each with its versions and its latest version's unticked
    checkboxes."""
    check_offs: frozenset[str] = frozenset()
    """The episodes that are check-offs: the owner's marks on the action items page."""

    @classmethod
    def of(cls, envelopes: Iterable[Envelope]) -> L0Metadata:
        ids: set[str] = set()
        addresses: set[str] = set()
        doers: dict[str, frozenset[str]] = {}
        exchanges: set[str] = set()
        participants: dict[str, frozenset[str]] = {}
        notes: set[str] = set()
        versions: dict[str, list[Envelope]] = defaultdict(list)
        check_offs: set[str] = set()
        for envelope in envelopes:
            ids.add(envelope.episode_id)
            listed = frozenset(
                p.identifier.strip().lower() for p in envelope.participants if "@" in p.identifier
            )
            addresses.update(listed)
            if listed:
                participants[envelope.episode_id] = listed
            if who := engagers(envelope):
                doers[envelope.episode_id] = who
            if envelope.kind is Kind.CHAT:
                exchanges.add(envelope.episode_id)
            if envelope.kind is Kind.NOTE:
                notes.add(envelope.episode_id)
                versions[envelope.native_id].append(envelope)
            if envelope.kind is Kind.CHECK_OFF:
                check_offs.add(envelope.episode_id)
        return cls(
            episode_ids=frozenset(ids),
            addresses=frozenset(addresses),
            engagers=doers,
            exchanges=frozenset(exchanges),
            participants=participants,
            notes=frozenset(notes),
            daily_notes=tuple(
                sorted(
                    map(_daily_note, versions.values()), key=lambda note: (note.day, note.latest)
                )
            ),
            check_offs=frozenset(check_offs),
        )

    def owner_episodes(self, owner: Owner) -> frozenset[str]:
        """The episodes that are `owner`'s own doing: those the owner sent, wrote, organized,
        or attends."""
        return frozenset(
            episode for episode, who in self.engagers.items() if not who.isdisjoint(owner.addresses)
        )

    def owner_exchanges(self, owner: Owner) -> frozenset[str]:
        """The chat exchanges `owner` took part in: where the owner's own word is."""
        return self.exchanges & self.owner_episodes(owner)

    def owners_own_word(self, owner: Owner) -> frozenset[str]:
        """The episodes that are `owner`'s own account of things: the notes the owner wrote,
        the chat exchanges the owner took part in, and the owner's check-offs on the action
        items page. Not the owner's mail or calendar, which say what the owner sent and
        booked, never what someone else did."""
        return (self.notes | self.exchanges | self.check_offs) & self.owner_episodes(owner)

    @property
    def domains(self) -> frozenset[str]:
        """The mail domain of every address, as seen (subdomains included)."""
        return frozenset(a.rpartition("@")[2] for a in self.addresses)


def _daily_note(versions: list[Envelope]) -> DailyNote:
    """The daily note whose `versions` these are, in any order: one vault path's episodes."""
    ordered = sorted(versions, key=version_order)
    latest = ordered[-1]
    return DailyNote(
        # A note spans its own day from midnight, whatever time zone it was ingested for.
        day=latest.occurred_at.start.date(),
        versions=tuple(version.episode_id for version in ordered),
        unticked=unticked_checkboxes(latest.body),
    )
