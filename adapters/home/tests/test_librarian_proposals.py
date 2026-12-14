"""Proposals: what dreaming asks the owner, in `proposals.md` at the wiki's root (#143).

Whole runs of `pa librarian dream` and `pa librarian run` over a temporary data root, through
the stand-in `claude` (the conftest at the repository root says what it does and how it's
scripted). Each test builds a wiki with a librarian run, scripts the dreaming session's writes
and the outcomes its final message reports, and asserts on the wiki, its git history, and what
the session was given: the stand-in records the open proposals listed under the prompt's
`## Open proposals` heading as `proposals`.
"""

import json
import os
import re
import subprocess
import textwrap
from datetime import datetime, time, timedelta
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.librarian.index import page_lines
from pa_home.cli import main
from pa_home.git_wiki import GitWikiRepository
from pa_home.librarian_project import LIBRARIAN_PROJECT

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


# The wiki's mail is dated by the clock, as the runs are: a page's age is measured from today,
# and one nothing has linked for 90 days is a candidate.
ROOM_LIST_DAY = days_ago(10)
"""The day the later email of `run_with_pages` is logged on, and its pages were updated."""
HOTEL = "gmail_9ff7394d0df8584d"
"""The id of the episode `email()` makes by default."""
CHAT = Path(__file__).parents[3] / "core/tests/fixtures/assistant_chat/single_exchange.json"
ANSWER = "assistant_chat_532dd6398f1dd884"
"""The id of that chat exchange's episode: the owner's word, which alone answers a proposal."""


def email(
    *,
    message_id: str = "wedding-0001@example.net",
    labels: str = "Inbox",
    # Sent late in Chicago, which is already the next day in UTC.
    date: str = mailed(12, "21:30"),
    sender: str = "David Kim <dkim@example.net>",
    to: str = "Argus McNevans <argus@example.com>",
    subject: str = "Hotel block",
    body: str = "The hotel block closes on Oct 9.",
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
        "PA_LIBRARIAN_NEW_PROPOSALS",
        "PA_LIBRARIAN_OPEN_PROPOSALS",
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


def run_librarian() -> int:
    return main(["librarian", "run"])


def dream() -> int:
    return main(["librarian", "dream"])


def run_error(data_root: Path) -> str:
    """The whole error of the last run that failed, librarian or dreaming, as the command
    keeps it under the data root: it prints only where the run failed."""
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
    """A commit message's `Field: value` lines: its last paragraph."""
    return dict(line.split(": ", 1) for line in message.strip().split("\n\n")[-1].splitlines())


def wiki_files(data_root: Path) -> dict[str, str]:
    wiki = data_root / "wiki"
    return {
        p.relative_to(wiki).as_posix(): p.read_text()
        for p in sorted(wiki.rglob("*"))
        if p.is_file()
    }


def tree_state(directory: Path) -> dict[str, object]:
    """Everything under `directory`, without following links: files, links, and directories."""
    state: dict[str, object] = {}
    for parent, dirs, files in os.walk(directory):
        for name in dirs + files:
            path = Path(parent) / name
            key = path.relative_to(directory).as_posix()
            if path.is_symlink():
                state[key] = ("link", str(path.readlink()))
            elif path.is_dir():
                state[key] = ("dir",)
            else:
                state[key] = ("file", path.read_bytes())
    return state


def flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


TODAY = days_ago(0)
DAVID, DAVE, TOPIC = "people/david-kim.md", "people/dave.md", "topics/wedding.md"
PROPOSALS = "proposals.md"
ANSWERED_PAGE = "proposals-answered.md"
"""The answered page (#182): where the host files what the owner answered."""


AHEAD = days_ago(-20)
"""A day ahead of every run here."""


def loop(what: str = "the room list", opened: int = 1) -> str:
    """An open loop on the wedding's page, opened `opened` days ago and estimated for a day
    ahead, so it is placed in time: no undated loop for dreaming to place (#202)."""
    return (
        f"- [ ] [[david-kim]] → me: {what} · asked {days_ago(opened)} · due ~{AHEAD} [ep:{HOTEL}]"
    )


def pages(*loops: str) -> dict[str, str]:
    """David Kim's page, a second page for him under the name his own has as an alias (lint's
    duplicate candidate), and his wedding's page with `loops` (one opened yesterday unless
    given). Every page is linked from a day log."""
    return {
        DAVID: textwrap.dedent(
            f"""\
            ---
            type: person
            aliases: [Dave]
            status: active
            summary: Old friend, getting married on Oct 24.
            updated: {ROOM_LIST_DAY}
            emails: [dkim@example.net]
            ---
            # David Kim

            ## Current state
            Getting married on Oct 24 [ep:{HOTEL}].

            ## Open loops

            ## Notes
            """
        ),
        DAVE: textwrap.dedent(
            f"""\
            ---
            type: person
            aliases: []
            status: active
            summary: Dave, who sent the room list.
            updated: {ROOM_LIST_DAY}
            emails: []
            ---
            # Dave

            ## Current state
            Sent the room list [ep:{HOTEL}].

            ## Open loops

            ## Notes
            """
        ),
        TOPIC: textwrap.dedent(
            f"""\
            ---
            type: topic
            aliases: [Dave's wedding]
            status: active
            summary: Dave's wedding on Oct 24.
            updated: {ROOM_LIST_DAY}
            ---
            # Wedding

            ## Current state
            The hotel block closes on Oct 9 [ep:{HOTEL}].

            ## Decisions

            ## Open loops
            """
        )
        + "\n".join(loops or (loop(),))
        + "\n\n## Notes\n",
    }


LINKS = {"Hotel block": ["david-kim", "wedding"], "Room list": ["dave", "david-kim", "wedding"]}
"""The slugs the stand-in's observations link, by the episode's subject. The owner sent the
room list, so both of David Kim's pages are engaged, and neither is an unengaged candidate."""


def run_with_pages(data_root: Path, written: dict[str, str] | None = None) -> None:
    """One librarian run over the hotel email, a later one sending the room list, and a chat
    exchange, whose consolidation writes `written` (`pages()` unless given)."""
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
            "assistant_chat/answer.json": CHAT.read_bytes(),
        },
    )
    written = pages() if written is None else written
    script(
        data_root,
        observation=[{"observe": True, "links": LINKS}],
        consolidation=[{"write": path, "text": text} for path, text in written.items()],
    )
    assert run_librarian() == 0


def proposal(
    number: int = 1,
    text: str = "Are [[dave]] and [[david-kim]] the same person?",
    *,
    kind: str = "change",
    cites: str = f"[ep:{HOTEL}]",
) -> str:
    """An open proposal's line, proposed today."""
    return f"- [ ] P{number} · {kind} · {text} · proposed {TODAY} {cites}"


def proposals_page(*lines: str) -> str:
    """`proposals.md` in its layout: its title, then `lines`, the open proposals."""
    return "\n".join(["# Proposals", *(("", *lines) if lines else ())]) + "\n"


def answered_page(*lines: str) -> str:
    """`proposals-answered.md` as the host writes it: its title, then `lines`, the answered
    proposals."""
    return "\n".join(["# Answered proposals", "", *lines]) + "\n"


def proposal_files(*opened: str, answered: tuple[str, ...] = ()) -> dict[str, str]:
    """The wiki's proposals: the `opened` ones on the proposals page and the `answered` ones on
    the answered page, which a wiki with nothing answered doesn't have."""
    files = {PROPOSALS: proposals_page(*opened)}
    return files | ({ANSWERED_PAGE: answered_page(*answered)} if answered else {})


def old_layout(*opened: str, answered: tuple[str, ...] = ()) -> str:
    """`proposals.md` as it was before the answered page (#182): the `opened` lines under Open
    and the `answered` ones under Answered. Lint fails it as it is, so the host files it
    first: only the tests of that write it."""
    return "\n".join(["# Proposals", "", "## Open", *opened, "", "## Answered", *answered, ""])


def proposing(*opened: str) -> dict:
    """The stand-in's action writing `proposals.md` with those lines."""
    return {"write": PROPOSALS, "text": proposals_page(*opened)}


def reporting(*outcomes: dict) -> dict:
    """The stand-in's action ending a session with `outcomes` in its final message."""
    return {"outcomes": list(outcomes)}


def proposed(proposal_id: str = "P1", candidate: str = "c01") -> dict:
    return {"candidate": candidate, "outcome": "proposed", "proposal": proposal_id}


DISMISSED = {"candidate": "c01", "outcome": "dismissed"}


def test_a_dreaming_run_that_proposes_commits_the_proposal_and_its_outcome_names_it(
    data_root: Path, capsys
):
    run_with_pages(data_root)
    history = commit_messages(data_root)
    script(data_root, dreaming=[proposing(proposal()), reporting(proposed("P1"))])
    capsys.readouterr()

    assert dream() == 0

    # The duplicate L0 can't settle was the run's one candidate.
    [session] = sessions(data_root, "dreaming")
    assert [(c["id"], c["kind"], c["pages"]) for c in session["candidates"]] == [
        ("c01", "duplicate", [DAVID, DAVE])
    ]
    # One commit, holding the proposal as the session wrote it; no page changed.
    assert commit_messages(data_root)[1:] == history
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal())
    assert git(data_root, f"--work-tree={data_root / 'wiki'}", "status", "--porcelain") == ""
    changed = git(data_root, "show", "--format=", "--name-only", "HEAD").split()
    assert PROPOSALS in changed
    assert not [path for path in changed if "/" in path]
    # The commit names the proposal on its candidate's line, and counts it.
    summary, listed, last = commit_messages(data_root)[0].split("\n\n")
    assert summary == "dreaming run: 1 candidates, 0 applied, 1 proposed, 0 dismissed"
    assert listed.splitlines() == [
        "Candidates:",
        f"- c01 · duplicate · {DAVID}, {DAVE} · proposed: P1",
    ]
    recorded = fields(last)
    assert recorded["Dreaming-Proposed"] == "1"
    assert (recorded["Dreaming-Applied"], recorded["Dreaming-Dismissed"]) == ("0", "0")
    assert "judged 1 candidates (0 applied, 1 proposed, 0 dismissed)" in capsys.readouterr().out
    # The next librarian run commits over the proposal, and leaves its line as it is.
    ingest(
        data_root,
        {"gmail/gift.eml": email(message_id="wedding-0003@example.net", subject="Gift")},
    )
    script(data_root)
    assert run_librarian() == 0
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal())


def test_a_proposed_outcome_naming_a_proposal_that_isnt_in_the_file_fails_the_run(
    data_root: Path, capsys
):
    run_with_pages(data_root)
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    # The session says it proposed, and wrote nothing; resumed, it says so again.
    script(data_root, dreaming=[reporting(proposed("P1"))], dreaming_resume=[reporting(proposed())])
    capsys.readouterr()

    assert dream() != 0

    attempts = sessions(data_root, "dreaming")
    assert ["--resume" in s["argv"] for s in attempts] == [False, True, True]
    told = "c01 names P1, which isn't an open proposal in proposals.md"
    assert told in attempts[1]["prompt"]
    error = run_error(data_root)
    assert told in error
    assert "The dreaming run was discarded: the wiki is as last committed." in error
    assert tree_state(data_root / "wiki") == before
    assert commit_messages(data_root) == history


def test_a_session_resumed_for_a_proposal_it_named_but_never_wrote_can_write_it(data_root: Path):
    run_with_pages(data_root)
    script(
        data_root,
        dreaming=[proposing(proposal(1)), reporting(proposed("P2"))],
        dreaming_resume=[reporting(proposed("P1"))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert "c01 names P2, which isn't an open proposal in proposals.md" in resumed["prompt"]
    assert "end your reply with the outcomes again" in resumed["prompt"]
    summary = commit_messages(data_root)[0].splitlines()[0]
    assert summary == "dreaming run: 1 candidates, 0 applied, 1 proposed, 0 dismissed"
    assert fields(commit_messages(data_root)[0])["Dreaming-Resumes"] == "1"


QUESTION = "Are [[dave]] and [[david-kim]] the same person?"


def padded(length: int) -> str:
    """The question, padded to `length` characters."""
    return QUESTION + " " + "x" * (length - len(QUESTION) - 1)


ANSWERED_LINE = (
    f"- [x] P2 · question · Did [[david-kim]] send the room list? · proposed {days_ago(9)} "
    f"· answered {days_ago(2)} [ep:{HOTEL}] [ep:{ANSWER}]"
)
"""An answered proposal in the schema's format, citing the owner's chat exchange last."""

# What a dreaming session leaves in `proposals.md` beside its outcome, proposed P1, and what
# lint says of it when the session is resumed. The page holds its title and open proposal
# lines, and nothing else (#189): no section, and no answered line, which only a librarian
# run's consolidation leaves there, for the host to file.
LINT_ERRORS = {
    "a kind that is neither change nor question": (
        proposals_page(proposal().replace("· change ·", "· merge ·")),
        f"{PROPOSALS}:3: malformed proposal: expected `- [ ] P<number> · <change|question> · ",
    ),
    "a line that isn't a proposal": (
        proposals_page(proposal(), "Please answer by Friday."),
        f"{PROPOSALS}:4: malformed proposal",
    ),
    "a proposal that cites nothing": (
        proposals_page(proposal(cites="").rstrip()),
        f"{PROPOSALS}:3: malformed proposal",
    ),
    "an id that isn't P and a number": (
        proposals_page(proposal().replace("P1 ·", "Q1 ·")),
        f"{PROPOSALS}:3: malformed proposal",
    ),
    "a date that is no day": (
        proposals_page(proposal().replace(f"proposed {TODAY}", "proposed 2026-02-30")),
        f"{PROPOSALS}:3: malformed proposal",
    ),
    "text holding the separator": (
        proposals_page(proposal(text="Are they one · or two?")),
        f"{PROPOSALS}:3: malformed proposal",
    ),
    "a duplicate id": (
        proposals_page(proposal(), proposal(text="Is [[dave]] David Kim?")),
        f"{PROPOSALS}:4: P1 is already the id of the proposal on line 3",
    ),
    "text over 200 characters": (
        proposals_page(proposal(text=padded(201))),
        f"{PROPOSALS}:3: P1's text is 201 characters, more than the 200 a proposal may have",
    ),
    "a link shown under a name that takes it over 200 characters": (
        proposals_page(proposal(text=padded(200).replace("[[dave]]", "[[dave|Davey]]"))),
        f"{PROPOSALS}:3: P1's text is 201 characters, more than the 200 a proposal may have",
    ),
    "a URL": (
        proposals_page(proposal(text=QUESTION + " See https://dave.example/rsvp")),
        f"{PROPOSALS}:3: P1's text holds a URL (https://dave.example/rsvp)",
    ),
    "a URL without a scheme": (
        proposals_page(proposal(text=QUESTION + " See www.dave.example")),
        f"{PROPOSALS}:3: P1's text holds a URL (www.dave.example)",
    ),
    "a host and a path": (
        proposals_page(proposal(text=QUESTION + " See dave.example/rsvp")),
        f"{PROPOSALS}:3: P1's text holds a URL (dave.example/rsvp)",
    ),
    "a bare hostname": (
        proposals_page(proposal(text=QUESTION + " See dave.example")),
        f"{PROPOSALS}:3: P1's text holds a URL (dave.example)",
    ),
    "a hostname and a query": (
        proposals_page(proposal(text=QUESTION + " See dave.example?rsvp=1")),
        f"{PROPOSALS}:3: P1's text holds a URL (dave.example)",
    ),
    "an email address": (
        proposals_page(proposal(text=QUESTION + " Write to rsvp@dave.example")),
        f"{PROPOSALS}:3: P1's text holds a URL (rsvp@dave.example)",
    ),
    "a Markdown link": (
        proposals_page(proposal(text="Are [[dave]] and [David](dave) the same person?")),
        f"{PROPOSALS}:3: P1's text holds a URL (](dave))",
    ),
    "a citation to an episode that isn't in L0": (
        proposals_page(proposal(cites="[ep:gmail_0000000000000000]")),
        f"{PROPOSALS}:3: cites gmail_0000000000000000, which isn't in L0",
    ),
    "a link that doesn't resolve": (
        proposals_page(proposal(text="Are [[jordan-reyes]] and [[david-kim]] the same person?")),
        f"{PROPOSALS}:3: P1 links [[jordan-reyes]], which has no page",
    ),
    # The heading the page once had: the host doesn't quietly drop it for the session.
    "a section heading above its proposals": (
        proposals_page("## Open", proposal()),
        f"{PROPOSALS}:3: a section heading: the proposals page holds only its title, "
        "`# Proposals`, and open proposal lines, got '## Open'",
    ),
    "a section heading below them": (
        proposals_page(proposal(), "", "## Declined"),
        f"{PROPOSALS}:5: a section heading: the proposals page holds only its title, "
        "`# Proposals`, and open proposal lines, got '## Declined'",
    ),
    "a title of its own": (
        proposals_page(proposal()).replace("# Proposals\n", "# Answer at dave.example\n"),
        f"{PROPOSALS}:1: its title is `# Proposals`, and nothing else",
    ),
    "a title that says more": (
        proposals_page(proposal()).replace("# Proposals\n", "# Proposals, due Friday\n"),
        f"{PROPOSALS}:1: its title is `# Proposals`, and nothing else",
    ),
    "text under its title": (
        proposals_page(proposal()).replace("# Proposals\n", "# Proposals\nAnswer in chat.\n"),
        f"{PROPOSALS}:2: malformed proposal",
    ),
    "an answered proposal": (
        proposals_page(proposal(), ANSWERED_LINE),
        f"{PROPOSALS}:4: P2 is answered: the proposals page holds only open proposals",
    ),
    "a checked proposal that says no answer": (
        proposals_page(proposal(), proposal(2).replace("- [ ]", "- [x]")),
        f"{PROPOSALS}:4: malformed proposal",
    ),
    "an unchecked proposal that says its answer": (
        proposals_page(proposal(), ANSWERED_LINE.replace("- [x]", "- [ ]")),
        f"{PROPOSALS}:4: malformed proposal",
    ),
    "a question answered as a change is": (
        proposals_page(proposal(), ANSWERED_LINE.replace("· answered", "· accepted")),
        f"{PROPOSALS}:4: malformed proposal",
    ),
    "a change answered as a question is": (
        proposals_page(proposal(), ANSWERED_LINE.replace("question", "change")),
        f"{PROPOSALS}:4: malformed proposal",
    ),
    "an answered proposal that cites no answer": (
        proposals_page(proposal(), ANSWERED_LINE.removesuffix(f" [ep:{ANSWER}]")),
        f"{PROPOSALS}:4: malformed proposal",
    ),
    "an answered proposal whose last citation isn't the owner's chat": (
        proposals_page(proposal(), ANSWERED_LINE.replace(ANSWER, HOTEL)),
        f"{PROPOSALS}:4: P2 is answered, but its last citation, {HOTEL}, isn't one of the "
        "owner's chat exchanges",
    ),
}


@pytest.mark.parametrize("error", LINT_ERRORS, ids=list(LINT_ERRORS))
def test_a_lint_error_in_the_proposals_resumes_the_session_with_the_finding(
    data_root: Path, error: str
):
    run_with_pages(data_root)
    written, told = LINT_ERRORS[error]
    script(
        data_root,
        dreaming=[{"write": PROPOSALS, "text": written}, reporting(proposed())],
        dreaming_resume=[proposing(proposal()), reporting(proposed())],
    )

    assert dream() == 0

    started, resumed = sessions(data_root, "dreaming")
    assert "--resume" not in started["argv"]
    assert flag(resumed["argv"], "--resume") == "session-1"
    assert told in resumed["prompt"]
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal())
    assert fields(commit_messages(data_root)[0])["Dreaming-Resumes"] == "1"


def test_a_lint_error_left_in_the_proposals_after_two_resumes_discards_the_run(
    data_root: Path, capsys
):
    run_with_pages(data_root)
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    written, told = LINT_ERRORS["a URL"]
    attempt = [{"write": PROPOSALS, "text": written}, reporting(proposed())]
    script(data_root, dreaming=attempt, dreaming_resume=attempt)
    capsys.readouterr()

    assert dream() != 0

    error = run_error(data_root)
    assert "the dreaming session left 1 lint errors after 2 resumes" in error
    assert told in error
    assert len(sessions(data_root, "dreaming")) == 3
    assert tree_state(data_root / "wiki") == before
    assert commit_messages(data_root) == history


def commit_by_hand(data_root: Path, files: dict[str, str]) -> None:
    """Commits `files` into the wiki under the last run's message, so the cursor stays: the
    wiki as earlier dreaming runs and the owner's answers would have left it."""
    repository = GitWikiRepository.open(data_root / "wiki", data_root / "wiki.git")
    for path, text in files.items():
        (data_root / "wiki" / path).parent.mkdir(parents=True, exist_ok=True)
        (data_root / "wiki" / path).write_text(text)
    repository.commit(repository.commits()[0].message)


def test_every_proposal_a_run_adds_is_named_by_an_outcome(data_root: Path):
    run_with_pages(data_root)
    stray = proposal(2, "Is [[dave]] invited to the wedding?", kind="question")
    script(
        data_root,
        dreaming=[proposing(proposal(), stray), reporting(proposed("P1"))],
        dreaming_resume=[proposing(proposal()), reporting(proposed("P1"))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert "P2 is new in proposals.md, but no outcome names it" in resumed["prompt"]
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal())


LAPSED = "Close these 2 loops on [[wedding]] as lapsed? Nothing has come since."


def test_several_candidates_can_be_gathered_into_one_proposal(data_root: Path):
    run_with_pages(data_root, pages(loop("the room list", 40), loop("the menu", 40)))
    gathered = proposing(proposal(text=LAPSED))
    script(
        data_root,
        dreaming=[
            gathered,
            reporting(
                proposed("P1", "c01"),
                proposed("P1", "c02"),
                {"candidate": "c03", "outcome": "dismissed"},
            ),
        ],
    )

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    summary, listed, _ = commit_messages(data_root)[0].split("\n\n")
    assert summary == "dreaming run: 3 candidates, 0 applied, 2 proposed, 1 dismissed"
    assert listed.splitlines()[1:] == [
        f"- c01 · loop-aging · {TOPIC} [ep:{HOTEL}] · proposed: P1",
        f"- c02 · loop-aging · {TOPIC} [ep:{HOTEL}] · proposed: P1",
        f"- c03 · duplicate · {DAVID}, {DAVE} · dismissed",
    ]
    assert wiki_files(data_root)[PROPOSALS] == gathered["text"]


def test_an_outcome_can_name_a_proposal_an_earlier_run_left_open(data_root: Path):
    run_with_pages(data_root)
    commit_by_hand(data_root, {PROPOSALS: proposals_page(proposal())})
    history = commit_messages(data_root)
    # The owner hasn't answered yet, so the same duplicate is asked nothing new.
    script(data_root, dreaming=[reporting(proposed("P1"))])

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    assert commit_messages(data_root)[1:] == history
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal())


EARLIER = proposal(2, "Is [[dave]] invited to the wedding?", kind="question")
"""A proposal an earlier run left open, numbered above a gap."""
ANSWERED_EARLIER = ANSWERED_LINE.replace("P2 ·", "P5 ·")
"""A proposal the owner answered, with the highest id so far."""


def earlier_proposals(data_root: Path) -> str:
    """Commits the proposals of a wiki that holds P2, open, and P5, answered, and returns its
    `proposals.md`."""
    files = proposal_files(EARLIER, answered=(ANSWERED_EARLIER,))
    commit_by_hand(data_root, files)
    return files[PROPOSALS]


def test_the_session_gets_the_open_proposals_and_the_next_id(data_root: Path):
    run_with_pages(data_root)
    earlier_proposals(data_root)
    script(data_root, dreaming=[reporting(DISMISSED)])

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    assert session["proposals"] == [
        {
            "id": "P2",
            "kind": "question",
            "text": "Is [[dave]] invited to the wedding?",
            "proposed": TODAY,
            "episodes": [HOTEL],
        }
    ]
    assert f"`{data_root / 'wiki' / PROPOSALS}`" in session["prompt"]
    # One past the highest id the file holds, answered proposals included.
    assert "number them from P6" in session["prompt"]


def test_a_wiki_with_no_proposals_starts_numbering_at_one(data_root: Path):
    run_with_pages(data_root)
    script(data_root, dreaming=[reporting(DISMISSED)])

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    assert session["proposals"] == []
    assert "number them from P1" in session["prompt"]
    assert PROPOSALS not in wiki_files(data_root)


def test_a_proposals_id_is_never_reused_even_one_below_an_answered_proposals(data_root: Path):
    run_with_pages(data_root)
    earlier = earlier_proposals(data_root)

    def adding(number: int) -> dict:
        added = earlier.replace(EARLIER, f"{EARLIER}\n{proposal(number)}")
        return {"write": PROPOSALS, "text": added}

    script(
        data_root,
        dreaming=[adding(3), reporting(proposed("P3"))],
        dreaming_resume=[adding(6), reporting(proposed("P6"))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert (
        "P3 is new, but ids up to P5 have been given out: an id is never reused, so number new "
        "proposals from P6" in resumed["prompt"]
    )
    assert wiki_files(data_root)[PROPOSALS] == adding(6)["text"]
    assert commit_messages(data_root)[0].split("\n\n")[1].splitlines()[1] == (
        f"- c01 · duplicate · {DAVID}, {DAVE} · proposed: P6"
    )


# What a dreaming session does to the proposals page an earlier run left (P2, open; P5 is on
# the answered page) as it adds its own, and what it's told when it's resumed.
TAMPERED = {
    "an open proposal reworded": (
        lambda text: text.replace("invited to the wedding", "coming to the wedding"),
        f"P2 was changed: a dreaming run only adds proposals. Put its line back as it was: "
        f"`{EARLIER}`",
    ),
    "an open proposal removed": (
        lambda text: text.replace(EARLIER + "\n", ""),
        f"P2 was removed: a dreaming run only adds proposals. Put its line back as it was: "
        f"`{EARLIER}`",
    ),
    "an open proposal marked answered": (
        lambda text: text.replace(
            EARLIER,
            EARLIER.replace("- [ ]", "- [x]").replace(
                f"proposed {TODAY} ", f"proposed {TODAY} · answered {TODAY} "
            )
            + f" [ep:{ANSWER}]",
        ),
        "P2 was changed: a dreaming run only adds proposals.",
    ),
}


@pytest.mark.parametrize("tampering", TAMPERED, ids=list(TAMPERED))
def test_a_dreaming_run_only_adds_proposals(data_root: Path, tampering: str):
    run_with_pages(data_root)
    earlier = earlier_proposals(data_root)
    added = earlier.replace(EARLIER, f"{EARLIER}\n{proposal(6)}")
    tamper, told = TAMPERED[tampering]
    script(
        data_root,
        dreaming=[{"write": PROPOSALS, "text": tamper(added)}, reporting(proposed("P6"))],
        dreaming_resume=[{"write": PROPOSALS, "text": added}, reporting(proposed("P6"))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert told in resumed["prompt"]
    assert wiki_files(data_root)[PROPOSALS] == added


SUGGESTION = proposal(
    2,
    "Organization pages keep a phone number in Notes. Add a Contact section to their template?",
)
SUGGESTED = {"outcome": "proposed", "proposal": "P2"}
"""A template suggestion: an outcome for no candidate."""


def test_a_template_suggestion_is_an_extra_outcome_with_no_candidate(data_root: Path):
    run_with_pages(data_root)
    script(
        data_root,
        dreaming=[proposing(proposal(), SUGGESTION), reporting(proposed("P1"), SUGGESTED)],
    )

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal(), SUGGESTION)
    summary, listed, last = commit_messages(data_root)[0].split("\n\n")
    # The counts are of candidates; the suggestion is recorded beside them.
    assert summary == "dreaming run: 1 candidates, 0 applied, 1 proposed, 0 dismissed"
    assert listed.splitlines() == [
        "Candidates:",
        f"- c01 · duplicate · {DAVID}, {DAVE} · proposed: P1",
    ]
    recorded = fields(last)
    assert recorded["Dreaming-Template-Suggestion"] == "P2"
    assert (recorded["Dreaming-Candidates"], recorded["Dreaming-Proposed"]) == ("1", "1")


def test_a_run_without_a_template_suggestion_records_none(data_root: Path):
    run_with_pages(data_root)
    script(data_root, dreaming=[proposing(proposal()), reporting(proposed("P1"))])

    assert dream() == 0

    assert "Dreaming-Template-Suggestion" not in fields(commit_messages(data_root)[0])


THIRD = proposal(3, "Topic pages have no place for a venue. Add a Where section?")

# Outcomes for no candidate that the host can't accept, beside the duplicate's, proposed P1:
# what the session wrote and reported, and what it's told when it's resumed.
INVALID_SUGGESTIONS = {
    "two template suggestions": (
        [
            proposing(proposal(), SUGGESTION, THIRD),
            reporting(proposed("P1"), SUGGESTED, {**SUGGESTED, "proposal": "P3"}),
        ],
        "2 outcomes have no candidate: a run makes at most one template suggestion",
    ),
    "a suggestion naming a proposal that isn't in the file": (
        [proposing(proposal()), reporting(proposed("P1"), SUGGESTED)],
        "the template suggestion names P2, which isn't a proposal this run added",
    ),
    "a suggestion naming a candidate's proposal": (
        [proposing(proposal()), reporting(proposed("P1"), {**SUGGESTED, "proposal": "P1"})],
        "the template suggestion names P1, which a candidate's outcome names too",
    ),
    "an applied outcome with no candidate": (
        [
            proposing(proposal()),
            reporting(proposed("P1"), {"outcome": "applied", "pages": [TOPIC]}),
        ],
        "outcomes.1.applied.candidate: Field required",
    ),
    "a dismissed outcome with no candidate": (
        [proposing(proposal()), reporting(proposed("P1"), {"outcome": "dismissed"})],
        "outcomes.1.dismissed.candidate: Field required",
    ),
}


@pytest.mark.parametrize("invalid", INVALID_SUGGESTIONS, ids=list(INVALID_SUGGESTIONS))
def test_an_outcome_for_no_candidate_is_one_template_suggestion_or_resumes_the_session(
    data_root: Path, invalid: str
):
    run_with_pages(data_root)
    first, told = INVALID_SUGGESTIONS[invalid]
    script(
        data_root,
        dreaming=first,
        dreaming_resume=[proposing(proposal()), reporting(proposed("P1"))],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert told in resumed["prompt"]
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal())


def questions(count: int, first: int = 1) -> list[str]:
    """`count` open proposals, numbered from `first`."""
    return [
        proposal(number, f"Is [[dave]] guest number {number}?", kind="question")
        for number in range(first, first + count)
    ]


def asking(count: int, candidates: int, *, first: int = 1, standing: tuple[str, ...] = ()) -> list:
    """What a session does to propose its first `count` candidates of `candidates`, each with a
    proposal of its own numbered from `first`, after the `standing` lines, and dismiss the
    rest."""
    outcomes = [
        proposed(f"P{first + n}", f"c{n + 1:02d}")
        if n < count
        else {"candidate": f"c{n + 1:02d}", "outcome": "dismissed"}
        for n in range(candidates)
    ]
    return [proposing(*standing, *questions(count, first)), reporting(*outcomes)]


def aging_loops(count: int) -> dict[str, str]:
    """The pages with `count` loops open 40 days: `count` candidates, then the duplicate."""
    return pages(*[loop(f"item {number}", 40) for number in range(1, count + 1)])


def test_a_run_adds_at_most_five_proposals(data_root: Path):
    run_with_pages(data_root, aging_loops(6))
    script(data_root, dreaming=asking(6, 7), dreaming_resume=asking(5, 7))

    assert dream() == 0

    started, resumed = sessions(data_root, "dreaming")
    assert "You may add at most 5 in this run" in started["prompt"]
    assert "this run adds 6 proposals, more than the 5 a run may add" in resumed["prompt"]
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(*questions(5))
    recorded = fields(commit_messages(data_root)[0])
    assert (recorded["Dreaming-Proposed"], recorded["Dreaming-Dismissed"]) == ("5", "2")


def test_the_cap_on_new_proposals_follows_the_configuration(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_NEW_PROPOSALS", "1")
    run_with_pages(data_root, aging_loops(2))
    script(data_root, dreaming=asking(2, 3), dreaming_resume=asking(1, 3))

    assert dream() == 0

    started, resumed = sessions(data_root, "dreaming")
    assert "You may add at most 1 in this run" in started["prompt"]
    assert "this run adds 2 proposals, more than the 1 a run may add" in resumed["prompt"]
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(*questions(1))


NO_ROOM = {"candidate": "c02", "outcome": "dismissed", "no_room": True}
"""The outcome of a candidate the session would have proposed, in a run with no room left."""


def test_a_candidate_set_aside_for_lack_of_room_is_offered_again_by_the_next_run(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_NEW_PROPOSALS", "1")
    # Two candidates the session would propose: the aging loop, then the duplicate.
    run_with_pages(data_root, aging_loops(1))
    script(data_root, dreaming=[proposing(*questions(1)), reporting(proposed(), NO_ROOM)])

    assert dream() == 0

    [started] = sessions(data_root, "dreaming")
    assert 'with `"no_room": true`' in started["prompt"]
    # It counts as dismissed, and its line says why.
    message = commit_messages(data_root)[0]
    assert fields(message)["Dreaming-Dismissed"] == "1"
    [listed] = [line for line in message.splitlines() if line.startswith("- c02 ")]
    assert listed.endswith(" · dismissed: no room")
    # The next run is offered it again, and not the loop, whose proposal is still open.
    script(data_root, dreaming=[reporting(DISMISSED)])
    assert dream() == 0
    [again] = sessions(data_root, "dreaming")[-1]["candidates"]
    assert (again["id"], again["kind"]) == ("c01", "duplicate")
    # Dismissed as not worth asking, it is held back like any dismissal.
    assert dream() == 0
    assert len(sessions(data_root, "dreaming")) == 2


def test_a_dismissal_for_lack_of_room_is_refused_while_the_run_has_room(data_root: Path):
    run_with_pages(data_root, aging_loops(1))
    script(
        data_root,
        dreaming=[reporting(DISMISSED, NO_ROOM)],
        dreaming_resume=[reporting(DISMISSED, {**NO_ROOM, "no_room": False})],
    )

    assert dream() == 0

    _, resumed = sessions(data_root, "dreaming")
    assert (
        "c02 is dismissed for lack of room, but this run may still add 5 proposals"
        in resumed["prompt"]
    )
    assert "dismissed: no room" not in commit_messages(data_root)[0]


ANSWERED_FIFTEENTH = ANSWERED_LINE.replace("P2 ·", "P15 ·")


def test_no_more_than_fifteen_proposals_are_open_at_once(data_root: Path):
    run_with_pages(data_root, aging_loops(2))
    # Fourteen are open; the one the owner answered doesn't count.
    standing = tuple(questions(14))
    commit_by_hand(data_root, proposal_files(*standing, answered=(ANSWERED_FIFTEENTH,)))

    def adding(count: int) -> list:
        return asking(count, 3, first=16, standing=standing)

    script(data_root, dreaming=adding(2), dreaming_resume=adding(1))

    assert dream() == 0

    started, resumed = sessions(data_root, "dreaming")
    assert (
        "You may add at most 1 in this run (14 are open, and at most 15 may be open at once)"
        in started["prompt"]
    )
    assert (
        "16 proposals would be open, more than the 15 that may be open at once: 14 were open "
        "already, so add at most 1" in resumed["prompt"]
    )
    assert wiki_files(data_root)[PROPOSALS] == adding(1)[0]["text"]


def test_the_cap_on_open_proposals_follows_the_configuration(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_OPEN_PROPOSALS", "2")
    run_with_pages(data_root, aging_loops(2))
    standing = tuple(questions(2))
    commit_by_hand(data_root, {PROPOSALS: proposals_page(*standing)})
    script(
        data_root,
        dreaming=asking(1, 3, first=3, standing=standing),
        dreaming_resume=asking(0, 3, first=3, standing=standing),
    )

    assert dream() == 0

    started, resumed = sessions(data_root, "dreaming")
    assert "You may add none in this run: 2 are open already" in started["prompt"]
    assert (
        "3 proposals would be open, more than the 2 that may be open at once: 2 were open "
        "already, so add at most 0" in resumed["prompt"]
    )
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(*standing)


def test_a_cap_lowered_below_what_is_open_fails_no_run_that_adds_nothing(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
):
    run_with_pages(data_root)
    commit_by_hand(data_root, {PROPOSALS: proposals_page(*questions(3))})
    monkeypatch.setenv("PA_LIBRARIAN_OPEN_PROPOSALS", "2")
    script(data_root, dreaming=[reporting(DISMISSED)])

    # The owner's answers reach the wiki through the librarian run, so it must still commit.
    assert dream() == 0
    ingest(
        data_root,
        {"gmail/gift.eml": email(message_id="wedding-0003@example.net", subject="Gift")},
    )
    script(data_root)
    assert run_librarian() == 0

    # Every proposal is still open.
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(*questions(3))


BESIDE_ANSWERS = "beside the owner's earlier answers"
"""The shape whose wiki has an answered page already, holding P2 and P1: the session adds P3."""
EARLIER_ANSWERS = (
    ANSWERED_LINE,
    ANSWERED_LINE.replace("P2 · question", "P1 · change").replace("· answered", "· declined"),
)

# Proposals in every shape the schema allows: what the session writes, proposing P1.
WELL_FORMED = {
    "no title line": proposals_page(proposal()).removeprefix("# Proposals\n\n"),
    "a question": proposals_page(
        proposal(text="Did [[david-kim]] get the room list?", kind="question")
    ),
    "a link shown under another name": proposals_page(
        proposal(text="Are [[dave|Dave]] and [[david-kim|David]] the same person?")
    ),
    "text of exactly 200 characters": proposals_page(proposal(text=padded(200))),
    "200 characters as the owner reads them, behind a piped link": proposals_page(
        proposal(text=padded(200).replace("[[david-kim]]", "[[david-kim|david-kim]]"))
    ),
    "prose with abbreviations and figures": proposals_page(
        proposal(
            text="Is [[dave]] (a.k.a. D.K., i.e. the best man) due at 9 a.m. on Oct. 9, e.g. "
            "for the U.S. trip, at $1.5k vs. the 2.5 quoted? No..."
        )
    ),
    "several citations": proposals_page(proposal(cites=f"[ep:{HOTEL}] [ep:{HOTEL}]")),
    "no link at all": proposals_page(proposal(text="Who is the Dave that sent the room list?")),
    BESIDE_ANSWERS: proposals_page(proposal(3)),
}


@pytest.mark.parametrize("shape", WELL_FORMED, ids=list(WELL_FORMED))
def test_a_well_formed_proposals_file_passes_lint(data_root: Path, shape: str):
    run_with_pages(data_root)
    written = WELL_FORMED[shape]
    earlier = proposal_files(answered=EARLIER_ANSWERS) if shape == BESIDE_ANSWERS else {}
    if earlier:
        # The owner's answers are there already; the session adds P3 to the proposals page.
        commit_by_hand(data_root, earlier)
    new = "P3" if earlier else "P1"
    script(data_root, dreaming=[{"write": PROPOSALS, "text": written}, reporting(proposed(new))])

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    files = wiki_files(data_root)
    assert files[PROPOSALS] == written
    assert files.get(ANSWERED_PAGE) == earlier.get(ANSWERED_PAGE)


def test_a_wiki_with_no_proposals_file_still_lints_clean(data_root: Path):
    run_with_pages(data_root)
    script(data_root, dreaming=[reporting(DISMISSED)])

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    assert PROPOSALS not in wiki_files(data_root)
    assert fields(commit_messages(data_root)[0])["Dreaming-Dismissed"] == "1"


KITCHEN = "topics/kitchen.md"
KITCHEN_PAGE = textwrap.dedent(
    f"""\
    ---
    type: topic
    aliases: []
    status: active
    summary: The kitchen remodel.
    updated: {ROOM_LIST_DAY}
    ---
    # Kitchen

    ## Current state
    Waiting on a quote [ep:{HOTEL}].

    ## Decisions

    ## Open loops

    ## Notes
    """
)
"""A topic page nothing links to."""


def test_a_page_linked_only_from_a_proposal_is_still_an_orphan(data_root: Path):
    run_with_pages(data_root, {**pages(), KITCHEN: KITCHEN_PAGE})
    asked = proposal(text="What is [[kitchen]] part of?", kind="question")
    script(
        data_root,
        dreaming=[
            proposing(asked),
            reporting(proposed("P1", "c01"), {"candidate": "c02", "outcome": "dismissed"}),
        ],
    )

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    assert [c["kind"] for c in session["candidates"]] == ["orphan", "duplicate"]
    # Asking about the page doesn't link it into the wiki: lint still warns about both.
    assert fields(commit_messages(data_root)[0])["Lint-Warnings"] == "2"


def test_after_a_merge_an_open_proposals_link_to_the_alias_goes_to_the_page(data_root: Path):
    written = pages()
    run_with_pages(data_root, written)
    commit_by_hand(data_root, {PROPOSALS: proposals_page(proposal())})
    # L0 settles it after all: David Kim's page takes Dave's, which is emptied.
    merged = written[DAVID].replace(
        "## Notes\n", f"## Notes\nGoes by Dave, who sent the room list [ep:{HOTEL}].\n"
    )
    script(
        data_root,
        dreaming=[
            {"write": DAVE, "text": ""},
            {"write": DAVID, "text": merged},
            reporting({"candidate": "c01", "outcome": "applied", "pages": [DAVE, DAVID]}),
        ],
    )

    assert dream() == 0

    assert len(sessions(data_root, "dreaming")) == 1
    files = wiki_files(data_root)
    assert DAVE not in files
    assert files[PROPOSALS] == proposals_page(
        proposal(text="Are [[david-kim|dave]] and [[david-kim]] the same person?")
    )


def test_a_proposal_at_the_length_cap_survives_the_merge_of_a_page_it_links(data_root: Path):
    written = pages()
    run_with_pages(data_root, written)
    commit_by_hand(data_root, {PROPOSALS: proposals_page(proposal(text=padded(200)))})
    merged = written[DAVID].replace(
        "## Notes\n", f"## Notes\nGoes by Dave, who sent the room list [ep:{HOTEL}].\n"
    )
    script(
        data_root,
        dreaming=[
            {"write": DAVE, "text": ""},
            {"write": DAVID, "text": merged},
            reporting({"candidate": "c01", "outcome": "applied", "pages": [DAVE, DAVID]}),
        ],
    )

    assert dream() == 0

    # The host's rewrite made the line longer, and the proposal no longer: a link counts as
    # the name it shows, which the rewrite keeps.
    asked = padded(200).replace("[[dave]]", "[[david-kim|dave]]")
    assert len(asked) > 200
    assert wiki_files(data_root)[PROPOSALS] == proposals_page(proposal(text=asked))
    # The next run still finds a wiki it can commit to.
    script(data_root, dreaming=[reporting(DISMISSED)])
    assert dream() == 0


def index_opening(data_root: Path) -> list[str]:
    """The index's lines down to its first section."""
    lines = wiki_files(data_root)["index.md"].splitlines()
    return lines[: lines.index("## People")]


def test_the_index_opens_with_the_number_of_open_proposals_and_a_link_to_them(data_root: Path):
    run_with_pages(data_root)
    # Before the librarian has asked anything, there is nothing to link.
    assert index_opening(data_root) == ["# Index", "", "Open proposals: 0", ""]
    second = proposal(2, "Is [[dave]] invited to the wedding?", kind="question")
    script(
        data_root,
        dreaming=[proposing(proposal(), second), reporting(proposed("P1"), SUGGESTED)],
    )

    assert dream() == 0

    assert index_opening(data_root) == ["# Index", "", "Open proposals: 2, in [[proposals]]", ""]
    changed = git(data_root, "show", "--format=", "--name-only", "HEAD").split()
    assert changed == ["index.md", PROPOSALS]


def test_an_indexs_page_lines_list_each_page_once_and_leave_out_its_link_to_the_proposals(
    data_root: Path,
):
    """What the evals count a session as having read of the index (#173)."""
    run_with_pages(data_root)
    second = proposal(2, "Is [[dave]] invited to the wedding?", kind="question")
    script(
        data_root,
        dreaming=[proposing(proposal(), second), reporting(proposed("P1"), SUGGESTED)],
    )
    assert dream() == 0
    files = wiki_files(data_root)

    lines = page_lines(files["index.md"])

    assert "in [[proposals]]" in files["index.md"]
    slugs = [Path(path).stem for path in files if path.split("/")[0] in ("people", "topics")]
    assert sorted(line.split("]]: ")[0] for line in lines) == sorted(f"- [[{s}" for s in slugs)
    assert len(slugs) > 1


def test_the_index_counts_only_the_proposals_the_owner_hasnt_answered(data_root: Path):
    run_with_pages(data_root)
    answered = ANSWERED_LINE.replace("P2 · question", "P1 · change").replace(
        "· answered", "· accepted"
    )
    commit_by_hand(data_root, proposal_files(answered=(answered, ANSWERED_LINE)))
    ingest(
        data_root,
        {"gmail/gift.eml": email(message_id="wedding-0003@example.net", subject="Gift")},
    )
    script(data_root)

    # The host regenerates the index on a librarian run too.
    assert run_librarian() == 0

    assert index_opening(data_root) == ["# Index", "", "Open proposals: 0", ""]


# The two files (#182): `proposals.md` holds what is waiting for the owner, and the host
# files what the owner answered on `proposals-answered.md`.


def earlier_answer(number: int, *, days: int) -> str:
    """A proposal the owner answered `days` days ago."""
    return ANSWERED_LINE.replace("P2 ·", f"P{number} ·").replace(
        f"answered {days_ago(2)}", f"answered {days_ago(days)}"
    )


LAST_WEEKS = (earlier_answer(1, days=8), earlier_answer(5, days=2), earlier_answer(4, days=2))
"""What the owner answered before the answered page, in the order the runs resolved them."""


def test_a_dreaming_run_brings_a_wiki_in_the_old_layout_to_the_new_in_its_commit(data_root: Path):
    run_with_pages(data_root)
    commit_by_hand(data_root, {PROPOSALS: old_layout(EARLIER, answered=LAST_WEEKS)})
    history = commit_messages(data_root)
    # The session adds its proposal as the last line of the page it was given, which has no
    # sections by then: under the old `## Answered` it would have failed lint.
    script(
        data_root,
        dreaming=[{"append": PROPOSALS, "text": proposal(6) + "\n"}, reporting(proposed("P6"))],
    )

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    assert [asked["id"] for asked in session["proposals"]] == ["P2"]
    first, fifth, fourth = LAST_WEEKS
    files = wiki_files(data_root)
    # The section headings are gone, and every answered line is on the answered page.
    assert files[PROPOSALS] == proposals_page(EARLIER, proposal(6))
    assert files[ANSWERED_PAGE] == answered_page(fifth, fourth, first)
    assert index_opening(data_root)[2] == "Open proposals: 2, in [[proposals]]"
    assert commit_messages(data_root)[1:] == history
    changed = git(data_root, "show", "--format=", "--name-only", "HEAD").split()
    assert {PROPOSALS, ANSWERED_PAGE} <= set(changed)
    assert git(data_root, f"--work-tree={data_root / 'wiki'}", "status", "--porcelain") == ""


def test_a_dreaming_run_with_nothing_to_judge_leaves_the_old_layout_as_it_was(data_root: Path):
    run_with_pages(data_root)
    script(data_root, dreaming=[reporting(DISMISSED)])
    assert dream() == 0
    # The duplicate is dismissed, so the next run is offered nothing.
    commit_by_hand(data_root, {PROPOSALS: old_layout(EARLIER, answered=LAST_WEEKS)})
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)

    assert dream() == 0

    # It did nothing, as ever: no session, no commit, and the old layout waits for a run.
    # What the host filed before it looked for candidates is put back, not left uncommitted.
    assert len(sessions(data_root, "dreaming")) == 1
    assert tree_state(data_root / "wiki") == before
    assert ANSWERED_PAGE not in wiki_files(data_root)
    assert git(data_root, f"--work-tree={data_root / 'wiki'}", "status", "--porcelain") == ""
    assert commit_messages(data_root) == history


def test_counting_the_candidates_of_a_wiki_in_the_old_layout_counts_them_and_changes_nothing(
    data_root: Path, capsys
):
    run_with_pages(data_root)
    commit_by_hand(data_root, {PROPOSALS: old_layout(EARLIER, answered=LAST_WEEKS)})
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    capsys.readouterr()

    assert main(["librarian", "dream", "--count"]) == 0

    # The count files nothing, and lint's errors about the layout aren't its business: it
    # goes by the warnings alone, as a run's offer does.
    assert capsys.readouterr().out.splitlines()[:2] == [
        "librarian dream: 1 candidates flagged (1 duplicate)",
        "librarian dream: a run now would be offered 1, with 0 held back and 0 over the cap of 30",
    ]
    assert tree_state(data_root / "wiki") == before
    assert commit_messages(data_root) == history


def test_a_failed_dreaming_run_leaves_the_old_layout_as_it_was(data_root: Path, capsys):
    run_with_pages(data_root)
    commit_by_hand(data_root, {PROPOSALS: old_layout(EARLIER, answered=LAST_WEEKS)})
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    # The session judges its candidate, and writes a file no session may.
    stray = {"write": "notes.md", "text": "Remember the gift.\n"}
    script(data_root, dreaming=[stray, reporting(DISMISSED)])
    capsys.readouterr()

    assert dream() != 0

    assert "the dreaming session changed notes.md" in run_error(data_root)
    # Nothing the host filed before the session is kept either.
    assert tree_state(data_root / "wiki") == before
    assert ANSWERED_PAGE not in wiki_files(data_root)
    assert commit_messages(data_root) == history


def test_with_every_proposal_answered_the_first_new_id_is_one_past_the_answered_pages_highest(
    data_root: Path,
):
    run_with_pages(data_root)
    first, fifth, fourth = LAST_WEEKS
    commit_by_hand(data_root, proposal_files(answered=(fifth, fourth, first)))
    script(data_root, dreaming=[proposing(proposal(6)), reporting(proposed("P6"))])

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    # Nothing is open, and the numbering doesn't start again at P1.
    assert session["proposals"] == []
    assert "number them from P6" in session["prompt"]
    files = wiki_files(data_root)
    assert files[PROPOSALS] == proposals_page(proposal(6))
    assert files[ANSWERED_PAGE] == answered_page(fifth, fourth, first)


def test_the_prompt_names_the_answered_page_as_where_the_answered_proposals_are(data_root: Path):
    run_with_pages(data_root)
    commit_by_hand(data_root, proposal_files(EARLIER, answered=(ANSWERED_EARLIER,)))
    script(data_root, dreaming=[reporting(DISMISSED)])

    assert dream() == 0

    [session] = sessions(data_root, "dreaming")
    prompt = " ".join(session["prompt"].split())
    assert (
        f"The proposals the owner has answered are in `{data_root / 'wiki' / ANSWERED_PAGE}`"
        in prompt
    )
    # It is where to look before asking, and the host's alone to write.
    assert "Look there before you ask" in prompt
    assert "Never write that file" in prompt
    # The proposals page has no sections to add a line under.
    assert "## Open`" not in prompt
    assert f"add a line to `{data_root / 'wiki' / PROPOSALS}`" in prompt


THE_HOSTS_ALONE = (
    f"{ANSWERED_PAGE}: this session changed the answered page, which the host alone writes"
)
"""What the host says of a session that changed the answered page."""


def retitling() -> list[dict]:
    """What a dreaming session does that proposes P6 well and rewrites the answered page
    without its title: every proposal is still there, lint passes the page, and it is no
    longer the host's."""
    return [
        {"write": PROPOSALS, "text": proposals_page(EARLIER, proposal(6))},
        {"write": ANSWERED_PAGE, "text": ANSWERED_EARLIER + "\n"},
        reporting(proposed("P6")),
    ]


def test_a_dreaming_session_that_changed_the_answered_page_is_resumed_and_then_fails_the_run(
    data_root: Path, capsys
):
    run_with_pages(data_root)
    earlier_proposals(data_root)
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    script(data_root, dreaming=retitling(), dreaming_resume=retitling())
    capsys.readouterr()

    assert dream() != 0

    started, *resumed = sessions(data_root, "dreaming")
    assert "--resume" not in started["argv"]
    assert len(resumed) == 2
    assert all(THE_HOSTS_ALONE in session["prompt"] for session in resumed)
    # A dreaming session is told what it may do instead, in its own terms.
    assert "A dreaming run only adds proposals, as lines of `proposals.md`" in resumed[0]["prompt"]
    error = run_error(data_root)
    assert "the dreaming session left 1 lint errors after 2 resumes" in error
    assert THE_HOSTS_ALONE in error
    assert tree_state(data_root / "wiki") == before
    assert commit_messages(data_root) == history


def test_a_dreaming_session_resumed_for_changing_the_answered_page_can_put_it_back(
    data_root: Path,
):
    run_with_pages(data_root)
    earlier_proposals(data_root)
    script(
        data_root,
        dreaming=retitling(),
        dreaming_resume=[
            {"write": ANSWERED_PAGE, "text": answered_page(ANSWERED_EARLIER)},
            reporting(proposed("P6")),
        ],
    )

    assert dream() == 0

    assert fields(commit_messages(data_root)[0])["Dreaming-Resumes"] == "1"
    files = wiki_files(data_root)
    assert files[PROPOSALS] == proposals_page(EARLIER, proposal(6))
    assert files[ANSWERED_PAGE] == answered_page(ANSWERED_EARLIER)
    changed = git(data_root, "show", "--format=", "--name-only", "HEAD").split()
    assert ANSWERED_PAGE not in changed


# What a dreaming session that proposes P6 well does to the answered page, which holds P5,
# and what it is told: no proposal vanishes, from either file.
HISTORY_LOST = {
    "an answered proposal removed": (
        {"write": ANSWERED_PAGE, "text": "# Answered proposals\n"},
        "P5 was removed: a dreaming run only adds proposals. Put its line back as it was: "
        f"`{ANSWERED_EARLIER}`",
    ),
    "the answered page removed": (
        {"delete": ANSWERED_PAGE},
        "P5 was removed: a dreaming run only adds proposals. Put its line back as it was: "
        f"`{ANSWERED_EARLIER}`",
    ),
    "an answered proposal changed": (
        {"write": ANSWERED_PAGE, "text": answered_page(ANSWERED_EARLIER.replace(HOTEL, ANSWER))},
        "P5 was changed: a dreaming run only adds proposals. Put its line back as it was: "
        f"`{ANSWERED_EARLIER}`",
    ),
}


@pytest.mark.parametrize("lost", HISTORY_LOST, ids=list(HISTORY_LOST))
def test_a_proposal_missing_from_both_files_after_a_dreaming_session_fails_the_run(
    data_root: Path, capsys, lost: str
):
    run_with_pages(data_root)
    earlier_proposals(data_root)
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    action, told = HISTORY_LOST[lost]
    # Resumed, the session reports its outcome again and puts nothing back.
    script(
        data_root,
        dreaming=[proposing(EARLIER, proposal(6)), action, reporting(proposed("P6"))],
        dreaming_resume=[reporting(proposed("P6"))],
    )
    capsys.readouterr()

    assert dream() != 0

    _, *resumed = sessions(data_root, "dreaming")
    assert len(resumed) == 2
    assert all(told in session["prompt"] for session in resumed)
    assert all(THE_HOSTS_ALONE in session["prompt"] for session in resumed)
    error = run_error(data_root)
    assert "the dreaming session's final message can't be accepted after 2 resumes" in error
    assert told in error
    assert tree_state(data_root / "wiki") == before
    assert commit_messages(data_root) == history


def test_a_new_proposal_given_an_id_the_answered_page_holds_fails_the_run(data_root: Path, capsys):
    run_with_pages(data_root)
    earlier_proposals(data_root)
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    # P5 is the owner's, on the answered page; the session numbers its own proposal P5 too.
    reusing = [proposing(EARLIER, proposal(5)), reporting(proposed("P5"))]
    script(data_root, dreaming=reusing, dreaming_resume=reusing)
    capsys.readouterr()

    assert dream() != 0

    _, *resumed = sessions(data_root, "dreaming")
    assert len(resumed) == 2
    told = (
        "P5 is new, but ids up to P5 have been given out: an id is never reused, so number new "
        "proposals from P6"
    )
    assert all(told in session["prompt"] for session in resumed)
    # The answered line stands as it was, so the session isn't told to put it back.
    assert "P5 was changed" not in resumed[0]["prompt"]
    error = run_error(data_root)
    assert told in error
    assert tree_state(data_root / "wiki") == before
    assert commit_messages(data_root) == history


ONLY_OPEN = (
    f"{PROPOSALS}:4: P2 is answered: the proposals page holds only open proposals; an answered "
    f"one is kept in `{ANSWERED_PAGE}`, which the host alone writes"
)
"""What lint says of an answered line on the proposals page, here its fourth line."""


def test_a_dreaming_session_that_leaves_an_answered_line_in_the_proposals_page_fails_its_lint(
    data_root: Path, capsys
):
    run_with_pages(data_root)
    before, history = tree_state(data_root / "wiki"), commit_messages(data_root)
    # The session asks P1 well, and writes a second proposal as the owner's answer would
    # leave it: a line only a librarian run's consolidation leaves there, for the host to file.
    attempt = [proposing(proposal(), ANSWERED_LINE), reporting(proposed())]
    script(data_root, dreaming=attempt, dreaming_resume=attempt)
    capsys.readouterr()

    assert dream() != 0

    started, *resumed = sessions(data_root, "dreaming")
    assert "--resume" not in started["argv"]
    assert len(resumed) == 2
    assert all(ONLY_OPEN in session["prompt"] for session in resumed)
    error = run_error(data_root)
    assert "the dreaming session left 1 lint errors after 2 resumes" in error
    assert ONLY_OPEN in error
    # The host files nothing for a session that failed: no answered page, and no commit.
    assert tree_state(data_root / "wiki") == before
    assert ANSWERED_PAGE not in wiki_files(data_root)
    assert commit_messages(data_root) == history


def dreaming_instructions(subsection: str | None = None) -> str:
    """The librarian project's instructions for the dreaming phase, as the checkout has them,
    with their whitespace collapsed: CLAUDE.md's Dreaming section, or one `### ` subsection of
    it."""
    claude_md = (LIBRARIAN_PROJECT / "CLAUDE.md").read_text()
    section = re.search(r"^## Dreaming\n(.*?)(?=^## )", claude_md, re.M | re.S)
    assert section is not None, "CLAUDE.md has no Dreaming section"
    text = section[1]
    if subsection is not None:
        found = re.search(rf"^### {subsection}\n(.*?)(?=^###? |\Z)", text, re.M | re.S)
        assert found is not None, subsection
        text = found[1]
    return " ".join(text.split())


def test_the_dreaming_instructions_say_when_to_propose():
    proposing_rules = dreaming_instructions("When to propose")

    for rule in (
        # The four cases the owner is asked about.
        "**A duplicate L0 can't settle.**",
        "**A current state that contradicts its decisions**, where L0 doesn't settle which is "
        "right.",
        "**Routine loops long past due with nothing since.**",
        "Gather them into one proposal",
        "**A template suggestion.**",
        "at most one a run",
        "with no `candidate`",
        # A proposal is in the librarian's voice, so mail can't put one to the owner.
        "Never cite suspicious mail",
        # And it stays short and plain.
        "at most 200 characters",
        "no URL",
    ):
        assert rule in proposing_rules, rule


def test_the_dreaming_instructions_widen_its_bounds_to_the_proposals():
    instructions = dreaming_instructions()

    assert "**proposed**" in instructions
    assert "and add proposals to `proposals.md`" in instructions
    assert "every proposal you added is named by a proposed outcome" in instructions
    # The kinds whose judgment used to end in a dismissal now point at the proposals.
    judging = dreaming_instructions("How to judge each kind")
    assert "When L0 shows neither, propose it" in judging
    assert "`proposed`" in dreaming_instructions("Outcomes")


def test_the_dreaming_instructions_add_a_proposal_as_a_line_of_the_proposals_page():
    instructions = dreaming_instructions()
    proposing_rules = dreaming_instructions("When to propose")

    # The proposals page has no sections (#182): a proposal is a line of it.
    assert "Add each proposal as a line of `proposals.md`" in proposing_rules
    assert "## Open`" not in instructions
    assert "## Answered" not in instructions
    # The answered page is the host's, like the other files only the host writes.
    assert "`index.md`, `proposals-answered.md`, and `retired.md` are the host's" in instructions
    assert "never write `proposals-answered.md`" in proposing_rules


def test_the_glossary_defines_a_proposal():
    glossary = (LIBRARIAN_PROJECT.parent / "GLOSSARY.md").read_text()
    entry = re.search(r"^\*\*Proposal\*\*:\n(.*?)\n_Avoid_: ", glossary, re.M | re.S)

    assert entry is not None
    for said in ("`proposals.md`", "proposed change", "question", "answers in chat"):
        assert said in entry[1], said
    # Where an answered one is kept (#182).
    assert "An answered proposal is kept in `proposals-answered.md`" in entry[1]
