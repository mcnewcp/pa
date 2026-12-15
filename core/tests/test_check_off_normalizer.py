import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from pa_core.action_items import CheckOff, LoopReference, Mark
from pa_core.envelope import Kind, Participant, Role, Source
from pa_core.errors import MalformedPayloadError
from pa_core.librarian.wiki import WikiLoop, parse_loop
from pa_core.normalizers.check_off import encode_check_off, normalize_check_off, read_check_off
from pa_core.owner import Owner

FIXTURES = Path(__file__).parent / "fixtures" / "check_offs"
INGESTED_AT = datetime(2026, 12, 9, 4, 0, tzinfo=UTC)
CHECK_OFF = (FIXTURES / "check_off.checkoff").read_bytes()
OWNER = Owner(
    name="Argus McNevans",
    email_addresses=("argus@example.com", "argus.mcnevans@example.org"),
    other_names=("Gus",),
)


def normalize(raw: bytes = CHECK_OFF):
    return normalize_check_off(raw, captured_at=INGESTED_AT, owner=OWNER)


def test_a_check_off_is_a_check_off_from_the_action_items_page_authored_by_the_owner():
    envelope = normalize()

    assert envelope.source == Source.ACTION_ITEMS
    assert envelope.kind == Kind.CHECK_OFF
    assert envelope.participants == [
        Participant(identifier="argus@example.com", name="Argus McNevans", role=Role.AUTHOR)
    ]


REFERENCE = LoopReference(
    page="organizations/summit-roofing.md",
    owed_by="me",
    owed_to="summit-roofing",
    episodes=("gmail_1a2b3c4d5e6f7a8b", "obsidian_0510599eb323eee0"),
    what_digest="5d0c1f6f3a2b4c7e",
)


def test_the_item_is_the_native_id_and_the_thread():
    envelope = normalize()

    assert envelope.native_id == REFERENCE.id
    assert envelope.thread_ref == REFERENCE.id


def test_the_item_with_the_capture_time_and_the_mark_makes_the_id():
    envelope = normalize()

    # Pinned: an id must come out the same from the same raw payload for as long as L0 holds it.
    assert envelope.episode_id == "action_items_eeed87a91c611c3f"
    assert envelope.raw_ref == "raw/action_items/2026-12/action_items_eeed87a91c611c3f.checkoff"


def test_it_occurred_and_was_captured_when_the_capture_header_says_the_collector_read_it():
    envelope = normalize()

    assert envelope.occurred_at.model_dump(mode="json") == {
        "start": "2026-12-08T15:15:00Z",
        "end": None,
    }
    assert envelope.captured_at == datetime(2026, 12, 8, 15, 15, tzinfo=UTC)


def test_the_body_states_the_reference_and_the_note_in_fixed_words():
    envelope = normalize()

    assert envelope.body == (
        "The owner's check-off of an item on the action items page.\n"
        "\n"
        "Ticked: yes, the owner marked it done\n"
        "Loop's page: organizations/summit-roofing.md\n"
        "Owed by: me\n"
        "Owed to: summit-roofing\n"
        "Opened by: gmail_1a2b3c4d5e6f7a8b, obsidian_0510599eb323eee0\n"
        "Digest of the loop's text: 5d0c1f6f3a2b4c7e\n"
        "\n"
        "The owner's note:\n"
        "paid by check, they'll send a receipt"
    )


def check_off(captured: str = "2026-12-08T09:15:00-06:00", **changes: Any) -> bytes:
    """The fixture's payload with `changes` to its fields; a field changed to None is left
    out."""
    _, _, body = CHECK_OFF.partition(b"\n\n")
    fields = {**json.loads(body), **changes}
    kept = {name: value for name, value in fields.items() if value is not None}
    return b"Captured-At: " + captured.encode() + b"\n\n" + json.dumps(kept).encode()


def test_a_ticked_item_with_no_note_is_an_episode_that_says_the_owner_left_none():
    envelope = normalize(check_off(note=""))

    assert envelope.kind == Kind.CHECK_OFF
    assert "Ticked: yes, the owner marked it done\n" in envelope.body
    assert envelope.body.endswith("\n\nThe owner left no note.")


def test_a_note_on_an_item_that_is_not_ticked_is_an_episode_that_says_it_is_not_done():
    envelope = normalize(check_off(ticked=False, note="pushed to January"))

    assert envelope.kind == Kind.CHECK_OFF
    assert "Ticked: no, the owner has not marked it done\n" in envelope.body
    assert envelope.body.endswith("\n\nThe owner's note:\npushed to January")


def test_a_payload_without_a_note_is_the_same_episode_as_one_with_an_empty_note():
    without = normalize(check_off(note=None))
    empty = normalize(check_off(note=""))

    assert without.episode_id == empty.episode_id
    assert without.content_hash == empty.content_hash


def test_a_later_change_to_an_items_note_is_a_new_version_in_the_same_thread():
    first = normalize()
    later = normalize(check_off("2026-12-08T09:30:00-06:00", note="paid by card after all"))

    assert later.episode_id != first.episode_id
    assert later.thread_ref == first.thread_ref
    assert later.captured_at > first.captured_at


def test_a_mark_made_again_after_it_was_undone_is_a_version_of_its_own():
    ticked = normalize(check_off("2026-12-08T09:15:00-06:00", note=""))
    unticked = normalize(check_off("2026-12-08T09:30:00-06:00", note="", ticked=False))
    ticked_again = normalize(check_off("2026-12-08T09:45:00-06:00", note=""))

    assert len({ticked.episode_id, unticked.episode_id, ticked_again.episode_id}) == 3
    assert ticked_again.captured_at > unticked.captured_at > ticked.captured_at


def test_the_same_capture_written_another_way_is_the_same_episode_with_the_same_content():
    first = normalize()
    # The same moment at another offset, the JSON on one line, and the note's line ending.
    second = normalize(
        check_off("2026-12-08T15:15:00+00:00", note="paid by check, they'll send a receipt\r\n")
    )

    assert second.episode_id == first.episode_id
    assert second.content_hash == first.content_hash
    assert second.body == first.body


def test_a_check_off_of_another_loop_is_in_another_thread():
    reference = {**REFERENCE.to_json(), "owed_to": "jordan-reyes"}

    other = normalize(check_off(reference=reference))

    assert other.thread_ref == LoopReference.from_json(reference).id
    assert other.thread_ref != normalize().thread_ref


# What a real payload could hold where it's broken, none of which a reason may repeat.
ITEM_TEXT = "Pay the Quackenbush deposit"
SALT = ("Quackenbush", "deposit", "marmalade", "2026")


def with_reference(**changes: Any) -> bytes:
    """The fixture's payload with `changes` to its reference's fields; a field changed to None
    is left out."""
    fields = {**REFERENCE.to_json(), **changes}
    return check_off(reference={n: value for n, value in fields.items() if value is not None})


JSON = CHECK_OFF.partition(b"\n\n")[2]

MALFORMED = {
    "no-header": (JSON, "no capture header"),
    "no-capture-time": (b"Captured-By: marmalade\n\n" + JSON, "no Captured-At"),
    "capture-time-without-offset": (
        check_off("2026-12-08T09:15:00"),
        "not a time with a UTC offset",
    ),
    "capture-time-unreadable": (
        check_off("after the marmalade"),
        "not a time with a UTC offset",
    ),
    "not-json": (b"Captured-At: 2026-12-08T09:15:00-06:00\n\n- [x] " + ITEM_TEXT.encode(), "JSON"),
    "not-an-object": (
        b"Captured-At: 2026-12-08T09:15:00-06:00\n\n" + json.dumps([ITEM_TEXT]).encode(),
        "not a JSON object",
    ),
    "not-utf8": (CHECK_OFF.replace(b"they'll", "th\xe9y'll".encode("latin-1")), "JSON"),
    "no-reference": (check_off(reference=None), "missing field 'reference'"),
    "no-tick": (check_off(ticked=None), "missing field 'ticked'"),
    "tick-in-words": (check_off(ticked="marmalade"), "'ticked' is not true or false"),
    "note-not-text": (check_off(note=["marmalade"]), "'note' is not text"),
    "the-items-text": (check_off(what=ITEM_TEXT), "1 unknown field"),
    "the-items-text-by-another-name": (check_off(marmalade=ITEM_TEXT), "1 unknown field"),
    "the-items-text-in-the-reference": (
        with_reference(what=ITEM_TEXT),
        "1 unknown field in 'reference'",
    ),
    "the-items-text-for-its-digest": (
        with_reference(text=ITEM_TEXT),
        "'reference.text' is not a digest",
    ),
    "a-short-digest": (with_reference(text="deadbeef"), "'reference.text' is not a digest"),
    "no-digest": (with_reference(text=None), "missing field 'reference.text'"),
    "a-page-outside-the-wiki": (
        with_reference(page="../marmalade/deposit.md"),
        "'reference.page' is not a file of the wiki",
    ),
    "a-page-in-words": (
        with_reference(page=ITEM_TEXT),
        "'reference.page' is not a file of the wiki",
    ),
    "a-party-by-name": (
        with_reference(owed_by="Zeb Quackenbush"),
        "'reference.owed_by' is not `me` or a slug",
    ),
    "a-party-linked": (
        with_reference(owed_to="[[marmalade]]"),
        "'reference.owed_to' is not `me` or a slug",
    ),
    "no-episodes": (with_reference(episodes=[]), "'reference.episodes' names no episode"),
    "episodes-in-words": (
        with_reference(episodes=["gmail_1a2b3c4d5e6f7a8b", ITEM_TEXT]),
        "'reference.episodes' holds what is not an episode id",
    ),
    "episodes-not-a-list": (
        with_reference(episodes="marmalade"),
        "'reference.episodes' is not a list",
    ),
}


@pytest.mark.parametrize("case", MALFORMED)
def test_a_payload_that_is_not_a_check_off_is_malformed_for_a_reason_that_holds_no_content(
    case: str,
):
    raw, reason = MALFORMED[case]

    with pytest.raises(MalformedPayloadError) as raised:
        normalize(raw)

    assert reason in str(raised.value)
    assert [salt for salt in SALT if salt.lower() in str(raised.value).lower()] == []


def loop_of_the_wiki() -> WikiLoop:
    line = (
        "- [ ] me → [[summit-roofing]]: pay the deposit · promised 2026-11-30 · due 2026-12-03 "
        "[ep:gmail_1a2b3c4d5e6f7a8b]"
    )
    loop = parse_loop(line)
    assert loop is not None
    return WikiLoop("topics/roof-repair.md", loop)


READ_AT = datetime(2026, 12, 8, 9, 15, tzinfo=ZoneInfo("America/Chicago"))


def test_a_check_off_of_a_loop_of_the_wiki_is_written_as_a_payload_that_reads_back():
    reference = LoopReference.of(loop_of_the_wiki())
    written = CheckOff(reference, Mark(ticked=True, note="paid by check\nthey'll send a receipt"))

    raw = encode_check_off(written, captured_at=READ_AT)

    assert read_check_off(raw) == written
    envelope = normalize(raw)
    assert envelope.thread_ref == reference.id
    assert envelope.captured_at == READ_AT
    assert envelope.body.endswith("\n\nThe owner's note:\npaid by check\nthey'll send a receipt")


def test_the_written_payload_holds_the_note_and_none_of_the_items_text():
    reference = LoopReference.of(loop_of_the_wiki())

    raw = encode_check_off(CheckOff(reference, Mark(ticked=True, note="paid")), captured_at=READ_AT)

    header, _, body = raw.partition(b"\n\n")
    assert header == b"Captured-At: 2026-12-08T09:15:00-06:00"
    assert json.loads(body) == {
        "reference": {
            "page": "topics/roof-repair.md",
            "owed_by": "me",
            "owed_to": "summit-roofing",
            "episodes": ["gmail_1a2b3c4d5e6f7a8b"],
            "text": reference.what_digest,
        },
        "ticked": True,
        "note": "paid",
    }
    assert b"deposit" not in raw


@pytest.mark.parametrize(
    ("check_off", "captured_at", "reason"),
    [
        (CheckOff(REFERENCE, Mark(ticked=True)), datetime(2026, 12, 8, 9, 15), "UTC offset"),
        (
            CheckOff(replace(REFERENCE, what_digest=ITEM_TEXT), Mark(ticked=True)),
            READ_AT,
            "'reference.text' is not a digest",
        ),
    ],
    ids=["a-time-without-an-offset", "the-items-text-for-its-digest"],
)
def test_a_check_off_that_ingest_would_quarantine_is_never_written(
    check_off: CheckOff, captured_at: datetime, reason: str
):
    with pytest.raises(MalformedPayloadError, match=reason):
        encode_check_off(check_off, captured_at=captured_at)
