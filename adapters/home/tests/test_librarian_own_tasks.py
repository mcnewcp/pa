"""Own tasks in librarian and dreaming runs: whole runs over a temporary data root, through the
stand-in `claude` (#203).

An own task is a loop the owner owes themselves. One that belongs to no topic is a line of
`own-tasks.md` at the wiki's root, which a consolidation session and a dreaming session may
write, and which the host drops closed lines from. The stand-in follows a script, as in
`test_librarian_run.py` and `test_librarian_dream.py`. The tests assert on the wiki, its git
history, and what a session was given.
"""

import json
import subprocess
import textwrap
from datetime import datetime, time, timedelta
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_home import librarian
from pa_home.cli import main
from pa_home.config import load_data_root, load_librarian_config, load_owner, load_time_zone
from pa_home.git_wiki import GitWikiRepository

CHICAGO = ZoneInfo("America/Chicago")
"""The owner's time zone."""


def days_ago(days: int) -> str:
    """The date `days` days before today in the owner's time zone; runs are told the clock."""
    return (datetime.now(CHICAGO).date() - timedelta(days=days)).isoformat()


def mailed(days: int, clock: str) -> str:
    """An email's `Date`: `clock` in the owner's time zone, `days` days before today."""
    moment = datetime.combine(
        datetime.now(CHICAGO).date() - timedelta(days=days), time.fromisoformat(clock), CHICAGO
    )
    return format_datetime(moment)


NOTE = "gmail_9ff7394d0df8584d"
"""The id of the episode `email()` makes by default: the owner's note to themselves."""


def email(
    *,
    message_id: str = "wedding-0001@example.net",
    date: str = mailed(12, "21:30"),
    subject: str = "Before the wedding",
) -> bytes:
    """Mail the owner sent themselves: the episode every own task here cites."""
    return (
        "X-Gmail-Labels: Sent\r\n"
        f"Message-ID: <{message_id}>\r\n"
        f"Date: {date}\r\n"
        "From: Argus McNevans <argus@example.com>\r\n"
        "To: Argus McNevans <argus@example.com>\r\n"
        f"Subject: {subject}\r\n"
        'Content-Type: text/plain; charset="utf-8"\r\n'
        "\r\n"
        "Get the suit pressed, and book the kennel.\r\n"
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
        "PA_LIBRARIAN_SANDBOX",
    ):
        monkeypatch.delenv(var, raising=False)
    return root


def ingest(data_root: Path, payloads: dict[str, bytes]) -> None:
    """Drop each payload at its path in the inbox (such as `gmail/note.eml`), then ingest."""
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


def run_librarian() -> int:
    return main(["librarian", "run"])


def dream() -> int:
    return main(["librarian", "dream"])


def run_error(data_root: Path) -> str:
    """The whole error of the last run that failed, as the command keeps it under the data
    root."""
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


OWN_TASKS, TOPIC = "own-tasks.md", "topics/wedding.md"
SUIT = (
    f"- [ ] me → me: get the suit pressed · promised {days_ago(12)} · due ~{days_ago(-20)} "
    f"[ep:{NOTE}]"
)
"""An own task that belongs to no topic, estimated for a day ahead: dreaming has nothing to
place (#202)."""
KENNEL = f"- [ ] me → me: book the kennel · promised {days_ago(12)} · due {days_ago(2)} [ep:{NOTE}]"
"""One that is two days past the date the owner gave it."""


def own_tasks(*lines: str) -> str:
    """The own-tasks file, with `lines` as its tasks."""
    return "# Own tasks\n\n" + "".join(f"{line}\n" for line in lines)


def wedding(*loops: str) -> str:
    """The wedding's page, with `loops` as its open loops."""
    return textwrap.dedent(
        """\
        ---
        type: topic
        aliases: []
        status: active
        summary: Dave's wedding on Oct 24.
        updated: {updated}
        ---
        # Wedding

        ## Current state
        The suit needs pressing [ep:{note}].

        ## Decisions

        ## Open loops
        {loops}

        ## Notes
        """
    ).format(updated=days_ago(12), note=NOTE, loops="\n".join(loops))


def run_writing(data_root: Path, files: dict[str, str]) -> None:
    """One librarian run over the owner's note to themselves, whose consolidation writes
    `files`."""
    ingest(data_root, {"gmail/note.eml": email()})
    script(
        data_root,
        observation=[{"observe": True, "links": {"Before the wedding": ["wedding"]}}],
        consolidation=[{"write": path, "text": text} for path, text in files.items()],
    )
    assert run_librarian() == 0


def night(data_root: Path, subject: str, **phases: list[dict]) -> int:
    """A later librarian run over one new note about `subject`, its sessions following
    `phases`."""
    ingest(
        data_root,
        {
            f"gmail/{subject.lower()}.eml": email(
                message_id=f"{subject.lower()}@example.net",
                date=mailed(1, "08:00"),
                subject=subject,
            )
        },
    )
    script(data_root, observation=[{"observe": True}], **phases)
    return run_librarian()


def test_a_consolidation_session_that_writes_the_own_tasks_file_stays_in_bounds(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(SUIT)})

    assert wiki_files(data_root)[OWN_TASKS] == own_tasks(SUIT)
    assert OWN_TASKS in committed(data_root)
    # The session was told where an own task with no topic goes.
    [session] = sessions(data_root, "consolidation")
    assert f"`{data_root / 'wiki' / OWN_TASKS}`" in session["prompt"]


def test_a_wiki_with_no_own_task_has_no_own_tasks_file(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(SUIT)})

    assert OWN_TASKS not in wiki_files(data_root)
    assert "Lint-Warnings: 0" in commit_messages(data_root)[0]


PLAIN = "- [ ] get the suit pressed"
"""A task as a daily note writes one: no loop line."""
WITH_DAVE = f"- [ ] me → [[david-kim]]: send the reading · promised {days_ago(12)} [ep:{NOTE}]"
"""A loop with another party, which has a page to go on."""

LEFT_WRONG = {
    "a line that isn't a loop line": (PLAIN, f"{OWN_TASKS}:3: malformed loop"),
    "a loop with another party": (WITH_DAVE, f"{OWN_TASKS}:3: a loop with another party"),
}


@pytest.mark.parametrize("wrong", LEFT_WRONG, ids=list(LEFT_WRONG))
def test_a_consolidation_session_that_leaves_the_own_tasks_file_wrong_is_resumed_to_fix_it(
    data_root: Path, wrong: str
):
    line, finding = LEFT_WRONG[wrong]
    ingest(data_root, {"gmail/note.eml": email()})
    script(
        data_root,
        observation=[{"observe": True, "links": {"Before the wedding": ["wedding"]}}],
        consolidation=[{"write": OWN_TASKS, "text": own_tasks(line)}],
        consolidation_resume=[{"write": OWN_TASKS, "text": own_tasks(SUIT)}],
    )

    assert run_librarian() == 0

    _, resumed = sessions(data_root, "consolidation")
    assert finding in resumed["prompt"]
    assert wiki_files(data_root)[OWN_TASKS] == own_tasks(SUIT)


@pytest.mark.parametrize("wrong", LEFT_WRONG, ids=list(LEFT_WRONG))
def test_an_own_tasks_file_left_wrong_is_never_committed(data_root: Path, wrong: str):
    line, finding = LEFT_WRONG[wrong]
    run_writing(data_root, {TOPIC: wedding()})
    history = commit_messages(data_root)

    failed = night(
        data_root, "Kennel", consolidation=[{"write": OWN_TASKS, "text": own_tasks(line)}]
    )

    assert failed != 0
    assert finding in run_error(data_root)
    assert OWN_TASKS not in wiki_files(data_root)
    assert commit_messages(data_root) == history


def commit_by_hand(data_root: Path, files: dict[str, str]) -> None:
    """Commits `files` into the wiki under the last run's message, so the cursor stays: as a
    wiki a rule tightened since its last run would be."""
    repository = GitWikiRepository.open(data_root / "wiki", data_root / "wiki.git")
    for path, text in files.items():
        (data_root / "wiki" / path).parent.mkdir(parents=True, exist_ok=True)
        (data_root / "wiki" / path).write_text(text)
    repository.commit(repository.commits()[0].message)


def test_an_error_the_own_tasks_file_already_had_is_handed_to_consolidation_to_fix(
    data_root: Path,
):
    run_writing(data_root, {TOPIC: wedding()})
    commit_by_hand(data_root, {OWN_TASKS: own_tasks(PLAIN)})

    fixed = night(
        data_root, "Kennel", consolidation=[{"write": OWN_TASKS, "text": own_tasks(SUIT)}]
    )

    assert fixed == 0
    consolidation = sessions(data_root, "consolidation")[-1]
    [error] = consolidation["errors"]
    assert error["path"] == OWN_TASKS and "malformed loop" in error["message"]
    assert wiki_files(data_root)[OWN_TASKS] == own_tasks(SUIT)


# The host drops a closed own task 30 days after it closed. These runs are told the day.

OPENED = f"me → me: {{what}} · promised 2026-10-30 [ep:{NOTE}]"
STILL_OPEN = "- [ ] " + OPENED.format(what="get the suit pressed")
CLOSED_ON_THE_10TH = (
    "- [x] " + OPENED.format(what="book the kennel") + f" · closed 2026-11-10 [ep:{NOTE}]"
)
CLOSED_ON_THE_11TH = (
    "- [x] " + OPENED.format(what="order the boutonniere") + f" · closed 2026-11-11 [ep:{NOTE}]"
)


def run_on(data_root: Path, day: str, **phases: list[dict]) -> None:
    """A librarian run told that it is early on `day`, over one new note of that day, its
    sessions following `phases`."""
    now = datetime.combine(datetime.fromisoformat(day), time(3), CHICAGO)
    ingest(
        data_root,
        {f"gmail/{day}.eml": email(message_id=f"{day}@example.net", date=format_datetime(now))},
    )
    script(data_root, observation=[{"observe": True}], **phases)
    librarian.run(
        load_data_root(),
        owner=load_owner(),
        time_zone=load_time_zone(),
        config=load_librarian_config(),
        now=lambda: now,
    )


def test_a_run_drops_a_closed_own_task_30_days_after_it_closed_and_not_before(data_root: Path):
    ingest(data_root, {"gmail/note.eml": email(date="Fri, 30 Oct 2026 21:30:00 -0500")})
    written = own_tasks(STILL_OPEN, CLOSED_ON_THE_10TH, CLOSED_ON_THE_11TH)
    run_on(data_root, "2026-11-12", consolidation=[{"write": OWN_TASKS, "text": written}])
    assert wiki_files(data_root)[OWN_TASKS] == written

    # 29 days after the first of them closed, the file is as the session left it.
    run_on(data_root, "2026-12-09")
    assert wiki_files(data_root)[OWN_TASKS] == written
    assert OWN_TASKS not in committed(data_root)

    # On the 30th day that one goes, in the run's own commit: no session wrote the file.
    run_on(data_root, "2026-12-10")
    assert wiki_files(data_root)[OWN_TASKS] == own_tasks(STILL_OPEN, CLOSED_ON_THE_11TH)
    assert OWN_TASKS in committed(data_root)
    assert commit_messages(data_root)[0].startswith("librarian run: 1 new episodes")

    # The next day the other goes. An open task stays however old it is, and so does the title.
    run_on(data_root, "2026-12-11")
    assert wiki_files(data_root)[OWN_TASKS] == own_tasks(STILL_OPEN)
    # Git keeps what was dropped.
    assert "book the kennel" in git(data_root, "show", f"HEAD~2:{OWN_TASKS}")


def test_a_closed_loop_on_a_page_is_never_dropped(data_root: Path):
    ingest(data_root, {"gmail/note.eml": email(date="Fri, 30 Oct 2026 21:30:00 -0500")})
    page = wedding(STILL_OPEN, CLOSED_ON_THE_10TH).replace(days_ago(12), "2026-11-12")
    run_on(data_root, "2026-11-12", consolidation=[{"write": TOPIC, "text": page}])

    run_on(data_root, "2027-03-01")

    assert wiki_files(data_root)[TOPIC] == page


# Dreaming


def candidates(data_root: Path) -> list[list[dict]]:
    """The candidates each dreaming session was offered, in order."""
    return [session["candidates"] for session in sessions(data_root, "dreaming")]


PAST_DUE = {
    "id": "c01",
    "kind": "loop-past-due",
    "pages": [OWN_TASKS],
    "path": OWN_TASKS,
    "line": 4,
    "message": f"a loop past due: due {days_ago(2)}, 2 days ago",
    "episodes": [NOTE],
}
"""The kennel's candidate, as a dreaming session is given it."""


def kennel_booked() -> str:
    """The own-tasks file with the kennel's task closed yesterday, citing the owner's note."""
    done = KENNEL.replace("- [ ]", "- [x]") + f" · closed {days_ago(1)} [ep:{NOTE}]"
    return own_tasks(SUIT, done)


def test_an_own_task_past_its_given_date_is_a_past_due_candidate(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(SUIT, KENNEL)})
    script(data_root, dreaming=[{"outcomes": [{"candidate": "c01", "outcome": "dismissed"}]}])

    assert dream() == 0

    # Lint warned of it in the librarian run's commit, and dreaming was offered it.
    warned = f"- {OWN_TASKS}:4: a loop past due: due {days_ago(2)}, 2 days ago"
    assert warned in commit_messages(data_root)[1]
    assert candidates(data_root) == [[PAST_DUE]]


def test_a_dreaming_session_that_writes_the_own_tasks_file_stays_in_bounds(data_root: Path):
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(SUIT, KENNEL)})
    script(
        data_root,
        dreaming=[
            {"write": OWN_TASKS, "text": kennel_booked()},
            {"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": [OWN_TASKS]}]},
        ],
    )

    assert dream() == 0

    assert wiki_files(data_root)[OWN_TASKS] == kennel_booked()
    assert committed(data_root) == [OWN_TASKS]
    assert (
        f"- c01 · loop-past-due · {OWN_TASKS} [ep:{NOTE}] · applied: {OWN_TASKS}"
        in (commit_messages(data_root)[0])
    )
    # The session was told it may write the file.
    [session] = sessions(data_root, "dreaming")
    assert f"`{data_root / 'wiki' / OWN_TASKS}`" in session["prompt"]


OUT_OF_BOUNDS = {
    "a change no outcome claims": (
        [
            {"write": OWN_TASKS, "text": kennel_booked()},
            {"outcomes": [{"candidate": "c01", "outcome": "dismissed"}]},
        ],
        f"the dreaming session changed {OWN_TASKS}, which no outcome claims",
    ),
    "a claim to a file left as it was": (
        [{"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": [OWN_TASKS]}]}],
        f"c01 names {OWN_TASKS}, which this session didn't change",
    ),
    "a line that isn't a loop line": (
        [
            {"write": OWN_TASKS, "text": own_tasks(SUIT, PLAIN)},
            {"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": [OWN_TASKS]}]},
        ],
        f"{OWN_TASKS}:4: malformed loop",
    ),
}


@pytest.mark.parametrize("wrong", OUT_OF_BOUNDS, ids=list(OUT_OF_BOUNDS))
def test_a_dreaming_session_changes_the_own_tasks_file_only_to_settle_a_candidate(
    data_root: Path, wrong: str
):
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(SUIT, KENNEL)})
    history = commit_messages(data_root)
    actions, reason = OUT_OF_BOUNDS[wrong]
    script(data_root, dreaming=actions, dreaming_resume=actions[-1:])

    assert dream() != 0

    assert reason in run_error(data_root)
    assert wiki_files(data_root)[OWN_TASKS] == own_tasks(SUIT, KENNEL)
    assert commit_messages(data_root) == history


def test_a_dismissed_own_task_isnt_offered_again_until_the_own_tasks_file_changes(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    run_writing(data_root, {TOPIC: wedding(), OWN_TASKS: own_tasks(SUIT, KENNEL)})
    dismissing = [{"outcomes": [{"candidate": "c01", "outcome": "dismissed"}]}]
    script(data_root, dreaming=dismissing)
    assert dream() == 0
    capsys.readouterr()

    # Dreaming remembers what it dismissed: the next run has nothing to judge.
    assert dream() == 0
    assert len(candidates(data_root)) == 1
    assert "every candidate is held back (1)" in capsys.readouterr().out

    # A night that changes the file brings its candidate back.
    reworded = own_tasks(SUIT.replace("pressed", "cleaned and pressed"), KENNEL)
    assert night(data_root, "Kennel", consolidation=[{"write": OWN_TASKS, "text": reworded}]) == 0
    script(data_root, dreaming=dismissing)
    assert dream() == 0
    assert candidates(data_root) == [[PAST_DUE], [PAST_DUE]]
