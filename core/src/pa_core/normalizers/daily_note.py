"""Daily note normalizer: one captured Obsidian daily note (`.md`) to an envelope."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time, timedelta, tzinfo
from pathlib import PurePosixPath

from pa_core.envelope import Envelope, Kind, Participant, Role, Source, TimeSpan, episode_id
from pa_core.errors import MalformedPayloadError
from pa_core.l0 import raw_ref
from pa_core.normalizers.capture_header import split_capture_header
from pa_core.owner import Owner

EXTENSION = ".md"


def normalize_daily_note(
    raw: bytes, *, captured_at: datetime, owner: Owner, time_zone: tzinfo
) -> Envelope:
    """The note's envelope. Its `captured_at` is the capture header's `Captured-At`, not the
    `captured_at` given, because ingest may land a day's versions out of order (ADR-0002).

    Its `occurred_at` is the day it is named for in `time_zone`, the owner's: the owner writes
    a note on their own calendar day, and neither the note nor the vault records a time zone."""
    path, captured_at, note = _split_capture(raw)
    day = _day(path)
    # A midnight to the next, so the span is 23 or 25 hours on a day the clocks change.
    start = datetime.combine(day, time(), tzinfo=time_zone)
    end = datetime.combine(day + timedelta(days=1), time(), tzinfo=time_zone)
    # Each distinct text of a note is its own version, so a correction is a new episode.
    eid = episode_id(Source.OBSIDIAN, path, hashlib.sha256(note).hexdigest())
    return Envelope.seal(
        episode_id=eid,
        source=Source.OBSIDIAN,
        kind=Kind.NOTE,
        native_id=path,
        occurred_at=TimeSpan(start=start, end=end),
        captured_at=captured_at,
        participants=[Participant(identifier=owner.identifier, name=owner.name, role=Role.AUTHOR)],
        thread_ref=path,
        body=_text(note).replace("\r\n", "\n").strip(),
        raw_ref=raw_ref(Source.OBSIDIAN, start, eid, EXTENSION),
    )


def _split_capture(raw: bytes) -> tuple[str, datetime, bytes]:
    """The note's vault path and capture time from its capture header, and the note's own
    bytes after it. The header records what the file alone does not say: its vault path, and
    when it was captured, which orders a day's versions."""
    header, note = split_capture_header(raw, what="daily note", required=("Vault-Path",))
    return header.require("Vault-Path"), header.captured_at, note


# Daily notes are named for their day, which may sit among other words (`2026-10-05 Monday`).
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _day(path: str) -> date:
    found = _ISO_DATE.search(PurePosixPath(path).stem)
    try:
        if found is None:
            raise ValueError
        return date.fromisoformat(found[0])
    except ValueError:
        raise MalformedPayloadError("daily note has no date in its name") from None


def _text(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise MalformedPayloadError(f"daily note is not UTF-8 ({error})") from None
