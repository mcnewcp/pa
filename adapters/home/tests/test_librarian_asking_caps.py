"""Asking is bounded: the room a consolidation is given, and the caps on questions (#218).

Whole runs over a temporary data root, through the stand-in `claude` (its script is described
in `test_librarian_run.py`). A first run takes one mail; the wiki is then given its waiting
questions by hand, under that run's message so the cursor stays; a second mail starts the run
under test, whose consolidation writes the lodge's page. Everything here is fictional.
"""

import json
import subprocess
from pathlib import Path

import pytest

from pa_home.cli import main
from pa_home.git_wiki import GitWikiRepository

HOTEL_EMAIL_ID = "gmail_9ff7394d0df8584d"
"""The id of the first mail below, which every question cites."""
DAY = "2026-09-30"
"""The first mail's day, in the owner's time zone, and the day the waiting questions were
asked."""
ASKED = "2026-10-02"
"""The day the run under test asks its questions."""
LODGE = "orgs/north-shore-lodge.md"


def email(message_id: str, subject: str, body: str) -> bytes:
    return (
        b"X-Gmail-Labels: Inbox\r\n"
        + f"Message-ID: <{message_id}>\r\n".encode()
        + b"Date: Wed, 30 Sep 2026 21:30:00 -0500\r\n"
        b"From: David Kim <dkim@example.net>\r\n"
        b"To: Argus McNevans <argus@example.com>\r\n"
        + f"Subject: {subject}\r\n".encode()
        + b'Content-Type: text/plain; charset="utf-8"\r\n'
        b"\r\n" + f"{body}\r\n".encode()
    )


HOTEL = email(
    "wedding-0001@example.net",
    "Hotel block",
    "The hotel block at North Shore Lodge closes on Oct 9. Check in whenever they open.",
)
SHUTTLE = email("wedding-0002@example.net", "Shuttle", "A shuttle will run from North Shore Lodge.")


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
        "PA_LIBRARIAN_SANDBOX",
        "PA_LIBRARIAN_NEW_QUESTIONS",
        "PA_LIBRARIAN_WAITING_QUESTIONS",
    ):
        monkeypatch.delenv(var, raising=False)
    return root


def ingest(data_root: Path, name: str, payload: bytes) -> None:
    target = data_root / "inbox" / "gmail" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    assert main(["ingest"]) == 0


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


def run_error(data_root: Path) -> str:
    """The whole error of the last run that failed, as the command keeps it."""
    [kept] = (data_root / "run-errors").glob("*.txt")
    return kept.read_text()


THINGS = (
    "check-in",
    "check-out",
    "the front desk",
    "the restaurant",
    "the pool",
    "the spa",
    "the gift shop",
    "the bar",
    "the gym",
    "the shuttle desk",
    "the ballroom",
    "the patio",
    "the bakery",
    "the boat dock",
    "the sauna",
    "the library",
    "the arcade",
    "the coffee bar",
    "the ski rental",
    "the bike rental",
)
"""What the lodge's questions ask about, one each: enough for a full wiki and a run's room
past it."""


def question(number: int, asked: str = DAY) -> str:
    """The `number`th question line (from 0), asked on `asked`."""
    return (
        f"- [needs lookup: When does {THINGS[number]} open at North Shore Lodge in Duluth?] "
        f"· asked {asked} [ep:{HOTEL_EMAIL_ID}]"
    )


def lodge_page(*questions: str) -> str:
    """The lodge's page, asking `questions`."""
    asking = "\n## External facts\n" + "".join(f"{q}\n" for q in questions) if questions else ""
    return (
        f"---\ntype: organization\naliases: []\nstatus: active\n"
        f"summary: The wedding venue, in Duluth.\nupdated: {DAY}\ndomains: []\n---\n"
        "# North Shore Lodge\n\n"
        "## Current state\n"
        f"The hotel block for the wedding closes on Oct 9 [ep:{HOTEL_EMAIL_ID}].\n"
        f"\n## Open loops\n\n## Notes\n{asking}"
    )


def waiting(count: int) -> list[str]:
    """The questions the wiki holds before the run under test: `count` of them."""
    return [question(number) for number in range(count)]


def asking(count: int, standing: list[str]) -> list[str]:
    """The `standing` questions, and `count` new ones the run under test asks after them."""
    first = len(standing)
    return [*standing, *(question(n, ASKED) for n in range(first, first + count))]


def with_waiting(data_root: Path, count: int) -> list[str]:
    """A wiki holding `count` waiting questions on the lodge's page, and a new mail for the
    run under test: the waiting questions."""
    ingest(data_root, "hotel.eml", HOTEL)
    script(data_root)
    assert main(["librarian", "run"]) == 0
    standing = waiting(count)
    repository = GitWikiRepository.open(data_root / "wiki", data_root / "wiki.git")
    page = data_root / "wiki" / LODGE
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(lodge_page(*standing))
    repository.commit(repository.commits()[0].message)
    ingest(data_root, "shuttle.eml", SHUTTLE)
    return standing


def writing(*questions: str) -> list[dict]:
    """A consolidation that leaves the lodge's page asking `questions`."""
    return [{"write": LODGE, "text": lodge_page(*questions)}]


ROOMS = {
    "an empty wiki": (
        0,
        "You may ask at most 5 new questions in this run (0 are waiting, and at most 15 may "
        "wait at once)",
    ),
    "a wiki near its cap": (
        13,
        "You may ask at most 2 new questions in this run (13 are waiting, and at most 15 may "
        "wait at once)",
    ),
    "a full wiki": (
        15,
        "You may ask no new question in this run: 15 are waiting already, and at most 15 may "
        "wait at once",
    ),
}


@pytest.mark.parametrize("shape", ROOMS, ids=list(ROOMS))
def test_the_consolidation_prompt_states_the_room_left_by_the_questions_waiting(
    data_root: Path, shape: str
):
    count, room = ROOMS[shape]
    with_waiting(data_root, count)
    script(data_root)

    assert main(["librarian", "run"]) == 0

    started = sessions(data_root, "consolidation")[-1]
    assert room in started["prompt"]


def test_a_question_marked_no_answer_isnt_waiting_and_takes_no_room(data_root: Path):
    """It isn't sent again as it stands (#225): only its rewording would be."""
    standing = with_waiting(data_root, 15)
    marked = [line.replace(" [ep:", f" · no answer {ASKED} [ep:") for line in standing[:3]]
    page = data_root / "wiki" / LODGE
    page.write_text(lodge_page(*marked, *standing[3:]))
    repository = GitWikiRepository.open(data_root / "wiki", data_root / "wiki.git")
    repository.commit(repository.commits()[0].message)
    script(data_root, consolidation=writing(*marked, *asking(3, standing[3:])))

    assert main(["librarian", "run"]) == 0

    started = sessions(data_root, "consolidation")[-1]
    assert (
        "You may ask at most 3 new questions in this run (12 are waiting, and at most 15 may "
        "wait at once)"
    ) in started["prompt"]
    assert "--resume" not in started["argv"]


def test_a_consolidation_that_asks_past_the_runs_cap_is_shown_the_cap_and_drops_one(
    data_root: Path,
):
    with_waiting(data_root, 0)
    script(
        data_root,
        consolidation=writing(*asking(6, [])),
        consolidation_resume=writing(*asking(5, [])),
    )

    assert main(["librarian", "run"]) == 0

    started, resumed = sessions(data_root, "consolidation")[-2:]
    cap = "this run asks 6 new questions, more than the 5 a run may ask (the cap on new questions)"
    assert cap not in started["prompt"]
    assert f"{LODGE}:" in resumed["prompt"]
    assert cap in resumed["prompt"]
    assert committed(data_root, LODGE) == lodge_page(*asking(5, []))


def test_a_consolidation_that_would_leave_too_many_waiting_is_shown_the_cap_and_drops_one(
    data_root: Path,
):
    standing = with_waiting(data_root, 13)
    script(
        data_root,
        consolidation=writing(*asking(3, standing)),
        consolidation_resume=writing(*asking(2, standing)),
    )

    assert main(["librarian", "run"]) == 0

    started, resumed = sessions(data_root, "consolidation")[-2:]
    cap = (
        "16 questions would be waiting, more than the 15 that may wait at once (the cap on "
        "waiting questions): 13 were waiting already, so ask at most 2 new ones"
    )
    assert cap not in started["prompt"]
    assert cap in resumed["prompt"]
    assert committed(data_root, LODGE) == lodge_page(*asking(2, standing))


def test_a_consolidation_left_past_a_cap_after_two_resumes_discards_the_run(data_root: Path):
    standing = with_waiting(data_root, 15)
    script(
        data_root,
        consolidation=writing(*asking(1, standing)),
        consolidation_resume=writing(*asking(1, standing)),
    )

    assert main(["librarian", "run"]) == 1

    assert "more than the 15 that may wait at once" in run_error(data_root)
    assert committed(data_root, LODGE) == lodge_page(*standing)


def reworded(line: str) -> str:
    return line.replace("When does", "At what hour does")


TIDYING = {
    "a question reworded in its place": lambda standing: [
        *standing[:3],
        reworded(standing[3]),
        *standing[4:],
    ],
    "a question removed": lambda standing: [*standing[:7], *standing[8:]],
    "a question removed and another reworded": lambda standing: [
        reworded(standing[0]),
        *standing[2:],
    ],
}


@pytest.mark.parametrize("change", TIDYING, ids=list(TIDYING))
def test_a_consolidation_that_only_rewords_or_removes_questions_passes_with_no_room(
    data_root: Path, change: str
):
    standing = with_waiting(data_root, 15)
    left = TIDYING[change](standing)
    script(data_root, consolidation=writing(*left))

    assert main(["librarian", "run"]) == 0

    [*_, run] = sessions(data_root, "consolidation")
    assert "--resume" not in run["argv"]
    assert committed(data_root, LODGE) == lodge_page(*left)


def test_a_cap_lowered_below_what_is_waiting_fails_no_run_that_asks_nothing_new(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    standing = with_waiting(data_root, 4)
    monkeypatch.setenv("PA_LIBRARIAN_WAITING_QUESTIONS", "2")
    left = [reworded(standing[0]), *standing[1:]]
    script(data_root, consolidation=writing(*left))

    assert main(["librarian", "run"]) == 0

    [*_, run] = sessions(data_root, "consolidation")
    assert "You may ask no new question in this run: 4 are waiting already" in run["prompt"]
    assert committed(data_root, LODGE) == lodge_page(*left)


def test_a_question_given_a_new_asked_date_is_a_new_question(data_root: Path):
    standing = with_waiting(data_root, 15)
    redated = reworded(standing[0]).replace(f"asked {DAY}", f"asked {ASKED}")
    script(
        data_root,
        consolidation=writing(redated, *standing[1:]),
        consolidation_resume=writing(reworded(standing[0]), *standing[1:]),
    )

    assert main(["librarian", "run"]) == 0

    _, resumed = sessions(data_root, "consolidation")[-2:]
    assert "--resume" in resumed["argv"]
    assert (
        "16 questions would be waiting, more than the 15 that may wait at once (the cap on "
        "waiting questions): 15 were waiting already, so ask at most 0 new ones, and a question "
        f"removed makes no room until the next run: remove their lines; the new ones are at "
        f"{LODGE}:19" in resumed["prompt"]
    )
    assert committed(data_root, LODGE) == lodge_page(reworded(standing[0]), *standing[1:])


def test_a_question_moved_unchanged_to_another_page_is_the_same_question(data_root: Path):
    standing = with_waiting(data_root, 15)
    wedding = "topics/wedding.md"
    page = (
        lodge_page(*standing[:1])
        .replace("type: organization", "type: topic")
        .replace("domains: []\n", "")
        .replace("# North Shore Lodge", "# Wedding")
        .replace("summary: The wedding venue, in Duluth.", "summary: The wedding in Duluth.")
        .replace("## Open loops", "## Decisions\n\n## Open loops")
    )
    script(
        data_root,
        consolidation=[
            *writing(*standing[1:]),
            {"write": wedding, "text": page},
        ],
    )

    assert main(["librarian", "run"]) == 0

    [*_, run] = sessions(data_root, "consolidation")
    assert "--resume" not in run["argv"]
    assert committed(data_root, wedding) == page


def test_the_room_follows_the_configured_caps(data_root: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PA_LIBRARIAN_NEW_QUESTIONS", "2")
    monkeypatch.setenv("PA_LIBRARIAN_WAITING_QUESTIONS", "20")
    with_waiting(data_root, 1)
    script(data_root)

    assert main(["librarian", "run"]) == 0

    [*_, run] = sessions(data_root, "consolidation")
    assert (
        "You may ask at most 2 new questions in this run (1 is waiting, and at most 20 may "
        "wait at once)" in run["prompt"]
    )


def test_a_run_with_a_bad_cap_is_refused_as_configuration(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    ingest(data_root, "hotel.eml", HOTEL)
    monkeypatch.setenv("PA_LIBRARIAN_WAITING_QUESTIONS", "0")

    assert main(["librarian", "run"]) == 1

    assert "PA_LIBRARIAN_WAITING_QUESTIONS must be a whole number" in capsys.readouterr().err
    assert not (data_root.parent / "sessions.jsonl").exists()
