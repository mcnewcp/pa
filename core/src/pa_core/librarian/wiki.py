"""The wiki model: the wiki's layout, slugs, citations, and line formats (spec #56).

The wiki is `index.md`, four folders of Markdown, `days/` (day logs, `YYYY-MM-DD.md`) and
`people/`, `orgs/` and `topics/` (pages, `<slug>.md`), and the root files: `proposals.md`, what
the librarian asks the owner, `proposals-answered.md`, what the owner has answered (spec #182),
`retired.md`, the slugs whose pages dreaming cleared (spec #140), and `own-tasks.md`, the
owner's own tasks that belong to no topic (spec #183). Nothing else may exist in it.

A page has its type's sections, and may have one more, last: External facts, which holds its
lookups, each a question line waiting to be sent to the web or a fact line the host wrote from
what came back (spec #184).
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TREE = "wiki"
"""The wiki's working tree, by this name in a data root and in a replay's target directory."""
GIT_DIR = "wiki.git"
"""The wiki's git directory, beside its tree and never inside it."""

INDEX = "index.md"
"""The generated index, at the wiki's top level."""
PROPOSALS = "proposals.md"
"""The proposals page: what the librarian asks the owner, and the owner hasn't answered yet."""
ANSWERED_PROPOSALS = "proposals-answered.md"
"""The answered page: every proposal the owner has answered, newest answer first. The host
writes it (`file_proposals`); no session does."""
RETIRED = "retired.md"
"""The retired slugs: each slug whose page dreaming cleared, with the day it was retired. The
host writes it; no session does."""
OWN_TASKS = "own-tasks.md"
"""The own-tasks file: the loops the owner owes themselves that belong to no topic's page.
Sessions write it, and the host drops a closed line from it once it has been closed long enough
(`drop_closed_own_tasks`)."""
PROPOSALS_FILES = (PROPOSALS, ANSWERED_PROPOSALS)
"""The two proposals files: a proposal is in one of them, open or answered."""
ROOT_FILES = (*PROPOSALS_FILES, RETIRED, OWN_TASKS)
"""The files at the wiki's top level beside the index, each with a line format of its own."""
DAYS = "days"
"""The folder of day logs."""
ACTION_ITEMS = "action-items.md"
"""The action items page: a file of the wiki view, which the host generates at the root of the
view's folder (`pa_core.action_items`), and never a file of the wiki. No page takes its name."""
LOOKUPS = "lookups.md"
"""The lookups page: a file of the wiki view, which the host generates at the root of the
view's folder from the research log and the wiki's question lines (`pa_core.lookups_page`),
and never a file of the wiki. No page takes its name."""

CURRENT_STATE, DECISIONS, OPEN_LOOPS, NOTES = "Current state", "Decisions", "Open loops", "Notes"
"""The sections a page's type gives it (`## <name>`). Current state and Notes are free-form."""
EXTERNAL_FACTS = "External facts"
"""The section any page may have last, after its type's, while it holds a line: the page's
lookups, each a question line or a fact line (spec #184). No page has to have it."""
FIELDS = ("type", "aliases", "status", "summary", "updated")
"""The frontmatter every page has."""
ACTIVE = "active"
"""The `status` of a page that's live, whatever its type."""


@dataclass(frozen=True)
class PageType:
    """A type of page, as the wiki schema gives it."""

    folder: str
    """The folder its pages are in."""
    type: str
    """Its name, which its pages' `type` must be."""
    heading: str
    """The heading its pages are listed under in `index.md`."""
    sections: tuple[str, ...]
    """Its sections, in order."""
    statuses: tuple[str, ...]
    """Its allowed `status` values."""
    list_field: str | None = None
    """The list of identifiers it adds to its frontmatter, if any: a person's email addresses,
    an organization's mail domains."""
    identifier: str | None = None
    """What one of those identifiers is, with its article: "an address", "a domain"."""

    @property
    def fields(self) -> tuple[str, ...]:
        """Its frontmatter: every page's, then its list of identifiers."""
        return (*FIELDS, *((self.list_field,) if self.list_field else ()))


PERSON = PageType(
    folder="people",
    type="person",
    heading="People",
    sections=(CURRENT_STATE, OPEN_LOOPS, NOTES),
    statuses=("active", "inactive"),
    list_field="emails",
    identifier="an address",
)
ORGANIZATION = PageType(
    folder="orgs",
    type="organization",
    heading="Organizations",
    sections=(CURRENT_STATE, OPEN_LOOPS, NOTES),
    statuses=("active", "inactive"),
    list_field="domains",
    identifier="a domain",
)
TOPIC = PageType(
    folder="topics",
    type="topic",
    heading="Topics",
    sections=(CURRENT_STATE, DECISIONS, OPEN_LOOPS, NOTES),
    statuses=("active", "settled", "dormant"),
)
PAGE_TYPES = {page_type.folder: page_type for page_type in (PERSON, ORGANIZATION, TOPIC)}
"""Each page folder's page type, in the order `index.md` lists them."""
PAGE_FOLDERS = tuple(PAGE_TYPES)
"""The folders of pages."""
FOLDERS = (DAYS, *PAGE_FOLDERS)

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
"""Lowercase ASCII words joined by hyphens: a page's name, and how it's linked."""
OWNER = "me"
"""How the wiki writes the owner, who is never linked and never gets a page."""
DAY_LOG_NAME = re.compile(r"\d{4}-\d{2}-\d{2}\.md")
PAGE_NAME = re.compile(rf"{SLUG.pattern}\.md")


def is_page_name(name: str) -> bool:
    """Whether `name` is a page's file name, `<slug>.md`; never a `CLAUDE.md`, in any case."""
    return PAGE_NAME.fullmatch(name) is not None and name.lower() != "claude.md"


def day_of(name: str) -> date | None:
    """The day a day log's file name, `YYYY-MM-DD.md`, is for; None if it names no real day."""
    if not DAY_LOG_NAME.fullmatch(name):
        return None
    try:
        return date.fromisoformat(name.removesuffix(".md"))
    except ValueError:
        return None


def folder_files(tree: Path, folder: str) -> list[Path]:
    """The regular files directly in `folder` of the wiki at `tree`, by name, never following a
    symbolic link; none when the folder isn't a directory. Lint reports anything else."""
    directory = tree / folder
    if not directory.is_dir() or directory.is_symlink():
        return []
    return [
        entry for entry in sorted(directory.iterdir()) if entry.is_file() and not entry.is_symlink()
    ]


# Deliberately stricter than evals' citations.py, which forgives spaces in what an answer cites;
# lint holds the wiki to the exact form.
CITATION = re.compile(r"\[ep:([A-Za-z0-9_-]+)\]")
"""A citation of one episode, `[ep:<episode_id>]`: plain text, never a wikilink."""
_SHOWN = r"[^\[\]|\n]+"
LINK = re.compile(rf"\[\[(?P<slug>{SLUG.pattern})(?:\|(?P<shown>{_SHOWN}))?\]\]")
"""A link to a person, organization, or topic by slug, whether or not it has a page yet:
`[[slug]]`, or `[[slug|text]]` showing `text` in its place (as a link rewritten from an alias
keeps the name it was written with)."""
PLACEHOLDER = re.compile(r"<[^<>\n]+>")
"""A template's `<placeholder>`, which a page or day log written from it replaces."""
WEB_ADDRESS = re.compile(
    r"[a-z][a-z0-9+.-]*://\S*"  # anything with a scheme
    r"|www\.\S+"
    r"|mailto:\S+"
    r"|\]\(\S*"  # a Markdown link's target
    r"|[^\s@]+@[\w-]+(?:\.[\w-]+)+"  # an email address
    # A bare hostname, with its path if it has one: a dotted name ending in letters. It starts
    # where its run of word characters does, which finds no more than starting anywhere would.
    r"|(?<![\w-])[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}(?:/\S*)?",
    re.IGNORECASE,
)
"""A web address or an email address, or anything a reader's app would turn into one: a chat
client on a phone links a bare hostname and an email address. A slug holds no dot, so no link to
a page is one. An abbreviation (`e.g.`, `a.m.`, `U.S.`) and a figure (`2.5`) aren't either: a
hostname's last part is two letters or more. Prose that leaves out the space after a full stop
is taken for one, which costs its session a resume.

Nothing around an address hides it: no part looks for a word's edge, since an app's linkifier
may count only ASCII as a word's characters (GFM links `www.` after `é` or `_`), or any letter.
A hostname's labels are any word characters, so one in another script or against an
underscore, a digit, or a letter past ASCII is one too, as `snake_case.py` and `naïve.js` are.
A last part is taken by the two letters or more it starts with, whatever follows, so a name
whose last part runs on into a digit or an underscore is refused too (`file.tar2`,
`model.gpt4`), and so is `www.` inside a word (`awww.ok`).

A proposal's text holds none (lint), and neither does a lookup's question (`lookups.py`): one
check for both, so neither can let through what the other refuses."""
NEEDS_LOOKUP = re.compile(r"\[needs lookup\b", re.IGNORECASE)
"""A question line's token, `[needs lookup: …]`, well-formed or not. It stands only at the
start of a question line, in a page's External facts section: the inline form, written where
outside information was missing, is retired."""

_OBSERVATION = re.compile(
    rf"- (?P<text>\S.*?) (?P<citations>{CITATION.pattern}(?: {CITATION.pattern})*)"
)


@dataclass(frozen=True)
class Observation:
    """One day-log line: what one episode shows, linking at least one slug."""

    text: str
    links: tuple[str, ...]
    citations: tuple[str, ...]


def links(text: str) -> list[str]:
    """The slugs `text` links, in order, piped links included."""
    return [match["slug"] for match in LINK.finditer(text)]


def parse_observation(line: str) -> Observation | None:
    """The observation `line` holds, or None if it isn't one.

    The format is `- <one line, linking at least one [[slug]]> [ep:<id>]`, with one or more
    citations at the end.
    """
    match = _OBSERVATION.fullmatch(line)
    if match is None:
        return None
    linked = tuple(links(match["text"]))
    if not linked:
        return None
    return Observation(match["text"], linked, tuple(CITATION.findall(match["citations"])))


def slugify(text: str) -> str:
    """The slug for a name: lowercase ASCII words joined by hyphens ("Zoë Brandt" is
    `zoe-brandt`); empty when the name has no letters or digits."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "-".join(re.findall(r"[a-z0-9]+", ascii_text.lower()))


def citations(text: str) -> list[str]:
    """The episode ids `text` cites, in order."""
    return CITATION.findall(text)


# Decision and loop lines. A party is `me` or a link; `<who>` is parties joined by ", ".

_DATE = r"\d{4}-\d{2}-\d{2}"
_CITES = r"\[ep:[A-Za-z0-9_-]+\](?: \[ep:[A-Za-z0-9_-]+\])*"
_PARTY = rf"(?:{OWNER}|\[\[{SLUG.pattern}(?:\|{_SHOWN})?\]\])"
_DECIDED = (
    rf"(?P<day>{_DATE}) · (?P<subject>[^:]+?): (?P<stance>proposed|decided|rejected) "
    rf"(?P<choice>\S.*?) \((?P<who>{_PARTY}(?:, {_PARTY})*)\) (?P<citations>{_CITES})"
)
_DECISION = re.compile(rf"- {_DECIDED}")
_SUPERSEDED_DECISION = re.compile(
    rf"- ~~{_DECIDED}~~ superseded (?P<by_day>{_DATE}) by (?P<by>\S.*?) (?P<by_citations>{_CITES})"
)
_LOOP = re.compile(
    rf"- \[(?P<mark>[ x])\] (?P<by>{_PARTY}) → (?P<to>{_PARTY}): (?P<what>\S.*?) · "
    rf"(?P<kind>asked|promised) (?P<opened>{_DATE})"
    rf"(?: · due (?P<due>{_DATE})| · due ~(?P<estimate>{_DATE}))? "
    rf"(?P<citations>{_CITES})(?: · closed (?P<closed>{_DATE}) (?P<closing>{_CITES}))?"
)
_MISPLACED_ESTIMATE = " · due ~"
"""An estimate anywhere but after the day a loop opened would read as part of what is owed,
and its loop as undated."""

DECISION_FORMAT = (
    "- YYYY-MM-DD · <subject>: <proposed|decided|rejected> <choice> (<who>) [ep:<id>], "
    "struck through when superseded: - ~~<the decision, with its citation>~~ superseded "
    "YYYY-MM-DD by <choice> [ep:<id>]"
)
LOOP_FORMAT = (
    "- [ ] <owed by> → <owed to>: <what> · <asked|promised> YYYY-MM-DD[ · due YYYY-MM-DD | "
    "· due ~YYYY-MM-DD] [ep:<id>], closed as - [x] <the same> · closed YYYY-MM-DD [ep:<id>]"
)


@dataclass(frozen=True)
class Supersession:
    """The later decision that replaced a decision line, which stays struck through."""

    day: date
    choice: str
    citations: tuple[str, ...]


@dataclass(frozen=True)
class Decision:
    """A dated decision line on a topic page: who proposed, decided, or rejected what."""

    day: date
    subject: str
    stance: str
    """proposed, decided, or rejected."""
    choice: str
    who: tuple[str, ...]
    """The parties: `me`, or slugs."""
    citations: tuple[str, ...]
    superseded: Supersession | None = None


@dataclass(frozen=True)
class Closure:
    """When a loop was closed, and the episodes that settled it."""

    day: date
    citations: tuple[str, ...]


@dataclass(frozen=True)
class Loop:
    """An open loop line: something owed by one party to another, asked or promised."""

    owed_by: str
    """`me`, or a slug."""
    owed_to: str
    what: str
    kind: str
    """asked (the party owed asked) or promised (the party owing promised)."""
    opened: date
    due: date | None
    """The day it is due, when one was given: a date someone gave, or one that follows from
    what was said. A loop is overdue by this day alone."""
    citations: tuple[str, ...]
    """The episodes that opened it."""
    closed: Closure | None = None
    estimate: date | None = None
    """Its estimated due date, when no date was given (`due ~`): the librarian's reading of
    when the thing will need doing. A loop has a given date, an estimate, or neither."""

    @property
    def is_open(self) -> bool:
        return self.closed is None

    @property
    def placed_by(self) -> date | None:
        """The day the loop is placed in time by: the day it was given as due, or else its
        estimate. None for a loop with neither."""
        return self.due or self.estimate

    def is_overdue_on(self, day: date) -> bool:
        """Whether the day the loop was given as due has passed by `day`. Nothing is overdue
        by an estimate."""
        return self.due is not None and self.due < day


def parse_decision(line: str) -> Decision | None:
    """The decision `line` holds, or None if it isn't one in the schema's format."""
    match = _DECISION.fullmatch(line) or _SUPERSEDED_DECISION.fullmatch(line)
    if match is None:
        return None
    groups = match.groupdict()
    superseded = None
    if groups.get("by_day") is not None:
        by_day = _date(groups["by_day"])
        if by_day is None:
            return None
        superseded = Supersession(by_day, groups["by"], tuple(citations(groups["by_citations"])))
    day = _date(match["day"])
    if day is None:
        return None
    return Decision(
        day=day,
        subject=match["subject"],
        stance=match["stance"],
        choice=match["choice"],
        who=tuple(_party(p) for p in match["who"].split(", ")),
        citations=tuple(citations(match["citations"])),
        superseded=superseded,
    )


def parse_loop(line: str) -> Loop | None:
    """The loop `line` holds, or None if it isn't one in the schema's format. A closed loop
    (`- [x]`) must say when it closed and cite what closed it; an open one must not. A loop
    has one due date at most, given (`due`) or estimated (`due ~`)."""
    match = _LOOP.fullmatch(line)
    if match is None or (match["mark"] == "x") != (match["closed"] is not None):
        return None
    opened = _date(match["opened"])
    due = _date(match["due"]) if match["due"] else None
    estimate = _date(match["estimate"]) if match["estimate"] else None
    closed_on = _date(match["closed"]) if match["closed"] else None
    if opened is None or (match["closed"] and not closed_on):
        return None
    if (match["due"] and due is None) or (match["estimate"] and estimate is None):
        return None
    if _MISPLACED_ESTIMATE in match["what"]:
        return None
    closure = Closure(closed_on, tuple(citations(match["closing"]))) if closed_on else None
    return Loop(
        owed_by=_party(match["by"]),
        owed_to=_party(match["to"]),
        what=match["what"],
        kind=match["kind"],
        opened=opened,
        due=due,
        citations=tuple(citations(match["citations"])),
        closed=closure,
        estimate=estimate,
    )


_QUESTION = re.compile(
    rf"- \[needs lookup: (?P<question>.*?)\] · asked (?P<asked>{_DATE})"
    rf"(?: · no answer (?P<no_answer>{_DATE}))? (?P<citations>{_CITES})"
)
QUESTION_FORMAT = "- [needs lookup: <question>] · asked YYYY-MM-DD [ep:<id>]"
NO_ANSWER_FORMAT = (
    "- [needs lookup: <question>] · asked YYYY-MM-DD · no answer YYYY-MM-DD [ep:<id>]"
)
"""A question line the host marked: its lookup found nothing, and it isn't sent again as it
stands."""


@dataclass(frozen=True)
class Question:
    """A question line: a lookup the librarian asks the web, on the page that lacks the
    answer, waiting to be sent. Not a proposal's question, which only the owner can answer."""

    question: str
    """The question as it will be sent: whether it may leave is `lookups.question_problems`'
    to say."""
    asked: date
    """The day a session asked it."""
    citations: tuple[str, ...]
    """The episodes that raise it, one or more."""
    no_answer: date | None = None
    """The day the host marked it as having got no answer, when it did: it isn't sent again as
    it stands (`NO_ANSWER_FORMAT`)."""

    @property
    def line(self) -> str:
        """Its line in the wiki, exactly as `parse_question` read it."""
        cited = " ".join(f"[ep:{episode}]" for episode in self.citations)
        marked = f" · no answer {self.no_answer.isoformat()}" if self.no_answer else ""
        return f"- [needs lookup: {self.question}] · asked {self.asked.isoformat()}{marked} {cited}"


def parse_question(line: str) -> Question | None:
    """The question line `line` is, or None if it isn't one in the schema's format.

    The format is `- [needs lookup: <question>] · asked YYYY-MM-DD [ep:<id>]`, with one or more
    citations, and ` · no answer YYYY-MM-DD` before them on a line the host marked. The
    question is read whatever it holds, a bracket included, so that lint can say what keeps it
    from leaving.
    """
    match = _QUESTION.fullmatch(line)
    asked = _date(match["asked"]) if match else None
    if match is None or asked is None:
        return None
    no_answer = None
    if match["no_answer"] is not None and (no_answer := _date(match["no_answer"])) is None:
        return None
    return Question(match["question"], asked, tuple(citations(match["citations"])), no_answer)


LOOKUP_ID = re.compile(r"W[1-9][0-9]*")
"""A lookup's id in the research log, `W<number>`: given once, in order, and never again."""
WEB_CITATION = re.compile(r"\[web:", re.IGNORECASE)
"""A citation of a lookup, `[web:W<number>]`, well-formed or not. It stands only at the end of
a fact line, in a page's External facts section."""
_FACT = re.compile(
    rf"- (?P<answer>\S.*?) · retrieved (?P<retrieved>{_DATE}) "
    rf"\[web:(?P<lookup>{LOOKUP_ID.pattern})\]"
)
FACT_FORMAT = "- <answer> · retrieved YYYY-MM-DD [web:W<number>]"


@dataclass(frozen=True)
class Fact:
    """A fact line: what one lookup found, on the page that asked it, as the host writes it
    from the research log. It cites only its lookup, and no session writes or rewords one."""

    answer: str
    """What the lookup found, as the fact line says it."""
    retrieved: date
    """The day the answer was retrieved."""
    lookup: str
    """The lookup's id in the research log, `W<number>`."""

    @property
    def line(self) -> str:
        """Its line in the wiki, exactly as `parse_fact` read it."""
        return f"- {self.answer} · retrieved {self.retrieved.isoformat()} [web:{self.lookup}]"


def parse_fact(line: str) -> Fact | None:
    """The fact line `line` is, or None if it isn't one in the schema's format.

    The format is `- <answer> · retrieved YYYY-MM-DD [web:W<number>]`: one citation, of the
    lookup, and nothing after it.
    """
    match = _FACT.fullmatch(line)
    retrieved = _date(match["retrieved"]) if match else None
    if match is None or retrieved is None:
        return None
    return Fact(match["answer"], retrieved, match["lookup"])


def _party(text: str) -> str:
    """`me`, or the slug a party's link goes to."""
    link = LINK.fullmatch(text)
    return link["slug"] if link else text


def _date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def day_logs(tree: Path) -> dict[date, tuple[str, ...]]:
    """Each day log in the wiki at `tree`, by day: its non-blank lines, in order.

    Only regular files named for a real day count; lint reports anything else.
    """
    logs: dict[date, tuple[str, ...]] = {}
    for entry in folder_files(tree, DAYS):
        day = day_of(entry.name)
        if day is None:
            continue
        text = entry.read_text(encoding="utf-8", errors="replace")
        logs[day] = tuple(line for line in text.splitlines() if line.strip())
    return logs


def linked_days(tree: Path) -> dict[str, list[date]]:
    """For each slug linked from an observation, the distinct days it's linked on, in order,
    over every day log in the wiki at `tree`. The owner, `me`, is never linked."""
    days: dict[str, set[date]] = defaultdict(set)
    for day, lines in day_logs(tree).items():
        for line in lines:
            observation = parse_observation(line)
            for slug in observation.links if observation else ():
                if slug != OWNER:
                    days[slug].add(day)
    return {slug: sorted(linked) for slug, linked in days.items()}


def reference_counts(tree: Path) -> dict[str, int]:
    """For each slug linked from an observation, the number of distinct days it's linked on,
    over every day log in the wiki at `tree`. The owner, `me`, isn't counted."""
    return {slug: len(days) for slug, days in linked_days(tree).items()}


# Pages

type FieldValue = str | tuple[str, ...]
"""A frontmatter value: a scalar, or a list (`[a, b]`, or `- a` lines below the key)."""


class PageFormatError(ValueError):
    """A page whose frontmatter can't be read at all."""

    def __init__(self, message: str, line: int) -> None:
        super().__init__(message)
        self.message = message
        self.line = line


@dataclass(frozen=True)
class Section:
    """A page's `## <name>` section and its non-blank lines, numbered from the page's top."""

    name: str
    line: int
    lines: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class Page:
    """A page for a person, organization, or topic: its frontmatter and its sections."""

    path: str
    """Relative to the wiki, such as `people/david-kim.md`."""
    fields: dict[str, FieldValue]
    preamble: tuple[tuple[int, str], ...]
    """The non-blank lines between the frontmatter and the first section, such as a title."""
    sections: tuple[Section, ...]

    @property
    def folder(self) -> str:
        return self.path.partition("/")[0]

    @property
    def slug(self) -> str:
        return self.path.rpartition("/")[2].removesuffix(".md")

    @property
    def summary(self) -> str:
        value = self.fields.get("summary", "")
        return value if isinstance(value, str) else ""

    @property
    def is_active(self) -> bool:
        """Whether its `status` says it's live."""
        return self.fields.get("status") == ACTIVE

    @property
    def updated(self) -> date | None:
        """The day it says it last changed; None when it doesn't say, or what it says is no
        date (lint reports that)."""
        value = self.fields.get("updated")
        return _date(value) if isinstance(value, str) else None

    @property
    def aliases(self) -> tuple[str, ...]:
        value = self.fields.get("aliases", ())
        return value if isinstance(value, tuple) else ()

    @property
    def page_type(self) -> PageType:
        return PAGE_TYPES[self.folder]

    @property
    def identifiers(self) -> tuple[str, ...]:
        """Its list of identifiers (a person's `emails`, an organization's `domains`), as
        written; none for a topic, or when the field isn't a list (lint reports that)."""
        key = self.page_type.list_field
        value = self.fields.get(key, ()) if key else ()
        return value if isinstance(value, tuple) else ()

    @property
    def title(self) -> str | None:
        """Its name, from the `# <name>` line before its sections, if it has one."""
        if self.preamble and self.preamble[0][1].startswith("# "):
            return self.preamble[0][1].removeprefix("# ").strip()
        return None

    def section(self, name: str) -> Section | None:
        return next((s for s in self.sections if s.name == name), None)

    @property
    def external_facts(self) -> tuple[tuple[int, str], ...]:
        """The non-blank lines of its External facts section, its question lines and fact
        lines, each with its number on the page, in order. A page has one such section at
        most, as lint holds it; one that has more has every one's lines here."""
        return tuple(
            numbered
            for section in self.sections
            if section.name == EXTERNAL_FACTS
            for numbered in section.lines
        )

    @property
    def decisions(self) -> list[Decision]:
        """The well-formed lines of its Decisions section."""
        return [d for d in map(parse_decision, self._lines(DECISIONS)) if d is not None]

    @property
    def loops(self) -> list[Loop]:
        """The well-formed lines of its Open loops section, open and closed."""
        return [loop for loop in map(parse_loop, self._lines(OPEN_LOOPS)) if loop is not None]

    def _lines(self, name: str) -> list[str]:
        section = self.section(name)
        return [line for _, line in section.lines] if section else []


def read_page(path: str, text: str) -> Page:
    """The page at `path` (relative to the wiki) with content `text`.

    Raises PageFormatError when its frontmatter can't be read; whether the page follows its
    type's schema is lint's to say.
    """
    lines = text.splitlines()
    fields, start = read_frontmatter(lines)
    preamble: list[tuple[int, str]] = []
    sections: list[Section] = []
    heading: tuple[int, str] | None = None
    body: list[tuple[int, str]] = []
    for number, line in enumerate(lines[start:], start=start + 1):
        if line.startswith("## "):
            if heading is not None:
                sections.append(Section(heading[1], heading[0], tuple(body)))
            heading, body = (number, line.removeprefix("## ").strip()), []
        elif line.strip():
            (body if heading is not None else preamble).append((number, line))
    if heading is not None:
        sections.append(Section(heading[1], heading[0], tuple(body)))
    return Page(path, fields, tuple(preamble), tuple(sections))


_FIELD = re.compile(r"(?P<key>[a-z_]+):(?: (?P<value>.*))?")
_BLOCK_ITEM = re.compile(r"\s*- (?P<value>.*)")


def read_frontmatter(lines: list[str]) -> tuple[dict[str, FieldValue], int]:
    """The fields of the frontmatter at the top of `lines`, and the index of the first line
    after it. Raises PageFormatError if there's none, or it can't be read."""
    if not lines or lines[0] != "---":
        raise PageFormatError("a page starts with frontmatter, between `---` lines", 1)
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise PageFormatError("the frontmatter is never closed with `---`", 1) from None
    fields: dict[str, FieldValue] = {}
    index = 1
    while index < end:
        line, number = lines[index], index + 1
        index += 1
        if not line.strip():
            continue
        match = _FIELD.fullmatch(line.rstrip())
        if match is None:
            raise PageFormatError(
                f"expected `<field>: <value>` in frontmatter, got {line!r}", number
            )
        key, value = match["key"], (match["value"] or "").strip()
        if key in fields:
            raise PageFormatError(f"`{key}` appears twice in the frontmatter", number)
        if value.startswith("["):
            if not value.endswith("]"):
                raise PageFormatError(f"`{key}` has an unclosed list: {value!r}", number)
            inner = value[1:-1].strip()
            fields[key] = tuple(_scalar(item) for item in inner.split(",")) if inner else ()
        elif value:
            fields[key] = _scalar(value)
        else:
            items: list[str] = []
            while index < end and (item := _BLOCK_ITEM.fullmatch(lines[index].rstrip())):
                items.append(_scalar(item["value"]))
                index += 1
            fields[key] = tuple(items)
    return fields, end + 1


def _scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def pages(tree: Path) -> list[Page]:
    """Every readable page in the wiki at `tree`, by folder, then slug."""
    found: list[Page] = []
    for folder in PAGE_FOLDERS:
        for entry in folder_files(tree, folder):
            if not is_page_name(entry.name):
                continue
            text = entry.read_text(encoding="utf-8", errors="replace")
            try:
                found.append(read_page(f"{folder}/{entry.name}", text))
            except PageFormatError:
                continue
    return found


@dataclass(frozen=True)
class WikiLoop:
    """A loop, and the file of the wiki whose line it is."""

    path: str
    """The file's path in the wiki, such as `topics/pergola-build.md`."""
    loop: Loop


@dataclass(frozen=True)
class LoopLine:
    """A well-formed loop line of the wiki, as written, with where it is and the loop it
    holds."""

    path: str
    """The file's path in the wiki, such as `topics/pergola-build.md`, or `own-tasks.md`."""
    number: int
    """The line's number, counting from the file's top."""
    line: str
    loop: Loop

    @property
    def found(self) -> WikiLoop:
        return WikiLoop(self.path, self.loop)


def loop_lines(
    tree: Path, on: Sequence[Page] | None = None, *, strict: bool = False
) -> list[LoopLine]:
    """Every well-formed loop line in the wiki at `tree`, open and closed: each page's Open
    loops section, by folder, then slug, in the page's order, then the own-tasks file's lines,
    in its order. `on` is the wiki's pages, for a caller that has read them already. The
    own-tasks file is read as `root_lines` reads it, `strict` or not."""
    held: list[tuple[str, Iterable[tuple[int, str]]]] = []
    for page in pages(tree) if on is None else on:
        section = page.section(OPEN_LOOPS)
        held.append((page.path, section.lines if section else ()))
    own_tasks = root_lines(tree, OWN_TASKS, strict=strict) or ()
    held.append((OWN_TASKS, enumerate(own_tasks, start=1)))
    return [
        LoopLine(path, number, line, loop)
        for path, lines in held
        for number, line in lines
        if (loop := parse_loop(line)) is not None
    ]


def read_loops(tree: Path) -> list[WikiLoop]:
    """Every well-formed loop line in the wiki at `tree`, open and closed, as `loop_lines`
    finds them."""
    return [line.found for line in loop_lines(tree)]


# Proposals

PROPOSALS_TITLE = "# Proposals"
"""The one line `proposals.md` may hold before its proposals."""
ANSWERED_PROPOSALS_TITLE = "# Answered proposals"
"""The title the host gives `proposals-answered.md`, and the one line it may hold before its
proposals."""
OLD_SECTIONS = ("Open", "Answered")
"""The sections `proposals.md` had (`## <name>`), in order, while it held the answered
proposals too: the old layout, which `file_proposals` brings to the two files. Neither file
has a section now."""
PROPOSAL_KINDS = {"change": ("accepted", "declined"), "question": ("answered",)}
"""Each kind of proposal, and how one of that kind can be answered: a proposed change is
accepted or declined, and a question is answered."""
PROPOSAL_TEXT_LIMIT = 200
"""The most characters a proposal's text may have, as the owner reads it (`Proposal.length`):
a proposal is a short question in the librarian's own words, never a paragraph of someone
else's."""
_PROPOSAL = re.compile(
    rf"- \[(?P<mark>[ x])\] (?P<id>P[1-9][0-9]*) · (?P<kind>{'|'.join(PROPOSAL_KINDS)}) · "
    rf"(?P<text>\S.*?) · proposed (?P<proposed>{_DATE})"
    rf"(?: · (?P<how>accepted|declined|answered) (?P<answered>{_DATE}))? (?P<citations>{_CITES})"
)
PROPOSAL_FORMAT = (
    "- [ ] P<number> · <change|question> · <text> · proposed YYYY-MM-DD [ep:<id>], answered as "
    "- [x] P<number> · <change|question> · <text> · proposed YYYY-MM-DD · "
    "<accepted|declined|answered> YYYY-MM-DD [ep:<id>] [ep:<the owner's answer>]"
)


@dataclass(frozen=True)
class Answer:
    """How the owner answered a proposal, and when."""

    how: str
    """accepted or declined (a proposed change), or answered (a question)."""
    day: date


@dataclass(frozen=True)
class Proposal:
    """One proposal line: something the librarian asks the owner, open (in `proposals.md`) or
    answered (in `proposals-answered.md`)."""

    id: str
    """`P` and a number, such as `P12`: its own for good, never given to another proposal."""
    kind: str
    """change (a proposed change, answered yes or no) or question (one only the owner can
    answer)."""
    text: str
    proposed: date
    citations: tuple[str, ...]
    """The episodes its line cites, in order: the episodes behind it and, once it's answered,
    the owner's answer last."""
    answer: Answer | None = None

    @property
    def number(self) -> int:
        return int(self.id[1:])

    @property
    def is_open(self) -> bool:
        return self.answer is None

    @property
    def links(self) -> tuple[str, ...]:
        """The slugs its text links, in order."""
        return tuple(links(self.text))

    @property
    def length(self) -> int:
        """How long its text is as the owner reads it: a piped link, `[[slug|shown]]`, counts
        as the name it shows, `[[shown]]`.

        So the host's rewrite of a link to an alias (`links.py`), which keeps the name the
        link was written with, never lengthens a proposal: one that passed lint still passes
        after a merge of a page it links, in a line no session may change.
        """
        return len(LINK.sub(lambda link: f"[[{link['shown'] or link['slug']}]]", self.text))

    @property
    def line(self) -> str:
        """Its line in the wiki, exactly as `parse_proposal` read it."""
        answered = f" · {self.answer.how} {self.answer.day.isoformat()}" if self.answer else ""
        return (
            f"- [{'x' if self.answer else ' '}] {self.id} · {self.kind} · {self.text} · proposed "
            f"{self.proposed.isoformat()}{answered} "
            + " ".join(f"[ep:{episode}]" for episode in self.citations)
        )

    def to_json(self) -> dict[str, object]:
        """The proposal as a session is given it."""
        return {
            "id": self.id,
            "kind": self.kind,
            "text": self.text,
            "proposed": self.proposed.isoformat(),
            "episodes": list(self.citations),
        }


def parse_proposal(line: str) -> Proposal | None:
    """The proposal `line` holds, or None if it isn't one in the schema's format.

    An answered proposal (`- [x]`) says how it was answered, in its kind's words, and when, and
    cites the owner's answer after the episodes it already cited; an open one says neither.
    The text holds no ` · `.
    """
    match = _PROPOSAL.fullmatch(line)
    if match is None or (match["mark"] == "x") != (match["how"] is not None):
        return None
    cited = tuple(citations(match["citations"]))
    proposed = _date(match["proposed"])
    if proposed is None or " · " in match["text"]:
        return None
    answer = None
    if match["how"] is not None:
        day = _date(match["answered"])
        if day is None or match["how"] not in PROPOSAL_KINDS[match["kind"]] or len(cited) < 2:
            return None
        answer = Answer(match["how"], day)
    return Proposal(match["id"], match["kind"], match["text"], proposed, cited, answer)


def read_proposals(tree: Path) -> tuple[Proposal, ...]:
    """Every well-formed proposal in the wiki at `tree`, open and answered, wherever it is:
    those of `proposals.md`, in the file's order, then those of `proposals-answered.md`, in
    its order. None when the wiki has neither file. Lint reports every other line.

    So a wiki reads the same in either layout: the old one, with every proposal in
    `proposals.md`, and the one `file_proposals` leaves.
    """
    return tuple(
        proposal
        for name in PROPOSALS_FILES
        for proposal in map(parse_proposal, root_lines(tree, name) or ())
        if proposal is not None
    )


def open_proposals(tree: Path) -> tuple[Proposal, ...]:
    """The proposals the owner hasn't answered yet, in the wiki at `tree`, in
    `read_proposals`' order."""
    return tuple(proposal for proposal in read_proposals(tree) if proposal.is_open)


def answered_proposals(tree: Path) -> tuple[Proposal, ...]:
    """The proposals the owner has answered, in the wiki at `tree`, in `read_proposals`'
    order: what is never asked again, and the ids that are never reused."""
    return tuple(proposal for proposal in read_proposals(tree) if not proposal.is_open)


def file_proposals(tree: Path) -> None:
    """Files the proposals of the wiki at `tree`, as the host does at the start of a run and
    again after its sessions: moves every answered line out of `proposals.md` to its place in
    `proposals-answered.md`, and drops the old layout's section headings, `## Open` and
    `## Answered`, however that layout let them be spaced.

    The answered page holds its title, `# Answered proposals`, once, as the host writes it,
    then the answered lines by the day answered, newest first, then by id, highest first. A
    line moves as it is written. A wiki with nothing answered gets no answered page, and
    `proposals.md` stays in place when nothing is left open. A wiki already filed is left
    exactly as it is, so filing is safe to repeat.

    It moves only those lines. Any other line is kept, in `proposals.md` where it is and on
    the answered page after the answered lines, for lint to fail if it has no place there: a
    file someone edited badly is put right by a person, never emptied by the host. A file
    that isn't in the wiki's layout (a symbolic link, a directory, text that isn't UTF-8) is
    left for lint as well, and then nothing is moved.
    """
    proposals = root_lines(tree, PROPOSALS, strict=True)
    answered_page = root_lines(tree, ANSWERED_PROPOSALS, strict=True)
    if proposals is None or (answered_page is None and _exists(tree / ANSWERED_PROPOSALS)):
        return
    # Each line is read once: with its place on the answered page, if it has one.
    read = [(_place(line), line) for line in proposals]
    kept = [line for place, line in read if place is None and not _is_old_heading(line)]
    if len(kept) == len(proposals):
        return
    (tree / PROPOSALS).write_text(_spaced(kept), encoding="utf-8")
    moving = [(place, line) for place, line in read if place is not None]
    if not moving:
        return
    standing = [(_place(line), line) for line in answered_page or () if line.strip()]
    if standing and is_title(standing[0][1], ANSWERED_PROPOSALS_TITLE):
        standing = standing[1:]
    stood = [(place, line) for place, line in standing if place is not None]
    answered = [line for _, line in sorted((*moving, *stood), key=lambda placed: placed[0])]
    others = [line for place, line in standing if place is None]
    filed = [ANSWERED_PROPOSALS_TITLE, "", *answered, *others]
    (tree / ANSWERED_PROPOSALS).write_text(_spaced(filed), encoding="utf-8")


def is_title(line: str, title: str) -> bool:
    """Whether `line`, the first of a proposals file, is its `title`: the title, with nothing
    after it but space. Lint and `file_proposals` read a title the same way, so the host
    never writes a second one above a title lint passed."""
    return line.rstrip() == title


def root_lines(tree: Path, name: str, *, strict: bool = False) -> list[str] | None:
    """The lines of the root file `name` of the wiki at `tree`; None when the wiki has no such
    file, or what is there is a symbolic link or a directory, which lint fails. Text that
    isn't UTF-8, which lint fails too, is read as far as it can be, or not at all when
    `strict`: what is read that way is never written back."""
    file = tree / name
    if file.is_symlink() or not file.is_file():
        return None
    try:
        text = file.read_text(encoding="utf-8", errors="strict" if strict else "replace")
    except UnicodeDecodeError:
        return None
    return text.splitlines()


def _exists(path: Path) -> bool:
    """Whether anything is at `path`, a dangling symbolic link included."""
    return path.is_symlink() or path.exists()


def _is_old_heading(line: str) -> bool:
    """Whether `line` is one of the old layout's section headings, as that layout's lint read
    one: `## `, then the section's name with any space around it. So every `proposals.md`
    that was valid in the old layout loses both headings, and no other line is taken for one."""
    return line.startswith("## ") and line.removeprefix("## ").strip() in OLD_SECTIONS


def _place(line: str) -> tuple[int, int] | None:
    """Where the answered proposal `line` holds goes on the answered page, as what its lines
    are sorted by: the day answered, newest first, then the id, highest first. None for an
    open proposal's line and for any other: neither has a place there."""
    proposal = parse_proposal(line)
    if proposal is None or proposal.answer is None:
        return None
    return -proposal.answer.day.toordinal(), -proposal.number


def _spaced(lines: Sequence[str]) -> str:
    """`lines` as a root file's text: no blank line at its start or its end, and never two
    together."""
    text: list[str] = []
    for line in lines:
        if line.strip() or (text and text[-1].strip()):
            text.append(line)
    while text and not text[-1].strip():
        text.pop()
    return "".join(f"{line}\n" for line in text)


# Retired slugs

_RETIREMENT = re.compile(rf"- (?P<slug>{SLUG.pattern}) · retired (?P<day>{_DATE})")
RETIREMENT_FORMAT = "- <slug> · retired YYYY-MM-DD"


@dataclass(frozen=True)
class Retirement:
    """One line of `retired.md`: a slug whose page dreaming cleared, and the day it did."""

    slug: str
    day: date
    """The day of the dreaming run that retired it, as the run was told it."""

    @property
    def line(self) -> str:
        """Its line in `retired.md`, exactly as `parse_retirement` reads it."""
        return f"- {self.slug} · retired {self.day.isoformat()}"


def parse_retirement(line: str) -> Retirement | None:
    """The retirement `line` holds, or None if it isn't one in the schema's format."""
    match = _RETIREMENT.fullmatch(line)
    day = _date(match["day"]) if match else None
    return Retirement(match["slug"], day) if match and day else None


def read_retired(tree: Path) -> dict[str, date]:
    """Each retired slug in `retired.md` of the wiki at `tree`, with the day it was retired, in
    the file's order; none when the wiki has no such file. Lint reports every other line."""
    file = tree / RETIRED
    if not file.is_file() or file.is_symlink():
        return {}
    retired: dict[str, date] = {}
    for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
        retirement = parse_retirement(line)
        if retirement is not None:
            retired.setdefault(retirement.slug, retirement.day)
    return retired


# Own tasks

OWN_TASKS_TITLE = "# Own tasks"
"""The one line `own-tasks.md` may hold before its loop lines."""
OWN_TASK_KEPT_DAYS = 30
"""How long a closed own task stays in `own-tasks.md` after the day it closed."""


def is_own_task(loop: Loop) -> bool:
    """Whether `loop` is an own task: owed by the owner to themselves, `me → me`."""
    return loop.owed_by == OWNER and loop.owed_to == OWNER


def drop_closed_own_tasks(tree: Path, *, today: date) -> None:
    """Drops from `own-tasks.md` of the wiki at `tree` each own task that closed
    `OWN_TASK_KEPT_DAYS` days before `today` or longer ago, as the host does in every
    librarian run, so the file doesn't grow with everything the owner ever finished. The day
    logs and git keep what is dropped.

    It drops only those lines. Every other line stays as it is, in its place: the title, an
    open task however old, and a line that has no place there, for lint to fail. The file
    stays when no task is left in it, and a file that isn't in the wiki's layout (a symbolic
    link, a directory, text that isn't UTF-8) is left for lint. A file with nothing to drop
    isn't written.
    """
    lines = root_lines(tree, OWN_TASKS, strict=True)
    if lines is None:
        return
    kept = [line for line in lines if not _closed_long_ago(line, today)]
    if len(kept) != len(lines):
        (tree / OWN_TASKS).write_text(_spaced(kept), encoding="utf-8")


def _closed_long_ago(line: str, today: date) -> bool:
    """Whether `line` holds an own task that closed long enough before `today` to be dropped."""
    loop = parse_loop(line)
    if loop is None or loop.closed is None or not is_own_task(loop):
        return False
    return (today - loop.closed.day).days >= OWN_TASK_KEPT_DAYS
