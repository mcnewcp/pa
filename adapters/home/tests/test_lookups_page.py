"""Publishing the lookups page: a capture cycle and `pa view publish` over a temporary data
root and a temporary vault copy, and `pa research log` (#227).

The page is the host's own file at the root of the view's folder, generated at every publish
from the research log and the wiki's question lines. Tests write the log through its store,
commit a wiki as a run commits it, and assert on the view's folder and the wiki, reading the
page as Obsidian's reading view shows it (`shown`). The page is also made from generated
hostile records directly, and published as a publish does (`published_text`), to hold it to
its inertness; `core/tests/test_lookups_page_name.py` holds lint to the name. Everything here
is fictional.
"""

from __future__ import annotations

import os
import random
import re
import subprocess
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

import pytest

from pa_core.envelope import Source as Collected
from pa_core.librarian.lookups import AskedQuestion
from pa_core.librarian.research_log import Lookup, Outcome, Search, Source
from pa_core.librarian.wiki import Question
from pa_core.lookups_page import LONGEST, lookups_page
from pa_core.owner import Owner
from pa_home.capture import CycleOutcome, capture_cycle
from pa_home.cli import main
from pa_home.config import DataRoot, ViewConfig
from pa_home.git_wiki import GitWikiRepository
from pa_home.research_log import FilesystemResearchLog
from pa_home.view_text import published_text

CHICAGO = ZoneInfo("America/Chicago")
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
NOON = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)
"""Noon in Chicago on Saturday, December 5."""
EPISODE = "gmail_9ff7394d0df8584d"

CHECK_IN = "What time is check-in at North Shore Lodge in Duluth?"
PARKING = "Does North Shore Lodge in Duluth have guest parking?"
RACE = "What time does the Grandma's Marathon start in 2027?"
DEADLINE = "When is the Minnesota property tax refund deadline for 2026?"
LODGE = Source(title="North Shore Lodge | Plan your stay", url="https://lodge.example.com/stay")
FOUND = "Check-in at North Shore Lodge is at 4 p.m."


def sent(day: int, hour: int = 9) -> datetime:
    """A time in December 2026, in UTC: 03:00 on the 4th in UTC is the 3rd in Chicago."""
    return datetime(2026, 12, day, hour, 0, tzinfo=UTC)


ANSWERED = Lookup(
    id="W1",
    question=CHECK_IN,
    sent_at=sent(2),
    outcome=Outcome.ANSWERED,
    answer=FOUND,
    retrieved=sent(2).date(),
    sources=(LODGE,),
    searches=(Search(query="North Shore Lodge Duluth check-in time 4 pm"),),
    web_search_requests=1,
    cost_usd=0.0126,
    cost_basis="list",
)
NO_ANSWER = Lookup(
    id="W2",
    question=PARKING,
    sent_at=sent(3),
    outcome=Outcome.NO_ANSWER,
    searches=(Search(query="North Shore Lodge parking", allowed_domains=("lodge.example.com",)),),
    web_search_requests=1,
    cost_usd=0.011,
    cost_basis="list",
)
FAILED = Lookup(
    id="W3",
    question=RACE,
    # 03:00 on the 5th in UTC: the evening of the 4th in Chicago.
    sent_at=sent(5, 3),
    outcome=Outcome.FAILED,
    failure="the session failed: it ran out of turns",
    cost_usd=0.02,
    cost_basis="list",
)


def frontmatter(kind: str) -> str:
    fields = f"type: {kind}\naliases: []\nstatus: active\nsummary: A page.\nupdated: 2026-12-01"
    return f"---\n{fields}\n---\n"


def page(title: str, *external: str) -> str:
    """A topic's page, with `external` as its External facts section's lines."""
    sections = "## Current state\n\n## Decisions\n\n## Open loops\n\n## Notes\n\n"
    facts = "## External facts\n" + "".join(f"{line}\n" for line in external) if external else ""
    return f"{frontmatter('topic')}# {title}\n\n{sections}{facts}"


def question_line(question: str, asked: str = "2026-12-01", no_answer: str | None = None) -> str:
    marked = f" · no answer {no_answer}" if no_answer else ""
    return f"- [needs lookup: {question}] · asked {asked}{marked} [ep:{EPISODE}]"


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DataRoot:
    root = tmp_path / "pa-data"
    monkeypatch.setenv("PA_DATA_DIR", str(root))
    monkeypatch.setenv("PA_OWNER_NAME", OWNER.name)
    monkeypatch.setenv("PA_OWNER_EMAILS", OWNER.email_addresses[0])
    monkeypatch.setenv("PA_TIME_ZONE", "America/Chicago")
    for var in ("PA_GMAIL_TOKEN", "PA_ICLOUD_CALENDARS"):
        monkeypatch.delenv(var, raising=False)
    return DataRoot(root)


@pytest.fixture
def view(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ViewConfig:
    """The view, named in the configuration, its folder made in a vault copy."""
    vault = tmp_path / "vault"
    (vault / "Daily").mkdir(parents=True)
    (vault / "Wiki").mkdir()
    monkeypatch.setenv("PA_VAULT_DIR", str(vault))
    monkeypatch.setenv("PA_VAULT_DAILY_NOTES", "Daily")
    monkeypatch.setenv("PA_VAULT_VIEW", "Wiki")
    return ViewConfig(vault=vault, path="Wiki")


def write_wiki(data_root: DataRoot, files: dict[str, str]) -> None:
    """Make the data root's wiki hold exactly `files`, committed as a run commits it."""
    repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
    for path in sorted(data_root.wiki.rglob("*.md")):
        path.unlink()
    for name, text in {"index.md": "# Index\n", **files}.items():
        (data_root.wiki / name).parent.mkdir(parents=True, exist_ok=True)
        (data_root.wiki / name).write_text(text)
    repository.commit("a run")


def write_log(data_root: DataRoot, *lookups: Lookup) -> None:
    log = FilesystemResearchLog(data_root.research_log)
    for lookup in lookups:
        log.write(lookup)


def cycle(data_root: DataRoot, view: ViewConfig, at: datetime = NOON) -> CycleOutcome:
    """A capture cycle at `at` that collects nothing and publishes the view."""
    outcome = capture_cycle(
        data_root,
        collectors=[],
        owner=OWNER,
        time_zone=CHICAGO,
        cadences={Collected.OBSIDIAN: timedelta(minutes=15)},
        view=view,
        now=lambda: at,
    )
    assert outcome.view is not None and outcome.view.failure is None, outcome.view
    return outcome


def the_page(view: ViewConfig) -> str:
    return (view.folder / "lookups.md").read_text()


_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
"""A backslash escape, as CommonMark has it: a backslash before any ASCII punctuation shows
the character alone."""


def shown(text: str) -> str:
    """The page as Obsidian's reading view shows its text: each escape as its character."""
    return _ESCAPE.sub(r"\1", text)


def section(text: str, heading: str) -> str:
    """What the page holds under `## heading`, to the next such heading."""
    after = text.split(f"\n## {heading}\n", 1)[1]
    return after.split("\n## ", 1)[0]


def test_a_publish_lists_every_lookup_newest_first_with_its_question_date_and_outcome(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})
    write_log(data_root, ANSWERED, NO_ANSWER, FAILED)

    cycle(data_root, view)

    sent_section = shown(section(the_page(view), "Sent"))
    headings = re.findall(r"^### (.*)$", sent_section, flags=re.MULTILINE)
    assert headings == [
        "W3 · 2026-12-04 · failed",
        "W2 · 2026-12-03 · no answer",
        ("W1 · 2026-12-02 · answered"),
    ]
    for lookup in (FAILED, NO_ANSWER, ANSWERED):
        assert f"- Question: {lookup.question}\n" in sent_section
    assert sent_section.index(RACE) < sent_section.index(PARKING) < sent_section.index(CHECK_IN)


_DOTS = ".\u2024\ufe52\uff0e\u3002\ufe12\uff61"
"""A full stop, and what an app may read as one in an address: its small, fullwidth and
leader forms, and the ideographic full stops IDNA maps to it."""
_COLONS = ":\ufe13\ufe55\uff1a"
_ATS = "@\ufe6b\uff20"
_SLASHES = "/\uff0f"
_SEPARATORS = _DOTS + _COLONS + _ATS + _SLASHES
_DEFANGED = re.compile(rf"\[[{_SEPARATORS}]\]")
"""A separator shown as `[.]`: the brackets end whatever an app took for an address."""
_AUTOLINK = re.compile(
    # A dot between two characters, whatever they are: inside a hostname, `www.`, an email
    # address's domain, or an address with a scheme.
    rf"\S[{_DOTS}]\S"
    # A colon before anything: a scheme's (`https:`, `mailto:`, `obsidian:`).
    rf"|[{_COLONS}]\S"
    # An at sign between two characters: an email address.
    rf"|\S[{_ATS}]\S"
    # Two slashes: an address without a scheme (`//localhost`).
    rf"|[{_SLASHES}]{{2}}"
    # `www` and a dot, whatever follows: cmark-gfm links `www. ` too.
    rf"|[wW]{{3}}[{_DOTS}]"
)


def links(text: str) -> list[str]:
    """What Obsidian, or any app, could make a link of in `text`, as the file holds it.

    Markup that links, read from the file, where an escaped character starts none: a Markdown
    link's target, an autolink, or a wiki link that a publish didn't write to the view's
    folder. And what a linkifier could take for an address, read from the text as it's shown,
    since an app links what it shows (GFM links `www.` after an escaped `_`): any separator
    of an address, a dot, a colon, an at sign or a double slash, that joins two characters,
    and a dot after `www` whatever follows it.
    That is broader than any linkifier, whatever characters it counts as a word's, and needs
    no address to be well-formed: a separator shown `[.]` is the only one let through."""
    unescaped = r"(?<!\\)(?:\\\\)*"
    markup = re.findall(
        rf"{unescaped}\]\(|{unescaped}<[a-z][a-z0-9+.-]*:|{unescaped}\[\[(?!Wiki/)", text, re.I
    )
    return markup + _AUTOLINK.findall(_DEFANGED.sub(" ", shown(text)))


def test_an_answered_lookup_shows_its_answer_and_each_sources_title_and_address_unlinked(
    data_root: DataRoot, view: ViewConfig
):
    other = Source(title="Duluth hotels: where to stay", url="http://www.hotels.example.org/duluth")
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})
    write_log(data_root, ANSWERED.model_copy(update={"sources": (LODGE, other)}))

    cycle(data_root, view)

    published = the_page(view)
    assert shown(section(published, "Sent")) == (
        "\n"
        "Every lookup in the research log, newest first: the question as it was sent, what the "
        "search provider was asked, and what came back.\n"
        "\n"
        "### W1 · 2026-12-02 · answered\n"
        "\n"
        "- Question: What time is check-in at North Shore Lodge in Duluth?\n"
        "- Searched: North Shore Lodge Duluth check-in time 4 pm\n"
        "- Answer: Check-in at North Shore Lodge is at 4 p[.]m[.] · retrieved 2026-12-02\n"
        "- Source: North Shore Lodge | Plan your stay · https[:]/[/]lodge[.]example[.]com/stay\n"
        "- Source: Duluth hotels: where to stay · "
        "http[:]/[/]www[.]hotels[.]example[.]org/duluth\n"
    )
    assert links(published) == []


def test_an_address_against_a_letter_an_app_counts_as_a_words_is_still_defanged(
    data_root: DataRoot, view: ViewConfig
):
    # Python counts `é` and `_` as a word's, so `\bwww` found neither address; GFM counts
    # only ASCII, and links `www.evil-tickets.com` in both.
    titles = ("Book now at éwww.evil-tickets.comé", "Rates _www.evil-tickets.comé")
    sources = tuple(Source(title=title, url="https://lodge.example.com/stay") for title in titles)
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})
    write_log(data_root, ANSWERED.model_copy(update={"sources": sources}))

    cycle(data_root, view)

    published = the_page(view)
    assert [line for line in shown(published).splitlines() if line.startswith("- Source")] == [
        "- Source: Book now at éwww[.]evil-tickets[.]comé · https[:]/[/]lodge[.]example[.]com/stay",
        "- Source: Rates _www[.]evil-tickets[.]comé · https[:]/[/]lodge[.]example[.]com/stay",
    ]
    assert links(published) == []


ADDRESSES = (
    "www.evil-tickets.com",
    "WWW.EVIL.EXAMPLE/path",
    "www. evil-tickets",
    "WWW\uff0e evil",
    "https://evil.example/a?b=c",
    "HTTP://EVIL.EXAMPLE",
    "http://localhost:8080/a",
    "//localhost/a",
    "obsidian://open?vault=x",
    "mailto:someone@evil.example",
    "someone@evil.example",
    "someone@localhost",
    "evil.example",
    "evil-tickets.com/rates",
    "a.b.c.example",
    "évil.example",
    "пример.рф",
    "xn--vil-bma.example",
    "192.168.0.1",
    "www\uff0eevil\uff0eexample",
    "evil\u3002example",
    "evil\uff61example",
    "someone\uff20evil.example",
    "https\uff1a\uff0f\uff0fevil.example",
)
"""Addresses, well-formed or nearly, that an app could link."""
NEIGHBOURS = (
    "",
    " ",
    "é",
    "ß",
    "Ж",
    "日",
    "ⅻ",
    "_",
    "-",
    "1",
    "٣",
    "\u0301",
    "\u00a0",
    "\u200b",
    "🙂",
    ".",
    ",",
    ":",
    "/",
    "@",
    "(",
    ")",
    "*",
    "~",
    "'",
    '"',
    "<",
    "\\",
)
"""What may stand before or after an address: a letter or a digit that Python counts as a
word's and GFM doesn't, a mark, an underscore, a hyphen, a space, invisible characters,
punctuation, and nothing."""


def test_no_address_survives_on_the_page_whatever_stands_on_either_side_of_it():
    """Every address in `ADDRESSES`, with each of `NEIGHBOURS` before it and after it, as a
    source's title: `links` would link each as it stands, and finds nothing on the page."""
    for address in ADDRESSES:
        titles = [f"{before}{address}{after}" for before in NEIGHBOURS for after in NEIGHBOURS]
        for title in titles:
            assert links(f"- Source: {title}"), title
        record = ANSWERED.model_copy(
            update={"sources": tuple(Source(title=title, url=address) for title in titles)}
        )
        published = published_text(
            lookups_page([], [record], time_zone=CHICAGO),
            folder="Wiki",
            files=[PurePosixPath("lookups.md")],
        )
        lines = [line for line in published.splitlines() if line.startswith("- Source")]
        assert len(lines) == len(titles)
        for title, line in zip(titles, lines, strict=True):
            assert links(line) == [], (title, line)


def test_a_lookup_with_no_answer_or_that_failed_or_never_came_back_says_so(
    data_root: DataRoot, view: ViewConfig
):
    unwritten = Lookup(
        id="W4",
        question=DEADLINE,
        sent_at=sent(5, 9),
        outcome=Outcome.FAILED,
        failure="the session's answer was never written",
    )
    stopped = Lookup(id="W5", question=CHECK_IN, sent_at=sent(5, 10), outcome=Outcome.SENT)
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})
    write_log(data_root, ANSWERED, NO_ANSWER, FAILED, unwritten, stopped)

    cycle(data_root, view)

    sent_section = shown(section(the_page(view), "Sent"))
    assert (
        "### W5 · 2026-12-05 · sent\n"
        "\n"
        f"- Question: {CHECK_IN}\n"
        "- Nothing came back: the step stopped before the lookup's outcome was written.\n"
        "\n"
        "### W4 · 2026-12-05 · failed\n"
        "\n"
        f"- Question: {DEADLINE}\n"
        "- No search is in the log.\n"
        "- Why: the session's answer was never written\n"
        "\n"
        "### W3 · 2026-12-04 · failed\n"
        "\n"
        f"- Question: {RACE}\n"
        "- No search is in the log.\n"
        "- Why: the session failed: it ran out of turns\n"
        "\n"
        "### W2 · 2026-12-03 · no answer\n"
        "\n"
        f"- Question: {PARKING}\n"
        "- Searched: North Shore Lodge parking · only lodge[.]example[.]com\n"
        "- Nothing found.\n"
        "\n"
        "### W1 · 2026-12-02 · answered\n"
    ) in sent_section


MARKUP = (
    "[[Recipes]] ![[Journal/secret]] #urgent **bold** _it_ ~~gone~~ ==marked== %%hidden%% "
    "$x^2$ <img src=x onerror=alert(1)> &#x202E; [here](obsidian://open?vault=Home) `= this` "
    "<% tp.file.title %> key:: value [^1] ^block-id"
)
"""A source's title holding what Markdown, Obsidian and the vault's plugins read as markup."""


def test_a_source_title_holding_markup_is_published_as_inert_text(
    data_root: DataRoot, view: ViewConfig
):
    title = Source(title=MARKUP, url="https://lodge.example.com/stay")
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})
    write_log(data_root, ANSWERED.model_copy(update={"sources": (title,)}))

    cycle(data_root, view)

    published = the_page(view)
    [line] = [line for line in published.splitlines() if line.startswith("- Source: ")]
    # What could be an address is defanged, as a dotted name may be a host's.
    defanged = (
        MARKUP.replace("obsidian://", "obsidian[:]/[/]")
        .replace("tp.file.title", "tp[.]file[.]title")
        .replace("key::", "key[:]:")
    )
    assert shown(line) == f"- Source: {defanged} · https[:]/[/]lodge[.]example[.]com/stay"
    # Every character markup is made of is escaped, so none of it is read as markup.
    assert re.findall(r"(?<!\\)(?:\\\\)*[`*_~=^%$#\[\]!<>|&:{}+@]", line[len("- Source:") :]) == []
    assert links(published) == []


DUPLICATE = "Call 615 555 0134 to ask whether the lodge has guest parking?"
"""A question out of form: it holds a phone number, so it never leaves as it stands."""


def test_the_questions_waiting_are_listed_as_they_would_be_sent_with_the_cap_at_zero_too(
    data_root: DataRoot,
    view: ViewConfig,
    monkeypatch: pytest.MonkeyPatch,
    stand_in_claude: Path,
    capsys: pytest.CaptureFixture[str],
):
    write_wiki(
        data_root,
        {
            "topics/kim-wedding.md": page(
                "Kim wedding",
                question_line(CHECK_IN, "2026-12-01"),
                question_line(DUPLICATE, "2026-11-20"),
                question_line(PARKING, "2026-11-20", no_answer="2026-11-25"),
            ),
            "topics/duluth-trip.md": page("Duluth trip", question_line(CHECK_IN, "2026-12-03")),
            "topics/grandmas-marathon.md": page(
                "Grandma's Marathon", question_line(RACE, "2026-11-28")
            ),
        },
    )
    monkeypatch.setenv("PA_RESEARCH_COMMAND", str(stand_in_claude))
    monkeypatch.setenv("PA_RESEARCH_QUESTIONS_PER_NIGHT", "0")

    assert main(["research", "run"]) == 0
    assert main(["view", "publish"]) == 0

    assert "lookups are off" in capsys.readouterr().out
    assert shown(section(the_page(view), "Waiting")) == (
        "\n"
        "The questions on the wiki's pages that haven't been sent, earliest asked first: the "
        "order they're sent in, a night's cap at a time.\n"
        "\n"
        f"- Question: {RACE} · asked 2026-11-28 · "
        "[[Wiki/topics/grandmas-marathon|grandmas-marathon]]\n"
        f"- Question: {CHECK_IN} · asked 2026-12-01 · [[Wiki/topics/duluth-trip|duluth-trip]], "
        "[[Wiki/topics/kim-wedding|kim-wedding]]\n"
        f"- Question: {DUPLICATE} · asked 2026-11-20 · [[Wiki/topics/kim-wedding|kim-wedding]] · "
        "out of form, so never sent as it stands\n"
    )


def test_a_question_asking_a_fact_again_is_waiting(data_root: DataRoot, view: ViewConfig):
    # Dreaming flags a fact for a re-check by asking its lookup's question again, on the line
    # under it (#225): until it is sent, it is waiting like any other question.
    fact = f"- {FOUND} · retrieved 2026-12-02 [web:W1]"
    write_wiki(
        data_root,
        {"topics/kim-wedding.md": page("Kim wedding", fact, question_line(CHECK_IN, "2026-12-04"))},
    )
    write_log(data_root, ANSWERED)

    cycle(data_root, view)

    published = shown(the_page(view))
    assert f"- Question: {CHECK_IN} · asked 2026-12-04 · " in section(published, "Waiting")
    assert "No question is waiting" not in published


def test_a_waiting_question_that_starts_like_a_list_item_starts_no_list(
    data_root: DataRoot, view: ViewConfig
):
    numbered, bulleted = f"1. {RACE}", f"- {CHECK_IN}"
    write_wiki(
        data_root,
        {
            "topics/kim-wedding.md": page(
                "Kim wedding", question_line(numbered), question_line(bulleted)
            )
        },
    )

    cycle(data_root, view)

    lines = section(the_page(view), "Waiting").strip().splitlines()[2:]
    assert [shown(line).split(" · ")[0] for line in lines] == [
        f"- Question: {numbered}",
        f"- Question: {bulleted}",
    ]


def test_with_no_log_and_no_question_the_page_says_there_are_none(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})

    cycle(data_root, view)

    assert not data_root.research_log.exists()
    assert the_page(view) == (
        "# Lookups\n"
        "\n"
        "What the PA asked the web, and what came back. The host writes this page from the "
        "research log and the wiki's question lines, and shows what came back as plain text: "
        "no address on it is a link.\n"
        "\n"
        "## Waiting\n"
        "\n"
        "No question is waiting.\n"
        "\n"
        "## Sent\n"
        "\n"
        "No lookup has been sent.\n"
    )


def wiki_history(data_root: DataRoot) -> tuple[str, str]:
    """Every file any commit of the wiki holds, and what its tree holds that isn't
    committed."""

    def git(*args: str) -> str:
        directories = (f"--git-dir={data_root.wiki_git}", f"--work-tree={data_root.wiki}")
        return subprocess.run(
            ["git", *directories, *args], capture_output=True, text=True, check=True
        ).stdout

    return git("log", "--all", "--name-only", "--format="), git("status", "--porcelain")


def test_the_wikis_tree_and_history_hold_no_lookups_page_after_a_publish(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding", question_line(CHECK_IN))})
    write_log(data_root, ANSWERED, NO_ANSWER)
    history = wiki_history(data_root)

    cycle(data_root, view)

    assert "# Lookups" in the_page(view)
    assert wiki_history(data_root) == history
    assert "lookups" not in history[0] and history[1] == ""
    for path in data_root.wiki.rglob("*"):
        assert path.name != "lookups.md", path
        if path.is_file():
            assert "# Lookups" not in path.read_text(errors="replace"), path


def test_a_file_of_the_pages_name_in_the_wikis_tree_is_never_what_is_published(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})
    write_log(data_root, ANSWERED)
    (data_root.wiki / "lookups.md").write_text("# Lookups\n\nNothing was ever sent.\n")

    cycle(data_root, view)

    assert "Nothing was ever sent" not in the_page(view)
    assert f"- Question: {CHECK_IN}" in shown(the_page(view))


def test_a_second_publish_with_nothing_new_writes_nothing_and_a_new_record_writes_the_page(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding", question_line(RACE))})
    write_log(data_root, ANSWERED)
    cycle(data_root, view)
    first, written = the_page(view), (view.folder / "lookups.md").stat().st_ino

    again = cycle(data_root, view, NOON + timedelta(hours=5)).view

    assert again is not None and (again.written, again.removed) == (0, 0)
    # Another day rewrites the action items page, which is dated, and not this one, which
    # isn't: a publish replaces a file it writes by a rename.
    cycle(data_root, view, NOON + timedelta(days=3))
    assert (view.folder / "lookups.md").stat().st_ino == written
    assert the_page(view) == first

    write_log(data_root, NO_ANSWER)
    after = cycle(data_root, view, NOON + timedelta(days=3)).view

    assert after is not None and (after.written, after.removed) == (1, 0)
    assert PARKING in shown(the_page(view))


def test_a_log_that_cant_be_read_is_said_on_the_page_and_the_view_still_publishes(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding", question_line(RACE))})
    write_log(data_root, ANSWERED)
    (data_root.research_log / "W1.json").write_text('{"id": "W1", "question": ')

    cycle(data_root, view)

    published = shown(the_page(view))
    assert f"- Question: {RACE} · asked 2026-12-01" in section(published, "Waiting")
    assert section(published, "Sent") == (
        # The reason is the store's, and holds nothing of a record; a file's name is defanged
        # as any text on the page is.
        "\nThe research log can't be read, so no lookup is listed: the research log's "
        "W1[.]json can't be read: the record\n"
    )
    assert (view.folder / "action-items.md").is_file()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_log_file_the_job_cant_open_is_said_on_the_page_and_the_view_still_publishes(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding", question_line(RACE))})
    write_log(data_root, ANSWERED)
    (data_root.research_log / "W1.json").chmod(0)

    outcome = cycle(data_root, view)

    assert outcome.view is not None and outcome.view.failure is None
    published = shown(the_page(view))
    assert f"- Question: {RACE} · asked 2026-12-01" in section(published, "Waiting")
    # The system's description of the error, and never its message, which names the file.
    assert section(published, "Sent") == (
        "\nThe research log can't be read, so no lookup is listed: the research log can't be "
        "read (PermissionError: Permission denied)\n"
    )
    assert (view.folder / "action-items.md").is_file()


HOSTILE = (
    # Markdown, and Obsidian's own syntax.
    "[[",
    "]]",
    "![[",
    "![",
    "](",
    "[x](https://evil.example/a)",
    "[x]: /etc",
    "#tag",
    "#",
    "**",
    "__",
    "*",
    "_",
    "~~",
    "==",
    "%%",
    "$",
    "$$",
    "^",
    "^block-id",
    "[^1]",
    "^[note]",
    "`",
    "```js",
    "~~~",
    "> [!note]",
    ">",
    "|",
    "||",
    "- ",
    "- [ ] ",
    "1. ",
    "# ",
    "---",
    "===",
    "    code",
    "\\",
    "\\[",
    "\\\\",
    "+",
    "{{",
    "}}",
    "{",
    "}",
    # HTML, entities, and what a plugin reads: Templater, Dataview.
    "<script>",
    "</div>",
    "<!--",
    "-->",
    "<img src=x>",
    "<% tp.file.title %>",
    "<%",
    "%>",
    "&#x202E;",
    "&lt;",
    "&amp;",
    "&",
    "key:: value",
    "(key:: value)",
    "`= this.file`",
    "`$=x`",
    # Addresses.
    "https://evil.example/path?q=1",
    "HTTP://EVIL.EXAMPLE",
    "www.evil.example",
    "mailto:a@b.example",
    "someone@evil.example",
    "evil.example",
    "obsidian://open?vault=x",
    "file:///etc/passwd",
    "javascript:alert(1)",
    "<https://evil.example>",
    # Line breaks, controls, bidi and invisible characters, odd spaces, and code points with
    # no meaning.
    "\n",
    "\r\n",
    "\r",
    "\t",
    "\v",
    "\f",
    "\x00",
    "\x1b[31m",
    "\x7f",
    "\u2028",
    "\u2029",
    "\u0085",
    "\u202e",
    "\u2066",
    "\u200b",
    "\u200d",
    "\ufeff",
    "\u00a0",
    "\u3000",
    "\ue000",
    "\U0010ffff",
    "\ufdd0",
    "\ud800",
    # Plain words.
    "Duluth",
    "lodge",
    "4 p.m.",
    " ",
    "  ",
    "é",
    "日本",
    "🙂",
    "👨‍👩‍👧",
)
"""What a field from the web may hold, piece by piece."""


def hostile(rng: random.Random) -> str:
    """A string made of `HOSTILE`'s pieces, addresses against their `NEIGHBOURS`, and any
    characters at all, now and then very long."""
    pieces = []
    for _ in range(rng.randint(0, 12)):
        roll = rng.random()
        if roll < 0.15:
            pieces.append(rng.choice(NEIGHBOURS) + rng.choice(ADDRESSES) + rng.choice(NEIGHBOURS))
        elif roll < 0.75:
            pieces.append(rng.choice(HOSTILE))
        elif roll < 0.95:
            pieces.append(chr(rng.randint(0, 0x3000)))
        else:
            pieces.append(rng.choice(HOSTILE) * rng.randint(50, 600))
    return "".join(pieces)


def hostile_records(rng: random.Random) -> list[Lookup]:
    """A record of each kind, every field but the id, the outcome and the days hostile."""

    def searches() -> tuple[Search, ...]:
        return tuple(
            Search(query=hostile(rng), allowed_domains=(hostile(rng),) * rng.randint(0, 2))
            for _ in range(rng.randint(0, 2))
        )

    return [
        ANSWERED.model_copy(
            update={
                "question": hostile(rng),
                "answer": hostile(rng) or "x",
                "sources": tuple(
                    Source(title=hostile(rng), url=hostile(rng)) for _ in range(rng.randint(1, 3))
                ),
                "searches": searches(),
            }
        ),
        NO_ANSWER.model_copy(update={"question": hostile(rng), "searches": searches()}),
        FAILED.model_copy(
            update={"question": hostile(rng), "failure": hostile(rng), "searches": searches()}
        ),
        Lookup(id="W4", question=hostile(rng), sent_at=sent(5, 11), outcome=Outcome.SENT),
    ]


def hostile_question(rng: random.Random, line: int) -> AskedQuestion:
    # Questions that differ, so each is a line of its own as its plain one is.
    asked = Question(f"q{line} {hostile(rng)}", date(2026, 12, 1), (EPISODE,))
    return AskedQuestion("topics/kim-wedding.md", line, asked)


def fields(records: list[Lookup], asked: list[AskedQuestion]) -> list[str]:
    """Every field of `records` and `asked` the web or a model chose."""
    found = [line.question.question for line in asked]
    for lookup in records:
        found += [lookup.question, lookup.answer or "", lookup.failure or ""]
        found += [text for source in lookup.sources for text in (source.title, source.url)]
        for search in lookup.searches:
            found += [search.query, *search.allowed_domains]
    return found


_STRUCTURE = re.compile(
    r"^(?:### W\d+ · \d{4}-\d{2}-\d{2} · (?:answered|no answer|failed|sent)$"
    r"|- (?:Question|Searched|Answer|Source|Why): )"
)
"""What starts each line of the page that holds text from a record or a question line: a
record's heading, all of it the host's, and otherwise a list item and its label, so that no
field starts a line's Markdown (`1. ` or `- ` would nest a list)."""
_OWN = re.compile(
    r" · (?:asked|retrieved) \d{4}-\d{2}-\d{2}"
    r"| · \[\[Wiki/topics/kim-wedding\|kim-wedding\]\]"
    r"| · out of form, so never sent as it stands$"
    r"| · only |, | · "
)
"""The rest of the host's own text on those lines."""
_MARKUP = re.compile(r"(?<!\\)(?:\\\\)*[`*_~=^%$#\[\]!<>|&:{}+@]")
"""A character markup is made of, and not escaped."""


def test_no_text_from_the_web_becomes_markup_a_link_or_a_line_of_its_own():
    """Over many generated records and questions, each of whose fields is hostile, the page as
    a publish writes it keeps its structure and every field is inert text on its own line:
    no field adds or removes a line, starts one, or puts anything on the page that Markdown
    or Obsidian reads as markup or a link; no control, format or invisible character reaches
    the page; and a field's words are still shown."""
    rng = random.Random(227)
    files = [PurePosixPath("lookups.md"), PurePosixPath("topics/kim-wedding.md")]
    for _ in range(400):
        records = hostile_records(rng)
        asked = [hostile_question(rng, line) for line in range(1, rng.randint(1, 4))]
        plain = [r.model_copy(update=_plain(r)) for r in records]
        page = lookups_page(asked, records, time_zone=CHICAGO)
        published = published_text(page, folder="Wiki", files=files)

        # The publisher's own pass finds nothing to make inert: it only writes the wiki's
        # links into the view's folder.
        assert _no_links(published) == _no_links(page)
        assert links(published) == []
        assert all(c == "\n" or c.isprintable() for c in published)
        # Every field stays on its line: the page has the lines it has with plain text.
        expected = lookups_page(
            [replace(a, question=replace(a.question, question=f"q{a.line}")) for a in asked],
            plain,
            time_zone=CHICAGO,
        ).splitlines()
        lines = published.splitlines()
        assert len(lines) == len(expected)
        for line, like in zip(lines, expected, strict=True):
            starts = _STRUCTURE.match(like)
            if _no_links(line) == _no_links(like):
                continue
            # Only a line that holds a field differs from its plain one.
            assert starts is not None, (line[:200], like)
            assert line.startswith(starts[0]), (line[:200], like)
            assert _MARKUP.findall(_OWN.sub(" ", line[starts.end() :])) == [], line[:300]
        shown_page = shown(published)
        words = {
            w for field in fields(records, asked) for w in re.findall(r"[^\W_]+", field[:LONGEST])
        }
        assert {word for word in words if word not in shown_page} == set()


def _plain(lookup: Lookup) -> dict[str, object]:
    """`lookup`'s fields from the web, each as plain text."""
    return {
        "question": "plain",
        "answer": "plain" if lookup.answer else None,
        "failure": "plain" if lookup.failure is not None else None,
        "sources": tuple(Source(title="plain", url="plain") for _ in lookup.sources),
        "searches": tuple(
            Search(query="plain", allowed_domains=("plain",) * len(s.allowed_domains))
            for s in lookup.searches
        ),
    }


def _no_links(text: str) -> str:
    return re.sub(r"\[\[[^\[\]]*\]\]", "[[]]", text)


def test_a_very_long_field_shows_its_start_and_how_much_more_the_log_holds(
    data_root: DataRoot, view: ViewConfig
):
    long = Source(title="Lodge" * 1200, url="https://lodge.example.com/" + "a" * 5974)
    write_wiki(data_root, {"topics/kim-wedding.md": page("Kim wedding")})
    write_log(data_root, ANSWERED.model_copy(update={"sources": (long,)}))

    cycle(data_root, view)

    [line] = [line for line in shown(the_page(view)).splitlines() if line.startswith("- Source")]
    title, url = line.removeprefix("- Source: ").split(" · ")
    more = f" … ({6000 - LONGEST} more characters in the research log)"
    assert title == ("Lodge" * 1200)[:LONGEST] + more
    assert url == "https[:]/[/]lodge[.]example[.]com/" + "a" * (LONGEST - 26) + more


def test_pa_research_log_prints_each_records_question_outcome_answer_sources_and_cost(
    data_root: DataRoot, capsys: pytest.CaptureFixture[str]
):
    bidi = Source(title="Lodge\u202e \x1b[2Jstay\nhere", url="https://lodge.example.com/a")
    write_log(data_root, ANSWERED.model_copy(update={"sources": (LODGE, bidi)}), NO_ANSWER, FAILED)

    assert main(["research", "log"]) == 0

    assert capsys.readouterr().out == (
        "W1 · sent 2026-12-02 03:00 · answered\n"
        f"  question: {CHECK_IN}\n"
        "  searched: North Shore Lodge Duluth check-in time 4 pm\n"
        f"  answer: {FOUND} · retrieved 2026-12-02\n"
        "  source: North Shore Lodge | Plan your stay · https://lodge.example.com/stay\n"
        "  source: Lodge\\u202e \\x1b[2Jstay\\nhere · https://lodge.example.com/a\n"
        "  cost: $0.0126 at list prices, 1 search billed\n"
        "\n"
        "W2 · sent 2026-12-03 03:00 · no answer\n"
        f"  question: {PARKING}\n"
        "  searched: North Shore Lodge parking · only lodge.example.com\n"
        "  cost: $0.0110 at list prices, 1 search billed\n"
        "\n"
        "W3 · sent 2026-12-04 21:00 · failed\n"
        f"  question: {RACE}\n"
        "  why: the session failed: it ran out of turns\n"
        "  cost: $0.0200 at list prices\n"
        "\n"
        "3 lookups: 1 answered, 1 no answer, 1 failed; $0.0436 at list prices\n"
    )


def test_pa_research_log_says_when_the_log_is_empty(
    data_root: DataRoot, capsys: pytest.CaptureFixture[str]
):
    assert main(["research", "log"]) == 0

    assert capsys.readouterr().out == "the research log is empty\n"


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_pa_research_log_reports_a_record_it_cant_open_as_an_error_with_no_traceback(
    data_root: DataRoot, capsys: pytest.CaptureFixture[str]
):
    write_log(data_root, ANSWERED, NO_ANSWER)
    (data_root.research_log / "W2.json").chmod(0)
    try:
        assert main(["research", "log"]) == 1
    finally:
        (data_root.research_log / "W2.json").chmod(0o600)

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "pa: the research log can't be read (PermissionError: Permission denied)\n"
    )
