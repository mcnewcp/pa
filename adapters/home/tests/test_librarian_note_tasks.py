"""Checkbox tasks in daily notes, as dreaming's candidates: whole runs over a temporary data
root with daily notes in L0, through the stand-in `claude` (#204).

The owner writes a task in a daily note as a checkbox. The librarian opens a loop for each, and
the host catches one it missed mechanically: a daily note whose latest version has more
unticked checkboxes than the wiki has loops citing it is a candidate, which a dreaming session
settles by opening the missing loops, or dismisses when the boxes aren't tasks. The stand-in
follows a script, as in `test_librarian_dream.py` and `test_librarian_own_tasks.py`. The tests
assert on the wiki, its git history, what the command prints, and what a session was given.
"""

import hashlib
import json
import subprocess
import textwrap
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.action_items import LoopReference
from pa_core.envelope import Source, episode_id
from pa_core.librarian.dreaming import DreamingOutcome
from pa_core.librarian.wiki import WikiLoop, parse_loop
from pa_home import librarian
from pa_home.cli import main
from pa_home.config import DataRoot, load_librarian_config, load_owner, load_time_zone

CHICAGO = ZoneInfo("America/Chicago")
"""The owner's time zone."""


def days_ago(days: int) -> str:
    """The date `days` days before today in the owner's time zone; runs are told the clock."""
    return (datetime.now(CHICAGO).date() - timedelta(days=days)).isoformat()


def vault_path(day: str) -> str:
    return f"Daily/{day}.md"


def daily_note(day: str, text: str, *, hours_later: int = 1) -> bytes:
    """The daily note of `day` holding `text`, as the vault collector captured it
    `hours_later` hours after the day ended: a later capture is a later version."""
    captured = datetime.combine(date.fromisoformat(day), time(), CHICAGO) + timedelta(
        days=1, hours=hours_later
    )
    return f"Vault-Path: {vault_path(day)}\nCaptured-At: {captured.isoformat()}\n\n{text}".encode()


def note_id(day: str, text: str) -> str:
    """The id of the episode that `daily_note(day, text)` lands as: each text of a note is
    its own version."""
    return episode_id(Source.OBSIDIAN, vault_path(day), hashlib.sha256(text.encode()).hexdigest())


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
    """Drop each payload at its path in the inbox (such as `obsidian/monday.md`), then
    ingest."""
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


def candidates(data_root: Path) -> list[list[dict]]:
    """The candidates each dreaming session was offered, in order."""
    return [session["candidates"] for session in sessions(data_root, "dreaming")]


def run_librarian() -> int:
    return main(["librarian", "run"])


def dream() -> int:
    return main(["librarian", "dream"])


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


OWN_TASKS = "own-tasks.md"
MONDAY, TUESDAY = days_ago(6), days_ago(5)
"""The days of the two daily notes."""
TWO_TASKS = (
    "Dave's wedding is in three weeks.\n\n- [ ] get the suit pressed\n- [ ] book the kennel\n"
)
"""Monday's note: two tasks, neither done."""
ONE_TASK = "- [ ] call the florist\n"
"""Tuesday's note."""
MONDAYS, TUESDAYS = note_id(MONDAY, TWO_TASKS), note_id(TUESDAY, ONE_TASK)
"""The two notes' episodes."""


DUE = days_ago(-30)
"""The day the loops here are due, given and still ahead: a loop with no date, or one past
its date, is a candidate of its own."""


def own_task(what: str, day: str, *cited: str) -> str:
    """An own task the owner wrote down on `day`, as a loop line citing the `cited`
    episodes."""
    return f"- [ ] me → me: {what} · promised {day} · due {DUE} " + " ".join(
        f"[ep:{e}]" for e in cited
    )


SUIT = own_task("get the suit pressed", MONDAY, MONDAYS)
KENNEL = own_task("book the kennel", MONDAY, MONDAYS)
FLORIST = own_task("call the florist", TUESDAY, TUESDAYS)


def own_tasks(*lines: str) -> str:
    """The own-tasks file, with `lines` as its tasks."""
    return "# Own tasks\n\n" + "".join(f"{line}\n" for line in lines)


def run_over(
    data_root: Path,
    notes: dict[str, bytes],
    files: dict[str, str],
    observation: list[dict] | None = None,
) -> None:
    """One librarian run over `notes`, by their names in the vault's inbox, whose
    consolidation writes `files`. Its observation logs each note as the stand-in does unless
    `observation` says what it does."""
    ingest(data_root, {f"obsidian/{name}.md": note for name, note in notes.items()})
    script(
        data_root,
        observation=observation or [{"observe": True}],
        consolidation=[{"write": path, "text": text} for path, text in files.items()],
    )
    assert run_librarian() == 0


def two_notes() -> dict[str, bytes]:
    return {"monday": daily_note(MONDAY, TWO_TASKS), "tuesday": daily_note(TUESDAY, ONE_TASK)}


def missed(note: str, day: str, boxes: int, loops: str, number: int = 1) -> dict:
    """The candidate for the daily note of `day` whose latest version is the episode `note`,
    with `boxes` unticked checkboxes against `loops`, as a dreaming session is given it."""
    return {
        "id": f"c{number:02d}",
        "kind": "note-tasks",
        "pages": [],
        "path": f"days/{day}.md",
        "message": "a daily note with more unticked checkboxes than loops citing it: "
        f"{boxes} unticked checkboxes in its latest version, and {loops} citing the note",
        "note": note,
    }


DISMISSING = [{"outcomes": [{"candidate": "c01", "outcome": "dismissed"}]}]
"""What a dreaming session does to dismiss its one candidate."""


def test_a_daily_note_with_more_unticked_checkboxes_than_loops_citing_it_is_a_candidate(
    data_root: Path,
):
    # The librarian opened one of Monday's two tasks, and Tuesday's one.
    run_over(data_root, two_notes(), {OWN_TASKS: own_tasks(SUIT, FLORIST)})
    script(data_root, dreaming=DISMISSING)

    assert dream() == 0

    # Monday's note is flagged, and Tuesday's, with as many loops as boxes, isn't.
    assert candidates(data_root) == [[missed(MONDAYS, MONDAY, 2, "1 loop")]]


def test_the_count_shows_the_kind_and_nothing_of_the_note(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    run_over(data_root, two_notes(), {OWN_TASKS: own_tasks(SUIT, FLORIST)})
    capsys.readouterr()

    assert main(["librarian", "dream", "--count"]) == 0

    output = capsys.readouterr()
    assert output.out.splitlines()[:2] == [
        "librarian dream: 1 candidates flagged (1 note-tasks)",
        "librarian dream: a run now would be offered 1, with 0 held back and 0 over the cap of 30",
    ]
    for value in ("suit", "kennel", "florist", "wedding", MONDAYS, MONDAY):
        assert value not in output.out + output.err, value
    assert sessions(data_root, "dreaming") == []


def flagged(capsys: pytest.CaptureFixture[str]) -> str:
    """What `pa librarian dream --count` says is flagged in the wiki."""
    capsys.readouterr()
    assert main(["librarian", "dream", "--count"]) == 0
    return capsys.readouterr().out.splitlines()[0].removeprefix("librarian dream: ")


NOTHING, ONE_NOTE = "0 candidates flagged", "1 candidates flagged (1 note-tasks)"

PASSPORT = "- [ ] renew the passport\n"
"""A third task, which Monday's note holds in one version and not in the other."""


def test_only_the_latest_version_is_counted_and_a_loop_citing_an_earlier_one_counts(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    # The librarian opened two of the three tasks Monday's note first had.
    first = note_id(MONDAY, TWO_TASKS + PASSPORT)
    loops = own_tasks(
        own_task("get the suit pressed", MONDAY, first), own_task("book the kennel", MONDAY, first)
    )
    run_over(data_root, {"monday": daily_note(MONDAY, TWO_TASKS + PASSPORT)}, {OWN_TASKS: loops})
    assert flagged(capsys) == ONE_NOTE

    # The owner takes the third out. The note's two boxes have their two loops, which cite
    # the version they were opened from.
    ingest(data_root, {"obsidian/later.md": daily_note(MONDAY, TWO_TASKS, hours_later=9)})

    assert flagged(capsys) == NOTHING


def test_a_note_the_owner_adds_a_task_to_is_a_candidate_naming_its_latest_version(
    data_root: Path,
):
    run_over(
        data_root, {"monday": daily_note(MONDAY, TWO_TASKS)}, {OWN_TASKS: own_tasks(SUIT, KENNEL)}
    )
    ingest(
        data_root, {"obsidian/later.md": daily_note(MONDAY, TWO_TASKS + PASSPORT, hours_later=9)}
    )
    script(data_root, dreaming=DISMISSING)

    assert dream() == 0

    latest = note_id(MONDAY, TWO_TASKS + PASSPORT)
    assert candidates(data_root) == [
        [{**missed(latest, MONDAY, 3, "2 loops"), "earlier_versions": [MONDAYS]}]
    ]


UNTICKED = {
    "a ticked box": ("- [x] book the kennel", NOTHING),
    "a box ticked with a capital": ("- [X] book the kennel", NOTHING),
    "a box with any other mark": ("- [-] book the kennel", NOTHING),
    "a box with nothing after it": ("- [ ]", NOTHING),
    "brackets inside a line": ("- the kennel [ ] is full", NOTHING),
    "a box in a code block": ("```\n- [ ] book the kennel\n```", NOTHING),
    "a plain list": ("- socks\n- charger\n- passport", NOTHING),
    "another bullet": ("* [ ] book the kennel", ONE_NOTE),
    "a numbered item": ("2. [ ] book the kennel", ONE_NOTE),
    "an indented item": ("    - [ ] book the kennel", ONE_NOTE),
    "a quoted item": ("> - [ ] book the kennel", ONE_NOTE),
    "a box after a code block": ("```\nls\n```\n- [ ] book the kennel", ONE_NOTE),
}
"""What a note may hold besides one unticked box that has its loop, and whether the note is
then flagged: only another unticked box makes it a box too many."""


@pytest.mark.parametrize("held", UNTICKED, ids=list(UNTICKED))
def test_only_an_unticked_checkbox_is_counted(
    data_root: Path, capsys: pytest.CaptureFixture[str], held: str
):
    more, expected = UNTICKED[held]
    text = f"- [ ] get the suit pressed\n{more}\n"
    suit = own_task("get the suit pressed", MONDAY, note_id(MONDAY, text))

    run_over(data_root, {"monday": daily_note(MONDAY, text)}, {OWN_TASKS: own_tasks(suit)})

    assert flagged(capsys) == expected


def check_off(data_root: Path, page: str, line: str) -> str:
    """The owner ticks the item of the action items page for the loop `line` holds on `page`,
    and a capture cycle lands the mark in L0. Returns the check-off's episode id."""
    loop = parse_loop(line)
    assert loop is not None
    payload = {
        "reference": LoopReference.of(WikiLoop(page, loop)).to_json(),
        "ticked": True,
        "note": "",
    }
    header = f"Captured-At: {datetime.now(CHICAGO).isoformat()}\n\n"
    landed = data_root / "l0" / "episodes" / "action_items"
    ingest(data_root, {"action_items/suit.checkoff": f"{header}{json.dumps(payload)}\n".encode()})
    [made] = landed.rglob("*.json")
    return json.loads(made.read_bytes())["episode_id"]


def test_a_note_whose_task_was_closed_on_a_check_off_isnt_flagged_while_its_box_stays_unticked(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    text = "- [ ] get the suit pressed\n"
    suit = own_task("get the suit pressed", MONDAY, note_id(MONDAY, text))
    run_over(data_root, {"monday": daily_note(MONDAY, text)}, {OWN_TASKS: own_tasks(suit)})

    # The owner ticks the item on the action items page, never the box in the note, and the
    # night's librarian run closes the loop, citing the check-off.
    done = check_off(data_root, OWN_TASKS, suit)
    closed = suit.replace("- [ ]", "- [x]") + f" · closed {days_ago(0)} [ep:{done}]"
    script(data_root, consolidation=[{"write": OWN_TASKS, "text": own_tasks(closed)}])
    assert run_librarian() == 0
    assert wiki_files(data_root)[OWN_TASKS] == own_tasks(closed)

    # The note's one box still has its one loop, closed: there is no task to catch.
    assert flagged(capsys) == NOTHING


# Its place in the order, and dreaming's memory of it

NINA = "people/nina-park.md"
STRANGER = textwrap.dedent(
    f"""\
    ---
    type: person
    aliases: []
    status: active
    summary: Wrote once.
    updated: {days_ago(0)}
    emails: []
    ---
    # Nina Park

    ## Current state
    Wrote once [ep:{MONDAYS}].

    ## Open loops

    ## Notes
    """
)
"""A page nothing links and the owner never engaged with: an orphan, and an unengaged page,
which is the last of the kinds that can close a loop."""


def offered(data_root: Path) -> list[list[str]]:
    """What each dreaming session so far was offered: every candidate as its id, its kind, and
    what it's about, as the dreaming commit lists it."""
    return [
        [
            " · ".join(
                [
                    candidate["id"],
                    candidate["kind"],
                    ", ".join(candidate["pages"])
                    + "".join(f" [ep:{episode}]" for episode in candidate.get("episodes", ()))
                    or f"[ep:{candidate['note']}]",
                ]
            )
            for candidate in session["candidates"]
        ]
        for session in sessions(data_root, "dreaming")
    ]


def dismissing(count: int) -> list[dict]:
    """What a dreaming session does to dismiss its `count` candidates."""
    return [
        {
            "outcomes": [
                {"candidate": f"c{number:02d}", "outcome": "dismissed"}
                for number in range(1, count + 1)
            ]
        }
    ]


def test_the_candidate_comes_after_the_kinds_that_can_close_a_loop(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_CANDIDATE_CAP", "3")
    # The one task the librarian opened has no date: a loop nothing places in time.
    undated = SUIT.replace(f" · due {DUE}", "")
    run_over(
        data_root,
        {"monday": daily_note(MONDAY, TWO_TASKS)},
        {OWN_TASKS: own_tasks(undated), NINA: STRANGER},
    )
    script(data_root, dreaming=dismissing(3))
    assert dream() == 0
    script(data_root, dreaming=dismissing(1))
    assert dream() == 0

    # The cap cuts the order of kinds: the note waits a run, behind the page's candidates and
    # the loop to place, which is the last of the kinds about a loop the wiki holds.
    assert offered(data_root) == [
        [
            f"c01 · orphan · {NINA}",
            f"c02 · unengaged · {NINA}",
            f"c03 · loop-undated · {OWN_TASKS} [ep:{MONDAYS}]",
        ],
        [f"c01 · note-tasks · [ep:{MONDAYS}]"],
    ]


def dream_at(data_root: Path, moment: datetime) -> DreamingOutcome:
    """A dreaming run told that `moment` is now, as the nightly job would start one then."""
    return librarian.dream(
        DataRoot(data_root),
        owner=load_owner(),
        time_zone=load_time_zone(),
        config=load_librarian_config(),
        now=lambda: moment,
    )


PACKING = "Packing for the lake:\n\n- [ ] socks\n- [ ] charger\n"
"""A checklist that isn't a set of tasks."""


def test_a_dismissed_note_is_held_back_like_any_other_candidate(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    packing = note_id(MONDAY, PACKING)
    run_over(data_root, {"monday": daily_note(MONDAY, PACKING)}, {})
    script(data_root, dreaming=DISMISSING)
    dismissed = datetime.now(CHICAGO)
    dream_at(data_root, dismissed)
    assert f"- c01 · note-tasks · [ep:{packing}] · dismissed" in commit_messages(data_root)[0]

    # Dreaming remembers what it dismissed: the note is flagged still, and held back.
    capsys.readouterr()
    assert dream() == 0
    assert "every candidate is held back (1)" in capsys.readouterr().out
    assert dream_at(data_root, dismissed + timedelta(days=29)).candidates == ()

    # It is about no page, so it waits out the days.
    dream_at(data_root, dismissed + timedelta(days=30))
    assert offered(data_root) == [[f"c01 · note-tasks · [ep:{packing}]"]] * 2


def test_a_dismissed_note_is_offered_again_once_the_owner_changes_it(data_root: Path):
    run_over(data_root, {"monday": daily_note(MONDAY, PACKING)}, {})
    script(data_root, dreaming=DISMISSING)
    assert dream() == 0

    # A later version is another episode: what was dismissed was the note as it was.
    edited = PACKING + "- [ ] book the kennel\n"
    ingest(data_root, {"obsidian/later.md": daily_note(MONDAY, edited, hours_later=9)})
    assert dream() == 0

    assert offered(data_root) == [
        [f"c01 · note-tasks · [ep:{note_id(MONDAY, PACKING)}]"],
        [f"c01 · note-tasks · [ep:{note_id(MONDAY, edited)}]"],
    ]


# Settling one

TOPIC = "topics/wedding.md"
THREE_TASKS = TWO_TASKS + "- [ ] send Dave the reading\n"
"""A note with a task for somebody among the owner's own."""
THREE = note_id(MONDAY, THREE_TASKS)


def wedding(*loops: str) -> str:
    """The wedding's page, with `loops` as its open loops."""
    return textwrap.dedent(
        """\
        ---
        type: topic
        aliases: []
        status: active
        summary: Dave's wedding, in three weeks.
        updated: {updated}
        ---
        # Wedding

        ## Current state
        Three weeks out [ep:{note}].

        ## Decisions

        ## Open loops
        {loops}

        ## Notes
        """
    ).format(updated=days_ago(0), note=THREE, loops="\n".join(loops))


def with_one_task_opened(data_root: Path) -> None:
    """A wiki whose librarian run opened one of the three tasks of Monday's note, which its
    day log links to the wedding's page."""
    run_over(
        data_root,
        {"monday": daily_note(MONDAY, THREE_TASKS)},
        {
            OWN_TASKS: own_tasks(own_task("get the suit pressed", MONDAY, THREE)),
            TOPIC: wedding(),
        },
        observation=[
            {
                "write": f"days/{MONDAY}.md",
                "text": f"- note about the [[wedding]] [ep:{THREE}]\n",
            }
        ],
    )


def test_an_applied_candidates_new_loops_are_committed_on_a_page_and_in_the_own_tasks_file(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    with_one_task_opened(data_root)
    opened = own_tasks(
        own_task("get the suit pressed", MONDAY, THREE),
        own_task("book the kennel", MONDAY, THREE),
    )
    reading = (
        f"- [ ] me → [[david-kim]]: send the reading · promised {MONDAY} · due {DUE} [ep:{THREE}]"
    )
    script(
        data_root,
        dreaming=[
            {"write": OWN_TASKS, "text": opened},
            {"write": TOPIC, "text": wedding(reading)},
            {"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": [OWN_TASKS, TOPIC]}]},
        ],
    )

    assert dream() == 0

    assert candidates(data_root) == [[missed(THREE, MONDAY, 3, "1 loop")]]
    files = wiki_files(data_root)
    assert files[OWN_TASKS] == opened
    assert files[TOPIC] == wedding(reading)
    assert committed(data_root) == [OWN_TASKS, TOPIC]
    listed = f"- c01 · note-tasks · [ep:{THREE}] · applied: {OWN_TASKS}, {TOPIC}"
    assert listed in commit_messages(data_root)[0]
    # Every box has its loop now, so the note is no candidate.
    assert flagged(capsys) == NOTHING


def test_a_candidate_names_its_note_by_episode_and_holds_none_of_its_text(data_root: Path):
    with_one_task_opened(data_root)
    script(data_root, dreaming=DISMISSING)

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    [candidate] = session["candidates"]
    assert candidate["note"] == THREE
    for said in (json.dumps(candidate), session["prompt"], commit_messages(data_root)[0]):
        for word in ("suit", "kennel", "reading", "Dave", "three weeks"):
            assert word not in said, word
    # The prompt says how to read it.
    told = " ".join(session["prompt"].split())
    assert "a daily note gives the `note`, the id of the episode of its latest version" in told
    assert "the `earlier_versions` that one supersedes" in told
