"""External facts on pages through librarian runs: a session may remove a fact line and carry
one in a merge, and never write or reword one (#219).

Whole runs over a temporary data root, through the stand-in `claude` (its script is described
in `test_librarian_run.py`). The research log is written through its store, and the wiki is
given its fact lines as the host's recording would give them: in a commit of the run's, before
the run under test. Everything here is fictional.
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, date, datetime, time, timedelta
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.librarian.research_log import Lookup, Outcome, Source
from pa_home.cli import main
from pa_home.config import DataRoot
from pa_home.research_log import FilesystemResearchLog

CHICAGO = ZoneInfo("America/Chicago")
TODAY = datetime.now(CHICAGO).date()
"""Runs are told the clock, so the wiki is dated by it."""
DAY = TODAY - timedelta(days=10)
"""The day of the first email, and of the pages the first run writes."""
HOTEL = "gmail_9ff7394d0df8584d"
"""The id of the first email's episode, which every page line cites."""
DAY_LOG = f"days/{DAY.isoformat()}.md"
KEPT, OTHER = "topics/kim-wedding.md", "topics/wedding-weekend.md"
"""The wedding's page, and a second page for it under the name the first has as an alias."""


def email(message_id: str, subject: str, day: date) -> bytes:
    moment = format_datetime(datetime.combine(day, time(10), CHICAGO))
    return (
        "X-Gmail-Labels: Inbox\r\n"
        f"Message-ID: <{message_id}>\r\n"
        f"Date: {moment}\r\n"
        "From: David Kim <dkim@example.net>\r\n"
        "To: Argus McNevans <argus@example.com>\r\n"
        f"Subject: {subject}\r\n"
        'Content-Type: text/plain; charset="utf-8"\r\n'
        "\r\n"
        "The wedding is at North Shore Lodge in Duluth on the 24th.\r\n"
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
        "PA_LIBRARIAN_SANDBOX",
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
        ["git", f"--git-dir={data_root / 'wiki.git'}", f"--work-tree={data_root / 'wiki'}", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def committed(data_root: Path) -> dict[str, str]:
    """Every page as the wiki's last commit holds it, by its path."""
    paths = git(data_root, "ls-tree", "-r", "--name-only", "HEAD").split()
    return {
        path: git(data_root, "show", f"HEAD:{path}") for path in paths if path.startswith("topics/")
    }


def run_error(data_root: Path) -> str:
    return (data_root / "run-errors" / "librarian-run.txt").read_text()


def answered(log: FilesystemResearchLog, question: str, answer: str) -> Lookup:
    """`question`'s answer, written to `log` with its next id, as retrieved on `DAY`."""
    lookup = Lookup(
        id=log.next_id(),
        question=question,
        sent_at=datetime.combine(DAY, time(8), UTC),
        outcome=Outcome.ANSWERED,
        answer=answer,
        retrieved=DAY,
        sources=(Source(title="North Shore Lodge", url="https://lodge.example.com/"),),
    )
    log.write(lookup)
    return lookup


def fact(lookup: Lookup) -> str:
    """The fact line the host writes from `lookup`."""
    assert lookup.fact is not None
    return lookup.fact.line


def question(text: str) -> str:
    return f"- [needs lookup: {text}] · asked {DAY.isoformat()} [ep:{HOTEL}]"


def topic(title: str, aliases: str, current: str, *external: str) -> str:
    return (
        f"---\ntype: topic\naliases: [{aliases}]\nstatus: active\nsummary: {title}.\n"
        f"updated: {DAY.isoformat()}\n---\n# {title}\n\n## Current state\n{current} "
        f"[ep:{HOTEL}].\n\n## Decisions\n\n## Open loops\n\n## Notes\n\n## External facts\n"
        + "".join(f"{line}\n" for line in external)
    )


CHECK_IN = question("What time is check-in at North Shore Lodge in Duluth?")
PARKING = question("Does North Shore Lodge in Duluth have guest parking?")
SHUTTLE = question("Does North Shore Lodge in Duluth run a shuttle from the airport?")
WINTER = question("Is North Shore Lodge in Duluth open in winter?")


class Wiki:
    """The wiki after its first run, with three answers recorded on its two pages."""

    def __init__(self, data_root: Path) -> None:
        log = FilesystemResearchLog(DataRoot(data_root).research_log)
        self.check_in = fact(answered(log, CHECK_IN, "Check-in at North Shore Lodge is at 4 pm."))
        self.parking = fact(answered(log, PARKING, "North Shore Lodge has free guest parking."))
        self.shuttle = fact(answered(log, SHUTTLE, "The lodge runs no airport shuttle."))
        self.kept = topic(
            "Kim wedding",
            "Wedding Weekend",
            "David Kim is getting married at North Shore Lodge",
            self.check_in,
            self.parking,
        )
        self.other = topic("Wedding weekend", "", "The wedding weekend is in Duluth", self.shuttle)
        ingest(data_root, "hotel.eml", email("wedding-0001@example.net", "Hotel block", DAY))
        # The first run asks the questions; their answers come after it.
        answers = f"{self.check_in}\n{self.parking}"
        script(
            data_root,
            observation=[
                {"observe": True, "links": {"Hotel block": ["kim-wedding", "wedding-weekend"]}}
            ],
            consolidation=[
                {"write": KEPT, "text": self.kept.replace(answers, CHECK_IN)},
                {"write": OTHER, "text": self.other.replace(self.shuttle, SHUTTLE)},
            ],
        )
        assert main(["librarian", "run"]) == 0
        # The host's recording: each question's line replaced by its fact line, from the log.
        (data_root / "wiki" / KEPT).write_text(self.kept)
        (data_root / "wiki" / OTHER).write_text(self.other)
        git(data_root, "commit", "-q", "--amend", "--no-edit", "-a")
        assert committed(data_root) == {KEPT: self.kept, OTHER: self.other}

    def next_run(self, data_root: Path, **phases: list[dict]) -> int:
        """A run over a second email, observed on the wedding's page, with `phases`' script."""
        ingest(data_root, "rsvp.eml", email("wedding-0002@example.net", "RSVP", TODAY))
        script(
            data_root,
            observation=[{"observe": True, "links": {"RSVP": ["kim-wedding"]}}],
            **phases,
        )
        return main(["librarian", "run"])


@pytest.fixture
def wiki(data_root: Path) -> Wiki:
    return Wiki(data_root)


def test_a_session_that_removes_a_fact_line_is_committed(data_root: Path, wiki: Wiki):
    # The fact line left on the page is held to the log, which the run reads.
    removed = wiki.kept.replace(f"{wiki.parking}\n", "")

    assert wiki.next_run(data_root, consolidation=[{"write": KEPT, "text": removed}]) == 0

    assert committed(data_root) == {KEPT: removed, OTHER: wiki.other}
    _, consolidation = sessions(data_root, "consolidation")
    assert "--resume" not in consolidation["argv"]


def test_a_session_that_rewords_a_fact_line_fails(data_root: Path, wiki: Wiki):
    reworded = wiki.kept.replace("free guest parking", "paid guest parking")

    assert wiki.next_run(data_root, consolidation=[{"write": KEPT, "text": reworded}]) != 0

    assert committed(data_root) == {KEPT: wiki.kept, OTHER: wiki.other}
    _, _, resumed, _ = sessions(data_root, "consolidation")
    assert f"{KEPT}:21: a fact line whose text isn't the research log's for W2" in resumed["prompt"]
    assert "a fact line whose text isn't the research log's for W2" in run_error(data_root)


def test_a_session_that_resumes_and_puts_a_reworded_fact_line_back_is_committed(
    data_root: Path, wiki: Wiki
):
    reworded = wiki.kept.replace("free guest parking", "paid guest parking")

    code = wiki.next_run(
        data_root,
        consolidation=[{"write": KEPT, "text": reworded}],
        consolidation_resume=[{"write": KEPT, "text": wiki.kept}],
    )

    assert code == 0
    assert committed(data_root) == {KEPT: wiki.kept, OTHER: wiki.other}


def test_a_session_that_copies_a_fact_line_to_another_page_fails(data_root: Path, wiki: Wiki):
    # Every word of it is the log's: only where it stands is the session's.
    copied = wiki.other.replace(wiki.shuttle, f"{wiki.shuttle}\n{wiki.check_in}")

    assert wiki.next_run(data_root, consolidation=[{"write": OTHER, "text": copied}]) != 0

    assert committed(data_root) == {KEPT: wiki.kept, OTHER: wiki.other}
    _, _, resumed, _ = sessions(data_root, "consolidation")
    assert f"{OTHER}:21: a fact line this session wrote" in resumed["prompt"]


def test_a_session_that_moves_a_fact_line_to_another_page_fails(data_root: Path, wiki: Wiki):
    moved = [
        {"write": KEPT, "text": wiki.kept.replace(f"{wiki.parking}\n", "")},
        {
            "write": OTHER,
            "text": wiki.other.replace(wiki.shuttle, f"{wiki.shuttle}\n{wiki.parking}"),
        },
    ]

    assert wiki.next_run(data_root, consolidation=moved) != 0

    assert committed(data_root) == {KEPT: wiki.kept, OTHER: wiki.other}


def test_a_session_that_copies_a_page_to_another_folder_by_its_slug_fails(
    data_root: Path, wiki: Wiki
):
    # The copy, an organization's page by the topic's slug, holds the topic's fact line word for
    # word; lint only warns of the duplicate.
    copy = "orgs/wedding-weekend.md"
    organization = (
        wiki.other.replace("type: topic", "type: organization")
        .replace("\n---\n# ", "\ndomains: []\n---\n# ", 1)
        .replace("## Decisions\n\n", "")
    )

    assert wiki.next_run(data_root, consolidation=[{"write": copy, "text": organization}]) != 0

    assert committed(data_root) == {KEPT: wiki.kept, OTHER: wiki.other}
    assert copy not in git(data_root, "ls-tree", "-r", "--name-only", "HEAD").split()
    _, _, resumed, _ = sessions(data_root, "consolidation")
    assert f"{copy}:19: a fact line this session wrote, citing W3" in resumed["prompt"]


def merged(wiki: Wiki) -> str:
    """The kept page, with the other page's questions and external facts carried over, line
    for line."""
    return wiki.kept.replace(
        f"{wiki.parking}\n", f"{wiki.parking}\n{wiki.shuttle}\n{WINTER}\n"
    ).replace("## Notes\n", f"## Notes\nThe wedding weekend is in Duluth [ep:{HOTEL}].\n")


def test_a_merge_leaves_both_pages_questions_and_external_facts_on_the_kept_page(
    data_root: Path, wiki: Wiki
):
    # The other page asks a question of its own by now.
    other = wiki.other.replace(wiki.shuttle, f"{wiki.shuttle}\n{WINTER}")
    consolidation = [{"write": OTHER, "text": ""}, {"write": KEPT, "text": merged(wiki)}]
    git_wiki = data_root / "wiki"
    (git_wiki / OTHER).write_text(other)
    git(data_root, "commit", "-q", "--amend", "--no-edit", "-a")

    assert wiki.next_run(data_root, consolidation=consolidation) == 0

    assert committed(data_root) == {KEPT: merged(wiki)}


def test_a_dreaming_merge_of_a_duplicate_carries_its_external_facts(data_root: Path, wiki: Wiki):
    kept = merged(wiki).replace(f"{WINTER}\n", "")
    script(
        data_root,
        dreaming=[
            {"write": OTHER, "text": ""},
            {"write": KEPT, "text": kept},
            {"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": [OTHER, KEPT]}]},
        ],
    )

    assert main(["librarian", "dream"]) == 0

    [dreaming] = sessions(data_root, "dreaming")
    assert [candidate["kind"] for candidate in dreaming["candidates"]] == ["duplicate"]
    assert committed(data_root) == {KEPT: kept}


def test_a_dreaming_session_that_copies_a_fact_line_fails(data_root: Path, wiki: Wiki):
    # Both pages stay: nothing was merged, so the kept page took the fact line from nowhere.
    kept = wiki.kept.replace(f"{wiki.parking}\n", f"{wiki.parking}\n{wiki.shuttle}\n")
    copying = [
        {"write": KEPT, "text": kept},
        {"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": [KEPT]}]},
    ]
    script(data_root, dreaming=copying, dreaming_resume=copying)

    assert main(["librarian", "dream"]) != 0

    assert committed(data_root) == {KEPT: wiki.kept, OTHER: wiki.other}
    _, resumed, _ = sessions(data_root, "dreaming")
    assert f"{KEPT}:22: a fact line this session wrote" in resumed["prompt"]
