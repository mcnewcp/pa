"""Dreaming places undated loops and looks again at passed estimates (#202): whole runs over a
temporary data root, through the stand-in `claude` (the conftest at the repository root says
what it does and how it's scripted).

An open loop with neither a due date nor an estimate is a candidate, `loop-undated`, which a
dreaming session settles by estimating it, or dismisses when the episodes give nothing to go
on. A loop whose estimate has passed is another, `loop-estimate-passed`: the session closes
it, estimates again, or dismisses it. The stand-in follows a script, as in
`test_librarian_dream.py`. The tests assert on the wiki, its git history, what the command
prints, and what a session was given.
"""

import json
import re
import subprocess
import textwrap
from datetime import datetime, time, timedelta
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.librarian.dreaming import DreamingOutcome
from pa_home import librarian
from pa_home.cli import main
from pa_home.config import DataRoot, load_librarian_config, load_owner, load_time_zone
from pa_home.librarian_project import LIBRARIAN_PROJECT

CHICAGO = ZoneInfo("America/Chicago")
"""The owner's time zone."""


def days_ago(days: int) -> str:
    """The date `days` days before today in the owner's time zone; runs are told the clock."""
    return (datetime.now(CHICAGO).date() - timedelta(days=days)).isoformat()


def days_ahead(days: int) -> str:
    return days_ago(-days)


def mailed(days: int, clock: str) -> str:
    """An email's `Date`: `clock` in the owner's time zone, `days` days before today."""
    moment = datetime.combine(
        datetime.now(CHICAGO).date() - timedelta(days=days), time.fromisoformat(clock), CHICAGO
    )
    return format_datetime(moment)


HOTEL = "gmail_9ff7394d0df8584d"
"""The id of the episode `email()` makes by default."""


def email(
    *,
    message_id: str = "wedding-0001@example.net",
    labels: str = "Inbox",
    date: str = mailed(12, "21:30"),
    sender: str = "David Kim <dkim@example.net>",
    to: str = "Argus McNevans <argus@example.com>",
    subject: str = "Hotel block",
    body: str = "The hotel block closes soon.",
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
        "PA_LIBRARIAN_SANDBOX",
    ):
        monkeypatch.delenv(var, raising=False)
    return root


def ingest(data_root: Path, payloads: dict[str, bytes]) -> None:
    """Drop each payload at its path in the inbox (such as `gmail/hotel.eml`), then ingest."""
    for name, payload in payloads.items():
        target = data_root / "inbox" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    assert main(["ingest"]) == 0


def script(data_root: Path, **phases: list[dict]) -> None:
    (data_root.parent / "script.json").write_text(json.dumps(phases))


def sessions(data_root: Path, phase: str | None = None) -> list[dict]:
    """What each session was given, in order; only `phase`'s sessions if given."""
    log = data_root.parent / "sessions.jsonl"
    records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return [r for r in records if phase is None or r["phase"] == phase]


def offered(data_root: Path) -> list[list[dict]]:
    """The candidates each dreaming session was offered, in order. A resumed session is
    given none again."""
    return [s["candidates"] for s in sessions(data_root, "dreaming") if s["candidates"]]


def run_librarian() -> int:
    return main(["librarian", "run"])


def dream() -> int:
    return main(["librarian", "dream"])


def run_error(data_root: Path) -> str:
    """The whole error of the last run that failed, as the command keeps it under the data
    root: it prints only where the run failed."""
    kept = sorted((data_root / "run-errors").glob("*.txt"), key=lambda file: file.stat().st_mtime)
    return kept[-1].read_text()


def git(data_root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", f"--git-dir={data_root / 'wiki.git'}", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def commit_messages(data_root: Path) -> list[str]:
    """Every commit's message, newest first."""
    return [m.strip() for m in git(data_root, "log", "--format=%B%x00").split("\0") if m.strip()]


def committed(data_root: Path) -> list[str]:
    """The files the last commit changed, once the working tree is known to hold nothing
    else."""
    assert git(data_root, f"--work-tree={data_root / 'wiki'}", "status", "--porcelain") == ""
    return git(data_root, "show", "--format=", "--name-only", "HEAD").split()


def wiki_files(data_root: Path) -> dict[str, str]:
    wiki = data_root / "wiki"
    return {
        p.relative_to(wiki).as_posix(): p.read_text()
        for p in sorted(wiki.rglob("*"))
        if p.is_file()
    }


PERSON, TOPIC, OWN_TASKS = "people/david-kim.md", "topics/wedding.md", "own-tasks.md"
FIRST_LOOP_LINE = 16
"""The line of the wedding's page that holds its first loop."""


def loop(what: str = "the room list", *, opened: int = 5, due: str = "") -> str:
    """An open loop on the wedding's page that Dave owes, asked `opened` days ago: undated,
    or with `due` (` · due <day>`, or ` · due ~<day>` for an estimate)."""
    return f"- [ ] [[david-kim]] → me: {what} · asked {days_ago(opened)}{due} [ep:{HOTEL}]"


def given(days: int) -> str:
    """A due date someone gave: `days` days ahead, or that many ago when negative."""
    return f" · due {days_ahead(days)}"


def about(days: int) -> str:
    """An estimated due date: `days` days ahead, or that many ago when negative."""
    return f" · due ~{days_ahead(days)}"


def closing(line: str, episode: str = HOTEL) -> str:
    """The open loop `line` closed today, citing `episode`."""
    return line.replace("- [ ]", "- [x]") + f" · closed {days_ago(0)} [ep:{episode}]"


def wedding(*loops: str, updated: int = 10) -> str:
    """The wedding's page, holding `loops`, last updated `updated` days ago."""
    return (
        textwrap.dedent(
            f"""\
            ---
            type: topic
            aliases: [Dave's wedding]
            status: active
            summary: Dave's wedding.
            updated: {days_ago(updated)}
            ---
            # Wedding

            ## Current state
            The hotel block closes soon [ep:{HOTEL}].

            ## Decisions

            ## Open loops
            """
        )
        + "".join(f"{line}\n" for line in loops)
        + "\n## Notes\n"
    )


def dave() -> str:
    """Dave's page: the owner wrote to him, and the day logs link him."""
    return textwrap.dedent(
        f"""\
        ---
        type: person
        aliases: [Dave]
        status: active
        summary: Old friend, getting married.
        updated: {days_ago(10)}
        emails: [dkim@example.net]
        ---
        # David Kim

        ## Current state
        Getting married [ep:{HOTEL}].

        ## Open loops

        ## Notes
        """
    )


def own_tasks(*lines: str) -> str:
    """The own-tasks file, with `lines` as its tasks."""
    return "# Own tasks\n\n" + "".join(f"{line}\n" for line in lines)


def own_task(what: str = "get the suit pressed", *, due: str = "") -> str:
    """An own task of `own-tasks.md`, promised 5 days ago."""
    return f"- [ ] me → me: {what} · promised {days_ago(5)}{due} [ep:{HOTEL}]"


LINKS = {"Hotel block": ["david-kim", "wedding"], "Room list": ["david-kim", "wedding"]}
"""The slugs the stand-in's observations link, by the episode's subject."""


def run_writing(
    data_root: Path, written: dict[str, str], links: dict[str, list[str]] | None = None
) -> str:
    """One librarian run over Dave's email about the hotel block and the owner's reply
    sending the room list, whose consolidation writes Dave's page and `written`: a wiki whose
    only candidates are its loops'. The observations link the slugs of `LINKS`, with `links`
    in place of any of its entries. Returns the reply's episode id."""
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
    files = {PERSON: dave(), **written}
    script(
        data_root,
        observation=[{"observe": True, "links": {**LINKS, **(links or {})}}],
        consolidation=[{"write": path, "text": text} for path, text in files.items()],
    )
    assert run_librarian() == 0
    [observation] = sessions(data_root, "observation")
    [room_list] = [e["id"] for e in observation["episodes"] if e["subject"] == "Room list"]
    return room_list


def reporting(*outcomes: dict) -> dict:
    """The stand-in's action ending a session with `outcomes` in its final message."""
    return {"outcomes": list(outcomes)}


def dismissed(*ids: str) -> dict:
    return reporting(*({"candidate": name, "outcome": "dismissed"} for name in ids))


def applied(name: str, *pages: str) -> dict:
    return {"candidate": name, "outcome": "applied", "pages": list(pages)}


def dream_at(data_root: Path, moment: datetime) -> DreamingOutcome:
    """A dreaming run told that the time is `moment`."""
    return librarian.dream(
        DataRoot(data_root),
        owner=load_owner(),
        time_zone=load_time_zone(),
        config=load_librarian_config(),
        now=lambda: moment,
    )


# The two kinds, from a wiki that has them and not from one that doesn't.


def test_an_open_loop_with_neither_a_due_date_nor_an_estimate_is_a_candidate(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(loop())})
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0

    assert offered(data_root) == [
        [
            {
                "id": "c01",
                "kind": "loop-undated",
                "pages": [TOPIC],
                "path": TOPIC,
                "line": FIRST_LOOP_LINE,
                "message": "an undated loop: it has neither a due date nor an estimate",
                "episodes": [HOTEL],
            }
        ]
    ]
    summary, listed, _ = commit_messages(data_root)[0].split("\n\n")
    assert summary == "dreaming run: 1 candidates, 0 applied, 0 proposed, 1 dismissed"
    assert listed.splitlines() == [
        "Candidates:",
        f"- c01 · loop-undated · {TOPIC} [ep:{HOTEL}] · dismissed",
    ]


def test_an_undated_own_task_is_a_candidate_about_the_own_tasks_file(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(own_task())})
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0

    [[candidate]] = offered(data_root)
    assert (candidate["kind"], candidate["pages"]) == ("loop-undated", [OWN_TASKS])
    assert (candidate["path"], candidate["line"]) == (OWN_TASKS, 3)
    listed = commit_messages(data_root)[0].split("\n\n")[1].splitlines()
    assert listed == ["Candidates:", f"- c01 · loop-undated · {OWN_TASKS} [ep:{HOTEL}] · dismissed"]


# Wikis in which every open loop is placed in time, by a date someone gave or by an estimate
# that is still ahead.
PLACED = {
    "a given date ahead": {TOPIC: wedding(loop(due=given(9)))},
    "an estimate ahead": {TOPIC: wedding(loop(due=about(9)))},
    "an estimate for today": {TOPIC: wedding(loop(due=about(0)))},
    "an undated loop that is closed": {TOPIC: wedding(closing(loop()))},
    "a passed estimate on a closed loop": {TOPIC: wedding(closing(loop(due=about(-2))))},
    "an own task with an estimate ahead": {
        TOPIC: wedding(),
        OWN_TASKS: own_tasks(own_task(due=about(9)), closing(own_task("book the kennel"))),
    },
}


@pytest.mark.parametrize("wiki", PLACED, ids=list(PLACED))
def test_a_wiki_whose_open_loops_all_have_a_date_or_an_estimate_ahead_offers_no_candidate(
    data_root: Path, capsys, wiki: str
):
    run_writing(data_root, PLACED[wiki])
    capsys.readouterr()

    assert dream() == 0

    assert sessions(data_root, "dreaming") == []
    assert "librarian dream: no candidates in the wiki" in capsys.readouterr().out


def test_a_loop_whose_estimate_has_passed_is_a_candidate(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(loop(due=about(-2)))})
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0

    assert offered(data_root) == [
        [
            {
                "id": "c01",
                "kind": "loop-estimate-passed",
                "pages": [TOPIC],
                "path": TOPIC,
                "line": FIRST_LOOP_LINE,
                "message": f"a loop whose estimate has passed: due ~{days_ago(2)}, 2 days ago",
                "episodes": [HOTEL],
            }
        ]
    ]
    listed = commit_messages(data_root)[0].split("\n\n")[1].splitlines()
    assert listed == [
        "Candidates:",
        f"- c01 · loop-estimate-passed · {TOPIC} [ep:{HOTEL}] · dismissed",
    ]


# Their place in the order, and the cap.

NINA = "people/nina-park.md"


def nina() -> str:
    """The page of someone who only ever wrote to the owner: an unengaged page, the last kind
    in the order before the loops nothing places in time."""
    page = dave().replace("# David Kim", "# Nina Park").replace("aliases: [Dave]", "aliases: []")
    return page.replace("emails: [dkim@example.net]", "emails: []")


def kinds_wiki() -> dict[str, str]:
    """A wiki with an aging loop that has a date ahead and an unengaged page, and after them
    an undated loop on Dave's page, an undated own task, and a passed estimate on the
    wedding's page."""
    return {
        NINA: nina(),
        PERSON: dave().replace(
            "## Open loops\n",
            f"## Open loops\n- [ ] me → [[david-kim]]: an RSVP · promised {days_ago(5)} "
            f"[ep:{HOTEL}]\n",
        ),
        OWN_TASKS: own_tasks(own_task()),
        TOPIC: wedding(
            loop("the menu", due=about(-2)), loop("the room list", opened=40, due=given(9))
        ),
    }


AGING = f"loop-aging · {TOPIC} [ep:{HOTEL}]"
UNENGAGED = f"unengaged · {NINA}"
PASSED = f"loop-estimate-passed · {TOPIC} [ep:{HOTEL}]"
UNDATED = f"loop-undated · {PERSON} [ep:{HOTEL}]"
UNDATED_OWN_TASK = f"loop-undated · {OWN_TASKS} [ep:{HOTEL}]"


def listed(data_root: Path) -> list[list[str]]:
    """The candidates each dreaming run was offered, oldest run first, each as its commit
    lists it without its outcome: its id, kind, and subject."""
    runs = [m for m in commit_messages(data_root) if m.startswith("dreaming run:")]
    return [
        [
            line.removeprefix("- ").rsplit(" · ", 1)[0]
            for line in run.split("\n\n")[1].splitlines()[1:]
        ]
        for run in reversed(runs)
    ]


def test_both_kinds_come_after_every_other_kind_a_passed_estimate_first(data_root: Path):
    run_writing(
        data_root, kinds_wiki(), links={"Hotel block": ["david-kim", "wedding", "nina-park"]}
    )
    script(data_root, dreaming=[dismissed("c01", "c02", "c03", "c04", "c05")])

    assert dream() == 0

    assert listed(data_root) == [
        [
            f"c01 · {AGING}",
            f"c02 · {UNENGAGED}",
            f"c03 · {PASSED}",
            f"c04 · {UNDATED}",
            f"c05 · {UNDATED_OWN_TASK}",
        ]
    ]


def test_a_capped_run_leaves_the_loops_past_the_cap_for_the_next_run(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys
):
    monkeypatch.setenv("PA_LIBRARIAN_CANDIDATE_CAP", "3")
    run_writing(
        data_root, kinds_wiki(), links={"Hotel block": ["david-kim", "wedding", "nina-park"]}
    )
    script(data_root, dreaming=[dismissed("c01", "c02", "c03")])
    capsys.readouterr()

    assert dream() == 0

    assert "2 over the cap" in capsys.readouterr().out
    script(data_root, dreaming=[dismissed("c01", "c02")])
    assert dream() == 0
    assert listed(data_root) == [
        [f"c01 · {AGING}", f"c02 · {UNENGAGED}", f"c03 · {PASSED}"],
        [f"c01 · {UNDATED}", f"c02 · {UNDATED_OWN_TASK}"],
    ]


# A loop that is also aging: one loop is one candidate in a run. Whether it is settled is
# asked first, and when it will need doing once that question is held back.

ALSO_AGING = {
    "an undated loop": (loop(opened=40), "loop-undated"),
    "a passed estimate": (loop(opened=40, due=about(-2)), "loop-estimate-passed"),
}


@pytest.mark.parametrize("unplaced", ALSO_AGING, ids=list(ALSO_AGING))
def test_a_loop_open_past_the_loop_age_is_offered_as_aging_and_placed_by_the_next_run(
    data_root: Path, capsys, unplaced: str
):
    line, kind = ALSO_AGING[unplaced]
    run_writing(data_root, {TOPIC: wedding(line)})
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0
    assert dream() == 0

    # Still owed, says the first run: its dismissal holds that question back, and the second
    # run is offered the loop to place.
    assert listed(data_root) == [[f"c01 · {AGING}"], [f"c01 · {kind} · {TOPIC} [ep:{HOTEL}]"]]
    capsys.readouterr()
    assert dream() == 0
    said = "librarian dream: nothing to judge; every candidate is held back (2)"
    assert said in capsys.readouterr().out


def test_an_undated_own_task_open_past_the_loop_age_is_offered_once_too(data_root: Path):
    old = own_task().replace(f"promised {days_ago(5)}", f"promised {days_ago(40)}")
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(old)})
    script(data_root, dreaming=[dismissed("c01")])

    assert dream() == 0

    assert listed(data_root) == [[f"c01 · loop-aging · {OWN_TASKS} [ep:{HOTEL}]"]]


def test_an_aging_loop_holds_back_no_other_loop_the_same_episode_opened(data_root: Path):
    menu, room_list = loop("the menu", opened=40, due=given(9)), loop("the room list", opened=40)
    run_writing(data_root, {TOPIC: wedding(menu, room_list, loop("a head count"))})
    script(data_root, dreaming=[dismissed("c01", "c02", "c03")])

    assert dream() == 0

    # The menu's loop and the room list's are aging, and the head count's is one more loop of
    # the same email, on the same page: it is placed in the same run.
    [given_candidates] = offered(data_root)
    assert [(c["kind"], c["line"]) for c in given_candidates] == [
        ("loop-aging", FIRST_LOOP_LINE),
        ("loop-aging", FIRST_LOOP_LINE + 1),
        ("loop-undated", FIRST_LOOP_LINE + 2),
    ]


# An undated loop's outcomes: estimated (applied) or left (dismissed), and never proposed.

ESTIMATED = wedding(loop(due=about(20)), updated=0)
"""The wedding's page as a session leaves it, with its one loop estimated."""
ESTIMATING = [{"write": TOPIC, "text": ESTIMATED}, reporting(applied("c01", TOPIC))]
"""A session that estimates the wedding's loop, and reports it."""


def test_an_undated_loop_a_session_estimates_is_committed_with_its_estimate(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(loop())})
    history = commit_messages(data_root)
    script(data_root, dreaming=ESTIMATING)

    assert dream() == 0

    assert wiki_files(data_root)[TOPIC] == ESTIMATED
    assert committed(data_root) == [TOPIC]
    summary, candidates, _ = commit_messages(data_root)[0].split("\n\n")
    assert summary == "dreaming run: 1 candidates, 1 applied, 0 proposed, 0 dismissed"
    assert candidates.splitlines() == [
        "Candidates:",
        f"- c01 · loop-undated · {TOPIC} [ep:{HOTEL}] · applied: {TOPIC}",
    ]
    assert commit_messages(data_root)[1:] == history
    # Placed, the loop is no candidate of the next run.
    assert dream() == 0
    assert len(sessions(data_root, "dreaming")) == 1


def test_an_undated_own_task_a_session_estimates_is_committed_in_the_own_tasks_file(
    data_root: Path,
):
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(own_task())})
    estimated = own_tasks(own_task(due=about(20)))
    script(
        data_root,
        dreaming=[{"write": OWN_TASKS, "text": estimated}, reporting(applied("c01", OWN_TASKS))],
    )

    assert dream() == 0

    assert wiki_files(data_root)[OWN_TASKS] == estimated
    assert committed(data_root) == [OWN_TASKS]


PROPOSALS = "proposals.md"
ASKED = (
    f"# Proposals\n\n- [ ] P1 · question · When is the room list from [[david-kim]] due? "
    f"· proposed {days_ago(0)} [ep:{HOTEL}]\n"
)
PROPOSING = [
    {"write": PROPOSALS, "text": ASKED},
    reporting({"candidate": "c01", "outcome": "proposed", "proposal": "P1"}),
]
"""A session that asks the owner when the wedding's loop is due."""
NEVER_PROPOSED = "c01 is proposed, but a `loop-undated` candidate is never proposed"


def test_a_proposed_outcome_for_an_undated_loop_resumes_the_session(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(loop())})
    script(data_root, dreaming=PROPOSING, dreaming_resume=[{"delete": PROPOSALS}, *ESTIMATING])

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    told = " ".join(resumed["prompt"].split())
    assert NEVER_PROPOSED in told
    assert "estimate it and report it applied, or dismiss it" in told
    assert wiki_files(data_root)[TOPIC] == ESTIMATED
    assert PROPOSALS not in wiki_files(data_root)
    summary = commit_messages(data_root)[0].splitlines()[0]
    assert summary == "dreaming run: 1 candidates, 1 applied, 0 proposed, 0 dismissed"


def test_an_undated_loop_still_proposed_after_its_resumes_fails_the_run(data_root: Path, capsys):
    run_writing(data_root, {TOPIC: wedding(loop())})
    before, history = wiki_files(data_root), commit_messages(data_root)
    script(data_root, dreaming=PROPOSING, dreaming_resume=PROPOSING)

    assert dream() == 1

    assert len(sessions(data_root, "dreaming")) == 3
    assert NEVER_PROPOSED in " ".join(run_error(data_root).split())
    assert wiki_files(data_root) == before
    assert commit_messages(data_root) == history


def test_an_undated_loop_is_never_dismissed_for_lack_of_room(data_root: Path):
    """Such a dismissal isn't remembered, so the loop would be offered every run."""
    run_writing(data_root, {TOPIC: wedding(loop())})
    no_room = reporting({"candidate": "c01", "outcome": "dismissed", "no_room": True})
    script(data_root, dreaming=[no_room], dreaming_resume=[dismissed("c01")])

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    told = " ".join(resumed["prompt"].split())
    assert "c01 is dismissed for lack of room, but a `loop-undated` candidate" in told
    listed_last = commit_messages(data_root)[0].split("\n\n")[1].splitlines()[-1]
    assert listed_last == f"- c01 · loop-undated · {TOPIC} [ep:{HOTEL}] · dismissed"


NOTED = wedding(loop(), updated=0).replace("## Notes\n", f"## Notes\nNo date yet [ep:{HOTEL}].\n")
"""The wedding's page as a session leaves it that notes the loop has no date, and gives it
none."""


def test_an_applied_outcome_that_leaves_its_loop_undated_resumes_the_session(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(loop())})
    script(
        data_root,
        dreaming=[{"write": TOPIC, "text": NOTED}, reporting(applied("c01", TOPIC))],
        dreaming_resume=ESTIMATING,
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    told = " ".join(resumed["prompt"].split())
    assert (
        f"c01 is applied, but the loop it is about, which {TOPIC} held citing [ep:{HOTEL}], "
        "still has neither a due date nor an estimate"
    ) in told
    assert "`· due ~YYYY-MM-DD`" in told
    assert wiki_files(data_root)[TOPIC] == ESTIMATED


# What an applied outcome may leave of an undated loop: an estimate, a date an episode gives,
# or the loop closed, by the rule that holds every closure.
PLACINGS = {
    "a given date": lambda reply: loop(due=given(20)),
    "an estimate that joins the owner's reply to its citations": lambda reply: loop(
        due=about(20)
    ).replace(f"[ep:{HOTEL}]", f"[ep:{HOTEL}] [ep:{reply}]"),
    "the loop closed on the owner's reply": lambda reply: closing(loop(), reply),
}


@pytest.mark.parametrize("placing", PLACINGS, ids=list(PLACINGS))
def test_an_applied_undated_loop_may_get_a_given_date_or_close(data_root: Path, placing: str):
    reply = run_writing(data_root, {TOPIC: wedding(loop())})
    left = wedding(PLACINGS[placing](reply), updated=0)
    script(data_root, dreaming=[{"write": TOPIC, "text": left}, reporting(applied("c01", TOPIC))])

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    assert wiki_files(data_root)[TOPIC] == left


def test_one_of_two_undated_loops_of_one_email_may_be_estimated_and_the_other_left(
    data_root: Path,
):
    menu, room_list = loop("the menu"), loop("the room list")
    run_writing(data_root, {TOPIC: wedding(menu, room_list)})
    left = wedding(loop("the menu", due=about(20)), room_list, updated=0)
    script(
        data_root,
        dreaming=[
            {"write": TOPIC, "text": left},
            reporting(applied("c01", TOPIC), {"candidate": "c02", "outcome": "dismissed"}),
        ],
    )

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    assert wiki_files(data_root)[TOPIC] == left


def test_two_undated_loops_of_one_email_both_reported_applied_are_both_to_be_placed(
    data_root: Path,
):
    run_writing(data_root, {TOPIC: wedding(loop("the menu"), loop("the room list"))})
    one = wedding(loop("the menu", due=about(20)), loop("the room list"), updated=0)
    both = wedding(loop("the menu", due=about(20)), loop("the room list", due=about(30)), updated=0)
    judged = reporting(applied("c01", TOPIC), applied("c02", TOPIC))
    script(
        data_root,
        dreaming=[{"write": TOPIC, "text": one}, judged],
        dreaming_resume=[{"write": TOPIC, "text": both}, judged],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    told = " ".join(resumed["prompt"].split())
    assert (
        f"c01 and c02 are applied, but of the 2 loops they are about, which {TOPIC} held "
        f"citing [ep:{HOTEL}], 1 still has neither a due date nor an estimate"
    ) in told
    assert wiki_files(data_root)[TOPIC] == both


# Dreaming's memory: an undated loop the session couldn't place is held back like any
# dismissed candidate, and stays undated.

HELD_BACK = "librarian dream: nothing to judge; every candidate is held back (1)"
UNDATED_ON_TOPIC = f"c01 · loop-undated · {TOPIC} [ep:{HOTEL}]"


def night(data_root: Path, subject: str, written: dict[str, str]) -> None:
    """A later librarian run over one new email about `subject`, whose consolidation writes
    `written`."""
    name = subject.lower()
    ingest(
        data_root,
        {f"gmail/{name}.eml": email(message_id=f"{name}@example.net", subject=subject)},
    )
    script(
        data_root,
        observation=[{"observe": True, "links": {subject: ["david-kim"]}}],
        consolidation=[{"write": path, "text": text} for path, text in written.items()],
    )
    assert run_librarian() == 0


def test_a_dismissed_undated_loop_isnt_offered_by_the_next_run_and_stays_undated(
    data_root: Path, capsys
):
    run_writing(data_root, {TOPIC: wedding(loop())})
    script(data_root, dreaming=[dismissed("c01")])
    assert dream() == 0
    capsys.readouterr()

    assert dream() == 0

    assert HELD_BACK in capsys.readouterr().out
    assert listed(data_root) == [[UNDATED_ON_TOPIC]]
    assert wiki_files(data_root)[TOPIC] == wedding(loop())


def test_a_dismissed_undated_loop_is_offered_again_once_its_page_changes(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(loop())})
    script(data_root, dreaming=[dismissed("c01")])
    assert dream() == 0

    # A night that changes another page leaves it held back.
    night(data_root, "Gift", {PERSON: dave().replace("Getting married", "Getting married soon")})
    assert dream() == 0
    assert listed(data_root) == [[UNDATED_ON_TOPIC]]

    # A night that changes its page brings it back.
    night(data_root, "Venue", {TOPIC: wedding(loop()).replace("closes soon", "closes Friday")})
    script(data_root, dreaming=[dismissed("c01")])
    assert dream() == 0
    assert listed(data_root) == [[UNDATED_ON_TOPIC], [UNDATED_ON_TOPIC]]


def test_a_dismissed_undated_loop_is_offered_again_after_the_dismissal_period(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    # The loop stays younger than the loop age all along, so it is never an aging loop.
    monkeypatch.setenv("PA_LIBRARIAN_LOOP_AGE_DAYS", "90")
    run_writing(data_root, {TOPIC: wedding(loop())})
    script(data_root, dreaming=[dismissed("c01")])
    first = datetime.now(CHICAGO)
    dream_at(data_root, first)

    assert dream_at(data_root, first + timedelta(days=29)).candidates == ()
    assert listed(data_root) == [[UNDATED_ON_TOPIC]]

    dream_at(data_root, first + timedelta(days=30))
    assert listed(data_root) == [[UNDATED_ON_TOPIC], [UNDATED_ON_TOPIC]]


# A passed estimate: closed where the closure rule allows it, or estimated again.


def calendar_event() -> bytes:
    """A calendar event as the collector lands it, listing nobody: the owner's own, with no
    organizer and no attendee."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Apple Inc.//iCloud 2.0//EN",
        "BEGIN:VEVENT",
        "UID:rooms-0001@example.com",
        "SEQUENCE:0",
        "DTSTAMP:20261020T131500Z",
        "DTSTART:20261021T150000Z",
        "DTEND:20261021T160000Z",
        "SUMMARY:Assign the rooms",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    header = "Calendar: Home\nCaptured-At: 2026-10-20T08:15:00-05:00\n\n"
    return header.encode() + "".join(f"{line}\r\n" for line in lines).encode()


def ingest_one(data_root: Path, name: str, payload: bytes) -> str:
    """Ingests `payload` at `name` in the inbox (`<source>/<file>`), and returns the id of the
    episode it makes."""
    directory = data_root / "l0" / "episodes" / name.partition("/")[0]
    before = set(directory.rglob("*.json"))
    ingest(data_root, {name: payload})
    [made] = set(directory.rglob("*.json")) - before
    return json.loads(made.read_bytes())["episode_id"]


PAST = loop(due=about(-2))
"""The wedding's loop, which Dave owes, with an estimate that passed 2 days ago."""


def test_a_passed_estimate_closes_on_an_episode_the_owing_party_is_in(data_root: Path):
    reply = run_writing(data_root, {TOPIC: wedding(PAST)})
    done = wedding(closing(PAST, reply), updated=0)
    script(data_root, dreaming=[{"write": TOPIC, "text": done}, reporting(applied("c01", TOPIC))])

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    assert wiki_files(data_root)[TOPIC] == done
    # Closed, it keeps its estimate, and is no candidate again.
    assert f"· due ~{days_ago(2)} [ep:{HOTEL}] · closed" in done
    assert dream() == 0
    assert len(sessions(data_root, "dreaming")) == 1


def test_a_passed_estimate_closed_on_an_episode_the_owing_party_isnt_in_is_reopened(
    data_root: Path,
):
    run_writing(data_root, {TOPIC: wedding(PAST)})
    # The owner's own event, made once the list would have come: it lists nobody.
    event = ingest_one(data_root, "icloud_calendar/rooms.ics", calendar_event())
    again = wedding(loop(due=about(14)), updated=0)
    script(
        data_root,
        dreaming=[
            {"write": TOPIC, "text": wedding(closing(PAST, event), updated=0)},
            reporting(applied("c01", TOPIC)),
        ],
        dreaming_resume=[{"write": TOPIC, "text": again}, reporting(applied("c01", TOPIC))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    told = " ".join(resumed["prompt"].split())
    assert f"{TOPIC} closes a loop [[david-kim]] owes the owner, citing [ep:{event}]" in told
    # It is told the line to write back, its estimate included.
    assert f"`{PAST}`" in told
    # Estimated again, the loop is open and no candidate of the next run.
    assert wiki_files(data_root)[TOPIC] == again
    assert dream() == 0
    assert len(sessions(data_root, "dreaming")) == 2


def test_a_dismissed_passed_estimate_is_held_back_as_it_was(data_root: Path, capsys):
    run_writing(data_root, {TOPIC: wedding(PAST)})
    script(data_root, dreaming=[dismissed("c01")])
    assert dream() == 0
    capsys.readouterr()

    assert dream() == 0

    assert HELD_BACK in capsys.readouterr().out
    assert wiki_files(data_root)[TOPIC] == wedding(PAST)


# The counts.


def count(capsys) -> list[str]:
    """What `pa librarian dream --count` prints about the candidates."""
    capsys.readouterr()
    assert main(["librarian", "dream", "--count"]) == 0
    return capsys.readouterr().out.splitlines()[:2]


def test_the_count_shows_both_kinds_in_their_place(data_root: Path, capsys, monkeypatch):
    monkeypatch.setenv("PA_LIBRARIAN_CANDIDATE_CAP", "3")
    run_writing(
        data_root, kinds_wiki(), links={"Hotel block": ["david-kim", "wedding", "nina-park"]}
    )

    assert count(capsys) == [
        "librarian dream: 5 candidates flagged (1 loop-aging, 1 unengaged, "
        "1 loop-estimate-passed, 2 loop-undated)",
        "librarian dream: a run now would be offered 3, with 0 held back and 2 over the cap of 3",
    ]


def test_the_count_shows_a_loop_that_is_also_aging_once(data_root: Path, capsys):
    run_writing(data_root, {TOPIC: wedding(loop(opened=40))})

    # Aging, until that question is held back; then undated, with the aging one held back.
    assert count(capsys)[0] == "librarian dream: 1 candidates flagged (1 loop-aging)"
    script(data_root, dreaming=[dismissed("c01")])
    assert dream() == 0
    assert count(capsys) == [
        "librarian dream: 2 candidates flagged (1 loop-aging, 1 loop-undated)",
        "librarian dream: a run now would be offered 1, with 1 held back and 0 over the cap of 30",
    ]


# The librarian project's instructions.


def judging(kind: str) -> str:
    """How the instructions say to judge a `kind` candidate: its bullet under "How to judge
    each kind" in CLAUDE.md's Dreaming section, with its whitespace collapsed."""
    claude_md = (LIBRARIAN_PROJECT / "CLAUDE.md").read_text()
    section = re.search(r"^## Dreaming\n(.*?)(?=^## )", claude_md, re.M | re.S)
    assert section is not None, "CLAUDE.md has no Dreaming section"
    bullet = re.search(rf"^- \*\*`{kind}`\*\*.*?(?=^- \*\*`|^### )", section[1], re.M | re.S)
    assert bullet is not None, f"no bullet says how to judge a {kind} candidate"
    return " ".join(bullet[0].split())


def test_the_instructions_say_how_to_judge_an_undated_loop():
    undated = judging("loop-undated")

    for rule in (
        # Estimated by the rules consolidation has, and reported applied.
        "what consolidation's step 4 says supports one",
        "write it into the loop's line as `· due ~`",
        "report the candidate applied",
        "`own-tasks.md`",
        # A real date, and the owner's word, outrank an estimate.
        "write that instead, as `· due`",
        'Corrections\' "When a loop is due"',
        # Left undated when the episodes give nothing to go on.
        "dismiss it and leave the loop undated",
        # Never proposed, and left alone while the owner is asked whether it is still owed.
        "Never propose it",
        "never dismiss it with `no_room`",
        "When a proposal asks whether the loop is still owed",
        "its page waits for the owner's answer",
    ):
        assert rule in undated, rule


def test_the_instructions_point_at_estimating_rules_the_project_has():
    """Dreaming's bullets name consolidation's step 4 and a rule under Corrections: both are
    where the instructions say what supports an estimate and how the owner's word is
    written."""
    claude_md = (LIBRARIAN_PROJECT / "CLAUDE.md").read_text()
    consolidation = re.search(r"^## Consolidation\n(.*?)(?=^## )", claude_md, re.M | re.S)
    corrections = re.search(r"^## Corrections\n(.*?)(?=^## )", claude_md, re.M | re.S)
    assert consolidation is not None and corrections is not None

    step_4 = re.search(r"^4\. \*\*Loops\.\*\*.*?(?=^5\. )", consolidation[1], re.M | re.S)
    assert step_4 is not None
    assert "What supports an estimate is" in " ".join(step_4[0].split())
    assert "- **When a loop is due.**" in corrections[1]


def test_the_instructions_say_how_to_judge_a_passed_estimate():
    passed = judging("loop-estimate-passed")

    for rule in (
        "the loop isn't past due",
        # Closed only by the rule that holds every closure.
        "close the loop as `loop-past-due` says",
        # Estimated again from the episodes, by the same rules.
        "estimate again",
        "what consolidation's step 4 says supports one",
        "A real date an episode has given since replaces the estimate",
        # Or left as it is.
        "dismiss it and leave the estimate as it is",
    ):
        assert rule in passed, rule
