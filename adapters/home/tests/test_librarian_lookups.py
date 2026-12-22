"""A librarian run asks a lookup: a question line on the page that lacks the answer (#217).

Whole runs over a temporary data root, through the stand-in `claude` (its script is described
in `test_librarian_run.py`). Nothing leaves the devbox here: a question line is written,
linted, and committed, and that is all. Everything here is fictional.
"""

import json
import subprocess
from pathlib import Path

import pytest

from pa_home.cli import main

HOTEL_EMAIL_ID = "gmail_9ff7394d0df8584d"
"""The id of the one mail below, which lint's citations must name."""
DAY = "2026-09-30"
"""Its day, in the owner's time zone."""
DAY_LOG = f"days/{DAY}.md"
LODGE = "orgs/north-shore-lodge.md"


def email() -> bytes:
    return (
        b"X-Gmail-Labels: Inbox\r\n"
        b"Message-ID: <wedding-0001@example.net>\r\n"
        b"Date: Wed, 30 Sep 2026 21:30:00 -0500\r\n"
        b"From: David Kim <dkim@example.net>\r\n"
        b"To: Argus McNevans <argus@example.com>\r\n"
        b"Subject: Hotel block\r\n"
        b'Content-Type: text/plain; charset="utf-8"\r\n'
        b"\r\n"
        b"The hotel block at North Shore Lodge closes on Oct 9. Check in whenever they open.\r\n"
    )


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stand_in_claude: Path) -> Path:
    root = tmp_path / "pa-data"
    monkeypatch.setenv("PA_DATA_DIR", str(root))
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_OWNER_OTHER_NAMES", "Gus")
    monkeypatch.setenv("PA_TIME_ZONE", "America/Chicago")
    monkeypatch.setenv("PA_LIBRARIAN_COMMAND", str(stand_in_claude))
    for var in (
        "PA_LIBRARIAN_MODEL",
        "PA_LIBRARIAN_EFFORT",
        "PA_LIBRARIAN_TIMEOUT_SECONDS",
        "PA_LIBRARIAN_PAGE_THRESHOLD",
    ):
        monkeypatch.delenv(var, raising=False)
    target = root / "inbox" / "gmail" / "hotel.eml"
    target.parent.mkdir(parents=True)
    target.write_bytes(email())
    assert main(["ingest"]) == 0
    return root


def script(data_root: Path, **phases: list[dict]) -> None:
    (data_root.parent / "script.json").write_text(json.dumps(phases))


def sessions(data_root: Path, phase: str) -> list[dict]:
    log = data_root.parent / "sessions.jsonl"
    records = [json.loads(line) for line in log.read_text().splitlines()]
    return [record for record in records if record["phase"] == phase]


def git(data_root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", f"--git-dir={data_root / 'wiki.git'}", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def committed(data_root: Path, path: str) -> str:
    """`path` as the wiki's last commit holds it."""
    return git(data_root, "show", f"HEAD:{path}")


QUESTION = (
    f"- [needs lookup: What time is check-in at North Shore Lodge in Duluth?] · asked {DAY} "
    f"[ep:{HOTEL_EMAIL_ID}]"
)
LODGE_PAGE = f"""\
---
type: organization
aliases: []
status: active
summary: The wedding venue, in Duluth.
updated: {DAY}
domains: []
---
# North Shore Lodge

## Current state
The hotel block for the wedding closes on Oct 9 [ep:{HOTEL_EMAIL_ID}].

## Open loops

## Notes

## External facts
{QUESTION}
"""
"""The lodge's page, asking when check-in is: nothing in L0 says."""
OBSERVATION = (
    "- [[david-kim]] says the hotel block at [[north-shore-lodge]] closes on Oct 9 "
    f"[ep:{HOTEL_EMAIL_ID}]\n"
)


def test_a_consolidation_that_asks_a_question_on_its_page_is_committed(data_root: Path):
    script(
        data_root,
        observation=[{"write": DAY_LOG, "text": OBSERVATION}],
        consolidation=[{"write": LODGE, "text": LODGE_PAGE}],
    )

    assert main(["librarian", "run"]) == 0

    assert committed(data_root, LODGE) == LODGE_PAGE
    [consolidation] = sessions(data_root, "consolidation")
    # The page lints clean: no session was resumed, and no warning names it.
    assert "--resume" not in consolidation["argv"]
    message = git(data_root, "log", "-1", "--format=%B")
    assert LODGE not in message
    assert "Lint-Warnings: 0" in message


FLAWS = {
    "a malformed question line": (
        LODGE,
        LODGE_PAGE.replace(f"· asked {DAY}", f"asked {DAY}"),
        f"{LODGE}:19: malformed question line",
    ),
    "a question out of form": (
        LODGE,
        LODGE_PAGE.replace("North Shore Lodge in Duluth", "northshorelodge.example.com"),
        f"{LODGE}:19: a question out of form: it holds a web or email address",
    ),
    "a question line citing no episode": (
        LODGE,
        LODGE_PAGE.replace(f" [ep:{HOTEL_EMAIL_ID}]\n", "\n").replace(
            "Oct 9.\n", f"Oct 9 [ep:{HOTEL_EMAIL_ID}].\n"
        ),
        f"{LODGE}:19: a question line citing no episode",
    ),
    "an inline marker outside a question line": (
        LODGE,
        LODGE_PAGE.replace("closes on Oct 9", "closes on Oct 9, check-in [needs lookup: when]"),
        f"{LODGE}:12: a `[needs lookup: …]` outside a question line",
    ),
    "an empty section": (
        LODGE,
        LODGE_PAGE.replace(f"{QUESTION}\n", ""),
        f"{LODGE}:18: an empty `## External facts` section",
    ),
    "a section that isn't last": (
        LODGE,
        LODGE_PAGE.replace("## Notes\n\n## External facts\n", "## External facts\n")
        + "\n## Notes\n",
        f"{LODGE}:16: `## External facts` isn't last",
    ),
}


@pytest.mark.parametrize("flaw", FLAWS, ids=list(FLAWS))
def test_a_consolidation_shown_a_flaw_in_its_question_fixes_it_in_the_same_run(
    data_root: Path, flaw: str
):
    path, broken, finding = FLAWS[flaw]
    script(
        data_root,
        observation=[{"write": DAY_LOG, "text": OBSERVATION}],
        consolidation=[{"write": path, "text": broken}],
        consolidation_resume=[{"write": LODGE, "text": LODGE_PAGE}],
    )

    assert main(["librarian", "run"]) == 0

    started, resumed = sessions(data_root, "consolidation")
    assert finding not in started["prompt"]
    assert finding in resumed["prompt"]
    assert committed(data_root, LODGE) == LODGE_PAGE


def test_an_observation_that_asks_a_question_in_a_day_log_is_shown_the_error_and_fixes_it(
    data_root: Path,
):
    script(
        data_root,
        observation=[{"write": DAY_LOG, "text": OBSERVATION + QUESTION + "\n"}],
        observation_resume=[{"write": DAY_LOG, "text": OBSERVATION}],
    )

    assert main(["librarian", "run"]) == 0

    _, resumed = sessions(data_root, "observation")
    assert f"{DAY_LOG}:2: a question in a day log" in resumed["prompt"]
    assert committed(data_root, DAY_LOG) == OBSERVATION
