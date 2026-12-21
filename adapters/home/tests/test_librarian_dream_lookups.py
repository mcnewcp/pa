"""Dreaming over the External facts sections (#225): a question that got no answer is a
candidate, and so is an external fact that may need checking again.

Whole dreaming runs over a temporary data root, through the stand-in `claude` (the conftest at
the repository root says what it does and how it's scripted). Each test builds a wiki with a
librarian run, then gives its pages the lines the research step would have left there (a
marked question, a fact line written from the research log), in a commit of the run's, as the
host's recording would. Everything here is fictional.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.librarian.research_log import Lookup, Outcome, Source
from pa_home.cli import main
from pa_home.config import DataRoot
from pa_home.librarian_project import LIBRARIAN_PROJECT
from pa_home.research_log import FilesystemResearchLog

CHICAGO = ZoneInfo("America/Chicago")
TODAY = datetime.now(CHICAGO).date()
"""Runs are told the clock, so the wiki is dated by it."""


def days_ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


def mailed(days: int, clock: str) -> str:
    moment = datetime.combine(TODAY - timedelta(days=days), time.fromisoformat(clock), CHICAGO)
    return format_datetime(moment)


HOTEL = "gmail_9ff7394d0df8584d"
"""The id of the hotel email's episode, which the pages' lines cite."""
HOTEL_DAY, ROOM_LIST_DAY = days_ago(12), days_ago(10)


def email(
    *,
    message_id: str = "wedding-0001@example.net",
    labels: str = "Inbox",
    date: str = mailed(12, "21:30"),
    sender: str = "David Kim <dkim@example.net>",
    to: str = "Argus McNevans <argus@example.com>",
    subject: str = "Hotel block",
    body: str = "The hotel block at North Shore Lodge closes on Oct 9.",
) -> bytes:
    return (
        f"X-Gmail-Labels: {labels}\r\n"
        f"Message-ID: <{message_id}>\r\n"
        f"Date: {date}\r\n"
        f"From: {sender}\r\n"
        f"To: {to}\r\n"
        f"Subject: {subject}\r\n"
        'Content-Type: text/plain; charset="utf-8"\r\n'
        "\r\n"
        f"{body}\r\n"
    ).encode()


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
        "PA_LIBRARIAN_MAX_TURNS",
        "PA_LIBRARIAN_TIMEOUT_SECONDS",
        "PA_LIBRARIAN_PAGE_THRESHOLD",
        "PA_LIBRARIAN_LOOP_AGE_DAYS",
        "PA_LIBRARIAN_STALE_LATER_DAYS",
        "PA_LIBRARIAN_QUIET_DAYS",
        "PA_LIBRARIAN_CANDIDATE_CAP",
        "PA_LIBRARIAN_NEW_QUESTIONS",
        "PA_LIBRARIAN_WAITING_QUESTIONS",
        "PA_LIBRARIAN_FACT_RECHECK_DAYS",
        "PA_LIBRARIAN_FACT_NEAR_DAYS",
        "PA_LIBRARIAN_FACT_OLD_DAYS",
        "PA_LIBRARIAN_SANDBOX",
    ):
        monkeypatch.delenv(var, raising=False)
    return root


def ingest(data_root: Path, payloads: dict[str, bytes]) -> None:
    for name, payload in payloads.items():
        target = data_root / "inbox" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    assert main(["ingest"]) == 0


def script(data_root: Path, **phases: list[dict]) -> None:
    (data_root.parent / "script.json").write_text(json.dumps(phases))


def sessions(data_root: Path, phase: str) -> list[dict]:
    log = data_root.parent / "sessions.jsonl"
    records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return [record for record in records if record["phase"] == phase]


def dream() -> int:
    return main(["librarian", "dream"])


def git(data_root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", f"--git-dir={data_root / 'wiki.git'}", f"--work-tree={data_root / 'wiki'}", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def commit_messages(data_root: Path) -> list[str]:
    """Every commit's message, newest first."""
    return [m.strip() for m in git(data_root, "log", "--format=%B%x00").split("\0") if m.strip()]


def committed(data_root: Path, path: str) -> str:
    return git(data_root, "show", f"HEAD:{path}")


def run_error(data_root: Path) -> str:
    kept = sorted((data_root / "run-errors").glob("*.txt"), key=lambda file: file.stat().st_mtime)
    return kept[-1].read_text()


def listed(data_root: Path) -> list[list[str]]:
    """The candidates each dreaming run was offered, oldest run first, each as its commit
    lists it: its id, kind, subject, and outcome."""
    runs = [m for m in commit_messages(data_root) if m.startswith("dreaming run:")]
    return [
        [line.removeprefix("- ") for line in run.split("\n\n")[1].splitlines()[1:]]
        for run in reversed(runs)
    ]


PERSON, TOPIC = "people/david-kim.md", "topics/wedding.md"
AHEAD = days_ago(-30)
"""A day well ahead, past any near date: a loop estimated for it is placed, and near nothing."""
ROOM_LIST = f"- [ ] [[david-kim]] → me: the room list · asked {days_ago(1)} · due ~{AHEAD} [ep:"


def wedding_pages(*external: str, loop: str | None = None) -> dict[str, str]:
    """Dave's page and his wedding's, with nothing for dreaming to judge, the wedding's page
    ending with the `external` lines in its External facts section, when there are any."""
    section = (
        "\n## External facts\n" + "".join(f"{line}\n" for line in external) if external else ""
    )
    the_loop = loop if loop is not None else f"{ROOM_LIST}{HOTEL}]"
    return {
        PERSON: (
            "---\ntype: person\naliases: [Dave]\nstatus: active\n"
            "summary: Old friend, getting married on Oct 24.\n"
            f"updated: {ROOM_LIST_DAY}\nemails: [dkim@example.net]\n---\n# David Kim\n\n"
            f"## Current state\nGetting married on Oct 24 [ep:{HOTEL}].\n\n## Open loops\n\n"
            "## Notes\n"
        ),
        TOPIC: (
            "---\ntype: topic\naliases: [Dave's wedding]\nstatus: active\n"
            f"summary: Dave's wedding on Oct 24.\nupdated: {ROOM_LIST_DAY}\n---\n# Wedding\n\n"
            "## Current state\nThe hotel block at North Shore Lodge closes on Oct 9 "
            f"[ep:{HOTEL}].\n\n## Decisions\n\n## Open loops\n{the_loop}\n\n## Notes\n{section}"
        ),
    }


LINKS = {"Hotel block": ["david-kim", "wedding"], "Room list": ["david-kim", "wedding"]}


def linked(day: str, *slugs: str) -> dict:
    """The stand-in's action logging an observation on `day` that links `slugs`."""
    links = " and ".join(f"[[{slug}]]" for slug in slugs)
    return {"append": f"days/{day}.md", "text": f"- a note about {links} [ep:{HOTEL}]\n"}


def run_with_pages(data_root: Path, logged: Sequence[dict] = ()) -> None:
    """A librarian run over the hotel email and the room list the owner sent, writing the
    wedding pages with no External facts, and logging `logged` (`linked` actions) too."""
    ingest(
        data_root,
        {
            "gmail/hotel.eml": email(),
            "gmail/room-list.eml": email(
                message_id="wedding-0002@example.net",
                labels="Sent",
                date=mailed(10, "09:00"),
                sender="Argus McNevans <argus@example.com>",
                to="David Kim <dkim@example.net>",
                subject="Room list",
                body="Here is the room list.",
            ),
        },
    )
    script(
        data_root,
        observation=[{"observe": True, "links": LINKS}, *logged],
        consolidation=[{"write": p, "text": t} for p, t in wedding_pages().items()],
    )
    assert main(["librarian", "run"]) == 0


def recorded(data_root: Path, pages: dict[str, str]) -> None:
    """The wiki's last commit with `pages` as they are, as the research step's recording would
    have left them."""
    for path, text in pages.items():
        (data_root / "wiki" / path).write_text(text)
    git(data_root, "commit", "-q", "--amend", "--no-edit", "-a")


def answered(data_root: Path, question: str, answer: str, retrieved: date) -> str:
    """`question`'s answer, written to the research log as retrieved on `retrieved`; returns
    the fact line the host writes from it."""
    research = FilesystemResearchLog(DataRoot(data_root).research_log)
    lookup = Lookup(
        id=research.next_id(),
        question=question,
        sent_at=datetime.combine(retrieved, time(8), UTC),
        outcome=Outcome.ANSWERED,
        answer=answer,
        retrieved=retrieved,
        sources=(Source(title="North Shore Lodge", url="https://lodge.example.com/"),),
    )
    research.write(lookup)
    assert lookup.fact is not None
    return lookup.fact.line


def asking(question: str, asked: str = days_ago(5), no_answer: str | None = None) -> str:
    """A question line, marked with the day it got no answer when it did."""
    marked = f" · no answer {no_answer}" if no_answer else ""
    return f"- [needs lookup: {question}] · asked {asked}{marked} [ep:{HOTEL}]"


def reporting(*outcomes: dict) -> dict:
    return {"outcomes": list(outcomes)}


def dismissed(*ids: str) -> dict:
    return reporting(*({"candidate": name, "outcome": "dismissed"} for name in ids))


def applied(name: str, *pages: str) -> dict:
    return {"candidate": name, "outcome": "applied", "pages": list(pages)}


CHECK_IN = "What time is check-in at North Shore Lodge in Duluth?"
PARKING = "Does North Shore Lodge in Duluth have guest parking?"


# A question that got no answer.


def warnings(data_root: Path) -> list[dict]:
    """The lint warnings a librarian run over a new email hands its consolidation."""
    ingest(data_root, {"gmail/gift.eml": email(message_id="gift@example.net", subject="Gift")})
    script(data_root, observation=[{"observe": True, "links": {"Gift": ["david-kim"]}}])
    assert main(["librarian", "run"]) == 0
    return sessions(data_root, "consolidation")[-1]["warnings"]


def test_a_question_marked_no_answer_is_a_warning_and_a_needs_lookup_candidate(data_root: Path):
    run_with_pages(data_root)
    unanswered = asking(CHECK_IN, no_answer=days_ago(4))
    recorded(data_root, wedding_pages(unanswered))

    assert [(w["path"], w["line"]) for w in warnings(data_root)] == [(TOPIC, 21)]
    script(data_root, dreaming=[dismissed("c01")])
    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    assert session["candidates"] == [
        {
            "id": "c01",
            "kind": "needs-lookup",
            "pages": [TOPIC],
            "path": TOPIC,
            "line": 21,
            "message": f"a question that got no answer: asked {days_ago(5)}, and marked no "
            f"answer {days_ago(4)}",
            "question": CHECK_IN,
        }
    ]
    message = commit_messages(data_root)[0]
    assert "Lint-Warnings: 1" in message
    assert f"- c01 · needs-lookup · {TOPIC} [question: {CHECK_IN}] · dismissed" in message


def test_a_wiki_whose_questions_all_wait_has_no_warning_and_no_candidate(data_root: Path):
    run_with_pages(data_root)
    recorded(data_root, wedding_pages(asking(CHECK_IN), asking(PARKING, asked=days_ago(0))))

    assert warnings(data_root) == []
    history = commit_messages(data_root)
    assert dream() == 0
    assert sessions(data_root, "dreaming") == []
    assert commit_messages(data_root) == history


def test_two_questions_without_an_answer_on_one_page_are_two_candidates_dismissed_apart(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    # One candidate a run, so the first run judges one question and the next run the other.
    monkeypatch.setenv("PA_LIBRARIAN_CANDIDATE_CAP", "1")
    run_with_pages(data_root)
    marked = (asking(CHECK_IN, no_answer=days_ago(4)), asking(PARKING, no_answer=days_ago(4)))
    recorded(data_root, wedding_pages(*marked))
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0
    # The dismissed question is held back, and the other one on its page isn't.
    assert dream() == 0

    assert listed(data_root) == [
        [f"c01 · needs-lookup · {TOPIC} [question: {CHECK_IN}] · dismissed"],
        [f"c01 · needs-lookup · {TOPIC} [question: {PARKING}] · dismissed"],
    ]


# An external fact to check again.

CHECKED_IN = "Check-in at North Shore Lodge is at 4 pm."
NEAR = days_ago(-10)
"""A day within the next 14."""


def loop_due(due: str) -> str:
    """The wedding's loop, placed in time by `due` (`due <day>` or `due ~<day>`)."""
    return f"- [ ] [[david-kim]] → me: the room list · asked {days_ago(1)} · {due} [ep:{HOTEL}]"


# Each wiki: how old its fact is, the wedding's loop, the day logs the librarian run logs, and
# the candidate's message when the fact is offered (None when it isn't).
RECHECKS = {
    "a week old, with a loop on its page given as due within 14 days": (
        7,
        loop_due(f"due {NEAR}"),
        (),
        f"an external fact retrieved {days_ago(7)}, 7 days ago, on a page with a loop due {NEAR}",
    ),
    "a week old, with a loop on its page estimated within 14 days": (
        7,
        loop_due(f"due ~{NEAR}"),
        (),
        f"an external fact retrieved {days_ago(7)}, 7 days ago, on a page with a loop due ~{NEAR}",
    ),
    "a week old, with a day log within 14 days linking its page": (
        7,
        None,
        (linked(NEAR, "wedding"),),
        f"an external fact retrieved {days_ago(7)}, 7 days ago, on a page the day log of {NEAR} "
        "links",
    ),
    "a week old, with nothing within 14 days": (7, None, (linked(days_ago(-15), "wedding"),), None),
    "six days old, with a loop on its page due within 14 days": (
        6,
        loop_due(f"due {NEAR}"),
        (),
        None,
    ),
    "a week old, with a loop on its page due 15 days ahead": (
        7,
        loop_due(f"due {days_ago(-15)}"),
        (),
        None,
    ),
    "180 days old": (180, None, (), f"an external fact retrieved {days_ago(180)}, 180 days ago"),
    "179 days old": (179, None, (), None),
}


@pytest.mark.parametrize("wiki", RECHECKS, ids=list(RECHECKS))
def test_an_external_fact_is_offered_for_a_recheck_when_old_enough_and_near_a_date(
    data_root: Path, wiki: str
):
    age, loop, logged, message = RECHECKS[wiki]
    run_with_pages(data_root, logged)
    fact = answered(data_root, CHECK_IN, CHECKED_IN, TODAY - timedelta(days=age))
    recorded(data_root, wedding_pages(fact, loop=loop))
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0

    offered = [candidate for s in sessions(data_root, "dreaming") for candidate in s["candidates"]]
    if message is None:
        assert offered == []
    else:
        assert offered == [
            {
                "id": "c01",
                "kind": "fact-recheck",
                "pages": [TOPIC],
                "path": TOPIC,
                "line": 21,
                "message": message,
                "question": CHECK_IN,
            }
        ]


def near_fact(data_root: Path) -> tuple[str, str]:
    """A wiki whose one candidate is its week-old fact, with a loop due within 14 days on its
    page: the fact line, and the page."""
    run_with_pages(data_root)
    fact = answered(data_root, CHECK_IN, CHECKED_IN, TODAY - timedelta(days=7))
    page = wedding_pages(fact, loop=loop_due(f"due {NEAR}"))[TOPIC]
    recorded(data_root, {TOPIC: page})
    return fact, page


def test_an_applied_recheck_adds_the_question_under_the_fact_and_leaves_the_fact(
    data_root: Path,
):
    fact, page = near_fact(data_root)
    again = asking(CHECK_IN, asked=days_ago(0))
    asked_again = page.replace(fact, f"{fact}\n{again}")
    script(
        data_root,
        dreaming=[{"write": TOPIC, "text": asked_again}, reporting(applied("c01", TOPIC))],
    )

    assert dream() == 0

    assert committed(data_root, TOPIC) == asked_again
    [session] = sessions(data_root, "dreaming")
    assert "--resume" not in session["argv"]
    assert listed(data_root) == [
        [f"c01 · fact-recheck · {TOPIC} [question: {CHECK_IN}] · applied: {TOPIC}"]
    ]


def test_an_applied_recheck_may_remove_the_fact(data_root: Path):
    fact, page = near_fact(data_root)
    # The section's one line goes, and its heading with it.
    removed = page.replace(f"\n## External facts\n{fact}\n", "")
    script(
        data_root, dreaming=[{"write": TOPIC, "text": removed}, reporting(applied("c01", TOPIC))]
    )

    assert dream() == 0

    assert committed(data_root, TOPIC) == removed


ASKED_WRONG = {
    "in other words": lambda fact: (
        f"{fact}\n{asking('When is check-in at the lodge?', days_ago(0))}"
    ),
    "on another day": lambda fact: f"{fact}\n{asking(CHECK_IN, days_ago(1))}",
    "above the fact": lambda fact: f"{asking(CHECK_IN, days_ago(0))}\n{fact}",
}


@pytest.mark.parametrize("wrong", ASKED_WRONG, ids=list(ASKED_WRONG))
def test_an_applied_recheck_that_doesnt_ask_again_under_the_fact_resumes_the_session(
    data_root: Path, wrong: str
):
    fact, page = near_fact(data_root)
    asked_again = page.replace(fact, f"{fact}\n{asking(CHECK_IN, asked=days_ago(0))}")
    script(
        data_root,
        dreaming=[
            {"write": TOPIC, "text": page.replace(fact, ASKED_WRONG[wrong](fact))},
            reporting(applied("c01", TOPIC)),
        ],
        dreaming_resume=[{"write": TOPIC, "text": asked_again}, reporting(applied("c01", TOPIC))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert (
        f"c01 is applied, but {TOPIC} doesn't ask again under its fact line: "
        f"`- [needs lookup: {CHECK_IN}] · asked {days_ago(0)} [ep:<id>]`"
    ) in resumed["prompt"]
    assert committed(data_root, TOPIC) == asked_again


UNANSWERED = asking(CHECK_IN, no_answer=days_ago(4))
SETTLED = {
    "reworded": lambda page: page.replace(
        UNANSWERED, asking("When does North Shore Lodge in Duluth open for check-in?", days_ago(0))
    ),
    "removed": lambda page: page.replace(f"\n## External facts\n{UNANSWERED}\n", ""),
    "answered from an episode": lambda page: page.replace(
        f"\n## External facts\n{UNANSWERED}\n", ""
    ).replace("closes on Oct 9 [ep:", "closes on Oct 9, and check-in is at 4 pm [ep:"),
}


@pytest.mark.parametrize("settled", SETTLED, ids=list(SETTLED))
def test_an_applied_question_without_an_answer_is_committed_as_the_session_settled_it(
    data_root: Path, settled: str
):
    run_with_pages(data_root)
    page = wedding_pages(UNANSWERED)[TOPIC]
    recorded(data_root, {TOPIC: page})
    left = SETTLED[settled](page)
    script(data_root, dreaming=[{"write": TOPIC, "text": left}, reporting(applied("c01", TOPIC))])

    assert dream() == 0

    assert committed(data_root, TOPIC) == left
    [session] = sessions(data_root, "dreaming")
    assert "--resume" not in session["argv"]


UNSETTLED = {
    "left as it was": lambda page: page.replace(
        "## Notes\n", "## Notes\nA note [ep:" + HOTEL + "].\n"
    ),
    "asked again as it was": lambda page: page.replace(UNANSWERED, asking(CHECK_IN, days_ago(0))),
}


@pytest.mark.parametrize("unsettled", UNSETTLED, ids=list(UNSETTLED))
def test_an_applied_question_without_an_answer_still_asked_as_it_was_resumes_the_session(
    data_root: Path, unsettled: str
):
    run_with_pages(data_root)
    page = wedding_pages(UNANSWERED)[TOPIC]
    recorded(data_root, {TOPIC: page})
    removed = SETTLED["removed"](page)
    script(
        data_root,
        dreaming=[
            {"write": TOPIC, "text": UNSETTLED[unsettled](page)},
            reporting(applied("c01", TOPIC)),
        ],
        dreaming_resume=[{"write": TOPIC, "text": removed}, reporting(applied("c01", TOPIC))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert f"c01 is applied, but {TOPIC} still asks `{CHECK_IN}` as it did" in resumed["prompt"]
    assert committed(data_root, TOPIC) == removed


def test_a_dreaming_session_that_asks_on_a_page_it_wasnt_offered_fails_the_run(
    data_root: Path, capsys
):
    run_with_pages(data_root)
    pages = wedding_pages(UNANSWERED)
    recorded(data_root, pages)
    history = commit_messages(data_root)
    # Dave's page is no candidate's, though the outcome names it beside the wedding's.
    asked = pages[PERSON] + f"\n## External facts\n{asking(PARKING, days_ago(0))}\n"
    script(
        data_root,
        dreaming=[
            {"write": TOPIC, "text": SETTLED["removed"](pages[TOPIC])},
            {"write": PERSON, "text": asked},
            reporting(applied("c01", TOPIC, PERSON)),
        ],
    )

    assert dream() != 0

    assert commit_messages(data_root) == history
    assert committed(data_root, PERSON) == pages[PERSON]
    assert len(sessions(data_root, "dreaming")) == 1
    assert (
        f"the dreaming session changed the questions on {PERSON}, which no candidate it applied "
        "is about"
    ) in run_error(data_root)


# The room: how many questions a dreaming run may ask.

LODGE_OPEN = "When does North Shore Lodge in Duluth open for check-in?"
LODGE_PARKS = "Is there guest parking at North Shore Lodge in Duluth?"


def test_a_dreaming_session_that_asks_more_than_its_room_is_shown_the_cap(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_NEW_QUESTIONS", "1")
    run_with_pages(data_root)
    marked = (UNANSWERED, asking(PARKING, no_answer=days_ago(4)))
    page = wedding_pages(*marked)[TOPIC]
    recorded(data_root, {TOPIC: page})
    # Rewording a question asks it anew: both rewordings are new questions.
    both = page.replace(marked[0], asking(LODGE_OPEN, days_ago(0))).replace(
        marked[1], asking(LODGE_PARKS, days_ago(0))
    )
    one = page.replace(marked[0], asking(LODGE_OPEN, days_ago(0))).replace(f"{marked[1]}\n", "")
    outcomes = reporting(applied("c01", TOPIC), applied("c02", TOPIC))
    script(
        data_root,
        dreaming=[{"write": TOPIC, "text": both}, outcomes],
        dreaming_resume=[{"write": TOPIC, "text": one}, outcomes],
    )

    assert dream() == 0

    first, resumed = sessions(data_root, "dreaming")
    # A question marked no answer isn't waiting: none are.
    assert (
        "You may ask at most 1 new questions in this run (0 are waiting, and at most 15 may wait "
        "at once)"
    ) in first["prompt"]
    assert (
        "this run asks 2 new questions, more than the 1 a run may ask (the cap on new questions)"
    ) in resumed["prompt"]
    assert committed(data_root, TOPIC) == one


def test_a_dreaming_run_with_no_room_may_still_remove_a_question(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_WAITING_QUESTIONS", "1")
    run_with_pages(data_root)
    page = wedding_pages(asking(LODGE_PARKS), UNANSWERED)[TOPIC]
    recorded(data_root, {TOPIC: page})
    removed = page.replace(f"{UNANSWERED}\n", "")
    script(
        data_root, dreaming=[{"write": TOPIC, "text": removed}, reporting(applied("c01", TOPIC))]
    )

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    assert "You may ask no new question in this run: 1 is waiting already" in session["prompt"]
    assert committed(data_root, TOPIC) == removed


def count(capsys) -> list[str]:
    """What `pa librarian dream --count` prints about the candidates."""
    capsys.readouterr()
    assert main(["librarian", "dream", "--count"]) == 0
    return capsys.readouterr().out.splitlines()[:2]


def test_a_capped_run_leaves_the_lookups_past_the_cap_for_the_next_and_the_count_shows_them(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys
):
    monkeypatch.setenv("PA_LIBRARIAN_CANDIDATE_CAP", "1")
    run_with_pages(data_root)
    fact = answered(data_root, CHECK_IN, CHECKED_IN, TODAY - timedelta(days=200))
    recorded(data_root, wedding_pages(fact, asking(PARKING, no_answer=days_ago(4))))

    assert count(capsys) == [
        "librarian dream: 2 candidates flagged (1 fact-recheck, 1 needs-lookup)",
        "librarian dream: a run now would be offered 1, with 0 held back and 1 over the cap of 1",
    ]
    script(data_root, dreaming=[dismissed("c01")])
    assert dream() == 0
    assert dream() == 0
    assert listed(data_root) == [
        [f"c01 · fact-recheck · {TOPIC} [question: {CHECK_IN}] · dismissed"],
        [f"c01 · needs-lookup · {TOPIC} [question: {PARKING}] · dismissed"],
    ]


def test_how_old_a_fact_is_before_a_near_date_flags_it_is_configured(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_FACT_RECHECK_DAYS", "3")
    monkeypatch.setenv("PA_LIBRARIAN_FACT_NEAR_DAYS", "20")
    run_with_pages(data_root)
    fact = answered(data_root, CHECK_IN, CHECKED_IN, TODAY - timedelta(days=3))
    recorded(data_root, wedding_pages(fact, loop=loop_due(f"due {days_ago(-18)}")))
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    assert [c["kind"] for c in session["candidates"]] == ["fact-recheck"]


# The librarian project's instructions, and the glossary.


def dreaming_instructions() -> str:
    """CLAUDE.md's Dreaming section, as the checkout has it, its whitespace collapsed."""
    claude_md = (LIBRARIAN_PROJECT / "CLAUDE.md").read_text()
    section = re.search(r"^## Dreaming\n(.*?)(?=^## )", claude_md, re.M | re.S)
    assert section is not None, "CLAUDE.md has no Dreaming section"
    return section[1]


def judging(kind: str) -> str:
    """How the instructions say to judge a `kind` candidate: its bullet under "How to judge
    each kind", with its whitespace collapsed."""
    bullet = re.search(
        rf"^- \*\*`{kind}`\*\*.*?(?=^- \*\*`|^### )", dreaming_instructions(), re.M | re.S
    )
    assert bullet is not None, f"no bullet says how to judge a {kind} candidate"
    return " ".join(bullet[0].split())


def test_the_instructions_say_how_to_judge_a_fact_to_check_again():
    recheck = judging("fact-recheck")

    for rule in (
        # Whether the date depends on the fact is the session's to judge.
        "When a date coming up depends on what the fact says",
        "When nothing coming up depends on it",
        # Asking again, as the host checks it.
        "on the line under the fact line",
        "in exactly those words",
        "asked today",
        "Leave the fact line exactly as it is",
        # An old fact.
        "remove its line",
        "keep it",
    ):
        assert rule in recheck, rule


def test_the_instructions_say_how_to_judge_a_question_that_got_no_answer():
    unanswered = judging("needs-lookup")

    for rule in (
        "When an episode now answers it",
        "reword it",
        "remove its line",
        "Never ask it again in the same words",
        "never write or remove `· no answer`",
    ):
        assert rule in unanswered, rule


def test_the_instructions_say_where_dreaming_may_ask_and_how_much():
    general = " ".join(dreaming_instructions().split("### How to judge each kind")[0].split())

    assert "only on a page of a candidate you settle" in general
    assert "the prompt says how many new questions you may ask" in general


def glossary(term: str) -> str:
    text = (Path(__file__).parents[3] / "GLOSSARY.md").read_text()
    entry = re.search(rf"^\*\*{term}\*\*:\n(.*?)\n_Avoid_: ", text, re.M | re.S)
    assert entry is not None, f"the glossary has no entry for {term}"
    return entry[1]


def test_the_glossary_says_what_dreaming_does_with_lookups_and_the_two_kinds_of_candidate():
    dreaming = glossary("Dreaming")
    candidate = glossary("Candidate")

    assert "question that got no answer" in dreaming
    assert "asks the fact's question again" in dreaming
    assert "a question marked no answer" in candidate
    assert "an external fact a week old" in candidate
    assert "by its page and its question" in candidate
