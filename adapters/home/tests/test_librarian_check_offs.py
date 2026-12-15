"""Check-offs in librarian runs: whole runs over a temporary data root, through the stand-in
`claude` (#200).

A check-off is the owner's mark on one item of the action items page. The night after the owner
ticks an item, the librarian run closes its loop, citing the check-off, and the host makes sure
of it. The stand-in follows a script, as in `test_librarian_run.py`, and records the check-offs
listed under its prompt's `## Check-offs` heading, as `check_offs`. The tests assert on the wiki,
its git history, the status, and what a session was given. Everything here is fictional.
"""

import json
import re
import subprocess
import textwrap
from datetime import datetime, time, timedelta
from email.utils import format_datetime
from itertools import takewhile
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.action_items import LoopReference, find_item_id
from pa_core.librarian.wiki import WikiLoop, parse_loop
from pa_core.normalizers.assistant_chat import encode_exchange
from pa_core.status import LibrarianRun, read_status
from pa_home.cli import main
from pa_home.librarian_project import LIBRARIAN_PROJECT, WIKI_SCHEMA

CHICAGO = ZoneInfo("America/Chicago")
"""The owner's time zone."""


def days_ago(days: int) -> str:
    """The date `days` days before today in the owner's time zone; runs are told the clock."""
    return (datetime.now(CHICAGO).date() - timedelta(days=days)).isoformat()


TODAY = days_ago(0)
"""The day the owner makes every mark here, and the day each run is told."""


def mailed(days: int, clock: str) -> str:
    """An email's `Date`: `clock` in the owner's time zone, `days` days before today."""
    moment = datetime.combine(
        datetime.now(CHICAGO).date() - timedelta(days=days), time.fromisoformat(clock), CHICAGO
    )
    return format_datetime(moment)


def email(
    *,
    message_id: str = "roof-0001@summit-roofing.example",
    date: str = mailed(6, "10:30"),
    sender: str = "Summit Roofing <office@summit-roofing.example>",
    subject: str = "Deposit",
    body: str = "The deposit is due in three days. We'll send the permit once it's filed.",
) -> bytes:
    return (
        "X-Gmail-Labels: Inbox\r\n"
        f"Message-ID: <{message_id}>\r\n"
        f"Date: {date}\r\n"
        f"From: {sender}\r\n"
        "To: Argus McNevans <argus@example.com>\r\n"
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
        "PA_LIBRARIAN_SANDBOX",
        "PA_VAULT_DIR",
        "PA_VAULT_VIEW",
    ):
        monkeypatch.delenv(var, raising=False)
    return root


def ingest_one(data_root: Path, name: str, payload: bytes) -> str:
    """Ingests `payload` at `name` in the inbox (`<source>/<file>`), and returns the id of the
    episode it makes."""
    directory = data_root / "l0" / "episodes" / name.partition("/")[0]
    before = set(directory.rglob("*.json"))
    target = data_root / "inbox" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    assert main(["ingest"]) == 0
    [made] = set(directory.rglob("*.json")) - before
    return json.loads(made.read_bytes())["episode_id"]


def script(data_root: Path, **phases: list[dict]) -> None:
    (data_root.parent / "script.json").write_text(json.dumps(phases))


def sessions(data_root: Path, phase: str | None = None) -> list[dict]:
    """What each session was given, in order; only `phase`'s sessions if given."""
    log = data_root.parent / "sessions.jsonl"
    records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return [r for r in records if phase is None or r["phase"] == phase]


def run_librarian() -> int:
    return main(["librarian", "run"])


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


def fields(message: str) -> dict[str, str]:
    """The `Field: value` lines that end a run's commit message."""
    lines = message.strip().split("\n\n")[-1].splitlines()
    return dict(line.split(": ", 1) for line in lines)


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


def last_run(data_root: Path) -> LibrarianRun:
    """The status's record of the last librarian run."""
    run = read_status(data_root / "status" / "status.json").wiki.last_run
    assert run is not None
    return run


# The wiki: the roofer's page, with what the owner owes them and what they owe the owner.

ROOFER = "orgs/summit-roofing.md"


def deposit(mail: str) -> str:
    """The loop the owner owes the roofer, opened by the episode `mail`."""
    return (
        f"- [ ] me → [[summit-roofing]]: pay the deposit · asked {days_ago(6)} "
        f"· due {days_ago(3)} [ep:{mail}]"
    )


def permit(mail: str) -> str:
    """The loop the roofer owes the owner, opened by the same episode."""
    return f"- [ ] [[summit-roofing]] → me: send the permit · promised {days_ago(6)} [ep:{mail}]"


def roofer(mail: str, *loops: str, state: str = "The deposit is due") -> str:
    """The roofer's page, with `loops` as its open loops."""
    return textwrap.dedent(
        """\
        ---
        type: organization
        aliases: []
        status: active
        summary: The roofer replacing the back porch's roof.
        updated: {updated}
        domains: [summit-roofing.example]
        ---
        # Summit Roofing

        ## Current state
        {state} [ep:{mail}].

        ## Open loops
        {loops}

        ## Notes
        """
    ).format(updated=TODAY, state=state, mail=mail, loops="\n".join(loops))


def closing(loop: str, episode: str, day: str = TODAY) -> str:
    """The open `loop` line closed on `day`, citing `episode`."""
    return loop.replace("- [ ]", "- [x]") + f" · closed {day} [ep:{episode}]"


def reference(page: str, line: str) -> LoopReference:
    """The reference of the loop `line` holds on `page`, as the action items page makes it."""
    loop = parse_loop(line)
    assert loop is not None
    return LoopReference.of(WikiLoop(page, loop))


def check_off(named: LoopReference, *, ticked: bool = True, note: str = "") -> bytes:
    """A check-off of the item for the loop `named`, as the collector lands it, read now."""
    payload = {"reference": named.to_json(), "ticked": ticked, "note": note}
    captured = datetime.now(CHICAGO).isoformat()
    return f"Captured-At: {captured}\n\n{json.dumps(payload, indent=2)}\n".encode()


def first_night(data_root: Path, pages=None) -> str:
    """One librarian run over the roofer's email, whose consolidation writes the roofer's page
    with both loops (or `pages`, given the email's episode id). Returns the email's id."""
    mail = ingest_one(data_root, "gmail/deposit.eml", email())
    written = {ROOFER: roofer(mail, deposit(mail), permit(mail))} if pages is None else pages(mail)
    script(
        data_root,
        observation=[{"observe": True, "links": {"Deposit": ["summit-roofing"]}}],
        consolidation=[{"write": path, "text": text} for path, text in written.items()],
    )
    assert run_librarian() == 0
    return mail


def tick(data_root: Path, page: str, line: str, *, ticked: bool = True, note: str = "") -> str:
    """The owner marks the item for the loop `line` holds on `page`, and a capture cycle lands
    the mark in L0. Returns the check-off's episode id."""
    payload = check_off(reference(page, line), ticked=ticked, note=note)
    return ingest_one(data_root, f"action_items/{len(payload)}-{ticked}.checkoff", payload)


OWN_TASKS = "own-tasks.md"


def gutters(note: str) -> str:
    """An own task that belongs to no topic, opened by the episode `note`."""
    return f"- [ ] me → me: clean the gutters · promised {days_ago(6)} [ep:{note}]"


def own_tasks(*lines: str) -> str:
    """The own-tasks file, with `lines` as its tasks."""
    return "# Own tasks\n\n" + "".join(f"{line}\n" for line in lines)


def note_to_self(data_root: Path) -> str:
    """Lands mail the owner sent themselves about the gutters, and returns its episode id."""
    return ingest_one(
        data_root,
        "gmail/gutters.eml",
        email(
            message_id="gutters-0001@example.com",
            sender="Argus McNevans <argus@example.com>",
            subject="Gutters",
            body="Clean the gutters before the roofers come.",
        ).replace(b"X-Gmail-Labels: Inbox", b"X-Gmail-Labels: Sent"),
    )


def test_a_ticked_check_off_is_offered_with_its_loop_and_the_run_commits_the_loop_closed(
    data_root: Path,
):
    mail = first_night(data_root)
    paid = tick(data_root, ROOFER, deposit(mail), note="paid by check, they'll send a receipt")
    closed = roofer(mail, closing(deposit(mail), paid), permit(mail), state="The deposit is paid")
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    # Consolidation was given the check-off with the loop the host resolved for it.
    consolidation = sessions(data_root, "consolidation")[-1]
    assert consolidation["check_offs"] == [
        {
            "episode": paid,
            "day": TODAY,
            "ticked": True,
            "note": "paid by check, they'll send a receipt",
            "loop": {"page": ROOFER, "line": deposit(mail)},
        }
    ]
    # The run committed that loop closed, citing the check-off, on the check-off's day.
    assert wiki_files(data_root)[ROOFER] == closed
    assert f"· closed {TODAY} [ep:{paid}]" in git(data_root, "show", f"HEAD:{ROOFER}")
    assert committed(data_root) == [f"days/{TODAY}.md", ROOFER]


def test_a_session_that_leaves_a_ticked_loop_open_is_resumed_to_close_it(data_root: Path):
    mail = first_night(data_root)
    paid = tick(data_root, ROOFER, deposit(mail))
    closed = roofer(mail, closing(deposit(mail), paid), permit(mail), state="The deposit is paid")
    # The session folds its observations in and leaves the loop as it was.
    script(data_root, consolidation_resume=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    _, resumed = sessions(data_root, "consolidation")[-2:]
    told = " ".join(resumed["prompt"].split())
    assert f"{ROOFER}: the owner ticked this loop's item, in the check-off [ep:{paid}]" in told
    # It is told the line to write.
    assert f"`{closing(deposit(mail), paid)}`" in told
    assert wiki_files(data_root)[ROOFER] == closed
    assert fields(commit_messages(data_root)[0])["Consolidation-Resumes"] == "1"


WRONGLY_CLOSED = {
    "left open": lambda mail, paid: deposit(mail),
    "closed on another episode": lambda mail, paid: closing(deposit(mail), mail),
    "closed on another day": lambda mail, paid: closing(deposit(mail), paid, days_ago(1)),
}


@pytest.mark.parametrize("wrong", WRONGLY_CLOSED, ids=list(WRONGLY_CLOSED))
def test_a_run_whose_session_never_closes_a_ticked_loop_on_its_check_off_fails(
    data_root: Path, wrong: str
):
    mail = first_night(data_root)
    history, before = commit_messages(data_root), wiki_files(data_root)
    paid = tick(data_root, ROOFER, deposit(mail))
    left = roofer(mail, WRONGLY_CLOSED[wrong](mail, paid), permit(mail))
    writing = [{"write": ROOFER, "text": left}]
    script(data_root, consolidation=writing, consolidation_resume=writing)

    assert run_librarian() != 0

    # The session was resumed twice, as for a lint error, and then the run failed.
    assert len(sessions(data_root, "consolidation")) == 1 + 3
    assert "the consolidation session left 1 lint errors after 2 resumes" in run_error(data_root)
    assert f"[ep:{paid}]" in run_error(data_root)
    assert wiki_files(data_root) == before
    assert commit_messages(data_root) == history
    # The check-off is still new: the next run is offered it again.
    run_librarian()
    again = sessions(data_root, "consolidation")[1 + 3]
    assert [listed["episode"] for listed in again["check_offs"]] == [paid]


def reworded(mail: str) -> str:
    """The deposit's loop as the wiki worded it when the owner's device last showed the page."""
    return deposit(mail).replace("pay the deposit", "send the deposit check")


def moved(mail: str) -> str:
    """The deposit's loop as it stood on a page since merged into the roofer's."""
    return deposit(mail).replace("[[summit-roofing]]", "[[summit-roofers]]")


NO_LONGER_MATCHING = {
    "reworded": lambda mail: reference(ROOFER, reworded(mail)),
    "moved by a merge": lambda mail: reference("orgs/summit-roofers.md", moved(mail)),
}


@pytest.mark.parametrize("changed", NO_LONGER_MATCHING, ids=list(NO_LONGER_MATCHING))
def test_a_check_off_whose_loop_has_changed_is_offered_with_the_loops_sharing_its_citations(
    data_root: Path, changed: str
):
    note = note_to_self(data_root)
    mail = first_night(
        data_root,
        lambda mail: {
            ROOFER: roofer(mail, deposit(mail), permit(mail)),
            OWN_TASKS: own_tasks(gutters(note)),
        },
    )
    payload = check_off(NO_LONGER_MATCHING[changed](mail))
    paid = ingest_one(data_root, "action_items/deposit.checkoff", payload)
    closed = roofer(mail, closing(deposit(mail), paid), permit(mail), state="The deposit is paid")
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    # The loops that cite the episode the ticked loop cited, and not the one that cites another.
    assert sessions(data_root, "consolidation")[-1]["check_offs"] == [
        {
            "episode": paid,
            "day": TODAY,
            "ticked": True,
            "loop": None,
            "sharing_citations": [
                {"page": ROOFER, "line": deposit(mail)},
                {"page": ROOFER, "line": permit(mail)},
            ],
        }
    ]
    # The session placed it among them.
    assert wiki_files(data_root)[ROOFER] == closed


GONE = LoopReference(
    page="people/jordan-reyes.md",
    owed_by="me",
    owed_to="jordan-reyes",
    episodes=("gmail_0a1b2c3d4e5f6a7b",),
    what_digest="5d0c1f6f3a2b4c7e",
)
"""A loop the wiki holds nothing of: no loop there cites the episode that opened it."""


def pages_of(files: dict[str, str]) -> dict[str, str]:
    """`files` without the day logs."""
    return {path: text for path, text in files.items() if path.partition("/")[0] != "days"}


def test_a_check_off_the_host_finds_no_loop_for_changes_nothing_and_is_counted_as_unplaced(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    first_night(data_root)
    before = pages_of(wiki_files(data_root))
    lost = ingest_one(
        data_root, "action_items/gate-code.checkoff", check_off(GONE, note="sent it on Tuesday")
    )

    assert run_librarian() == 0

    # The session was told the host found nothing to place it among.
    assert sessions(data_root, "consolidation")[-1]["check_offs"] == [
        {
            "episode": lost,
            "day": TODAY,
            "ticked": True,
            "note": "sent it on Tuesday",
            "loop": None,
            "sharing_citations": [],
        }
    ]
    # Nothing changed but the day log, which gained the check-off's observation.
    assert pages_of(wiki_files(data_root)) == before
    assert committed(data_root) == [f"days/{TODAY}.md"]
    # It is counted, in the run's commit and in the status, and never silently dropped.
    recorded = fields(commit_messages(data_root)[0])
    assert (recorded["Check-Offs"], recorded["Check-Offs-Unplaced"]) == ("1", "1")
    assert last_run(data_root).check_offs_unplaced == 1
    capsys.readouterr()
    assert main(["status"]) == 0
    shown = capsys.readouterr().out
    assert ", 1 check-offs unplaced\n" in shown
    # `pa status` shows the count and nothing of the check-off.
    assert not [word for word in ("Tuesday", "jordan", lost) if word in shown]


def test_a_check_off_the_session_places_among_no_loop_is_counted_as_unplaced(data_root: Path):
    mail = first_night(data_root)
    before = wiki_files(data_root)[ROOFER]
    ingest_one(
        data_root, "action_items/deposit.checkoff", check_off(reference(ROOFER, reworded(mail)))
    )

    # The session judges that neither loop sharing its citations is plainly the one.
    assert run_librarian() == 0

    assert wiki_files(data_root)[ROOFER] == before
    assert last_run(data_root).check_offs_unplaced == 1


def test_a_run_that_placed_every_check_off_counts_none_unplaced(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    mail = first_night(data_root)
    # A run with no check-off records none, and its commit says nothing of them.
    assert last_run(data_root).check_offs_unplaced == 0
    assert "Check-Offs" not in fields(commit_messages(data_root)[0])
    paid = tick(data_root, ROOFER, deposit(mail))
    formerly = permit(mail).replace("send the permit", "mail the permit")
    sent = ingest_one(
        data_root, "action_items/permit.checkoff", check_off(reference(ROOFER, formerly))
    )
    closed = roofer(mail, closing(deposit(mail), paid), closing(permit(mail), sent))
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    recorded = fields(commit_messages(data_root)[0])
    assert (recorded["Check-Offs"], recorded["Check-Offs-Unplaced"]) == ("2", "0")
    assert last_run(data_root).check_offs_unplaced == 0
    capsys.readouterr()
    assert main(["status"]) == 0
    assert ", 0 check-offs unplaced\n" in capsys.readouterr().out


def test_a_check_off_of_a_loop_already_closed_changes_nothing_and_doesnt_fail_the_run(
    data_root: Path,
):
    # The roofer's receipt had closed the loop before the owner's device showed it.
    def settled(mail: str) -> str:
        return closing(deposit(mail), mail, days_ago(4))

    mail = first_night(data_root, lambda mail: {ROOFER: roofer(mail, settled(mail))})
    before = wiki_files(data_root)[ROOFER]
    again = tick(data_root, ROOFER, deposit(mail))

    assert run_librarian() == 0

    # The session was given the loop as it stands, closed.
    [listed] = sessions(data_root, "consolidation")[-1]["check_offs"]
    assert (listed["episode"], listed["loop"]) == (again, {"page": ROOFER, "line": settled(mail)})
    # The loop stays closed as it was, on the episode that closed it, and nothing is unplaced.
    assert wiki_files(data_root)[ROOFER] == before
    assert len(sessions(data_root, "consolidation")) == 2
    assert last_run(data_root).check_offs_unplaced == 0


def test_a_check_off_of_a_loop_the_wiki_holds_closed_and_open_is_held_to_the_open_one(
    data_root: Path,
):
    # A session closed the loop and wrote it again open: the page lists the open one.
    def twice(mail: str) -> dict[str, str]:
        settled = closing(deposit(mail), mail, days_ago(4))
        return {ROOFER: roofer(mail, settled, deposit(mail))}

    mail = first_night(data_root, twice)
    tick(data_root, ROOFER, deposit(mail))

    # The session leaves both lines as they are, so the open one is still open.
    assert run_librarian() == 1

    [listed] = sessions(data_root, "consolidation")[1]["check_offs"]
    assert listed["loop"] == {"page": ROOFER, "line": deposit(mail)}
    assert "the loop isn't closed citing it" in run_error(data_root)


def test_a_note_on_an_unticked_item_is_offered_as_the_owners_word_and_needs_no_closure(
    data_root: Path,
):
    mail = first_night(data_root)
    before = wiki_files(data_root)[ROOFER]
    noted = tick(data_root, ROOFER, deposit(mail), ticked=False, note="pushed to January")

    # The session folds the note in, or doesn't: the host asks for no closure.
    assert run_librarian() == 0

    consolidation = sessions(data_root, "consolidation")[-1]
    assert consolidation["check_offs"] == [
        {
            "episode": noted,
            "day": TODAY,
            "ticked": False,
            "note": "pushed to January",
            "loop": {"page": ROOFER, "line": deposit(mail)},
        }
    ]
    told = " ".join(consolidation["prompt"].split())
    assert "A `note` is the owner's own word, as an owner turn in a chat is" in told
    assert wiki_files(data_root)[ROOFER] == before
    assert len(sessions(data_root, "consolidation")) == 2
    assert last_run(data_root).check_offs_unplaced == 0


def test_a_superseded_version_of_a_check_off_is_never_offered(data_root: Path):
    mail = first_night(data_root)
    first = tick(data_root, ROOFER, deposit(mail))
    latest = tick(data_root, ROOFER, deposit(mail), note="paid by check")
    closed = roofer(mail, closing(deposit(mail), latest), permit(mail))
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    # Each session is given the owner's latest mark on the item, and the version it replaces
    # only by name.
    observation = sessions(data_root, "observation")[-1]
    assert [(e["id"], e.get("supersedes")) for e in observation["episodes"]] == [(latest, [first])]
    consolidation = sessions(data_root, "consolidation")[-1]
    assert [listed["episode"] for listed in consolidation["check_offs"]] == [latest]
    assert first not in consolidation["prompt"]
    # The loop is closed on the latest version: the host asked for that one.
    assert wiki_files(data_root)[ROOFER] == closed
    assert first not in "".join(wiki_files(data_root).values())


def test_a_check_off_closes_the_loop_whoever_owed_it(data_root: Path):
    mail = first_night(data_root)
    # The permit came in the post: no episode ever closed what the roofer owed.
    arrived = tick(data_root, ROOFER, permit(mail), note="came in the post")
    closed = roofer(mail, deposit(mail), closing(permit(mail), arrived))
    script(data_root, consolidation_resume=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    # The host held the session to it as it holds one to a loop of the owner's own.
    assert fields(commit_messages(data_root)[0])["Consolidation-Resumes"] == "1"
    assert wiki_files(data_root)[ROOFER] == closed


def test_the_observation_session_is_given_the_check_offs_and_the_day_log_gains_one_observation(
    data_root: Path,
):
    mail = first_night(data_root)
    paid = tick(data_root, ROOFER, deposit(mail), note="paid by check")
    closed = roofer(mail, closing(deposit(mail), paid), permit(mail))
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    observation = sessions(data_root, "observation")[-1]
    [listed] = observation["episodes"]
    assert (listed["id"], listed["kind"], listed["day"]) == (paid, "check_off", TODAY)
    # Observation is told which loop the mark is on, as consolidation is, so that it can say
    # what the owner checked off.
    assert observation["check_offs"] == sessions(data_root, "consolidation")[-1]["check_offs"]
    # The day log of the check-off's day gained an observation citing it.
    assert wiki_files(data_root)[f"days/{TODAY}.md"] == (
        f"- check_off about None with [[someone]] [ep:{paid}]\n"
    )


def test_a_check_off_of_an_own_task_closes_its_line_in_the_own_tasks_file(data_root: Path):
    note = note_to_self(data_root)
    first_night(
        data_root,
        lambda mail: {
            ROOFER: roofer(mail, deposit(mail), permit(mail)),
            OWN_TASKS: own_tasks(gutters(note)),
        },
    )
    done = tick(data_root, OWN_TASKS, gutters(note))
    closed = own_tasks(closing(gutters(note), done))
    script(data_root, consolidation_resume=[{"write": OWN_TASKS, "text": closed}])

    assert run_librarian() == 0

    first, resumed = sessions(data_root, "consolidation")[-2:]
    assert first["check_offs"] == [
        {
            "episode": done,
            "day": TODAY,
            "ticked": True,
            "loop": {"page": OWN_TASKS, "line": gutters(note)},
        }
    ]
    # Left open, it is the session's to close, as a loop on a page is.
    assert f"{OWN_TASKS}: the owner ticked this loop's item" in resumed["prompt"]
    assert wiki_files(data_root)[OWN_TASKS] == closed
    assert committed(data_root) == [f"days/{TODAY}.md", OWN_TASKS]


# The action items page, in the view the host publishes.


@pytest.fixture
def view(data_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The view's folder, named in the configuration and made in a vault copy."""
    vault = tmp_path / "vault"
    (vault / "Daily").mkdir(parents=True)
    (vault / "Wiki").mkdir()
    monkeypatch.setenv("PA_VAULT_DIR", str(vault))
    monkeypatch.setenv("PA_VAULT_DAILY_NOTES", "Daily")
    monkeypatch.setenv("PA_VAULT_VIEW", "Wiki")
    # A capture cycle here collects the vault and the page, and no source over the network.
    for var in ("PA_GMAIL_TOKEN", "PA_ICLOUD_CALENDARS"):
        monkeypatch.delenv(var, raising=False)
    return vault / "Wiki"


def published_page(view: Path) -> dict[str, list[str]]:
    """The action items page after a publish: its item lines under each `## ` heading."""
    assert main(["view", "publish"]) == 0
    groups: dict[str, list[str]] = {}
    heading = ""
    for line in (view / "action-items.md").read_text().splitlines():
        if line.startswith("## "):
            heading = line.removeprefix("## ")
        elif line.startswith("- ["):
            groups.setdefault(heading, []).append(line)
    return groups


def test_after_the_run_the_page_lists_the_item_under_closed_and_not_in_its_group(
    data_root: Path, view: Path
):
    mail = first_night(data_root)
    item = reference(ROOFER, deposit(mail)).id
    # The item the owner ticks: overdue, in the near term.
    listed = published_page(view)
    assert [find_item_id(line) for line in listed["Near term"]] == [item]
    paid = tick(data_root, ROOFER, deposit(mail))
    closed = roofer(mail, closing(deposit(mail), paid), permit(mail))
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])
    assert run_librarian() == 0

    listed = published_page(view)

    today = datetime.now(CHICAGO).date()
    assert listed["Closed in the last 7 days"] == [
        "- [x] Pay the deposit · [[Wiki/orgs/summit-roofing|summit-roofing]] "
        f"· closed {today:%b} {today.day} ^{item}"
    ]
    assert "Near term" not in listed
    # What the roofer still owes is the one open item left.
    assert [line.partition(": ")[2] for line in listed["Unsure"]] == [
        f"Send the permit ^{reference(ROOFER, permit(mail)).id}"
    ]


# From the page to the wiki and back: the collector, the runs and the publish together (#199).


def capture() -> None:
    """A capture cycle, as `pa capture` runs one: it collects the owner's marks from the page,
    lands them in L0, and publishes the view."""
    assert main(["capture"]) == 0


def tick_on_the_page(view: Path, item: str, *under: str) -> None:
    """The owner's device ticks the item `item` on the page, and puts `under` under it."""
    lines = (view / "action-items.md").read_text().splitlines()
    [at] = [number for number, line in enumerate(lines) if find_item_id(line) == item]
    assert lines[at].startswith("- [ ] ")
    lines[at : at + 1] = ["- [x] " + lines[at].removeprefix("- [ ] "), *under]
    (view / "action-items.md").write_text("".join(f"{line}\n" for line in lines))


def captured_check_offs(data_root: Path) -> list[str]:
    """The ids of the check-off episodes in L0, in the order they were captured."""
    held = [
        json.loads(file.read_bytes())
        for file in (data_root / "l0" / "episodes" / "action_items").rglob("*.json")
    ]
    held.sort(key=lambda envelope: datetime.fromisoformat(envelope["captured_at"]))
    return [envelope["episode_id"] for envelope in held]


def item_on_the_page(view: Path, item: str) -> list[str]:
    """The item's line on the page as the folder holds it, and the lines under it."""
    lines = (view / "action-items.md").read_text().splitlines()
    [at] = [number for number, line in enumerate(lines) if find_item_id(line) == item]
    return [lines[at], *takewhile(lambda line: line.startswith("    "), lines[at + 1 :])]


def waiting(data_root: Path) -> int | None:
    """How many check-offs the status says wait for the librarian."""
    return read_status(data_root / "status" / "status.json").check_offs.waiting


def ticked_on_the_page(data_root: Path, view: Path) -> tuple[str, str, str]:
    """The roofer's page after its first night, published, and the owner's tick of the deposit
    on the action items page with a note, which a capture cycle lands. Returns the mail's
    episode id, the item's id and the check-off's episode id."""
    mail = first_night(data_root)
    item = reference(ROOFER, deposit(mail)).id
    published_page(view)
    tick_on_the_page(view, item, "    - paid by check")
    capture()
    [paid] = captured_check_offs(data_root)
    return mail, item, paid


def test_a_tick_made_on_the_page_is_captured_and_closed_by_the_run_and_then_listed_under_closed(
    data_root: Path, view: Path
):
    mail, item, paid = ticked_on_the_page(data_root, view)
    # The tick holds the box while its check-off waits for the run.
    assert published_page(view)["Near term"] == [deposit_item(item, "x")]
    assert item_on_the_page(view, item) == [deposit_item(item, "x"), "    - paid by check"]
    assert waiting(data_root) == 1
    closed = roofer(mail, closing(deposit(mail), paid), permit(mail), state="The deposit is paid")
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    # The run was offered the check-off the collector captured, with its loop, and closed it.
    assert sessions(data_root, "consolidation")[-1]["check_offs"] == [
        {
            "episode": paid,
            "day": TODAY,
            "ticked": True,
            "note": "paid by check",
            "loop": {"page": ROOFER, "line": deposit(mail)},
        }
    ]
    assert wiki_files(data_root)[ROOFER] == closed
    listed = published_page(view)
    assert listed["Closed in the last 7 days"] == [
        "- [x] Pay the deposit · [[Wiki/orgs/summit-roofing|summit-roofing]] "
        f"· closed {day_on_the_page(0)} ^{item}"
    ]
    assert "Near term" not in listed
    assert waiting(data_root) == 0
    # The closed line is the host's: the next cycle captures nothing from it.
    capture()
    assert captured_check_offs(data_root) == [paid]


def told_the_assistant(data_root: Path, owner: str, assistant: str) -> str:
    """An exchange with the assistant, as the capture hook drops it in the inbox, landed in L0.
    Returns its episode id."""
    started = datetime.now(CHICAGO)
    exchange = encode_exchange(
        session_id="5b0f3c2e-8d41-4a7e-9c16-2f7d0a9e4b13",
        message_id="msg_0001",
        started_at=started.isoformat(),
        ended_at=(started + timedelta(seconds=20)).isoformat(),
        turns=[("owner", owner), ("assistant", assistant)],
    )
    return ingest_one(data_root, "assistant_chat/not-paid.json", exchange)


def test_a_loop_reopened_after_its_tick_shows_open_with_its_note_and_takes_a_new_tick(
    data_root: Path, view: Path
):
    mail, item, paid = ticked_on_the_page(data_root, view)
    closed = roofer(mail, closing(deposit(mail), paid), permit(mail), state="The deposit is paid")
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])
    assert run_librarian() == 0
    assert "Near term" not in published_page(view)

    # The owner tells the assistant the tick was wrong, and the next run reopens the loop as
    # it stood: the same line, so the same item.
    told_the_assistant(
        data_root,
        "I ticked the roofer's deposit by mistake. It isn't paid yet.",
        "Noted: the deposit to Summit Roofing is still open.",
    )
    reopened = roofer(mail, deposit(mail), permit(mail))
    script(data_root, consolidation=[{"write": ROOFER, "text": reopened}])
    assert run_librarian() == 0

    # The page shows the item open again, with the owner's note under it.
    listed = published_page(view)
    assert listed["Near term"] == [deposit_item(item, " ")]
    assert "Closed in the last 7 days" not in listed
    assert item_on_the_page(view, item) == [deposit_item(item, " "), "    - paid by check"]
    assert waiting(data_root) == 0
    # The host took the tick off, not the owner: no version says they unticked the item.
    capture()
    capture()
    assert captured_check_offs(data_root) == [paid]
    assert item_on_the_page(view, item) == [deposit_item(item, " "), "    - paid by check"]

    # The owner ticks it afresh: a new check-off, which holds the box while it waits.
    tick_on_the_page(view, item)
    capture()

    [_, again] = captured_check_offs(data_root)
    assert again != paid
    assert item_on_the_page(view, item) == [deposit_item(item, "x"), "    - paid by check"]
    assert waiting(data_root) == 1
    # And the night's run closes the loop on it.
    closed = roofer(mail, closing(deposit(mail), again), permit(mail), state="The deposit is paid")
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])
    assert run_librarian() == 0
    offered = sessions(data_root, "consolidation")[-1]["check_offs"]
    assert [check_off["episode"] for check_off in offered] == [again]
    listed = published_page(view)
    assert [find_item_id(line) for line in listed["Closed in the last 7 days"]] == [item]


def test_a_run_that_fails_leaves_the_check_off_waiting_and_its_tick_holding_the_box(
    data_root: Path, view: Path
):
    mail, item, paid = ticked_on_the_page(data_root, view)
    # The session never closes the loop, so the run fails and commits nothing.
    left = [{"write": ROOFER, "text": roofer(mail, deposit(mail), permit(mail))}]
    script(data_root, consolidation=left, consolidation_resume=left)

    assert run_librarian() != 0

    assert published_page(view)["Near term"] == [deposit_item(item, "x")]
    assert waiting(data_root) == 1
    capture()
    assert captured_check_offs(data_root) == [paid]
    assert item_on_the_page(view, item) == [deposit_item(item, "x"), "    - paid by check"]


def deposit_item(item: str, box: str) -> str:
    """The deposit's line on the page while its loop is open, with `box` in its box."""
    return (
        f"- [{box}] **Overdue** · Pay the deposit · [[Wiki/orgs/summit-roofing|summit-roofing]] "
        f"· due {day_on_the_page(3)} ^{item}"
    )


# A loop that gains a citation: the run applies a note, or a chat moves its date (#183, S2).


def note_on_the_page(view: Path, item: str, *under: str) -> None:
    """The owner's device puts `under` under the item `item` on the page, its box as it was."""
    lines = (view / "action-items.md").read_text().splitlines()
    [at] = [number for number, line in enumerate(lines) if find_item_id(line) == item]
    lines[at + 1 : at + 1] = under
    (view / "action-items.md").write_text("".join(f"{line}\n" for line in lines))


def pushed(mail: str, *cited: str) -> str:
    """The deposit's loop moved to a month from now, on the word of the episodes `cited`,
    which join the line's citations."""
    return deposit(mail).replace(f"due {days_ago(3)}", f"due {days_ago(-30)}") + "".join(
        f" [ep:{episode}]" for episode in cited
    )


def pushed_item(item: str, box: str) -> str:
    """The deposit's line on the page once it is due in a month, with `box` in its box."""
    return (
        f"- [{box}] Pay the deposit · [[Wiki/orgs/summit-roofing|summit-roofing]] "
        f"· due {day_on_the_page(-30)} ^{item}"
    )


def test_a_note_that_moves_a_date_stays_under_its_item_once_the_run_cites_it_on_the_loop(
    data_root: Path, view: Path
):
    mail = first_night(data_root)
    item = reference(ROOFER, deposit(mail)).id
    published_page(view)
    note_on_the_page(view, item, "    - pushed to January")
    capture()
    [noted] = captured_check_offs(data_root)
    # The run applies the note: the loop is due later, citing the check-off beside its email.
    script(data_root, consolidation=[{"write": ROOFER, "text": roofer(mail, pushed(mail, noted))}])
    assert run_librarian() == 0

    listed = published_page(view)

    # The item keeps its line on the page, and the owner's note stays under it.
    assert listed["Mid term"] == [pushed_item(item, " ")]
    assert item_on_the_page(view, item) == [pushed_item(item, " "), "    - pushed to January"]
    # The next cycle captures nothing new: the note is the one already in L0.
    capture()
    assert captured_check_offs(data_root) == [noted]
    assert item_on_the_page(view, item) == [pushed_item(item, " "), "    - pushed to January"]


def test_a_tick_made_after_collection_survives_its_loop_gaining_a_citation_and_is_collected(
    data_root: Path, view: Path
):
    mail = first_night(data_root)
    item = reference(ROOFER, deposit(mail)).id
    published_page(view)
    capture()
    # The owner ticks the item once the cycle has collected, and the night's run moves the
    # loop's date on what the owner told the assistant, citing the exchange.
    tick_on_the_page(view, item, "    - paid by check")
    told = told_the_assistant(
        data_root, "Summit Roofing gave me another month.", "Noted: the deposit is due later."
    )
    script(data_root, consolidation=[{"write": ROOFER, "text": roofer(mail, pushed(mail, told))}])
    assert run_librarian() == 0

    # The publish after the run carries the tick over to the item, which keeps its line.
    published_page(view)
    assert item_on_the_page(view, item) == [pushed_item(item, "x"), "    - paid by check"]
    assert captured_check_offs(data_root) == []
    # The next cycle collects it, and the night's run is offered it with the loop as it is now.
    capture()
    [paid] = captured_check_offs(data_root)
    closed = roofer(mail, closing(pushed(mail, told), paid), state="The deposit is paid")
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])
    assert run_librarian() == 0
    [offered] = sessions(data_root, "consolidation")[-1]["check_offs"]
    assert (offered["episode"], offered["ticked"], offered["loop"]) == (
        paid,
        True,
        {"page": ROOFER, "line": pushed(mail, told)},
    )


def test_a_check_off_of_a_loop_that_has_since_gained_a_citation_closes_that_loop_alone(
    data_root: Path,
):
    note = note_to_self(data_root)
    # The wiki has moved the deposit's date since the owner's device showed the page, on the
    # owner's note to self, which joined the line's citations.
    mail = first_night(
        data_root, lambda mail: {ROOFER: roofer(mail, pushed(mail, note), permit(mail))}
    )
    paid = tick(data_root, ROOFER, deposit(mail))
    closed = roofer(mail, closing(pushed(mail, note), paid), permit(mail))
    # The session leaves the loop open, so the host holds it to closing it.
    script(data_root, consolidation_resume=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    first, resumed = sessions(data_root, "consolidation")[-2:]
    # It is offered with the loop it grew into, and not among the loops sharing its citations.
    assert first["check_offs"] == [
        {
            "episode": paid,
            "day": TODAY,
            "ticked": True,
            "loop": {"page": ROOFER, "line": pushed(mail, note)},
        }
    ]
    assert f"{ROOFER}: the owner ticked this loop's item" in resumed["prompt"]
    # The deposit closed on it; the permit, which cites the same email, is open still.
    assert wiki_files(data_root)[ROOFER] == closed
    assert last_run(data_root).check_offs_unplaced == 0


def test_a_check_off_of_a_loop_grown_into_two_is_offered_among_the_loops_sharing_its_citations(
    data_root: Path,
):
    note = note_to_self(data_root)
    told = told_the_assistant(data_root, "The deposit is due next month.", "Noted.")
    # The deposit's line is there twice, each citing one more episode: neither is plainly it.
    mail = first_night(
        data_root,
        lambda mail: {ROOFER: roofer(mail, pushed(mail, note), pushed(mail, told))},
    )
    paid = tick(data_root, ROOFER, deposit(mail))
    closed = roofer(mail, closing(pushed(mail, note), paid), pushed(mail, told))
    script(data_root, consolidation=[{"write": ROOFER, "text": closed}])

    assert run_librarian() == 0

    [offered] = sessions(data_root, "consolidation")[-1]["check_offs"]
    assert offered["loop"] is None
    assert offered["sharing_citations"] == [
        {"page": ROOFER, "line": pushed(mail, note)},
        {"page": ROOFER, "line": pushed(mail, told)},
    ]


def day_on_the_page(days: int) -> str:
    """The day `days` days ago as the page writes it, such as `Dec 9`."""
    day = datetime.now(CHICAGO).date() - timedelta(days=days)
    year = "" if day.year == datetime.now(CHICAGO).year else f", {day.year}"
    return f"{day:%b} {day.day}{year}"


def test_a_replay_offers_a_check_off_with_its_loop_as_a_production_run_does(
    data_root: Path, tmp_path: Path
):
    # The email is two weeks old, so a replay takes it a batch before the check-off.
    asked = days_ago(14)
    mail = ingest_one(data_root, "gmail/deposit.eml", email(date=mailed(14, "10:30")))
    owed = f"- [ ] me → [[summit-roofing]]: pay the deposit · asked {asked} [ep:{mail}]"
    paid = ingest_one(
        data_root, "action_items/deposit.checkoff", check_off(reference(ROOFER, owed))
    )

    def page(loop: str) -> str:
        return roofer(mail, loop).replace(f"updated: {TODAY}", f"updated: {asked}")

    # Each batch's session writes the page with the loop open: the second is resumed to close it.
    script(
        data_root,
        observation=[{"observe": True, "links": {"Deposit": ["summit-roofing"]}}],
        consolidation=[{"write": ROOFER, "text": page(owed)}],
        consolidation_resume=[{"write": ROOFER, "text": page(closing(owed, paid))}],
    )
    target = tmp_path / "rebuilt"

    assert main(["librarian", "replay", str(target)]) == 0

    first, second, resumed = sessions(data_root, "consolidation")
    assert first["check_offs"] is None
    assert second["check_offs"] == [
        {"episode": paid, "day": TODAY, "ticked": True, "loop": {"page": ROOFER, "line": owed}}
    ]
    assert f"the check-off [ep:{paid}]" in resumed["prompt"]
    assert (target / "wiki" / ROOFER).read_text() == page(closing(owed, paid))
    recorded = fields(commit_messages(target)[0])
    assert (recorded["Check-Offs"], recorded["Check-Offs-Unplaced"]) == ("1", "0")


# Dreaming's closure rule: a check-off is the owner's own word, as a daily note or an exchange is.


def dream() -> int:
    return main(["librarian", "dream"])


def reporting(*outcomes: dict) -> dict:
    """The stand-in's action ending a dreaming session with `outcomes`."""
    return {"outcomes": list(outcomes)}


APPLIED = {"candidate": "c01", "outcome": "applied", "pages": [ROOFER]}
"""The outcome of the roofer's loop past due, closed."""
PAGE_KEPT = {"candidate": "c02", "outcome": "dismissed"}
"""The outcome of the roofer's page, which the owner never wrote to: kept."""


def overdue_permit(mail: str) -> str:
    """The loop the roofer owes the owner, two days past the date they gave."""
    return permit(mail).replace(f" [ep:{mail}]", f" · due {days_ago(2)} [ep:{mail}]")


def test_a_dreaming_run_may_close_a_loop_another_party_owes_on_the_owners_check_off(
    data_root: Path,
):
    mail = first_night(data_root, lambda mail: {ROOFER: roofer(mail, overdue_permit(mail))})
    # The owner ticked the permit on a copy of the page from before the loop had its date. No
    # session placed it, so the loop is still open, and past due.
    formerly = reference(ROOFER, permit(mail).replace("send the permit", "mail the permit"))
    arrived = ingest_one(data_root, "action_items/permit.checkoff", check_off(formerly))
    assert run_librarian() == 0
    assert last_run(data_root).check_offs_unplaced == 1
    closed = roofer(mail, closing(overdue_permit(mail), arrived))
    script(
        data_root,
        dreaming=[
            {"write": ROOFER, "text": closed},
            reporting(APPLIED, PAGE_KEPT),
        ],
    )

    assert dream() == 0, run_error(data_root)

    # The roofer is in no episode that shows the permit came: the owner's check-off is enough,
    # and the host doesn't resume the session to write the loop back open.
    [session] = sessions(data_root, "dreaming")
    assert [c["kind"] for c in session["candidates"]] == ["loop-past-due", "unengaged"]
    assert wiki_files(data_root)[ROOFER] == closed
    assert committed(data_root) == [ROOFER]


def test_a_dreaming_run_leaves_closed_a_loop_a_check_off_closed(data_root: Path):
    mail = first_night(data_root)
    arrived = tick(data_root, ROOFER, permit(mail))
    by_check_off = closing(permit(mail), arrived)
    script(
        data_root,
        consolidation=[{"write": ROOFER, "text": roofer(mail, deposit(mail), by_check_off)}],
    )
    assert run_librarian() == 0
    # Dreaming judges the deposit, past due on the same page, and rewrites the page for it.
    settled = roofer(mail, closing(deposit(mail), mail), by_check_off, state="All settled")
    script(
        data_root,
        dreaming=[
            {"write": ROOFER, "text": settled},
            reporting(APPLIED, PAGE_KEPT),
        ],
    )

    assert dream() == 0, run_error(data_root)

    assert len(sessions(data_root, "dreaming")) == 1
    assert by_check_off in wiki_files(data_root)[ROOFER]


# The librarian project: what the sessions are told, in general terms.


def instructions(heading: str) -> str:
    """A section of the librarian's instructions, by its heading, with its whitespace
    collapsed: a `## ` section whole, a `### ` one up to the next heading."""
    claude_md = (LIBRARIAN_PROJECT / "CLAUDE.md").read_text()
    level = heading.partition(" ")[0]
    until = r"^#{2,3} " if level == "###" else r"^## "
    found = re.search(rf"^{re.escape(heading)}\n(.*?)(?={until}|\Z)", claude_md, re.M | re.S)
    assert found is not None, heading
    return " ".join(found[1].split())


def test_the_instructions_say_how_a_check_off_is_observed():
    observation = instructions("## Observation")

    for rule in (
        "A check-off (`kind` `check_off`) is the owner's mark on one item of the action items",
        "It is always relevant",
        # What it is about comes from the host, and what it links from the loop.
        "The prompt's `## Check-offs` section gives the loop it names",
        "Link the loop's parties other than `me`, and its topic",
        # A later version is a later act: the earlier day's record stays.
        "the earlier versions' observations stay",
    ):
        assert rule in observation, rule


def test_the_instructions_say_how_a_check_off_is_applied():
    assert "Apply every check-off the prompt lists" in instructions("## Consolidation")
    assert "or a check-off on the action items page" in instructions("## Corrections")
    check_offs = instructions("### Check-offs")

    for rule in (
        # A tick closes the loop, whoever owed it, on the check-off's day, citing it.
        "A ticked check-off closes its loop, whoever owed it",
        "with `· closed` on the check-off's `day` and the check-off's citation",
        "A loop in `own-tasks.md` closes the same way",
        "its Current state and `summary` stop saying the thing is owed",
        # The host's check, so no session spends a resume finding out.
        "the host resumes you with the line to write",
        # A loop that has changed, and one that is gone.
        "`sharing_citations` in place of `loop`",
        "the one that is plainly the same thing owed between the same parties",
        "the host counts the check-off as unplaced",
        "With no loop found",
        # Ticking twice is harmless.
        "A loop already closed stays exactly as it is",
        # The note is the owner's word, and closes nothing by itself.
        "**A note is the owner's own word**, read as an owner turn in a chat is",
        "An unticked check-off closes nothing",
        # What the owner closed stays closed, whatever a daily note still shows.
        "A loop closed on a check-off stays closed",
        "A daily note that still shows the task's box unticked leaves it closed",
    ):
        assert rule in check_offs, rule


def test_dreamings_instructions_count_a_check_off_as_the_owners_own_word():
    dreaming = instructions("## Dreaming")

    assert "the owner noting that it happened or checking its item off" in dreaming
    assert "or is the owner's own note, chat, or check-off" in dreaming
    assert "A loop closed on a check-off stays closed, as Check-offs says" in dreaming


def test_the_wiki_schema_says_a_check_off_can_be_a_loops_closing_citation():
    schema = WIKI_SCHEMA.read_text()

    assert "may be the owner's check-off of the loop" in " ".join(schema.split())
    # Its example is a loop closed on one.
    [example] = [
        loop
        for loop in map(parse_loop, schema.splitlines())
        if loop is not None and loop.closed is not None
        if any(episode.startswith("action_items_") for episode in loop.closed.citations)
    ]
    assert (example.owed_by, example.owed_to) == ("me", "summit-roofing")


def test_the_glossary_says_a_check_off_is_a_correction_and_closes_a_loop_in_dreaming():
    glossary = (LIBRARIAN_PROJECT.parent / "GLOSSARY.md").read_text()
    entries = dict(re.findall(r"^\*\*(.+?)\*\*:\n(.+)$", glossary, re.M))

    assert "A check-off is a correction too" in entries["Correction"]
    assert "counted in the status as unplaced" in entries["Correction"]
    assert "daily notes, exchanges, or check-offs" in entries["Dreaming"]


def test_the_glossary_says_a_tick_holds_its_box_while_its_check_off_waits_for_the_librarian():
    glossary = (LIBRARIAN_PROJECT.parent / "GLOSSARY.md").read_text()
    entries = dict(re.findall(r"^\*\*(.+?)\*\*:\n(.+)$", glossary, re.M))

    page = entries["Action items page"]
    assert "stays checked while its check-off waits for the librarian" in page
    assert "whose loop is open all the same is spent" in page
    assert "shows open again, with the note" in page
    assert "no change of the owner's, and no version" in entries["Check-off"]
