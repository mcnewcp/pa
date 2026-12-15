"""Check-offs from the inbox to L0 and on to the librarian's batch (#198): whole commands over a
temporary data root.

A check-off is the owner's mark on one item of the action items page. Its payload is what the
check-off collector will write (#199): the loop's reference, whether the item is ticked, and the
owner's note, behind a capture header. Everything here is fictional.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from pa_core.action_items import LoopReference
from pa_home.cli import main

REFERENCE = LoopReference(
    page="organizations/summit-roofing.md",
    owed_by="me",
    owed_to="summit-roofing",
    episodes=("gmail_1a2b3c4d5e6f7a8b",),
    what_digest="5d0c1f6f3a2b4c7e",
)
"""The loop the owner checks off, as the action items page names it."""
READ_AT = "2026-12-08T09:15:00-06:00"
"""When the collector read the mark."""


def check_off(
    captured: str = READ_AT,
    *,
    ticked: bool = True,
    note: str = "paid by check, they'll send a receipt",
    reference: LoopReference = REFERENCE,
    **more: Any,
) -> bytes:
    payload = {"reference": reference.to_json(), "ticked": ticked, "note": note, **more}
    return f"Captured-At: {captured}\n\n{json.dumps(payload, indent=2)}\n".encode()


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "pa-data"
    monkeypatch.setenv("PA_DATA_DIR", str(root))
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_TIME_ZONE", "America/Chicago")
    return root


def drop_in_inbox(data_root: Path, name: str, payload: bytes) -> None:
    """Write `payload` at `name`, a path within the inbox such as `action_items/item.checkoff`."""
    target = data_root / "inbox" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)


def envelopes(data_root: Path) -> list[dict[str, Any]]:
    """Every stored envelope, by capture time."""
    files = (data_root / "l0" / "episodes").glob("*/*/*.json")
    return sorted((json.loads(path.read_bytes()) for path in files), key=lambda e: e["captured_at"])


def test_a_check_off_ingests_as_the_owners_episode_in_its_items_thread(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    drop_in_inbox(data_root, "action_items/deposit.checkoff", check_off())

    assert main(["ingest"]) == 0

    [episode] = envelopes(data_root)
    assert (episode["source"], episode["kind"]) == ("action_items", "check_off")
    assert episode["participants"] == [
        {"identifier": "argus@example.com", "name": "Argus McNevans", "role": "author"}
    ]
    assert episode["thread_ref"] == REFERENCE.id
    assert episode["occurred_at"] == {"start": "2026-12-08T15:15:00Z", "end": None}
    assert episode["captured_at"] == "2026-12-08T15:15:00Z"
    assert episode["body"] == (
        "The owner's check-off of an item on the action items page.\n"
        "\n"
        "Ticked: yes, the owner marked it done\n"
        "Loop's page: organizations/summit-roofing.md\n"
        "Owed by: me\n"
        "Owed to: summit-roofing\n"
        "Opened by: gmail_1a2b3c4d5e6f7a8b\n"
        "Digest of the loop's text: 5d0c1f6f3a2b4c7e\n"
        "\n"
        "The owner's note:\n"
        "paid by check, they'll send a receipt"
    )
    assert episode["raw_ref"].startswith("raw/action_items/2026-12/action_items_")
    assert (data_root / "l0" / episode["raw_ref"]).read_bytes() == check_off()
    assert not (data_root / "inbox" / "action_items" / "deposit.checkoff").exists()
    assert capsys.readouterr().out == "ingested 1, unchanged 0, quarantined 0\n"


def test_a_tick_with_no_note_and_a_note_with_no_tick_are_both_episodes(data_root: Path):
    other = LoopReference("people/jordan-reyes.md", "me", "jordan-reyes", ("gmail_2b",), "0" * 16)
    drop_in_inbox(data_root, "action_items/deposit.checkoff", check_off(note=""))
    drop_in_inbox(
        data_root,
        "action_items/gate-code.checkoff",
        check_off(
            "2026-12-08T09:30:00-06:00", ticked=False, note="pushed to January", reference=other
        ),
    )

    assert main(["ingest"]) == 0

    tick, note = envelopes(data_root)
    assert tick["thread_ref"] == REFERENCE.id
    assert "Ticked: yes, the owner marked it done\n" in tick["body"]
    assert tick["body"].endswith("\n\nThe owner left no note.")
    assert note["thread_ref"] == other.id
    assert "Ticked: no, the owner has not marked it done\n" in note["body"]
    assert note["body"].endswith("\n\nThe owner's note:\npushed to January")
    assert quarantined(data_root) == []


def test_two_versions_of_an_item_are_two_episodes_in_its_thread_by_the_headers_capture_time(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    ticked = check_off("2026-12-08T09:15:00-06:00", note="")
    noted = check_off("2026-12-08T09:30:00-06:00", note="paid by check")
    # Ingest takes the inbox in name order, so the later version lands first.
    drop_in_inbox(data_root, "action_items/a-later.checkoff", noted)
    drop_in_inbox(data_root, "action_items/b-earlier.checkoff", ticked)

    assert main(["ingest"]) == 0

    first, second = envelopes(data_root)
    assert first["episode_id"] != second["episode_id"]
    assert first["thread_ref"] == second["thread_ref"] == REFERENCE.id
    assert (first["captured_at"], second["captured_at"]) == (
        "2026-12-08T15:15:00Z",
        "2026-12-08T15:30:00Z",
    )
    assert (data_root / "l0" / first["raw_ref"]).read_bytes() == ticked
    assert (data_root / "l0" / second["raw_ref"]).read_bytes() == noted
    assert quarantined(data_root) == []
    assert capsys.readouterr().out == "ingested 2, unchanged 0, quarantined 0\n"


def snapshot(directory: Path) -> dict[Path, bytes]:
    files = (path for path in directory.rglob("*") if path.is_file())
    return {path.relative_to(directory): path.read_bytes() for path in files}


def test_reingesting_the_same_check_off_is_a_no_op(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    drop_in_inbox(data_root, "action_items/deposit.checkoff", check_off())
    main(["ingest"])
    before = snapshot(data_root / "l0")
    capsys.readouterr()

    drop_in_inbox(data_root, "action_items/deposit.checkoff", check_off())
    assert main(["ingest"]) == 0

    assert snapshot(data_root / "l0") == before
    assert capsys.readouterr().out == "ingested 0, unchanged 1, quarantined 0\n"


@dataclass
class Quarantined:
    raw: bytes
    record: dict[str, Any]


def quarantined(data_root: Path) -> list[Quarantined]:
    """Each quarantined item: its raw bytes and its record, which sits beside it as `.json`."""
    quarantine = data_root / "l0" / "quarantine"
    if not quarantine.exists():
        return []
    files = sorted(quarantine.iterdir())
    return [
        Quarantined(
            raw=record_file.with_suffix("").read_bytes(),
            record=json.loads(record_file.read_bytes()),
        )
        for record_file in files
        if record_file.suffix == ".json" and record_file.with_suffix("") in files
    ]


# What a real payload could hold where it's broken, none of which a reason may repeat.
ITEM_TEXT = "Pay the Quackenbush deposit"
NOTE = "the marmalade vault opens at the third gong"
SALT = ("Quackenbush", "deposit", "marmalade", "vault", "gong", "2026", "summit", "roofing")

MALFORMED = {
    "the-items-text": (check_off(note=NOTE, what=ITEM_TEXT), "1 unknown field"),
    "the-items-text-for-its-digest": (
        check_off(note=NOTE, reference=replace(REFERENCE, what_digest=ITEM_TEXT)),
        "'reference.text' is not a digest",
    ),
    "no-tick": (
        check_off(note=NOTE).replace(b'"ticked": true,', b""),
        "missing field 'ticked'",
    ),
    "capture-time": (check_off(f"after {ITEM_TEXT}", note=NOTE), "not a time with a UTC offset"),
    "no-header": (check_off(note=NOTE).partition(b"\n\n")[2], "no capture header"),
    "cut-short": (check_off(note=NOTE)[:-40], "is not JSON"),
}


@pytest.mark.parametrize("case", MALFORMED)
def test_a_malformed_check_off_is_quarantined_with_a_reason_that_holds_no_content(
    data_root: Path, capsys: pytest.CaptureFixture[str], case: str
):
    payload, reason = MALFORMED[case]
    drop_in_inbox(data_root, "action_items/item.checkoff", payload)
    drop_in_inbox(data_root, "action_items/other.checkoff", check_off())

    assert main(["ingest"]) == 0

    [item] = quarantined(data_root)
    assert item.raw == payload
    assert item.record["inbox_name"] == "action_items/item.checkoff"
    assert reason in item.record["reason"]
    assert [salt for salt in SALT if salt.lower() in item.record["reason"].lower()] == []
    # The rest of the inbox still lands.
    assert [episode["kind"] for episode in envelopes(data_root)] == ["check_off"]
    assert list((data_root / "inbox").rglob("*.checkoff")) == []
    assert capsys.readouterr().out == "ingested 1, unchanged 0, quarantined 1\n"


def email() -> bytes:
    return (
        b"X-Gmail-Labels: Inbox\r\n"
        b"Message-ID: <roof-0001@example.net>\r\n"
        b"Date: Mon, 30 Nov 2026 10:30:00 -0600\r\n"
        b"From: Summit Roofing <office@summit-roofing.example>\r\n"
        b"To: Argus McNevans <argus@example.com>\r\n"
        b"Subject: Deposit\r\n"
        b'Content-Type: text/plain; charset="utf-8"\r\n'
        b"\r\n"
        b"The deposit is due on Dec 3.\r\n"
    )


def daily_note() -> bytes:
    header = "Vault-Path: Daily/2026-12-07.md\nCaptured-At: 2026-12-08T01:00:00-06:00\n"
    return f"{header}\n## Roof\n\n- [x] Pay the deposit\n".encode()


def exchange() -> bytes:
    payload = {
        "session_id": "5b0f3c2e-8d41-4a7e-9c16-2f7d0a9e4b13",
        "message_id": "c4e1a7d2-3b9f-4e58-a061-7d2c9b8e1f40",
        "started_at": "2026-12-08T15:12:04.512Z",
        "ended_at": "2026-12-08T15:12:31.907Z",
        "turns": [
            {"role": "owner", "text": "I paid the roofing deposit."},
            {"role": "assistant", "text": "Noted: the deposit is paid."},
        ],
    }
    return json.dumps(payload, indent=2).encode()


@pytest.mark.parametrize(
    ("name", "payload", "reason"),
    [
        (
            "gmail/deposit.checkoff",
            check_off(),
            "inbox/gmail/ takes '.eml' payloads, not '.checkoff'",
        ),
        (
            "obsidian/deposit.checkoff",
            check_off(),
            "inbox/obsidian/ takes '.md' payloads, not '.checkoff'",
        ),
        (
            "assistant_chat/deposit.checkoff",
            check_off(),
            "inbox/assistant_chat/ takes '.json' payloads, not '.checkoff'",
        ),
        ("obsidian/deposit.md", check_off(), "daily note has no Vault-Path"),
        ("assistant_chat/deposit.json", check_off(), "assistant_chat payload does not match"),
        ("deposit.checkoff", check_off(), "inbox root"),
        (
            "action_items/deposit.eml",
            email(),
            "inbox/action_items/ takes '.checkoff' payloads, not '.eml'",
        ),
        (
            "action_items/2026-12-07.md",
            daily_note(),
            "inbox/action_items/ takes '.checkoff' payloads, not '.md'",
        ),
        (
            "action_items/exchange.json",
            exchange(),
            "inbox/action_items/ takes '.checkoff' payloads, not '.json'",
        ),
        # A mail's headers read as a capture header, one that says nothing a check-off needs.
        ("action_items/deposit.checkoff", email(), "check-off has no Captured-At"),
        ("action_items/2026-12-07.checkoff", daily_note(), "check-off is not JSON"),
        ("action_items/exchange.checkoff", exchange(), "check-off has no capture header"),
    ],
    ids=[
        "check-off-in-gmail",
        "check-off-in-obsidian",
        "check-off-in-chat",
        "check-off-named-as-a-note",
        "check-off-named-as-an-exchange",
        "check-off-at-the-root",
        "email-in-action-items",
        "note-in-action-items",
        "exchange-in-action-items",
        "email-named-as-a-check-off",
        "note-named-as-a-check-off",
        "exchange-named-as-a-check-off",
    ],
)
def test_a_check_off_lands_only_from_its_own_directory_and_nothing_else_lands_from_there(
    data_root: Path, capsys: pytest.CaptureFixture[str], name: str, payload: bytes, reason: str
):
    drop_in_inbox(data_root, name, payload)

    assert main(["ingest"]) == 0

    [item] = quarantined(data_root)
    assert item.raw == payload
    assert item.record["inbox_name"] == name
    assert reason in item.record["reason"]
    assert not (data_root / "l0" / "episodes").exists()
    assert capsys.readouterr().out == "ingested 0, unchanged 0, quarantined 1\n"


def test_renormalizing_l0_gives_the_same_envelopes(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    drop_in_inbox(data_root, "action_items/tick.checkoff", check_off(note=""))
    drop_in_inbox(data_root, "action_items/note.checkoff", check_off("2026-12-08T09:30:00-06:00"))
    drop_in_inbox(data_root, "gmail/deposit.eml", email())
    main(["ingest"])
    before = envelopes(data_root)
    raw_before = snapshot(data_root / "l0" / "raw")
    capsys.readouterr()

    assert main(["renormalize"]) == 0

    assert envelopes(data_root) == before
    assert snapshot(data_root / "l0" / "raw") == raw_before
    assert capsys.readouterr().out == "renormalized 3 episodes; catalog rebuilt\n"
    # A recapture after it is still the same episode.
    drop_in_inbox(data_root, "action_items/tick.checkoff", check_off(note=""))
    assert main(["ingest"]) == 0
    assert capsys.readouterr().out == "ingested 0, unchanged 1, quarantined 0\n"


def test_a_librarian_run_is_offered_an_items_latest_check_off_with_the_version_it_supersedes(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, stand_in_claude: Path
):
    # The stand-in `claude` (the conftest at the repository root) records what its session was
    # given: the batch's episodes, as the observation prompt lists them.
    monkeypatch.setenv("PA_LIBRARIAN_COMMAND", str(stand_in_claude))
    gate_code = LoopReference(
        "people/jordan-reyes.md", "me", "jordan-reyes", ("gmail_2b",), "0" * 16
    )
    drop_in_inbox(
        data_root, "action_items/a-noted.checkoff", check_off("2026-12-08T09:30:00-06:00")
    )
    drop_in_inbox(
        data_root, "action_items/b-ticked.checkoff", check_off("2026-12-08T09:15:00-06:00", note="")
    )
    drop_in_inbox(
        data_root,
        "action_items/c-other.checkoff",
        check_off("2026-12-08T09:20:00-06:00", reference=gate_code),
    )
    main(["ingest"])
    ticked, other, noted = envelopes(data_root)

    assert main(["librarian", "run"]) == 0

    [session] = [
        json.loads(line)
        for line in (data_root.parent / "sessions.jsonl").read_text().splitlines()
        if json.loads(line)["phase"] == "observation"
    ]
    listed = {episode["id"]: episode for episode in session["episodes"]}
    # The earlier version is not offered: the later one names it.
    assert list(listed) == [other["episode_id"], noted["episode_id"]]
    assert listed[noted["episode_id"]]["supersedes"] == [ticked["episode_id"]]
    assert "supersedes" not in listed[other["episode_id"]]
    offered = listed[noted["episode_id"]]
    assert (offered["source"], offered["kind"]) == ("action_items", "check_off")
    assert offered["day"] == "2026-12-08"
    assert offered["participants"] == [
        {"identifier": "argus@example.com", "role": "author", "name": "Argus McNevans"}
    ]
    assert json.loads(Path(offered["path"]).read_text())["body"].endswith(
        "\n\nThe owner's note:\npaid by check, they'll send a receipt"
    )
