"""Check-off normalizer: one captured check-off (`.checkoff`) to an envelope.

A check-off is the owner's mark on one item of the action items page: its box, ticked or not,
and the note indented under it (spec #183). Its raw payload is a JSON object behind a capture
header whose `Captured-At` says when the collector read the mark, as ADR-0002's does for a note:

    Captured-At: 2026-12-08T09:15:00-06:00

    {"reference": {...}, "ticked": true, "note": "paid by check"}

- **The reference** names the loop as the action items page does (`LoopReference`): its page,
  its parties, the episodes that opened it, and a digest of its text.
- **The item's text is never in it.** A loop's text may derive from mail, and everything in a
  check-off is the owner's word. So the payload is held to its schema exactly: a field it
  doesn't define, or a reference that holds anything but a wiki path, slugs, episode ids and a
  digest, is malformed. The note is the only prose, and the owner wrote it.
- **The envelope.** The owner is the author. The thread is the item (the reference's id). It
  occurred when the collector read the mark. The body states the reference and the note in
  the words this module writes, and holds nothing else.
- **Versions.** Each capture of an item is a version of it, ordered by capture time, and
  episode selection reads the latest (`pa_core.selection`). Unlike a note's, a check-off's
  capture time is part of its episode id: a mark made, undone and made again is three
  versions, where versions told apart by content alone would make the third the first again
  and leave the undone one the latest. The collector writes a payload only when an item's
  mark changes, so the time is when it first read that version.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pa_core.action_items import CheckOff, LoopReference
from pa_core.envelope import Envelope, Kind, Participant, Role, Source, TimeSpan, episode_id
from pa_core.errors import MalformedPayloadError
from pa_core.l0 import raw_ref
from pa_core.librarian.wiki import OWNER, SLUG
from pa_core.normalizers.capture_header import encode_capture_header, split_capture_header
from pa_core.owner import Owner

EXTENSION = ".checkoff"

_WHAT = "check-off"
_PAGE = re.compile(rf"(?:{SLUG.pattern}/)*{SLUG.pattern}\.md")
"""A file's path in the wiki, such as `topics/pergola-build.md`."""
_EPISODE = re.compile(r"[A-Za-z0-9_-]+")
"""An episode id, as a citation holds it."""
_DIGEST = re.compile(r"[0-9a-f]{16}")
"""The digest of a loop's text, as `LoopReference.of` makes it."""


def normalize_check_off(raw: bytes, *, captured_at: datetime, owner: Owner) -> Envelope:
    """The check-off's envelope. Its `captured_at` is the capture header's `Captured-At`, not
    the `captured_at` given, and it occurred then too: when the collector read the mark."""
    captured_at, check_off = _parse(raw)
    item = check_off.reference.id
    mark = json.dumps([check_off.ticked, check_off.note], ensure_ascii=False)
    version = f"{captured_at.isoformat()}\n{hashlib.sha256(mark.encode()).hexdigest()}"
    eid = episode_id(Source.ACTION_ITEMS, item, version)
    return Envelope.seal(
        episode_id=eid,
        source=Source.ACTION_ITEMS,
        kind=Kind.CHECK_OFF,
        native_id=item,
        occurred_at=TimeSpan(start=captured_at),
        captured_at=captured_at,
        participants=[Participant(identifier=owner.identifier, name=owner.name, role=Role.AUTHOR)],
        thread_ref=item,
        body=_body(check_off),
        raw_ref=raw_ref(Source.ACTION_ITEMS, captured_at, eid, EXTENSION),
    )


def encode_check_off(check_off: CheckOff, *, captured_at: datetime) -> bytes:
    """One check-off as its raw payload, read by the collector at `captured_at`, held to the
    schema ingest holds it to.

    Raises MalformedPayloadError when it doesn't match the schema (a time with no UTC offset, a
    reference that holds more than a reference may), so a payload that would be quarantined is
    never written.
    """
    document = {
        "reference": check_off.reference.to_json(),
        "ticked": check_off.ticked,
        "note": check_off.note,
    }
    header = encode_capture_header({"Captured-At": captured_at.isoformat()})
    raw = header + (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()
    _parse(raw)
    return raw


def read_check_off(raw: bytes) -> CheckOff:
    """The check-off a raw payload holds: its loop's reference, whether the item is ticked, and
    the owner's note.

    Read from the payload, not the envelope's body, where the note could hold a line that
    reads like part of the reference.
    """
    _, check_off = _parse(raw)
    return check_off


def _body(check_off: CheckOff) -> str:
    """What the check-off says, in this module's own words around the reference and the note.
    The note comes last, so nothing in it reads as part of the reference."""
    reference = check_off.reference
    ticked = "yes, the owner marked it done" if check_off.ticked else _NOT_TICKED
    note = ["The owner's note:", check_off.note] if check_off.note else ["The owner left no note."]
    lines = [
        "The owner's check-off of an item on the action items page.",
        "",
        f"Ticked: {ticked}",
        f"Loop's page: {reference.page}",
        f"Owed by: {reference.owed_by}",
        f"Owed to: {reference.owed_to}",
        f"Opened by: {', '.join(reference.episodes)}",
        f"Digest of the loop's text: {reference.text}",
        "",
        *note,
    ]
    return "\n".join(lines)


_NOT_TICKED = "no, the owner has not marked it done"


def _parse(raw: bytes) -> tuple[datetime, CheckOff]:
    """When the collector read the mark, and the check-off the payload holds.

    Raises MalformedPayloadError for a payload that isn't one. The message names the fields
    the schema defines and never repeats a value, or a name the schema doesn't define (#82).
    """
    header, body = split_capture_header(raw, what=_WHAT, required=())
    try:
        document = json.loads(body)
    except ValueError:  # not JSON, or not UTF-8
        raise MalformedPayloadError(f"{_WHAT} is not JSON after its capture header") from None
    if not isinstance(document, dict):
        raise MalformedPayloadError(f"{_WHAT} is not a JSON object after its capture header")
    problems: list[str] = []
    check_off = _check_off(document, problems)
    if check_off is None:
        raise MalformedPayloadError(
            f"{_WHAT} payload does not match its schema: {'; '.join(problems)}"
        )
    return header.captured_at, check_off


def _check_off(document: dict[str, Any], problems: list[str]) -> CheckOff | None:
    """The check-off `document` holds, or None with what's wrong with it added to `problems`."""
    _require(document, ("reference", "ticked"), ("note",), "", problems)
    ticked, note = document.get("ticked"), document.get("note", "")
    if "ticked" in document and not isinstance(ticked, bool):
        problems.append("'ticked' is not true or false")
    if not isinstance(note, str):
        problems.append("'note' is not text")
    reference = _reference(document["reference"], problems) if "reference" in document else None
    if problems or reference is None or not isinstance(ticked, bool) or not isinstance(note, str):
        return None
    return CheckOff(reference, ticked, note.replace("\r\n", "\n").strip())


def _reference(value: object, problems: list[str]) -> LoopReference | None:
    if not isinstance(value, dict):
        problems.append("'reference' is not an object")
        return None
    names = ("page", "owed_by", "owed_to", "episodes", "text")
    _require(value, names, (), "reference", problems)
    page, owed_by, owed_to = value.get("page"), value.get("owed_by"), value.get("owed_to")
    episodes, text = value.get("episodes"), value.get("text")
    if "page" in value and not _matches(_PAGE, page):
        problems.append("'reference.page' is not a file of the wiki")
    for name, party in (("owed_by", owed_by), ("owed_to", owed_to)):
        if name in value and not _matches(SLUG, party):
            problems.append(f"'reference.{name}' is not `{OWNER}` or a slug")
    if "episodes" in value:
        if not isinstance(episodes, list):
            problems.append("'reference.episodes' is not a list")
        elif not episodes:
            problems.append("'reference.episodes' names no episode")
        elif not all(_matches(_EPISODE, episode) for episode in episodes):
            problems.append("'reference.episodes' holds what is not an episode id")
    if "text" in value and not _matches(_DIGEST, text):
        problems.append("'reference.text' is not a digest of the loop's text")
    if problems:
        return None
    return LoopReference.from_json(value)


def _require(
    fields: dict[str, Any],
    required: Sequence[str],
    optional: Sequence[str],
    where: str,
    problems: list[str],
) -> None:
    """Add to `problems` each of the `required` fields that `fields` lacks, and how many it
    holds that are neither `required` nor `optional`: a count, since such a name is content."""
    prefix = f"{where}." if where else ""
    problems += [f"missing field '{prefix}{name}'" for name in required if name not in fields]
    unknown = len(set(fields) - {*required, *optional})
    if unknown:
        inside = f" in '{where}'" if where else ""
        problems.append(f"{unknown} unknown {'field' if unknown == 1 else 'fields'}{inside}")


def _matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None
