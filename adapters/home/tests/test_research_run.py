"""`pa research run`: the research step over a temporary data root, through the stand-in
`claude` (the conftest at the repository root says what it does and how it's scripted) (#220).

Each test builds a wiki with a librarian run whose consolidation asks questions on a page,
scripts the worker's answer to each question, and runs the command. The tests assert on the
wiki, its git history, the research log, and what each worker session was given. Everything
here is fictional.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
from datetime import date, datetime, time, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from pa_core.librarian.lint import Thresholds, lint
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research_log import ExternalFacts, Lookup, Outcome, Search, Source
from pa_core.librarian.session import LibrarianRunError
from pa_core.owner import Owner
from pa_home import research as research_step
from pa_home import research_project
from pa_home.cli import main
from pa_home.config import DataRoot, load_research_config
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


def replies(data_root: Path, by_question: dict[str, dict[str, Any]]) -> None:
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
    "found nothing": (SEARCHED_NOTHING, Outcome.NO_ANSWER, None),
    "too long": (answered("The lodge " + "a" * 290 + "."), Outcome.FAILED, "301 characters"),
    "names a site": (
        answered("The lodge.example.com page gives 4 p.m."),
        Outcome.FAILED,
        "address",
    ),
    "from memory": (MEMORY, Outcome.FAILED, "no search ran"),
    "a source no search returned": (UNRETURNED, Outcome.FAILED, "isn't among the links"),
    "a denied search": (DENIED, Outcome.FAILED, "no search ran"),
    "no answer given": (NO_ANSWER_GIVEN, Outcome.FAILED, "shape"),
    "the session failed": ({"fail": "Something went wrong"}, Outcome.FAILED, "failed"),
}


@pytest.mark.parametrize("case", NOT_CLEAN, ids=list(NOT_CLEAN))
def test_a_lookup_that_doesnt_go_cleanly_is_logged_and_its_line_stays(data_root: Path, case: str):
    asked = ask(data_root, question_line(CHECK_IN))
    before = commits(data_root)
    reply, outcome, why = NOT_CLEAN[case]
    replies(data_root, {CHECK_IN: reply})

    assert research() == 0

    [lookup] = records(data_root)
    assert (lookup.question, lookup.outcome) == (CHECK_IN, outcome)
    assert (lookup.answer, lookup.retrieved, lookup.sources) == (None, None, ())
    if why is None:
        assert lookup.failure is None
    else:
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
