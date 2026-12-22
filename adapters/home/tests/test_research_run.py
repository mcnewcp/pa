"""`pa research run`: the research step over a temporary data root, through the stand-in
`claude` (the conftest at the repository root says what it does and how it's scripted) (#220).

Each test builds a wiki with a librarian run whose consolidation asks questions on a page,
scripts the worker's answer to each question, and runs the command. The tests assert on the
wiki, its git history, the research log, and what each worker session was given. Everything
here is fictional.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from pa_core.librarian.lint import Finding, LintReport, Thresholds, lint
from pa_core.librarian.lookups import FAILED_NIGHTS, asked_questions
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research import ResearchOutcome
from pa_core.librarian.research_log import ExternalFacts, Lookup, Outcome, Search, Source
from pa_core.librarian.session import LibrarianRunError
from pa_core.librarian.wiki import parse_fact, parse_question
from pa_core.librarian.worker import WorkerFailure, WorkerReply, WorkerSearch
from pa_core.owner import Owner
from pa_core.status import ResearchRun, read_status
from pa_home import research as research_step
from pa_home import research_project
from pa_home.cli import main
from pa_home.config import (
    DataRoot,
    load_librarian_config,
    load_owner,
    load_research_config,
    load_time_zone,
)
from pa_home.filesystem_l0 import FilesystemL0
from pa_home.lock import data_root_lock
from pa_home.research_log import FilesystemResearchLog

CHICAGO = ZoneInfo("America/Chicago")
TODAY = datetime.now(CHICAGO).date()
"""Runs are told the clock, so the wiki is dated by it."""
DAY = TODAY - timedelta(days=10)
"""The day of the email, and of the page the librarian run writes."""
HOTEL = "gmail_9ff7394d0df8584d"
"""The id of the email's episode, which every page line cites."""
PAGE = "topics/kim-wedding.md"
OWNER = Owner("Argus McNevans", ("argus@example.com",), ("Gus",))

CHECK_IN = "What time is check-in at North Shore Lodge in Duluth?"
PARKING = "Does North Shore Lodge in Duluth have guest parking?"
LODGE = Source(title="North Shore Lodge | Plan your stay", url="https://lodge.example.com/stay")
FOUND = "Check-in at North Shore Lodge is at 4 p.m."


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stand_in_claude: Path) -> Path:
    root = tmp_path / "pa-data"
    monkeypatch.setenv("PA_DATA_DIR", str(root))
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_OWNER_OTHER_NAMES", "Gus")
    monkeypatch.setenv("PA_TIME_ZONE", "America/Chicago")
    monkeypatch.setenv("PA_LIBRARIAN_COMMAND", str(stand_in_claude))
    monkeypatch.setenv("PA_RESEARCH_COMMAND", str(stand_in_claude))
    for var in (
        "PA_LIBRARIAN_MODEL",
        "PA_LIBRARIAN_EFFORT",
        "PA_LIBRARIAN_MAX_TURNS",
        "PA_LIBRARIAN_TIMEOUT_SECONDS",
        "PA_LIBRARIAN_PAGE_THRESHOLD",
        "PA_LIBRARIAN_LOOP_AGE_DAYS",
        "PA_LIBRARIAN_SANDBOX",
        "PA_RESEARCH_QUESTIONS_PER_NIGHT",
        "PA_RESEARCH_MODEL",
        "PA_RESEARCH_EFFORT",
        "PA_RESEARCH_MAX_TURNS",
        "PA_RESEARCH_TIMEOUT_SECONDS",
        "PA_RESEARCH_SANDBOX",
    ):
        monkeypatch.delenv(var, raising=False)
    return root


def email(day: date) -> bytes:
    moment = format_datetime(datetime.combine(day, time(10), CHICAGO))
    return (
        "X-Gmail-Labels: Inbox\r\n"
        "Message-ID: <wedding-0001@example.net>\r\n"
        f"Date: {moment}\r\n"
        "From: David Kim <dkim@example.net>\r\n"
        "To: Argus McNevans <argus@example.com>\r\n"
        "Subject: Hotel block\r\n"
        'Content-Type: text/plain; charset="utf-8"\r\n'
        "\r\n"
        "The wedding is at North Shore Lodge in Duluth on the 24th.\r\n"
    ).encode()


def question_line(question: str, asked: date = DAY) -> str:
    return f"- [needs lookup: {question}] · asked {asked.isoformat()} [ep:{HOTEL}]"


def page(*external: str) -> str:
    """The wedding's page, with `external` as its External facts section's lines."""
    return (
        "---\ntype: topic\naliases: []\nstatus: active\nsummary: Kim wedding.\n"
        f"updated: {DAY.isoformat()}\n---\n# Kim wedding\n\n## Current state\n"
        f"David Kim is getting married at North Shore Lodge [ep:{HOTEL}].\n\n"
        "## Decisions\n\n## Open loops\n\n## Notes\n\n"
        + ("## External facts\n" + "".join(f"{line}\n" for line in external) if external else "")
    )


def script(data_root: Path, **script: Any) -> None:
    (data_root.parent / "script.json").write_text(json.dumps(script))


def ask(data_root: Path, *lines: str) -> str:
    """A librarian run whose consolidation writes the wedding's page with `lines` as its
    External facts: the wiki the research step reads. Returns the page as committed."""
    target = data_root / "inbox" / "gmail" / "hotel.eml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(email(DAY))
    assert main(["ingest"]) == 0
    text = page(*lines)
    script(
        data_root,
        observation=[{"observe": True, "links": {"Hotel block": ["kim-wedding"]}}],
        consolidation=[{"write": PAGE, "text": text}],
    )
    assert main(["librarian", "run"]) == 0
    return text


def answered(answer: str = FOUND, *sources: Source, query: str | None = None) -> dict[str, Any]:
    """A worker's session that searched once, got `sources` among its links, and answered."""
    sources = sources or (LODGE,)
    links = [{"title": s.title, "url": s.url} for s in sources]
    links.append({"title": "Duluth hotels", "url": "https://hotels.example.org/duluth"})
    return {
        "searches": [{"query": query or "North Shore Lodge Duluth check-in", "links": links}],
        "answer": {
            "found": True,
            "answer": answer,
            "sources": [{"title": s.title, "url": s.url} for s in sources],
        },
    }


def replies(data_root: Path, by_question: dict[str, Any]) -> None:
    """The worker's session for each question, by the question (`research`), beside the
    librarian's script as it was."""
    path = data_root.parent / "script.json"
    script = json.loads(path.read_text()) if path.exists() else {}
    script["research"] = by_question
    path.write_text(json.dumps(script))


def research() -> int:
    return main(["research", "run"])


def sessions(data_root: Path, phase: str) -> list[dict[str, Any]]:
    log = data_root.parent / "sessions.jsonl"
    records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return [record for record in records if record["phase"] == phase]


def records(data_root: Path) -> tuple[Lookup, ...]:
    return FilesystemResearchLog(DataRoot(data_root).research_log).records()


def git(data_root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", f"--git-dir={data_root / 'wiki.git'}", f"--work-tree={data_root / 'wiki'}", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def commits(data_root: Path) -> list[str]:
    """Every commit's message, newest first."""
    logged = git(data_root, "log", "--format=%B%x00").split("\0")
    return [message.strip() for message in logged if message.strip()]


def fields(message: str) -> dict[str, str]:
    """A commit message's `Field: value` lines: its last paragraph."""
    return dict(line.split(": ", 1) for line in message.strip().split("\n\n")[-1].splitlines())


def committed(data_root: Path, path: str = PAGE) -> str:
    return git(data_root, "show", f"HEAD:{path}")


def lint_errors(data_root: Path) -> list[str]:
    """The wiki's lint errors as last committed, held to the data root's research log."""
    root = DataRoot(data_root)
    report = lint(
        root.wiki,
        l0=L0Metadata.of(FilesystemL0(root.l0).envelopes()),
        owner=OWNER,
        thresholds=Thresholds(TODAY, 3, 30),
        facts=ExternalFacts.of(records(data_root)),
    )
    return [f"{error.path}: {error.message}" for error in report.errors]


def test_a_waiting_question_is_answered_logged_and_recorded_on_its_page(data_root: Path):
    asked = ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    replies(data_root, {CHECK_IN: answered(query="North Shore Lodge Duluth check-in time")})

    assert research() == 0

    [lookup] = records(data_root)
    assert lookup.id == "W1"
    assert lookup.question == CHECK_IN
    assert lookup.outcome is Outcome.ANSWERED
    assert (lookup.answer, lookup.retrieved, lookup.sources) == (FOUND, TODAY, (LODGE,))
    assert lookup.searches == (Search(query="North Shore Lodge Duluth check-in time"),)
    assert (lookup.web_search_requests, lookup.cost_usd, lookup.cost_basis) == (1, 0.0126, "list")
    fact = f"- Check-in at North Shore Lodge is at 4 p.m · retrieved {TODAY.isoformat()} [web:W1]"
    assert committed(data_root) == asked.replace(question_line(CHECK_IN), fact)
    assert commits(data_root)[1:] == before
    assert lint_errors(data_root) == []


def test_the_worker_is_given_the_question_and_the_day_and_nothing_else(data_root: Path):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered()})

    assert research() == 0

    [session] = sessions(data_root, "research")
    assert session["prompt"] == f"Today's date: {TODAY.isoformat()}\nQuestion: {CHECK_IN}\n"
    # No page, no episode, no name of the owner's: not in its directory, which holds the
    # worker's project alone, its environment, or its arguments, which hold no settings and no
    # system prompt.
    assert session["cwd_entries"] == ["CLAUDE.md"]
    assert not Path(session["cwd"]).is_relative_to(data_root)
    assert session["pa_environment"] == []
    argv = session["argv"]
    assert "--settings" not in argv
    assert "--append-system-prompt" not in argv
    assert "--no-session-persistence" in argv
    assert not any(str(data_root) in arg or "Argus" in arg or HOTEL in arg for arg in argv)
    # Its answer is held to the schema's numbers.
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert schema["properties"]["answer"]["maxLength"] == 300
    assert schema["properties"]["sources"]["maxItems"] == 3
    # The session's directory went with it.
    assert not Path(session["cwd"]).exists()


def test_the_answers_sources_are_kept_in_the_log_and_nowhere_in_the_wiki(data_root: Path):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered()})

    assert research() == 0

    [lookup] = records(data_root)
    assert lookup.sources == (LODGE,)
    history = git(data_root, "log", "-p", "--all")
    for text in (LODGE.url, LODGE.title, "lodge.example.com", "hotels.example.org"):
        assert text not in history
        assert not any(text in path.read_text() for path in (data_root / "wiki").rglob("*.md"))


def test_the_recording_commit_carries_the_cursor_and_version_and_leaves_updated_alone(
    data_root: Path,
):
    asked = ask(data_root, question_line(CHECK_IN))
    run = fields(commits(data_root)[0])
    replies(data_root, {CHECK_IN: answered()})

    assert research() == 0

    recording = fields(commits(data_root)[0])
    assert recording["Cursor"] == run["Cursor"]
    assert recording["Librarian-Version"] == run["Librarian-Version"]
    assert "Research-At" in recording
    assert (recording["Research-Sent"], recording["Research-Answered"]) == ("1", "1")
    assert (recording["Research-Facts"], recording["Research-Recorded"]) == ("1", "W1")
    # No librarian session ran in it.
    assert not any("Session" in name or name in ("Model", "Effort") for name in recording)
    # The question's line alone changed: the page's `updated` date is the librarian's.
    assert git(data_root, "diff", "--name-only", "HEAD~1", "HEAD").split() == [PAGE]
    changed = [
        line
        for line in git(data_root, "diff", "--unified=0", "HEAD~1", "HEAD").splitlines()
        if line[:1] in "+-" and line[:3] not in ("+++", "---")
    ]
    assert changed == [f"-{question_line(CHECK_IN)}", f"+{committed(data_root).splitlines()[-1]}"]
    assert f"updated: {DAY.isoformat()}" in committed(data_root)
    assert f"updated: {DAY.isoformat()}" in asked


def test_the_next_librarian_run_starts_from_the_recordings_carried_cursor(data_root: Path):
    ask(data_root, question_line(CHECK_IN))
    run = fields(commits(data_root)[0])
    replies(data_root, {CHECK_IN: answered()})
    assert research() == 0
    # A second email for the next run, captured after the first run's cursor.
    target = data_root / "inbox" / "gmail" / "rsvp.eml"
    target.write_bytes(
        email(TODAY).replace(b"wedding-0001", b"wedding-0002").replace(b"Hotel block", b"RSVP")
    )
    assert main(["ingest"]) == 0
    script(data_root, observation=[{"observe": True, "links": {"RSVP": ["kim-wedding"]}}])

    assert main(["librarian", "run"]) == 0

    [first, second] = sessions(data_root, "observation")
    assert [episode["subject"] for episode in first["episodes"]] == ["Hotel block"]
    assert [episode["subject"] for episode in second["episodes"]] == ["RSVP"]
    assert fields(commits(data_root)[0])["Cursor"] != run["Cursor"]


def test_pa_research_run_refuses_while_another_job_holds_the_data_roots_lock(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    replies(data_root, {CHECK_IN: answered()})
    capsys.readouterr()

    with data_root_lock(DataRoot(data_root)):
        assert research() == 1

    assert "lock" in capsys.readouterr().err
    assert sessions(data_root, "research") == []
    assert records(data_root) == ()
    assert commits(data_root) == before


def test_a_librarian_run_reverted_under_a_recording_takes_its_cursor_back(data_root: Path):
    """The recording carries the cursor, but is no librarian run: reverting the run it sat on
    makes the next run offer that run's episodes again."""
    ask(data_root, question_line(CHECK_IN))
    target = data_root / "inbox" / "gmail" / "rsvp.eml"
    target.write_bytes(
        email(TODAY).replace(b"wedding-0001", b"wedding-0002").replace(b"Hotel block", b"RSVP")
    )
    assert main(["ingest"]) == 0
    script(data_root, observation=[{"observe": True, "links": {"RSVP": ["kim-wedding"]}}])
    assert main(["librarian", "run"]) == 0
    second_run = git(data_root, "rev-parse", "HEAD").strip()
    replies(data_root, {CHECK_IN: answered()})
    assert research() == 0
    git(
        data_root,
        "-c",
        "user.name=Owner",
        "-c",
        "user.email=owner@example.com",
        "revert",
        "--no-edit",
        second_run,
    )

    assert main(["librarian", "run"]) == 0

    _, _, again = sessions(data_root, "observation")
    assert [episode["subject"] for episode in again["episodes"]] == ["RSVP"]


def plant(data_root: Path, *lines: str) -> str:
    """The wedding's page with `lines` as its External facts, put into the last librarian
    run's commit by hand: questions no run of today's could ask, such as one written before a
    rule existed, or more than a run may ask. Returns the page."""
    text = page(*lines)
    (data_root / "wiki" / PAGE).write_text(text)
    git(data_root, "commit", "-q", "--amend", "--no-edit", "-a")
    return text


OUT_OF_FORM = "Is the check-in time on lodge.example.com still right?"


def test_a_question_out_of_form_at_sending_never_reaches_the_worker(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    ask(data_root, question_line(PARKING))
    planted = plant(data_root, question_line(OUT_OF_FORM), question_line(PARKING))
    replies(data_root, {PARKING: answered("North Shore Lodge has free guest parking.")})

    assert research() == 0

    assert [session["question"] for session in sessions(data_root, "research")] == [PARKING]
    assert [lookup.question for lookup in records(data_root)] == [PARKING]
    fact = f"- North Shore Lodge has free guest parking · retrieved {TODAY.isoformat()} [web:W1]"
    assert committed(data_root) == planted.replace(question_line(PARKING), fact)
    assert "1 out of form, never sent" in capsys.readouterr().out


SEVEN = [f"Does North Shore Lodge in Duluth offer amenity {n} to guests?" for n in range(1, 8)]


def test_with_seven_questions_waiting_the_five_asked_earliest_are_sent_and_two_wait(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    ask(data_root, question_line(CHECK_IN))
    # Asked on different days, in an order unlike the page's.
    asked = dict(zip(SEVEN, (5, 2, 7, 1, 6, 3, 4), strict=True))
    plant(data_root, *(question_line(q, DAY - timedelta(days=asked[q])) for q in SEVEN))
    replies(data_root, {q: answered(f"The lodge offers amenity {n}.") for n, q in enumerate(SEVEN)})

    assert research() == 0

    earliest = sorted(SEVEN, key=asked.__getitem__, reverse=True)[:5]
    assert [session["question"] for session in sessions(data_root, "research")] == earliest
    assert [lookup.question for lookup in records(data_root)] == earliest
    left = committed(data_root)
    assert [q for q in SEVEN if question_line(q, DAY - timedelta(days=asked[q])) in left] == [
        SEVEN[1],
        SEVEN[3],
    ]
    assert "sent 5 (5 answered, 0 no answer, 0 failed); 2 waiting" in capsys.readouterr().out
    assert lint_errors(data_root) == []


def test_with_the_cap_at_zero_nothing_is_sent_logged_or_committed(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    ask(data_root, question_line(CHECK_IN), question_line(PARKING))
    before = commits(data_root)
    replies(data_root, {CHECK_IN: answered()})
    monkeypatch.setenv("PA_RESEARCH_QUESTIONS_PER_NIGHT", "0")

    assert research() == 0

    assert sessions(data_root, "research") == []
    assert not (data_root / "research-log").exists()
    assert commits(data_root) == before
    out = capsys.readouterr().out
    assert "lookups are off (PA_RESEARCH_QUESTIONS_PER_NIGHT is 0); 2 questions waiting" in out


SEARCHED_NOTHING = {
    "searches": [
        {
            "query": "North Shore Lodge Duluth parking",
            "links": [{"title": "Duluth hotels", "url": "https://hotels.example.org/duluth"}],
        }
    ],
    "answer": {"found": False, "answer": "", "sources": []},
}
MEMORY = {"searches": [], "answer": answered()["answer"]}
"""A session sure of its answer, which gave it without searching and marked it found."""
UNRETURNED = {
    **answered(),
    "searches": [
        {
            "query": "North Shore Lodge",
            "links": [{"title": "Duluth hotels", "url": "https://hotels.example.org/duluth"}],
        }
    ],
}
"""A source the session's search never returned."""
DENIED = {**answered(), "searches": [{**answered()["searches"][0], "denied": True}]}
"""A search the session wasn't granted: it never reached the provider."""
NO_ANSWER_GIVEN = {**answered(), "answer": None}

NOT_CLEAN = {
    "too long": (answered("The lodge " + "a" * 290 + "."), "301 characters", 2),
    "names a site": (answered("The lodge.example.com page gives 4 p.m."), "address", 2),
    "no answer given": (NO_ANSWER_GIVEN, "shape", 2),
    "from memory": (MEMORY, "no search ran", 1),
    "a source no search returned": (UNRETURNED, "isn't among the links", 1),
    "a denied search": (DENIED, "no search ran", 1),
    "the session failed": ({"fail": "Something went wrong"}, "failed", 1),
}
"""A failed lookup: an answer out of form is asked for once more in the same step (#221), and
any other failure is the night's."""


@pytest.mark.parametrize("case", NOT_CLEAN, ids=list(NOT_CLEAN))
def test_a_failed_lookup_is_logged_and_its_line_stays(data_root: Path, case: str):
    asked = ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    reply, why, sent = NOT_CLEAN[case]
    replies(data_root, {CHECK_IN: reply})

    assert research() == 0

    logged = records(data_root)
    assert len(sessions(data_root, "research")) == len(logged) == sent
    for lookup in logged:
        assert (lookup.question, lookup.outcome) == (CHECK_IN, Outcome.FAILED)
        assert (lookup.answer, lookup.retrieved, lookup.sources) == (None, None, ())
        assert lookup.failure is not None and why in lookup.failure
        # Why it failed holds nothing that came back.
        assert "lodge" not in lookup.failure.lower()
        assert "Something went wrong" not in lookup.failure
    assert committed(data_root) == asked
    assert commits(data_root) == before


def test_a_session_out_of_time_is_a_failed_lookup(data_root: Path, monkeypatch: pytest.MonkeyPatch):
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: {**answered(), "sleep": 5}})
    monkeypatch.setenv("PA_RESEARCH_TIMEOUT_SECONDS", "0.5")

    assert research() == 0

    [lookup] = records(data_root)
    assert lookup.outcome is Outcome.FAILED
    assert lookup.failure == "the worker's session ran out of time (0.5 seconds)"
    assert committed(data_root) == asked


def test_each_search_the_session_made_is_logged_with_its_domains_but_a_denied_one_isnt(
    data_root: Path,
):
    ask(data_root, question_line(CHECK_IN))
    reply = answered()
    reply["searches"] = [
        {"query": "lodge check-in", "denied": True, "links": []},
        {
            "query": "North Shore Lodge check-in",
            "allowed_domains": ["lodge.example.com"],
            "links": reply["searches"][0]["links"],
        },
    ]
    replies(data_root, {CHECK_IN: reply})

    assert research() == 0

    [lookup] = records(data_root)
    assert lookup.outcome is Outcome.ANSWERED
    assert lookup.searches == (
        Search(query="North Shore Lodge check-in", allowed_domains=("lodge.example.com",)),
    )
    assert lookup.web_search_requests == 1


def flag(session: dict[str, Any], name: str) -> str | None:
    argv = session["argv"]
    return argv[argv.index(name) + 1] if name in argv else None


def test_the_workers_session_runs_on_haiku_in_eight_turns_unless_configured(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    ask(data_root, question_line(CHECK_IN), question_line(PARKING))
    replies(data_root, {CHECK_IN: answered(), PARKING: answered("The lodge has free parking.")})
    monkeypatch.setenv("PA_RESEARCH_QUESTIONS_PER_NIGHT", "1")
    assert research() == 0
    monkeypatch.setenv("PA_RESEARCH_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("PA_RESEARCH_EFFORT", "low")
    monkeypatch.setenv("PA_RESEARCH_MAX_TURNS", "6")

    assert research() == 0

    unconfigured, configured = sessions(data_root, "research")
    assert [unconfigured["question"], configured["question"]] == [CHECK_IN, PARKING]
    flags = ("--model", "--effort", "--max-turns")
    assert [flag(unconfigured, f) for f in flags] == ["claude-haiku-5-5", None, "8"]
    assert [flag(configured, f) for f in flags] == ["claude-sonnet-5-5", "low", "6"]


def test_the_glossary_says_the_research_worker_searches_alone_and_the_host_judges_it():
    glossary = (Path(__file__).parents[3] / "GLOSSARY.md").read_text()
    entries = dict(re.findall(r"^\*\*(.+?)\*\*:\n(.+)$", glossary, re.M))

    worker = entries["Research worker"]
    assert "only tool is web search" in worker
    assert "holds nothing of the store" in worker
    assert "question and today's date" in worker
    assert "Whether the answer counts is the host's to say" in worker


def test_without_the_workers_command_nothing_is_sent_and_the_step_says_why(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """The worker's fence is its VM: on the host, a `claude` session would have whatever
    tools the host's settings give it. So the step never runs one there by default."""
    ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    monkeypatch.delenv("PA_RESEARCH_COMMAND")
    capsys.readouterr()

    assert research() == 1

    assert "PA_RESEARCH_COMMAND" in capsys.readouterr().err
    assert sessions(data_root, "research") == []
    assert records(data_root) == ()
    assert commits(data_root) == before
    # Off, it needs no worker.
    monkeypatch.setenv("PA_RESEARCH_QUESTIONS_PER_NIGHT", "0")
    assert research() == 0


# Lookups that don't go cleanly (#221): no answer, a re-ask, retries, reuse, a question on two
# pages, a fact asked again, and a recording discarded or cut short. A night is the step run
# at 2 a.m. on a day after the librarian run that asked.


def night(n: int = 0) -> date:
    """The `n`th night after the librarian run that asked."""
    return TODAY + timedelta(days=1 + n)


def research_on(day: date) -> ResearchOutcome:
    """The research step over the data root, told it is 2 a.m. on `day`, configured as
    `pa research run` is."""
    return research_step.run(
        DataRoot(Path(os.environ["PA_DATA_DIR"])),
        owner=load_owner(),
        time_zone=load_time_zone(),
        librarian=load_librarian_config(),
        config=load_research_config(),
        now=lambda: datetime.combine(day, time(2), CHICAGO),
    )


def marked(question: str, day: date, asked: date = DAY) -> str:
    """A question line the host marked as having got no answer on `day`."""
    return (
        f"- [needs lookup: {question}] · asked {asked.isoformat()} · no answer {day} [ep:{HOTEL}]"
    )


def fact(answer: str, day: date, lookup: str) -> str:
    return f"- {answer.removesuffix('.')} · retrieved {day.isoformat()} [web:{lookup}]"


def edit(data_root: Path, text: str, path: str = PAGE) -> None:
    """`path` written as `text` and committed by hand, as the owner might."""
    (data_root / "wiki" / path).parent.mkdir(parents=True, exist_ok=True)
    (data_root / "wiki" / path).write_text(text)
    git(data_root, "add", "-A")
    owner = ("-c", "user.name=Owner", "-c", "user.email=owner@example.com")
    git(data_root, *owner, "commit", "-q", "-m", "an edit by hand")


TOO_LONG = answered("The lodge " + "a" * 290 + ".")
"""An answer out of form: 301 characters."""
FAILING = {"fail": "Something went wrong"}


def test_a_question_found_false_is_marked_no_answer_and_not_sent_the_next_night(
    data_root: Path,
):
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: SEARCHED_NOTHING})

    outcome = research_on(night(0))

    [lookup] = records(data_root)
    assert lookup.outcome is Outcome.NO_ANSWER
    assert committed(data_root) == asked.replace(
        question_line(CHECK_IN), marked(CHECK_IN, night(0))
    )
    assert (outcome.marked, outcome.facts) == (1, 0)
    assert fields(commits(data_root)[0])["Research-Marked"] == "1"
    assert lint_errors(data_root) == []
    before = commits(data_root)
    for later in (night(1), night(30)):
        research_on(later)
    assert len(sessions(data_root, "research")) == 1
    assert len(records(data_root)) == 1
    assert commits(data_root) == before


def test_an_answer_out_of_form_is_asked_for_once_more_and_recorded_when_in_form(
    data_root: Path,
):
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: [TOO_LONG, answered()]})

    outcome = research_on(night(0))

    assert [s["question"] for s in sessions(data_root, "research")] == [CHECK_IN, CHECK_IN]
    first, second = records(data_root)
    assert (first.id, first.outcome) == ("W1", Outcome.FAILED)
    assert first.failure is not None and "301 characters" in first.failure
    assert (second.id, second.outcome) == ("W2", Outcome.ANSWERED)
    assert committed(data_root) == asked.replace(
        question_line(CHECK_IN), fact(FOUND, night(0), "W2")
    )
    assert outcome.counts == {"answered": 1, "no answer": 0, "failed": 1}


def test_a_second_answer_out_of_form_fails_the_lookup_for_the_night(data_root: Path):
    asked = ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    replies(data_root, {CHECK_IN: TOO_LONG})

    outcome = research_on(night(0))

    assert len(sessions(data_root, "research")) == 2
    assert [lookup.outcome for lookup in records(data_root)] == [Outcome.FAILED] * 2
    assert committed(data_root) == asked
    assert (outcome.commit, commits(data_root)) == (None, before)


def test_a_lookup_that_fails_on_three_nights_is_recorded_as_no_answer_on_the_third(
    data_root: Path,
):
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: FAILING})

    research_on(night(0))
    research_on(night(1))
    assert committed(data_root) == asked
    research_on(night(2))

    assert [lookup.outcome for lookup in records(data_root)] == [Outcome.FAILED] * 3
    assert committed(data_root) == asked.replace(
        question_line(CHECK_IN), marked(CHECK_IN, night(2))
    )
    research_on(night(3))
    assert len(sessions(data_root, "research")) == 3


def last_step(data_root: Path) -> ResearchRun:
    run = read_status(DataRoot(data_root).status).research.last_run
    assert run is not None
    return run


def test_the_status_counts_a_question_asked_for_once_more_once_by_where_the_night_left_it(
    data_root: Path,
):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: [TOO_LONG, answered()]})

    research_on(night(0))

    run = last_step(data_root)
    assert (run.sent, run.sessions) == (1, 2)
    assert (run.answered, run.no_answer, run.failed, run.facts) == (1, 0, 0, 1)


def test_the_status_counts_a_lookup_failed_on_its_third_night_as_no_answer(data_root: Path):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: FAILING})

    research_on(night(0))
    first = last_step(data_root)
    research_on(night(1))
    research_on(night(2))

    assert (first.sent, first.no_answer, first.failed) == (1, 0, 1)
    third = last_step(data_root)
    assert (third.sent, third.no_answer, third.failed) == (1, 1, 0)
    assert read_status(DataRoot(data_root).status).wiki.questions_waiting == 0


def test_a_lookup_that_fails_and_then_succeeds_is_recorded_on_the_second_night(
    data_root: Path,
):
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: [FAILING, answered()]})

    research_on(night(0))
    assert committed(data_root) == asked
    research_on(night(1))

    assert committed(data_root) == asked.replace(
        question_line(CHECK_IN), fact(FOUND, night(1), "W2")
    )


SECOND_PAGE = "topics/kim-wedding-weekend.md"


def test_an_answer_in_the_log_is_recorded_without_a_session_within_the_window_and_sent_after(
    data_root: Path,
):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered()})
    research_on(night(0))
    # A page that asks the same question later, as a rebuilt wiki would.
    weekend = page(question_line(CHECK_IN, TODAY)).replace("# Kim wedding", "# Kim weekend")
    edit(data_root, weekend, SECOND_PAGE)

    outcome = research_on(night(6))

    assert len(sessions(data_root, "research")) == 1
    assert len(records(data_root)) == 1
    assert committed(data_root, SECOND_PAGE) == weekend.replace(
        question_line(CHECK_IN, TODAY), fact(FOUND, night(0), "W1")
    )
    assert (outcome.from_log, outcome.facts, outcome.lookups) == (1, 1, ())
    assert fields(commits(data_root)[0])["Research-Recorded"] == "W1"
    # After the window, the question is sent again.
    edit(data_root, weekend, SECOND_PAGE)
    research_on(night(7))
    assert len(sessions(data_root, "research")) == 2
    assert committed(data_root, SECOND_PAGE) == weekend.replace(
        question_line(CHECK_IN, TODAY), fact(FOUND, night(7), "W2")
    )


def test_the_reuse_window_is_configuration(data_root: Path, monkeypatch: pytest.MonkeyPatch):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered()})
    research_on(night(0))
    weekend = page(question_line(CHECK_IN, TODAY)).replace("# Kim wedding", "# Kim weekend")
    edit(data_root, weekend, SECOND_PAGE)
    monkeypatch.setenv("PA_RESEARCH_REUSE_DAYS", "2")

    research_on(night(2))

    assert len(sessions(data_root, "research")) == 2


def test_one_question_on_two_pages_makes_one_session_and_one_record_and_both_get_the_fact(
    data_root: Path,
):
    ask(data_root, question_line(CHECK_IN))
    weekend = page(question_line(CHECK_IN, TODAY)).replace("# Kim wedding", "# Kim weekend")
    edit(data_root, weekend, SECOND_PAGE)
    replies(data_root, {CHECK_IN: answered()})

    outcome = research_on(night(0))

    assert len(sessions(data_root, "research")) == 1
    [lookup] = records(data_root)
    line = fact(FOUND, night(0), lookup.id)
    assert committed(data_root).splitlines()[-1] == line
    assert committed(data_root, SECOND_PAGE).splitlines()[-1] == line
    assert outcome.facts == 2
    assert lint_errors(data_root) == []


EARLIER = "Check-in at North Shore Lodge is at 3 p.m."


def test_a_fact_asked_again_and_answered_is_replaced_by_the_new_fact_line(data_root: Path):
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered(EARLIER)})
    research_on(night(0))
    old = fact(EARLIER, night(0), "W1")
    # Asked again under the fact, as dreaming does for a fact to check again.
    again = question_line(CHECK_IN, night(20))
    edit(data_root, asked.replace(question_line(CHECK_IN), f"{old}\n{again}"))
    replies(data_root, {CHECK_IN: answered()})

    outcome = research_on(night(20))

    assert committed(data_root) == asked.replace(
        question_line(CHECK_IN), fact(FOUND, night(20), "W2")
    )
    assert (outcome.facts, outcome.dropped) == (1, 1)
    recorded = fields(commits(data_root)[0])
    assert (recorded["Research-Facts"], recorded["Research-Dropped"]) == ("1", "1")
    assert lint_errors(data_root) == []


def test_a_fact_asked_again_with_no_answer_is_still_on_its_page(data_root: Path):
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered(EARLIER)})
    research_on(night(0))
    old = fact(EARLIER, night(0), "W1")
    again = question_line(CHECK_IN, night(20))
    edit(data_root, asked.replace(question_line(CHECK_IN), f"{old}\n{again}"))
    replies(data_root, {CHECK_IN: SEARCHED_NOTHING})

    research_on(night(20))

    assert committed(data_root) == asked.replace(
        question_line(CHECK_IN), f"{old}\n{marked(CHECK_IN, night(20), night(20))}"
    )


def failing_lint_at_recording(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lint with one rule more, that every fact line breaks: a rule the answer's form didn't
    foresee, which is what a lint error at recording would be."""

    def stricter(tree: Path, **given: Any) -> LintReport:
        report = lint(tree, **given)
        broken = tuple(
            Finding(str(path.relative_to(tree)), "a rule every fact line breaks", number)
            for path in sorted(tree.rglob("*.md"))
            for number, line in enumerate(path.read_text().splitlines(), start=1)
            if "[web:" in line
        )
        return replace(report, errors=report.errors + broken)

    monkeypatch.setattr("pa_core.librarian.research.lint", stricter)


def test_a_recording_that_fails_lint_commits_nothing_and_the_next_run_records_from_the_log(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    asked = ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    replies(data_root, {CHECK_IN: answered()})
    capsys.readouterr()

    with monkeypatch.context() as patched:
        failing_lint_at_recording(patched)
        assert research() == 1

    # The wiki is as last committed, the log keeps the answer, and the error is kept.
    assert commits(data_root) == before
    assert committed(data_root) == asked
    assert (data_root / "wiki" / PAGE).read_text() == asked
    assert git(data_root, "status", "--porcelain") == ""
    [lookup] = records(data_root)
    assert lookup.outcome is Outcome.ANSWERED
    kept = DataRoot(data_root).run_errors / "research-run.txt"
    assert "a rule every fact line breaks" in kept.read_text()
    err = capsys.readouterr().err
    assert str(kept) in err
    assert "a rule every fact line breaks" not in err and FOUND not in err
    # The next run records the logged answer without a session.

    outcome = research_on(TODAY)

    assert len(sessions(data_root, "research")) == 1
    assert committed(data_root) == asked.replace(question_line(CHECK_IN), fact(FOUND, TODAY, "W1"))
    assert outcome.from_log == 1


def test_a_question_removed_before_its_answer_came_leaves_the_wiki_and_keeps_the_answer(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    ask(data_root, question_line(CHECK_IN), question_line(PARKING))
    replies(data_root, {CHECK_IN: answered()})
    monkeypatch.setenv("PA_RESEARCH_QUESTIONS_PER_NIGHT", "1")
    with monkeypatch.context() as patched:
        failing_lint_at_recording(patched)
        with pytest.raises(LibrarianRunError):
            research_on(night(0))
    monkeypatch.delenv("PA_RESEARCH_QUESTIONS_PER_NIGHT")
    # Before the next night, the question leaves its page.
    edit(data_root, page(question_line(PARKING)))
    before = commits(data_root)
    replies(data_root, {PARKING: SEARCHED_NOTHING})

    outcome = research_on(night(1))

    # Only the question still asked is sent; the answer that came back is recorded nowhere.
    assert [s["question"] for s in sessions(data_root, "research")] == [CHECK_IN, PARKING]
    assert committed(data_root) == page(marked(PARKING, night(1)))
    assert outcome.from_log == 0
    assert len(commits(data_root)) == len(before) + 1
    assert [(r.question, r.outcome) for r in records(data_root)] == [
        (CHECK_IN, Outcome.ANSWERED),
        (PARKING, Outcome.NO_ANSWER),
    ]


def test_after_a_recording_commit_is_reverted_the_next_librarian_run_finds_its_cursor(
    data_root: Path,
):
    ask(data_root, question_line(CHECK_IN))
    run = fields(commits(data_root)[0])
    replies(data_root, {CHECK_IN: answered()})
    research_on(night(0))
    recording = git(data_root, "rev-parse", "HEAD").strip()
    owner = ("-c", "user.name=Owner", "-c", "user.email=owner@example.com")
    git(data_root, *owner, "revert", "--no-edit", recording)
    assert committed(data_root).splitlines()[-1] == question_line(CHECK_IN)
    target = data_root / "inbox" / "gmail" / "rsvp.eml"
    target.write_bytes(
        email(TODAY).replace(b"wedding-0001", b"wedding-0002").replace(b"Hotel block", b"RSVP")
    )
    assert main(["ingest"]) == 0
    script(data_root, observation=[{"observe": True, "links": {"RSVP": ["kim-wedding"]}}])

    assert main(["librarian", "run"]) == 0

    _, second = sessions(data_root, "observation")
    assert [episode["subject"] for episode in second["episodes"]] == ["RSVP"]
    assert fields(commits(data_root)[0])["Cursor"] != run["Cursor"]
    # Within the window, the next step records the same answer again from the log: a fact is
    # dropped for good only with its question's line.
    research_on(night(1))
    assert len(sessions(data_root, "research")) == 1
    assert committed(data_root).splitlines()[-1] == fact(FOUND, night(0), "W1")


def test_a_step_killed_mid_session_keeps_what_it_logged_and_the_next_records_and_resends(
    data_root: Path,
):
    """A power cut in the middle of a night: the first lookup's answer is logged and not
    committed, and the second's record stands as sent. The next run records the first from
    the log with no session, and sends the second again under a new id."""
    asked = ask(data_root, question_line(CHECK_IN), question_line(PARKING, DAY + timedelta(1)))
    before = commits(data_root)
    parking = answered("North Shore Lodge has free guest parking.")
    replies(data_root, {CHECK_IN: answered(), PARKING: [{"crash": True}, parking]})

    killed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from pa_home.cli import main; sys.exit(main())",
            "research",
            "run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert killed.returncode == -signal.SIGKILL
    assert [(r.id, r.question, r.outcome) for r in records(data_root)] == [
        ("W1", CHECK_IN, Outcome.ANSWERED),
        ("W2", PARKING, Outcome.SENT),
    ]
    assert commits(data_root) == before
    assert git(data_root, "show", f"HEAD:{PAGE}") == asked

    research_on(TODAY)

    assert [s["question"] for s in sessions(data_root, "research")] == [
        CHECK_IN,
        PARKING,
        PARKING,
    ]
    assert [(r.id, r.outcome) for r in records(data_root)] == [
        ("W1", Outcome.ANSWERED),
        ("W2", Outcome.SENT),
        ("W3", Outcome.ANSWERED),
    ]
    assert committed(data_root) == asked.replace(
        question_line(CHECK_IN), fact(FOUND, TODAY, "W1")
    ).replace(
        question_line(PARKING, DAY + timedelta(1)),
        fact("North Shore Lodge has free guest parking.", TODAY, "W3"),
    )
    assert lint_errors(data_root) == []


def test_a_lookup_whose_outcome_cant_be_logged_ends_the_night_failed_and_the_step_goes_on(
    data_root: Path,
):
    """Whatever keeps a lookup's outcome from being written (here a search query holding a
    lone surrogate, which no record can store), the lookup ends the night as a failed record
    saying so in no words of its own, and is tried again the next night like any failure."""
    asked = ask(data_root, question_line(CHECK_IN), question_line(PARKING, DAY + timedelta(1)))
    unstorable = answered(query="North Shore Lodge check-in \ud800")
    parking = answered("North Shore Lodge has free guest parking.")
    replies(data_root, {CHECK_IN: [unstorable, answered()], PARKING: parking})

    assert research_on(night(0)).counts == {"answered": 1, "no answer": 0, "failed": 1}

    first, second = records(data_root)
    assert (first.id, first.question, first.outcome) == ("W1", CHECK_IN, Outcome.FAILED)
    assert first.failure == "its outcome couldn't be written to the research log"
    assert (first.answer, first.searches) == (None, ())
    assert (second.question, second.outcome) == (PARKING, Outcome.ANSWERED)
    assert committed(data_root) == asked.replace(
        question_line(PARKING, DAY + timedelta(1)),
        fact("North Shore Lodge has free guest parking.", night(0), "W2"),
    )

    research_on(night(1))

    assert committed(data_root).splitlines()[-2] == fact(FOUND, night(1), "W3")


# Every lookup settles (#221): played over many nights, each question is answered, marked no
# answer, or stops being sent, within a bound the rules set, however the worker behaves and
# whatever day its line says it was asked.


class PowerCut(BaseException):
    """The step dies mid-session, as at a power cut, leaving the session's record as sent."""


SEARCHED = (WorkerSearch(query="North Shore Lodge Duluth", links=(LODGE.url,)),)
BEHAVIOURS: dict[str, WorkerReply | WorkerFailure | PowerCut] = {
    "answers": WorkerReply(
        reported={"found": True, "answer": FOUND, "sources": [LODGE.model_dump()]},
        searches=SEARCHED,
        web_search_requests=1,
    ),
    "finds nothing": WorkerReply(
        reported={"found": False, "answer": "", "sources": []},
        searches=SEARCHED,
        web_search_requests=1,
    ),
    "answers out of form": WorkerReply(
        reported={"found": True, "answer": "The lodge " + "a" * 291, "sources": []},
        searches=SEARCHED,
        web_search_requests=1,
    ),
    "fails": WorkerFailure("the worker's session could not run or failed"),
    "crashes": PowerCut(),
}
"""What a session gives back, as the worker gives it, or the step dying in it."""


class Worker:
    """The research worker: for each question, one behaviour a session (`BEHAVIOURS`), in
    turn and round again, counting each question's sessions by night."""

    def __init__(self, behaviours: dict[str, tuple[str, ...]]) -> None:
        self.behaviours = behaviours
        self.sessions: Counter[tuple[str, date]] = Counter()

    def ready(self) -> None:
        pass

    def ask(self, question: str, day: date) -> WorkerReply | WorkerFailure:
        turn = sum(n for (asked, _), n in self.sessions.items() if asked == question)
        self.sessions[(question, day)] += 1
        cycle = self.behaviours[question]
        reply = BEHAVIOURS[cycle[turn % len(cycle)]]
        if isinstance(reply, PowerCut):
            raise PowerCut
        return reply


Lines = dict[str, list[tuple[str, int, tuple[str, ...]]]]
"""By page, each question line: its question, its asked date as nights after the first night
the step runs (negative before it), and the worker's behaviours for the question."""

SETTLING: dict[str, tuple[Lines, int]] = {
    # Each case's lines, and its reuse window in days.
    "fails, asked before the first night": ({PAGE: [(CHECK_IN, -11, ("fails",))]}, 7),
    "fails, asked on the first night": ({PAGE: [(CHECK_IN, 0, ("fails",))]}, 7),
    "fails, asked a night after the first": ({PAGE: [(CHECK_IN, 1, ("fails",))]}, 7),
    "fails, asked two nights after the first": ({PAGE: [(CHECK_IN, 2, ("fails",))]}, 7),
    "fails, asked a year later": ({PAGE: [(CHECK_IN, 365, ("fails",))]}, 7),
    "answers out of form": ({PAGE: [(CHECK_IN, -11, ("answers out of form",))]}, 7),
    "crashes the step": ({PAGE: [(CHECK_IN, -11, ("crashes",))]}, 7),
    "crashes the step, asked a year later": ({PAGE: [(CHECK_IN, 365, ("crashes",))]}, 7),
    "crashes the step in the re-ask": (
        {PAGE: [(CHECK_IN, -11, ("answers out of form", "crashes"))]},
        7,
    ),
    "crashes the step, then fails": ({PAGE: [(CHECK_IN, -11, ("crashes", "fails"))]}, 7),
    "fails, then answers": ({PAGE: [(CHECK_IN, -11, ("fails", "answers"))]}, 7),
    "fails, then finds nothing, asked a night after the first": (
        {PAGE: [(CHECK_IN, 1, ("fails", "finds nothing"))]},
        1,
    ),
    "answers while one asked later crashes the step, the window a day": (
        {PAGE: [(CHECK_IN, -11, ("answers",)), (PARKING, -10, ("crashes",))]},
        1,
    ),
    "answers while one asked later crashes the step, the window a week": (
        {PAGE: [(CHECK_IN, -11, ("answers",)), (PARKING, -10, ("crashes",))]},
        7,
    ),
    "crashes the step before one asked later that fails": (
        {PAGE: [(CHECK_IN, -11, ("crashes",)), (PARKING, -10, ("fails",))]},
        7,
    ),
    "on two pages, asked a year later on one, and fails": (
        {PAGE: [(CHECK_IN, 365, ("fails",))], SECOND_PAGE: [(CHECK_IN, -2, ("fails",))]},
        7,
    ),
    "on two pages, asked later on one, fails and then answers": (
        {
            PAGE: [(CHECK_IN, 2, ("fails", "answers"))],
            SECOND_PAGE: [(CHECK_IN, -2, ("fails", "answers"))],
        },
        1,
    ),
}


def nights_allowed(asked: int) -> int:
    """The most nights a question whose earliest line is `asked` nights after the first night
    is sent on, alone in its case: `FAILED_NIGHTS`, and up to `FAILED_NIGHTS - 1` more when
    that day comes after the first night and before the question could settle, since the
    failures before the day it was asked stop counting then."""
    return FAILED_NIGHTS + (FAILED_NIGHTS - 1 if 0 < asked < FAILED_NIGHTS else 0)


@pytest.mark.parametrize("case", SETTLING, ids=list(SETTLING))
def test_every_question_settles_and_stops_being_sent_within_its_bound(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, case: str
):
    """The bound: a question is sent on at most `nights_allowed` nights for each question of
    its case (one asked earlier that crashes the step holds back the ones after it, and an
    answer it keeps from being recorded is sent again past a short window), and at most twice
    a night (a re-ask). Within the sum of its questions' `nights_allowed` nights and one more,
    every question's lines are settled on every page asking it, as its fact line or marked no
    answer, and nothing is sent again."""
    lines, reuse_days = SETTLING[case]
    ask(data_root, question_line(CHECK_IN))
    for path, asking in lines.items():
        text = page(*(question_line(question, night(day)) for question, day, _ in asking))
        edit(data_root, text.replace("# Kim wedding", f"# {path}"), path)
    behaviours = {q: cycle for asking in lines.values() for q, _, cycle in asking}
    earliest = {q: min(d for a in lines.values() for o, d, _ in a if o == q) for q in behaviours}
    allowed = {q: len(behaviours) * nights_allowed(earliest[q]) for q in behaviours}
    settles_by = sum(nights_allowed(day) for day in earliest.values())
    worker = Worker(behaviours)
    monkeypatch.setattr(
        research_step, "research_worker", lambda config: contextlib.nullcontext(worker)
    )
    monkeypatch.setenv("PA_RESEARCH_REUSE_DAYS", str(reuse_days))

    for n in range(settles_by + 1):
        with contextlib.suppress(PowerCut):
            research_on(night(n))

    waiting = [a for a in asked_questions(DataRoot(data_root).wiki) if a.question.no_answer is None]
    assert waiting == []
    answered = {r.id: r.question for r in records(data_root) if r.outcome is Outcome.ANSWERED}
    for path, asking in lines.items():
        settled: set[str | None] = set()
        for line in committed(data_root, path).splitlines():
            if fact := parse_fact(line):
                settled.add(answered.get(fact.lookup))
            elif (question := parse_question(line)) and question.no_answer:
                settled.add(question.question)
        assert settled == {question for question, _, _ in asking}, path
    for question in behaviours:
        by_night = [n for (asked, _), n in worker.sessions.items() if asked == question]
        assert len(by_night) <= allowed[question], (question, by_night)
        assert max(by_night) <= 2, (question, by_night)
    # Nothing is sent once they have settled.
    sent = worker.sessions.total()
    for n in range(settles_by + 1, settles_by + 4):
        research_on(night(n))
    assert worker.sessions.total() == sent
    # The recordings kept the wiki to lint, but for the asked dates the case wrote later
    # than today, and only a step that died left a record as sent.
    assert [e for e in lint_errors(data_root) if "a day after today" not in e] == []
    stopped = {r.question for r in records(data_root) if r.outcome is Outcome.SENT}
    assert all("crashes" in behaviours[question] for question in stopped)


@pytest.mark.parametrize(
    "behaviours",
    [("fails",), ("finds nothing",), ("answers out of form",), ("crashes",), ("fails", "answers")],
    ids=lambda behaviours: ", then ".join(behaviours),
)
def test_a_question_asked_again_under_its_fact_settles_within_its_bound(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, behaviours: tuple[str, ...]
):
    """A re-check: the fact's own lookup doesn't settle the question asked again under it, so
    it is sent, and within `FAILED_NIGHTS` nights it is answered, its new fact line replacing
    the old, or marked no answer under the old fact, which stands."""
    asked = ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered(EARLIER)})
    research_on(night(0))
    old = fact(EARLIER, night(0), "W1")
    edit(
        data_root,
        asked.replace(question_line(CHECK_IN), f"{old}\n{question_line(CHECK_IN, night(20))}"),
    )
    worker = Worker({CHECK_IN: behaviours})
    monkeypatch.setattr(
        research_step, "research_worker", lambda config: contextlib.nullcontext(worker)
    )

    for n in range(20, 20 + FAILED_NIGHTS + 1):
        with contextlib.suppress(PowerCut):
            research_on(night(n))

    assert [
        a for a in asked_questions(DataRoot(data_root).wiki) if a.question.no_answer is None
    ] == []
    external = [
        line for line in committed(data_root).splitlines() if "[web:" in line or "[needs" in line
    ]
    if "answers" in behaviours:
        [line] = external
        recorded = parse_fact(line)
        assert recorded is not None and recorded.lookup != "W1"
        assert line.startswith(fact(FOUND, recorded.retrieved, recorded.lookup))
    else:
        assert external[0] == old
        [question] = [parse_question(line) for line in external[1:]]
        assert question is not None and question.no_answer is not None
    by_night = list(worker.sessions.values())
    assert len(by_night) <= FAILED_NIGHTS and max(by_night) <= 2, by_night
    sent = worker.sessions.total()
    for n in range(20 + FAILED_NIGHTS + 1, 20 + FAILED_NIGHTS + 4):
        research_on(night(n))
    assert worker.sessions.total() == sent
    # The recordings kept the wiki to lint, but for the asked date, later than the clock's
    # today, that lint here is told.
    assert [e for e in lint_errors(data_root) if "a day after today" not in e] == []


# The worker's sandbox (#226)


def stand_in_sandbox(directory: Path, claude: Path) -> Path:
    """A sandbox that "shares" the step's project by symbolic link at `directory / "vm" /
    "research"`, records each command but `claude` to `sandbox.jsonl`, and runs the stand-in
    `claude` there. As in a VM, `claude` runs apart from the command that started it, so killing
    that command doesn't kill it; `kill` does, recording whether the session was still alive.
    `sandbox-fail` holding a command's name, one a line, makes that command fail."""
    script = directory / "sandbox"
    script.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            f"""\
            import json, os, signal, subprocess, sys
            from pathlib import Path
            HERE = Path({str(directory)!r})
            CLAUDE = {str(claude)!r}
            """
        )
        + textwrap.dedent(
            """\
            command, *args = sys.argv[1:]
            vm = HERE / "vm"
            if command == "kill":
                pid = int((HERE / "claude.pid").read_text())
                try:
                    os.kill(pid, signal.SIGKILL)
                    args = ["alive"]
                except ProcessLookupError:
                    args = ["dead"]
            if command != "claude":
                with (HERE / "sandbox.jsonl").open("a") as log:
                    log.write(json.dumps([command, *args]) + "\\n")
            failing = HERE / "sandbox-fail"
            if failing.exists() and command in failing.read_text().split():
                print(f"the sandbox can't {command}", file=sys.stderr)
                sys.exit(1)
            if command == "start":
                vm.mkdir()
                (vm / "research").symlink_to(args[0])
                modes = {p.name: oct(p.stat().st_mode & 0o777)
                         for p in [Path(args[0]), *Path(args[0]).rglob("*")]}
                (HERE / "shared-modes.json").write_text(json.dumps(modes))
            elif command == "stop":
                if vm.exists():
                    for link in vm.iterdir():
                        link.unlink()
                    vm.rmdir()
            elif command == "claude":
                output = HERE / "claude.out"
                with output.open("w") as out:
                    session = subprocess.Popen([CLAUDE, *args], cwd=vm / "research",
                                               stdout=out, start_new_session=True)
                    (HERE / "claude.pid").write_text(str(session.pid))
                    code = session.wait()
                sys.stdout.write(output.read_text())
                sys.exit(code)
            """
        )
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


@pytest.fixture
def sandbox(data_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The worker configured with a stand-in sandbox and no command of its own; the sandbox's
    commands are logged in the returned file."""
    claude = Path(os.environ["PA_RESEARCH_COMMAND"])
    monkeypatch.delenv("PA_RESEARCH_COMMAND")
    monkeypatch.setenv("PA_RESEARCH_SANDBOX", str(stand_in_sandbox(tmp_path, claude)))
    return tmp_path / "sandbox.jsonl"


def sandbox_commands(log: Path) -> list[list[str]]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_a_step_in_the_sandbox_starts_it_before_the_first_question_and_stops_it_after_the_last(
    data_root: Path, sandbox: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    # A checkout made with a umask that leaves its files to the devbox user alone.
    checkout = tmp_path / "checkout" / "research-worker"
    shutil.copytree(research_project.RESEARCH_PROJECT, checkout)
    (checkout / "CLAUDE.md").chmod(0o600)
    checkout.chmod(0o700)
    monkeypatch.setattr(research_project, "RESEARCH_PROJECT", checkout)
    ask(data_root, question_line(CHECK_IN), question_line(PARKING))
    replies(data_root, {CHECK_IN: answered(), PARKING: answered("The lodge has free parking.")})

    assert research() == 0

    [start, stop] = sandbox_commands(sandbox)
    assert stop == ["stop"]
    command, project = start
    assert command == "start"
    assert not Path(project).is_relative_to(data_root)
    # Both sessions ran there, in the worker's project as the sandbox shared it.
    first, second = sessions(data_root, "research")
    for session in (first, second):
        assert Path(session["cwd"]) == Path(project).resolve()
        assert session["cwd_entries"] == ["CLAUDE.md"]
    assert [lookup.outcome for lookup in records(data_root)] == [Outcome.ANSWERED] * 2
    # The worker's user in the VM isn't the devbox's: the project is readable to all.
    modes = json.loads((tmp_path / "shared-modes.json").read_text())
    assert modes == {"project": "0o755", "CLAUDE.md": "0o644"}
    # The project went with the step.
    assert not Path(project).exists()


def test_a_step_with_nothing_to_send_never_starts_the_sandbox(data_root: Path, sandbox: Path):
    ask(data_root)

    assert research() == 0

    assert sandbox_commands(sandbox) == []


def test_a_timed_out_session_is_killed_in_the_sandbox_before_the_step_goes_on(
    data_root: Path, sandbox: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    ask(data_root, question_line(CHECK_IN), question_line(PARKING))
    replies(
        data_root,
        {CHECK_IN: {**answered(), "sleep": 30}, PARKING: answered("The lodge has free parking.")},
    )
    monkeypatch.setenv("PA_RESEARCH_TIMEOUT_SECONDS", "1")

    assert research() == 0

    # Killed while it still ran, before the next question was sent.
    assert sandbox_commands(sandbox) == [
        ["start", sandbox_commands(sandbox)[0][1]],
        ["kill", "alive"],
        ["stop"],
    ]
    assert [session["question"] for session in sessions(data_root, "research")] == [
        CHECK_IN,
        PARKING,
    ]
    [timed_out, answered_after] = records(data_root)
    assert timed_out.failure == "the worker's session ran out of time (1 seconds)"
    assert answered_after.outcome is Outcome.ANSWERED


def test_a_sandbox_that_fails_to_start_sends_nothing_and_is_still_taken_down(
    data_root: Path, sandbox: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    replies(data_root, {CHECK_IN: answered()})
    (tmp_path / "sandbox-fail").write_text("start")

    assert research() == 1

    assert "research worker's sandbox failed to start" in capsys.readouterr().err
    assert [command for command, *_ in sandbox_commands(sandbox)] == ["start", "stop"]
    assert sessions(data_root, "research") == []
    assert commits(data_root) == before
    # Nothing left the devbox, so the log says nothing did: no record stands as sent, and no
    # night counts as the question's failure.
    assert records(data_root) == ()


def test_a_question_whose_step_found_the_sandbox_down_is_sent_whole_the_next_time(
    data_root: Path, sandbox: Path, tmp_path: Path
):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered()})
    failing = tmp_path / "sandbox-fail"
    failing.write_text("start")
    for _ in range(FAILED_NIGHTS):
        assert research() == 1
    failing.unlink()

    assert research() == 0

    [lookup] = records(data_root)
    assert lookup.outcome is Outcome.ANSWERED
    assert parse_fact(committed(data_root).splitlines()[-1]) is not None


def test_a_sandbox_that_fails_to_stop_fails_the_step_and_the_log_keeps_its_answers(
    data_root: Path, sandbox: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered()})
    (tmp_path / "sandbox-fail").write_text("stop")

    assert research() == 1

    assert "research worker's sandbox failed to stop" in capsys.readouterr().err
    [lookup] = records(data_root)
    assert lookup.outcome is Outcome.ANSWERED


def test_a_sandbox_that_fails_to_start_then_to_stop_reports_both_the_start_first(
    data_root: Path, sandbox: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    ask(data_root, question_line(CHECK_IN))
    replies(data_root, {CHECK_IN: answered()})
    (tmp_path / "sandbox-fail").write_text("start\nstop\n")

    assert research() == 1

    err = capsys.readouterr().err
    assert "research worker's sandbox failed to start" in err
    assert err.index("failed to start") < err.index("failed to stop")


def test_a_failed_recording_stays_the_steps_error_when_the_sandbox_then_fails_to_stop(
    data_root: Path,
    sandbox: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
):
    """The recording's error is kept under the data root, with the stop's failure after it."""

    def failed_recording(*, worker: Any, **_: Any) -> None:
        worker.sandbox.start()
        raise LibrarianRunError("the recording has 1 lint errors:\n- a fictional finding")

    monkeypatch.setattr(research_step, "run_research", failed_recording)
    ask(data_root, question_line(CHECK_IN))
    (tmp_path / "sandbox-fail").write_text("stop")

    assert research() == 1

    err = capsys.readouterr().err
    assert "the run failed and was discarded" in err
    assert "research worker's sandbox failed to stop" in err
    kept = (DataRoot(data_root).run_errors / research_step.RESEARCH_ERROR).read_text()
    assert kept.index("the recording has 1 lint errors") < kept.index("failed to stop")


def test_a_configured_command_overrides_the_sandboxs_own():
    environ = {"PA_RESEARCH_SANDBOX": "deploy/home/research-sandbox.sh --quiet"}

    config = load_research_config(environ)
    assert config.command == ("deploy/home/research-sandbox.sh", "--quiet", "claude")
    assert config.sandbox == ("deploy/home/research-sandbox.sh", "--quiet")
    environ["PA_RESEARCH_COMMAND"] = "claude"
    assert load_research_config(environ).command == ("claude",)
    assert load_research_config({}).sandbox is None
    assert load_research_config({}).command is None
