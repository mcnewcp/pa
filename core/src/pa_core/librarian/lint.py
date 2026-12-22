"""Lint: what may be committed to the wiki.

An error fails the run. The rules so far:

- **Layout.** Nothing but `index.md`, the root files (`proposals.md`, `proposals-answered.md`,
  `retired.md`, and `own-tasks.md`), and Markdown files directly in `days/`, `people/`,
  `orgs/`, and `topics/`: no dotfiles, symbolic links, subdirectories, other files, or any
  `CLAUDE.md`, so nothing in the wiki can be loaded as instructions or run as code (ADR-0007).
  A day log is named for its day (`YYYY-MM-DD.md`), a page for its slug (`<slug>.md`).
- **Day logs** hold only observation lines (and blank lines).
- **Pages** follow their type's schema (`wiki.py`): frontmatter with exactly the type's fields
  and valid values; the type's sections, in order, with only a `# <title>` before them, and
  `## External facts` after them if the page asks anything, holding at least one line;
  well-formed decision and loop lines in Decisions and Open loops; question lines and fact
  lines in External facts, and nothing else there, each question line citing the episodes
  that raise it, asked no later than the run's day, and each question in the form that may
  leave the devbox (`lookups.py`); a citation on every other line; and no template
  `<placeholder>` left in its summary, aliases, or title. No page is
  named for a file at the wiki's top level (`index`, `proposals`, `proposals-answered`,
  `retired`, `own-tasks`), which a link by that name goes to, or for a page the host
  generates in the wiki view and the wiki never holds: the action items page
  (`action-items`) and the lookups page (`lookups`).
- **Lookups.** A lookup's marker, `[needs lookup: …]`, stands only at the start of a question
  line in a page's External facts section. Anywhere else it is an error, in a day log too, so
  observation can't ask: the inline marker is retired.
- **External facts.** A lookup's citation, `[web:…]`, stands only at the end of a fact line in
  a page's External facts section: anywhere else, a day log included, it is an error, so web
  text never reaches the rest of the wiki. Each fact line is the research log's exactly
  (`research_log.ExternalFacts`): its lookup holds an answer, and the line gives that answer
  and the day it was retrieved, so no session invents or rewords one. Without the log, every
  fact line is an error. Whether a session moved one is the host's check, not lint's: lint
  sees one wiki, and one lookup may stand on two pages (`session.written_fact_findings`).
- **Citations** name episodes that are in L0.
- **Proposals.** Each of the two files has one meaning. `proposals.md` holds at most its
  title, `# Proposals`, and well-formed open proposal lines. `proposals-answered.md` holds at
  most its title, `# Answered proposals`, and well-formed answered proposal lines. Neither
  holds a section heading, or a proposal that belongs in the other. No two proposals share an
  id, across both files; a proposal's text is short and holds no URL; every link of an open
  proposal goes to a page, or to a retired slug; and an answered proposal's last citation is
  one of the owner's chat exchanges, so nothing but the owner's word closes one.

  One lint lets an answered line stand in `proposals.md`: a consolidation session's own
  (`lint`'s `resolving`). The session resolves a proposal where its line stands, and the host
  files the line (`wiki.file_proposals`) before the run's last lint. So a wiki written before
  the answered page, with its two sections, `## Open` and `## Answered`, fails lint as it is:
  whatever lints one files it first, on the wiki itself or on a copy.
- **Retired slugs.** `retired.md` holds nothing but retirement lines, each slug once, after an
  optional title.
- **Own tasks.** `own-tasks.md` holds at most its title, `# Own tasks`, and loop lines, open
  and closed, each one well-formed and an own task: owed by the owner to themselves,
  `me → me`. A loop with another party has a page to go on.
- **Identifiers.** A person page's `emails` and an organization page's `domains` are in L0's
  metadata (any episode's participants), no address or domain is on two pages, and no page
  lists one of the owner's configured addresses (the owner is `me`). A person page's addresses
  aren't all automated mailboxes (`identity.py`): a machine never gets a person page.

A warning doesn't fail the run; it's recorded with it, and handed to the next consolidation:

- **Orphan pages**, which nothing in the wiki links to.
- **Aging loops**: open past the date they were given as due, or open longer than the loop
  age (30 days unless configured otherwise), on a page or in `own-tasks.md`. An estimated
  due date (`due ~`) makes no loop past due.
- **Duplicate candidates**: pages sharing an alias, a page with an alias that's another page's
  slug or name, or pages with near-identical slugs.
- **Slugs without pages**: linked on enough days to reach the page threshold, and engaged
  (`engagement.py`), but with no page. A retired slug isn't one until the owner engages with
  it again (`retirement.py`).
- **Questions that got no answer**: a question line the host marked ` · no answer`, which isn't
  sent again as it stands. A question waiting to be sent is no warning.

Each rule is a function over one of the wiki's files that yields findings; add a rule by
writing one and listing it in `_RULES` (rules about the layout itself live in `_layout`). The
proposals' rule and the identifiers' are called on their own, since each needs more than its
file: both proposals files, the pages, the retired slugs, and the owner.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pa_core.librarian.engagement import engaged_days
from pa_core.librarian.identity import is_automated_mailbox
from pa_core.librarian.kinds import CandidateKind
from pa_core.librarian.links import alias_targets
from pa_core.librarian.lookups import question_problems
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research_log import NO_FACTS, ExternalFacts
from pa_core.librarian.retirement import still_retired
from pa_core.librarian.wiki import (
    ACTION_ITEMS,
    ANSWERED_PROPOSALS,
    ANSWERED_PROPOSALS_TITLE,
    DAYS,
    DECISION_FORMAT,
    DECISIONS,
    EXTERNAL_FACTS,
    FACT_FORMAT,
    FOLDERS,
    INDEX,
    LOOKUPS,
    LOOP_FORMAT,
    NEEDS_LOOKUP,
    OPEN_LOOPS,
    ORGANIZATION,
    OWN_TASKS,
    OWN_TASKS_TITLE,
    OWNER,
    PAGE_TYPES,
    PERSON,
    PLACEHOLDER,
    PROPOSAL_FORMAT,
    PROPOSAL_TEXT_LIMIT,
    PROPOSALS,
    PROPOSALS_TITLE,
    QUESTION_FORMAT,
    RETIRED,
    RETIREMENT_FORMAT,
    ROOT_FILES,
    WEB_ADDRESS,
    WEB_CITATION,
    FieldValue,
    LoopLine,
    Page,
    PageFormatError,
    PageType,
    Proposal,
    citations,
    day_of,
    is_own_task,
    is_page_name,
    is_title,
    linked_days,
    links,
    loop_lines,
    pages,
    parse_decision,
    parse_fact,
    parse_loop,
    parse_observation,
    parse_proposal,
    parse_question,
    parse_retirement,
    read_page,
    read_retired,
    slugify,
)
from pa_core.owner import Owner


@dataclass(frozen=True)
class Finding:
    """One problem lint found, where it is in the wiki."""

    path: str
    """The file, relative to the wiki."""
    message: str
    line: int | None = None
    """The line, counting from 1, when the problem is on one."""
    kind: CandidateKind | None = None
    """A warning's kind, which is the kind of candidate dreaming judges it as
    (`pa_core.librarian.candidates`); an error has none."""
    pages: tuple[str, ...] = ()
    """The pages a warning is about, relative to the wiki: both pages of a duplicate, and the
    own-tasks file for a loop in it."""
    episodes: tuple[str, ...] = ()
    """For a warning about a loop, the episodes its line cites as opening it: which loop it is,
    wherever its line moves."""
    slug: str | None = None
    """For a slug without a page, the slug."""
    question: str | None = None
    """For a question that got no answer, its question: which lookup it is, of those its page
    asks."""

    def __str__(self) -> str:
        where = self.path if self.line is None else f"{self.path}:{self.line}"
        return f"{where}: {self.message}"


@dataclass(frozen=True)
class LintReport:
    errors: tuple[Finding, ...]
    """Problems that fail the run."""
    warnings: tuple[Finding, ...] = ()
    """Problems that don't: recorded with the run, and handed to the next consolidation."""
    engaged_days: Mapping[str, Sequence[date]] = field(default_factory=dict)
    """For each slug the owner has engaged with, the days that show it (`engaged_days` in
    `engagement.py`): what the warnings went by, for whoever tells a session the same."""


@dataclass(frozen=True)
class WikiFile:
    """A Markdown file in the wiki's layout, and its lines."""

    path: str
    """Relative to the wiki, such as `days/2026-10-05.md`."""
    lines: tuple[str, ...]

    @property
    def is_day_log(self) -> bool:
        return self.path.startswith(f"{DAYS}/")


type Rule = Callable[[WikiFile, L0Metadata], Iterator[Finding]]
"""A check of one file, given L0's metadata."""


STALE_LATER_DAYS = 1
"""Unless configured otherwise, the days a page is linked on after its last update before
dreaming is offered it as stale. One: a page that an observation linked after it was last
updated is the shape of the stale cross-page state the wiki has answered wrongly from (the
v0.12.1 verdict), and the scale eval wiki holds no page linked on three later days. A stale
page that turns out fine is dismissed, and held back until it changes."""
QUIET_DAYS = 90
"""Unless configured otherwise, how long an active page may go unlinked before dreaming is
offered it as quiet."""
FACT_RECHECK_DAYS = 7
"""Unless configured otherwise, how old an external fact is before a date near on its page has
dreaming offered it for a check again: a week, so that a schedule that changed is caught
before the day. The research step's reuse window can't undo it, whatever either is set to: a
fact asked again is answered only by a lookup newer than the fact (`lookups.settled`)."""
FACT_NEAR_DAYS = 14
"""Unless configured otherwise, how near a date on an external fact's page must be, counting
from today, for the fact to be checked again before it: two weeks."""
FACT_OLD_DAYS = 180
"""Unless configured otherwise, how old an external fact is before dreaming is offered it
whatever its page holds: half a year."""


@dataclass(frozen=True)
class Thresholds:
    """What the warnings, and dreaming's other candidates, measure against."""

    today: date
    """The day the run is told it is, in the owner's time zone."""
    page_threshold: int
    """The distinct days a slug is linked on before it should have a page."""
    loop_age_days: int
    """How long a loop may stay open before it's flagged."""
    stale_later_days: int = STALE_LATER_DAYS
    """The distinct days, after a page's `updated` date and up to `today`, that observations
    link the page's slug on before the page is flagged as stale. Lint has no warning for it;
    it is a candidate for dreaming (`pa_core.librarian.candidates`)."""
    quiet_days: int = QUIET_DAYS
    """The days since an observation last linked an active page's slug, counting none after
    `today`, at which the page is flagged as quiet. A candidate for dreaming too."""
    fact_recheck_days: int = FACT_RECHECK_DAYS
    """How old an external fact is, by the day it was retrieved, before a date within
    `fact_near_days` on its page flags it for a check again. A candidate for dreaming too."""
    fact_near_days: int = FACT_NEAR_DAYS
    """How many days from `today` a loop on a fact's page may be due, or a day log linking
    the page may be dated, for the date to be near."""
    fact_old_days: int = FACT_OLD_DAYS
    """How old an external fact is before it is flagged whatever its page holds."""


def lint(
    tree: Path,
    *,
    l0: L0Metadata,
    owner: Owner,
    thresholds: Thresholds,
    resolving: bool = False,
    facts: ExternalFacts = NO_FACTS,
) -> LintReport:
    """Lints the wiki at `tree` against `l0`, the metadata of every episode in L0, for
    `owner`, and its fact lines against `facts`, what the research log's answers say they are.
    Without the log, a fact line is an error: it cites an answer lint can't find.

    `resolving` is for a consolidation session's own lint, and nothing else: an answered line
    in `proposals.md` passes it, held to every rule an answered proposal has. That is how a
    proposal the session resolved stands until the host files it (`wiki.file_proposals`),
    before the run's last lint, which fails one as every other lint does.
    """
    files: list[WikiFile] = []
    errors = list(_layout(tree, files))
    for file in files:
        for rule in _RULES:
            errors.extend(rule(file, l0))
    errors.extend(_proposals(files, tree, l0, owner, resolving=resolving))
    found = pages(tree)
    errors.extend(_identifiers(found, l0, owner))
    errors.extend(_held_to_the_log(found, facts))
    errors.extend(_asked_later(found, thresholds.today))
    engaged = engaged_days(tree, l0, owner)
    warnings = [
        *_orphans(files, found),
        *_aging_loops(loop_lines(tree, found, strict=True), thresholds),
        *_duplicate_candidates(found),
        *_slugs_without_pages(
            tree, found, thresholds, engaged, still_retired(read_retired(tree), engaged)
        ),
        *_unanswered(found),
    ]
    return LintReport(errors=tuple(errors), warnings=tuple(warnings), engaged_days=engaged)


def external_fact_findings(tree: Path, facts: ExternalFacts) -> tuple[Finding, ...]:
    """Lint's errors about external facts, and no other: each `[web:…]` in the wiki at `tree`
    stands at the end of a well-formed fact line in a page's External facts section, and each
    fact line is `facts`' exactly.

    For a wiki whose other rules were held when it was written, perhaps by another version's
    lint, such as a cut's: what holds it to the research log it was written from.
    """
    files: list[WikiFile] = []
    for _ in _layout(tree, files):
        pass
    found = pages(tree)
    misplaced = [finding for file in files for finding in _misplaced_web_citations(file)]
    malformed = [
        finding
        for page in found
        for section in page.sections
        if section.name == EXTERNAL_FACTS
        for number, line in section.lines
        if (finding := _malformed_fact(page.path, number, line)) is not None
    ]
    return (*misplaced, *malformed, *_held_to_the_log(found, facts))


_NOT_IN_LAYOUT = (
    f"isn't part of the wiki's layout: only {', '.join((INDEX, *ROOT_FILES))}, and Markdown in "
    "days/, people/, orgs/, and topics/"
)


def _layout(tree: Path, files: list[WikiFile]) -> Iterator[Finding]:
    """Findings about anything outside the layout; the files inside it go into `files`."""
    for entry in sorted(tree.iterdir()):
        if entry.name in (INDEX, *ROOT_FILES) and entry.is_file() and not entry.is_symlink():
            yield from _read(entry, entry.name, files)
        elif entry.name in FOLDERS and entry.is_dir() and not entry.is_symlink():
            yield from _folder(entry, files)
        else:
            yield _misplaced(entry, entry.name)


def _folder(folder: Path, files: list[WikiFile]) -> Iterator[Finding]:
    for entry in sorted(folder.iterdir()):
        path = f"{folder.name}/{entry.name}"
        if entry.is_symlink() or not entry.is_file():
            yield _misplaced(entry, path)
        elif entry.name.lower() == "claude.md":
            yield Finding(path, "a CLAUDE.md is never allowed in the wiki")
        elif folder.name == DAYS and day_of(entry.name) is None:
            yield Finding(path, "isn't a day log: day logs are named YYYY-MM-DD.md")
        elif folder.name != DAYS and not is_page_name(entry.name):
            yield Finding(path, "isn't a page: pages are named <slug>.md")
        else:
            yield from _read(entry, path, files)


def _misplaced(entry: Path, path: str) -> Finding:
    if entry.is_symlink():
        return Finding(path, "is a symbolic link; the wiki holds only files")
    if entry.name.lower() == "claude.md":
        return Finding(path, "a CLAUDE.md is never allowed in the wiki")
    if entry.is_dir() and path.count("/"):
        return Finding(path, "is a directory; the wiki's folders hold only Markdown files")
    return Finding(path, _NOT_IN_LAYOUT)


def _read(entry: Path, path: str, files: list[WikiFile]) -> Iterator[Finding]:
    try:
        text = entry.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        yield Finding(path, "isn't UTF-8 text")
        return
    files.append(WikiFile(path, tuple(text.splitlines())))


def _observations(file: WikiFile, l0: L0Metadata) -> Iterator[Finding]:
    """A day log holds only observation lines."""
    if not file.is_day_log:
        return
    for number, line in enumerate(file.lines, start=1):
        if line.strip() and parse_observation(line) is None and not NEEDS_LOOKUP.search(line):
            yield Finding(
                file.path,
                "malformed observation: expected `- <one line linking a [[slug]]> "
                f"[ep:<episode_id>]`, got {line!r}",
                number,
            )


def _cited_episodes_exist(file: WikiFile, l0: L0Metadata) -> Iterator[Finding]:
    """Every citation names an episode in L0."""
    for number, line in enumerate(file.lines, start=1):
        for episode_id in citations(line):
            if episode_id not in l0.episode_ids:
                yield Finding(file.path, f"cites {episode_id}, which isn't in L0", number)


def _pages(file: WikiFile, l0: L0Metadata) -> Iterator[Finding]:
    """A page follows its type's schema: frontmatter, sections, and line formats."""
    folder = file.path.partition("/")[0]
    if folder not in PAGE_TYPES:
        return
    slug = file.path.rpartition("/")[2].removesuffix(".md")
    if f"{slug}.md" in (INDEX, *ROOT_FILES):
        yield Finding(
            file.path,
            f"a page can't be named `{slug}`: {slug}.md is a file at the wiki's top level, and "
            f"[[{slug}]] links it",
        )
    elif f"{slug}.md" == ACTION_ITEMS:
        yield Finding(
            file.path,
            f"a page can't be named `{slug}`: {slug}.md is the wiki view's action items page, "
            f"and [[{slug}]] links it",
        )
    elif f"{slug}.md" == LOOKUPS:
        yield Finding(
            file.path,
            f"a page can't be named `{slug}`: {slug}.md is the wiki view's lookups page, and "
            f"[[{slug}]] links it",
        )
    try:
        page = read_page(file.path, "\n".join(file.lines))
    except PageFormatError as error:
        yield Finding(file.path, f"bad frontmatter: {error.message}", error.line)
        return
    page_type = PAGE_TYPES[folder]
    for problem in _frontmatter_problems(page.fields, page_type):
        yield Finding(file.path, f"bad frontmatter: {problem}", 1)
    yield from _sections(page, page_type)
    yield from _section_lines(page)


def _frontmatter_problems(fields: Mapping[str, FieldValue], page_type: PageType) -> Iterator[str]:
    identifiers = page_type.list_field
    expected = page_type.fields
    for key in expected:
        if key not in fields:
            yield f"`{key}` is missing"
    for key in fields:
        if key not in expected:
            yield f"`{key}` isn't a field of a {page_type.type} page"
    if "type" in fields and fields["type"] != page_type.type:
        yield (
            f"`type` is {fields['type']!r}, but pages in {page_type.folder}/ are "
            f"{page_type.type} pages"
        )
    statuses = page_type.statuses
    if "status" in fields and fields["status"] not in statuses:
        yield f"`status` is {fields['status']!r}, not one of {', '.join(statuses)}"
    summary = fields.get("summary")
    if "summary" in fields and not (isinstance(summary, str) and summary):
        yield "`summary` must be one line of text"
    if isinstance(summary, str) and (placeholder := PLACEHOLDER.search(summary)):
        yield f"`summary` still holds the template's placeholder {placeholder[0]}"
    aliases = fields.get("aliases")
    for alias in aliases if isinstance(aliases, tuple) else ():
        if placeholder := PLACEHOLDER.search(alias):
            yield f"`aliases` still holds the template's placeholder {placeholder[0]}"
    updated = fields.get("updated")
    if "updated" in fields and not (isinstance(updated, str) and _is_date(updated)):
        yield f"`updated` must be a date, YYYY-MM-DD, not {updated!r}"
    for key in ("aliases", *([identifiers] if identifiers else [])):
        if key in fields and not isinstance(fields[key], tuple):
            yield f"`{key}` must be a list, such as [a, b] or []"


def _sections(page: Page, page_type: PageType) -> Iterator[Finding]:
    """A page has its type's sections, in order, and may have `## External facts` after them,
    holding at least one line."""
    expected = page_type.sections
    names = tuple(section.name for section in page.sections)
    others = tuple(name for name in names if name != EXTERNAL_FACTS)
    asking = [section for section in page.sections if section.name == EXTERNAL_FACTS]
    if others == expected and len(asking) == 1 and names[-1] != EXTERNAL_FACTS:
        yield Finding(
            page.path,
            f"`## {EXTERNAL_FACTS}` isn't last: it comes after every other section, "
            f"`## {expected[-1]}` included",
            asking[0].line,
        )
    elif names not in (expected, (*expected, EXTERNAL_FACTS)):
        line = page.sections[0].line if page.sections else None
        yield Finding(
            page.path,
            f"wrong sections for a {page_type.type} page: expected "
            f"{', '.join(f'`## {name}`' for name in expected)}, in that order, and "
            f"`## {EXTERNAL_FACTS}` last if the page asks anything; got "
            f"{', '.join(f'`## {name}`' for name in names) or 'none'}",
            line,
        )
    for section in asking:
        if not section.lines:
            yield Finding(
                page.path,
                f"an empty `## {EXTERNAL_FACTS}` section: it holds at least one question line; "
                "remove the heading when the page asks nothing",
                section.line,
            )
    for number, line in page.preamble:
        if number != page.preamble[0][0] or not line.startswith("# "):
            yield Finding(
                page.path,
                f"text before its first section: only a `# <title>` line may come before "
                f"the sections, got {line!r}",
                number,
            )
        elif placeholder := PLACEHOLDER.search(line):
            yield Finding(
                page.path,
                f"its title still holds the template's placeholder {placeholder[0]}",
                number,
            )


def _section_lines(page: Page) -> Iterator[Finding]:
    for section in page.sections:
        for number, line in section.lines:
            if section.name == EXTERNAL_FACTS:
                yield from _external_fact(page.path, number, line)
            elif section.name == DECISIONS and parse_decision(line) is None:
                yield Finding(
                    page.path,
                    f"malformed decision: expected `{DECISION_FORMAT}`, got {line!r}",
                    number,
                )
            elif section.name == OPEN_LOOPS and parse_loop(line) is None:
                yield _malformed_loop(page.path, number, line)
            elif (
                section.name not in (DECISIONS, OPEN_LOOPS)
                and not line.startswith("#")
                and not NEEDS_LOOKUP.search(line)
                and not WEB_CITATION.search(line)
                and not citations(line)
            ):
                yield Finding(
                    page.path,
                    "a line without a citation: every line cites the episodes it came from, as "
                    f"[ep:<episode_id>]; got {line!r}",
                    number,
                )


def _external_fact(path: str, number: int, line: str) -> Iterator[Finding]:
    """A line of a page's External facts section is a fact line, which `_held_to_the_log`
    holds to the research log, or a question line whose question may leave the devbox
    (`lookups.question_problems`)."""
    if parse_fact(line) is not None:
        return
    question = parse_question(line)
    if question is None and (malformed := _malformed_fact(path, number, line)) is not None:
        yield malformed
    elif question is None and not NEEDS_LOOKUP.match(line, 2):
        yield Finding(
            path,
            f"neither a question line nor a fact line: expected `{QUESTION_FORMAT}`, or a fact "
            f"line the host wrote, `{FACT_FORMAT}`; got {line!r}",
            number,
        )
    elif question is None and not citations(line):
        yield Finding(
            path,
            "a question line citing no episode: it cites the episodes that raise it, as "
            f"`{QUESTION_FORMAT}`; got {line!r}",
            number,
        )
    elif question is None:
        yield Finding(
            path, f"malformed question line: expected `{QUESTION_FORMAT}`, got {line!r}", number
        )
    else:
        for problem in question_problems(question.question):
            yield Finding(
                path, f"a question out of form: {problem}; got {question.question!r}", number
            )


def _malformed_fact(path: str, number: int, line: str) -> Finding | None:
    """For a line of a page's External facts section that cites a lookup without being a fact
    line, what is wrong with it."""
    if parse_fact(line) is not None or not WEB_CITATION.search(line):
        return None
    return Finding(
        path,
        f"a malformed fact line: expected `{FACT_FORMAT}`, got {line!r}: the host writes a "
        "fact line from the research log, and no session writes or rewords one; remove it",
        number,
    )


def _markers(file: WikiFile, l0: L0Metadata) -> Iterator[Finding]:
    """A lookup's marker, `[needs lookup: …]`, stands only at the start of a question line, in
    a page's External facts section, which `_pages` checks: anywhere else, a day log
    included, it is an error. The index is the host's, and shows a page's summary as it is."""
    if file.path == INDEX:
        return
    asking = _question_lines(file)
    for number, line in enumerate(file.lines, start=1):
        if number in asking or not NEEDS_LOOKUP.search(line):
            continue
        if file.is_day_log:
            yield Finding(
                file.path,
                "a question in a day log: a day log holds only observations; a question goes "
                f"on its page, in `## {EXTERNAL_FACTS}`, and only consolidation asks one",
                number,
            )
        else:
            yield Finding(
                file.path,
                "a `[needs lookup: …]` outside a question line: a question goes on a line of "
                f"its own in its page's `## {EXTERNAL_FACTS}` section, last on the page, as "
                f"`{QUESTION_FORMAT}`, and nowhere else",
                number,
            )


def _web_citations(file: WikiFile, l0: L0Metadata) -> Iterator[Finding]:
    """A lookup's citation, `[web:…]`, stands only at the end of a fact line, in a page's
    External facts section, which `_pages` checks: anywhere else, a day log included, it is an
    error, so web text never reaches the rest of the wiki. The index is the host's, and shows
    a page's summary as it is."""
    return _misplaced_web_citations(file)


def _misplaced_web_citations(file: WikiFile) -> Iterator[Finding]:
    if file.path == INDEX:
        return
    section = _question_lines(file)
    for number, line in enumerate(file.lines, start=1):
        if number in section or not WEB_CITATION.search(line):
            continue
        if file.is_day_log:
            yield Finding(
                file.path,
                "a `[web:…]` in a day log: a day log holds only observations of episodes; what "
                f"a lookup found stands on its page, in `## {EXTERNAL_FACTS}`, as the host wrote "
                "it",
                number,
            )
        else:
            yield Finding(
                file.path,
                "a `[web:…]` outside a fact line: what a lookup found stands only on the fact "
                f"line the host wrote, in its page's `## {EXTERNAL_FACTS}` section, and never "
                "rests anything else on the page; remove the citation",
                number,
            )


def _held_to_the_log(found: Iterable[Page], facts: ExternalFacts) -> Iterator[Finding]:
    """Each fact line is the research log's, exactly: its lookup's answer, as the host wrote
    it, and the day it was retrieved. So no session invents or rewords one."""
    for page in found:
        for section in page.sections:
            if section.name != EXTERNAL_FACTS:
                continue
            for number, line in section.lines:
                fact = parse_fact(line)
                if fact is None:
                    continue
                logged = facts.get(fact.lookup)
                if logged is None:
                    yield Finding(
                        page.path,
                        f"a fact line citing {fact.lookup}, which the research log holds no "
                        "answer for: the host writes a fact line from the log alone, and no "
                        "session writes one; remove it",
                        number,
                    )
                    continue
                if fact.answer != logged.answer:
                    yield Finding(
                        page.path,
                        f"a fact line whose text isn't the research log's for {fact.lookup}: "
                        "no session rewords a fact line; put it back exactly as "
                        f"{logged.line!r}, or remove it",
                        number,
                    )
                if fact.retrieved != logged.retrieved:
                    yield Finding(
                        page.path,
                        f"a fact line whose date isn't the research log's for {fact.lookup}: "
                        "no session redates a fact line; put it back exactly as "
                        f"{logged.line!r}, or remove it",
                        number,
                    )


def _asked_later(found: Iterable[Page], today: date) -> Iterator[Finding]:
    """A question line's asked date is the day it was asked, never a day after `today`: a
    wrong year, or an event's date copied, would leave its failed lookups uncounted. What is
    said holds the dates alone, so the finding stays the same when the host marks the line."""
    for page in found:
        for section in page.sections:
            if section.name != EXTERNAL_FACTS:
                continue
            for number, line in section.lines:
                question = parse_question(line)
                if question is not None and question.asked > today:
                    yield Finding(
                        page.path,
                        f"a question line asked {question.asked.isoformat()}, a day after "
                        f"today ({today.isoformat()}): its asked date is the day it was asked; "
                        "write the day it was asked, or today's",
                        number,
                    )


def _unanswered(found: Iterable[Page]) -> Iterator[Finding]:
    """A question line the host marked `no answer`: its lookup found nothing, or failed on its
    last night, and it isn't sent again as it stands. A question waiting to be sent is no
    warning."""
    for page in found:
        section = page.section(EXTERNAL_FACTS)
        for number, line in section.lines if section else ():
            question = parse_question(line)
            if question is None or question.no_answer is None:
                continue
            yield Finding(
                page.path,
                f"a question that got no answer: asked {question.asked.isoformat()}, and marked "
                f"no answer {question.no_answer.isoformat()}",
                number,
                kind=CandidateKind.NEEDS_LOOKUP,
                pages=(page.path,),
                question=question.question,
            )


def _question_lines(file: WikiFile) -> set[int]:
    """The numbers of the lines in a page's External facts section: none for a file that
    isn't a page, or a page whose frontmatter can't be read."""
    if file.path.partition("/")[0] not in PAGE_TYPES:
        return set()
    try:
        page = read_page(file.path, "\n".join(file.lines))
    except PageFormatError:
        return set()
    return {
        number
        for section in page.sections
        if section.name == EXTERNAL_FACTS
        for number, _ in section.lines
    }


def _malformed_loop(path: str, number: int, line: str) -> Finding:
    return Finding(path, f"malformed loop: expected `{LOOP_FORMAT}`, got {line!r}", number)


def _identifiers(pages: Iterable[Page], l0: L0Metadata, owner: Owner) -> Iterator[Finding]:
    """A page's addresses and domains are in L0's metadata, none is on two pages, none of
    its addresses is the owner's, and a person's aren't all automated mailboxes."""
    known = {PERSON: l0.addresses, ORGANIZATION: l0.domains}
    owners = owner.addresses
    listed: dict[tuple[str, str], str] = {}
    """The page listing each identifier first, by its field and its lowercase form."""
    for page in pages:
        page_type = page.page_type
        key = page_type.list_field
        for value in page.identifiers:
            identifier = value.strip().lower()
            if identifier not in known.get(page_type, frozenset()):
                yield Finding(
                    page.path,
                    f"`{key}` lists {value}, which isn't in L0's metadata: identifiers are "
                    "copied from the identity table, never made up",
                    1,
                )
            if page_type is PERSON and identifier in owners:
                yield Finding(
                    page.path,
                    f"`{key}` lists {value}, one of the owner's addresses: the owner is `me`, "
                    "never on a page",
                    1,
                )
            first = listed.setdefault((str(key), identifier), page.path)
            if first != page.path:
                yield Finding(
                    page.path,
                    f"`{key}` lists {value}, which {first} lists too: {page_type.identifier} "
                    "belongs on one page",
                    1,
                )
        if (
            page_type is PERSON
            and page.identifiers
            and all(is_automated_mailbox(value) for value in page.identifiers)
        ):
            yield Finding(
                page.path,
                f"`{key}` lists only automated mailboxes ({', '.join(page.identifiers)}): an "
                "automated mailbox never gets a person page; what it sends belongs on its "
                "organization's page or its topic's",
                1,
            )


def _proposals(
    files: Sequence[WikiFile], tree: Path, l0: L0Metadata, owner: Owner, *, resolving: bool
) -> Iterator[Finding]:
    """The proposals follow their schema, every line of both files: `proposals.md`
    (`_PROPOSALS_PAGE`) and `proposals-answered.md` (`_ANSWERED_PAGE`), each holding only its
    fixed title and proposal lines, each proposal with its own id across both files, short
    plain text, and, while it's open, links that go to pages. An answered one cites one of
    `owner`'s chat exchanges last: only the owner's word closes a proposal.

    A proposal reaches the owner in the librarian's voice, so its text can't carry a link or a
    paragraph of someone else's. A link goes to a page when its slug is a page's, or an alias
    the host is about to rewrite to its page's (`links.py`), or a retired slug (`retired.md`
    lists it): the page a proposal is about may be retired while it waits for its answer. An
    answered proposal is history:
    its links stay as written, whatever became of the pages.
    """
    by_path = {file.path: file for file in files}
    proposals, answered = by_path.get(PROPOSALS), by_path.get(ANSWERED_PROPOSALS)
    if proposals is None and answered is None:
        return
    resolvable = {page.slug for page in pages(tree)} | alias_targets(tree).keys()
    # A retired slug's link stays good: the proposal may be what brings its page back.
    resolvable |= read_retired(tree).keys()
    lines = _ProposalLines(resolvable, l0, l0.owner_exchanges(owner))
    # The answered page first: it is history, so of two lines with one id, the one to put
    # right is the proposals page's.
    if answered is not None:
        yield from _proposal_lines(answered, _ANSWERED_PAGE, lines)
    if proposals is not None:
        yield from _proposal_lines(proposals, _PROPOSALS_PAGE, lines, resolving=resolving)


@dataclass
class _ProposalLines:
    """What every well-formed proposal line is held to, whichever file it is in."""

    resolvable: Collection[str]
    """The slugs a link may go to."""
    l0: L0Metadata
    owners_word: Collection[str]
    """The owner's chat exchanges."""
    first: dict[str, tuple[str, int]] = field(default_factory=dict)
    """The file and line of the first proposal with each id."""

    def check(self, path: str, number: int, proposal: Proposal) -> Iterator[Finding]:
        """Findings about `proposal`, on line `number` of the file at `path`."""
        name = proposal.id
        if name in self.first:
            file, line = self.first[name]
            where = f"line {line}" if file == path else f"line {line} of {file}"
            yield Finding(
                path,
                f"{name} is already the id of the proposal on {where}: every "
                "proposal has an id of its own, and an id is never reused",
                number,
            )
        self.first.setdefault(name, (path, number))
        if proposal.length > PROPOSAL_TEXT_LIMIT:
            yield Finding(
                path,
                f"{name}'s text is {proposal.length} characters, more than the "
                f"{PROPOSAL_TEXT_LIMIT} a proposal may have: ask one short question",
                number,
            )
        # Only within the limit: the address pattern takes time quadratic in the text's
        # length, and a text over it is refused already.
        if proposal.length <= PROPOSAL_TEXT_LIMIT and (url := WEB_ADDRESS.search(proposal.text)):
            yield Finding(
                path,
                f"{name}'s text holds a URL ({url[0]}): a proposal is plain text, linking only "
                "pages, as [[slug]]",
                number,
            )
        for slug in dict.fromkeys(proposal.links if proposal.is_open else ()):
            if slug not in self.resolvable:
                yield Finding(
                    path,
                    f"{name} links [[{slug}]], which has no page: an open proposal links only "
                    "the pages it is about",
                    number,
                )
        # A citation that isn't in L0 at all is the citations rule's to report.
        last = proposal.citations[-1]
        if not proposal.is_open and last in self.l0.episode_ids and last not in self.owners_word:
            yield Finding(
                path,
                f"{name} is answered, but its last citation, {last}, isn't one of the owner's "
                "chat exchanges: only the owner's answer in chat resolves a proposal, cited "
                "last",
                number,
            )


def _malformed_proposal(path: str, number: int, line: str) -> Finding:
    return Finding(path, f"malformed proposal: expected `{PROPOSAL_FORMAT}`, got {line!r}", number)


def _wrong_title(path: str, number: int, title: str, line: str) -> Finding:
    # The owner reads the file whole, so no line of it is free text.
    return Finding(path, f"its title is `{title}`, and nothing else, got {line!r}", number)


@dataclass(frozen=True)
class _ProposalsFile:
    """One of the two proposals files, as `_proposal_lines` holds it to its one meaning."""

    title: str
    """Its fixed title, the one line it may hold before its proposals."""
    page: str
    """What the file is called."""
    holds: str
    """The lines it may have."""
    holds_open: bool
    """Whether its proposals are the open ones, or the answered ones."""
    misfiled: str
    """What's wrong with a proposal that belongs in the other file, said after its id."""


_PROPOSALS_PAGE = _ProposalsFile(
    PROPOSALS_TITLE,
    "the proposals page",
    "open proposal lines",
    holds_open=True,
    misfiled=(
        "is answered: the proposals page holds only open proposals; an answered one is kept "
        f"in `{ANSWERED_PROPOSALS}`, which the host alone writes"
    ),
)
"""`proposals.md` holds only its title and open proposal lines: no section heading, and no
answered proposal, which the host keeps in `proposals-answered.md` (`wiki.file_proposals`)."""
_ANSWERED_PAGE = _ProposalsFile(
    ANSWERED_PROPOSALS_TITLE,
    "the answered page",
    "answered proposal lines",
    holds_open=False,
    misfiled=(
        "is open: the answered page holds only answered proposals; an open one is listed in "
        f"`{PROPOSALS}`"
    ),
)
"""`proposals-answered.md` holds only its title and answered proposal lines: no open
proposal, which belongs in `proposals.md`, and no section heading. The host writes it
(`wiki.file_proposals`), so lint fails only a file someone else changed."""


def _proposal_lines(
    file: WikiFile, kind: _ProposalsFile, lines: _ProposalLines, *, resolving: bool = False
) -> Iterator[Finding]:
    """`file`, the proposals file of `kind`, holds only its title, as its first line if at
    all, and well-formed proposal lines (`lines.check`), none of them one that belongs in the
    other file. Unless `resolving`: a consolidation session resolves a proposal where it
    stands, so its own lint lets an answered line stand in `proposals.md`."""
    started = False
    for number, line in enumerate(file.lines, start=1):
        if not line.strip():
            continue
        if line.startswith("## "):
            yield Finding(
                file.path,
                f"a section heading: {kind.page} holds only its title, `{kind.title}`, and "
                f"{kind.holds}, got {line!r}",
                number,
            )
        elif not started and line.startswith("# "):
            if not is_title(line, kind.title):
                yield _wrong_title(file.path, number, kind.title, line)
        elif (proposal := parse_proposal(line)) is None:
            yield _malformed_proposal(file.path, number, line)
        else:
            if proposal.is_open != kind.holds_open and not resolving:
                yield Finding(file.path, f"{proposal.id} {kind.misfiled}", number)
            yield from lines.check(file.path, number, proposal)
        started = True


def _retired(file: WikiFile, l0: L0Metadata) -> Iterator[Finding]:
    """`retired.md` holds only retirement lines, each slug once, after an optional
    `# <title>` line. The host writes it (`retirement.py`), so this fails only a file someone
    else changed."""
    if file.path != RETIRED:
        return
    first: dict[str, int] = {}
    """The line each slug is first listed on."""
    titled = False
    for number, line in enumerate(file.lines, start=1):
        if not line.strip():
            continue
        if line.startswith("# ") and not titled and not first:
            titled = True
            continue
        retirement = parse_retirement(line)
        if retirement is None:
            yield Finding(
                RETIRED,
                f"malformed retirement: expected `{RETIREMENT_FORMAT}`, got {line!r}",
                number,
            )
        elif retirement.slug in first:
            yield Finding(
                RETIRED,
                f"{retirement.slug} is already listed, on line {first[retirement.slug]}: a "
                "retired slug is listed once",
                number,
            )
        else:
            first[retirement.slug] = number


def _own_tasks(file: WikiFile, l0: L0Metadata) -> Iterator[Finding]:
    """`own-tasks.md` holds only its title, as its first line if at all, and well-formed loop
    lines that are own tasks. Sessions write it, and the owner reads it whole in the wiki
    view, so no line of it is free text; a loop with another party has a page to go on."""
    if file.path != OWN_TASKS:
        return
    started = False
    for number, line in enumerate(file.lines, start=1):
        if not line.strip():
            continue
        if not started and line.startswith("# "):
            if not is_title(line, OWN_TASKS_TITLE):
                yield _wrong_title(file.path, number, OWN_TASKS_TITLE, line)
        elif (loop := parse_loop(line)) is None:
            yield _malformed_loop(file.path, number, line)
        elif not is_own_task(loop):
            other = loop.owed_to if loop.owed_by == OWNER else loop.owed_by
            yield Finding(
                file.path,
                f"a loop with another party: `{OWN_TASKS}` holds only own tasks, "
                f"`{OWNER} → {OWNER}`. A loop with [[{other}]] goes on its topic's page, or else "
                f"on [[{other}]]'s; got {line!r}",
                number,
            )
        started = True


# Warnings


def _orphans(files: Sequence[WikiFile], pages: Sequence[Page]) -> Iterator[Finding]:
    """A page no other page and no day log links to. The files at the wiki's top level don't
    count: the index lists every page, and a proposal about a page doesn't place it."""
    linked_from: dict[str, set[str]] = defaultdict(set)
    for file in files:
        if "/" in file.path:
            for line in file.lines:
                for slug in links(line):
                    linked_from[slug].add(file.path)
    for page in pages:
        if not linked_from[page.slug] - {page.path}:
            yield Finding(
                page.path,
                f"an orphan page: nothing in the wiki links [[{page.slug}]]",
                kind=CandidateKind.ORPHAN,
                pages=(page.path,),
            )


def _aging_loops(loops: Iterable[LoopLine], thresholds: Thresholds) -> Iterator[Finding]:
    """An open loop past the date it was given as due, or open longer than the loop age, among
    `loops`, the wiki's. A loop is never past due by its estimate, which ages like a loop with
    no date."""
    for held in loops:
        path, number, loop = held.path, held.number, held.loop
        if not loop.is_open:
            continue
        age = (thresholds.today - loop.opened).days
        if loop.due is not None and loop.is_overdue_on(thresholds.today):
            late = (thresholds.today - loop.due).days
            yield Finding(
                path,
                f"a loop past due: due {loop.due}, {late} days ago",
                number,
                kind=CandidateKind.LOOP_PAST_DUE,
                pages=(path,),
                episodes=loop.citations,
            )
        elif age > thresholds.loop_age_days:
            yield Finding(
                path,
                f"a loop open {age} days, more than {thresholds.loop_age_days}: is it "
                "settled, or still owed?",
                number,
                kind=CandidateKind.LOOP_AGING,
                pages=(path,),
                episodes=loop.citations,
            )


def _duplicate_candidates(pages: Sequence[Page]) -> Iterator[Finding]:
    """Two pages that may be one: a shared alias, an alias that's another page's slug or name,
    or near-identical slugs."""
    aliased: dict[str, str] = {}
    """The first page with each alias, by its folded form."""
    for page in pages:
        for alias in dict.fromkeys(_folded(a) for a in page.aliases):
            first = aliased.setdefault(alias, page.path)
            if first != page.path:
                yield Finding(
                    page.path,
                    f"a duplicate candidate: it shares the alias {alias} with {first}",
                    kind=CandidateKind.DUPLICATE,
                    pages=(page.path, first),
                )
    by_slug = {page.slug: page for page in pages}
    by_name = {_folded(page.title): page for page in pages if page.title}
    for page in pages:
        for alias in dict.fromkeys(page.aliases):
            named = by_slug.get(slugify(alias))
            if named is not None and named is not page:
                yield Finding(
                    page.path,
                    f"a duplicate candidate: its alias {alias} is the slug of {named.path}",
                    kind=CandidateKind.DUPLICATE,
                    pages=(page.path, named.path),
                )
                continue
            named = by_name.get(_folded(alias))
            if named is not None and named is not page:
                yield Finding(
                    page.path,
                    f"a duplicate candidate: its alias {alias} is the name of {named.path}",
                    kind=CandidateKind.DUPLICATE,
                    pages=(page.path, named.path),
                )
    for index, page in enumerate(pages):
        for other in pages[:index]:
            if _nearly(page.slug, other.slug):
                yield Finding(
                    page.path,
                    f"a duplicate candidate: its slug is nearly {other.path}'s",
                    kind=CandidateKind.DUPLICATE,
                    pages=(page.path, other.path),
                )


def _folded(name: str) -> str:
    return " ".join(name.split()).casefold()


def _nearly(first: str, second: str) -> bool:
    """Whether two slugs are the same but for hyphens, or one letter (`david-kim-2`)."""
    a, b = first.replace("-", ""), second.replace("-", "")
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    short, long = sorted((a, b), key=len)
    index = next(
        (i for i, (x, y) in enumerate(zip(short, long, strict=False)) if x != y), len(short)
    )
    return short[index:] == long[index + 1 :]


def _slugs_without_pages(
    tree: Path,
    pages: Sequence[Page],
    thresholds: Thresholds,
    engaged: Collection[str],
    retired: Collection[str],
) -> Iterator[Finding]:
    """A slug the owner has engaged with, linked on enough days to need a page, that has none.

    An unengaged slug is left alone: a person the owner never engaged with gets no page at
    the threshold, and before a slug has a page nothing here tells a person's from an
    organization's. So is one of the `retired`, the slugs whose retirement stands
    (`retirement.py`): dreaming cleared its page, and the owner hasn't engaged with it since.
    """
    with_pages = {page.slug for page in pages}
    for slug, days in sorted(linked_days(tree).items()):
        if slug not in engaged or slug in retired:
            continue
        if len(days) >= thresholds.page_threshold and slug not in with_pages:
            yield Finding(
                f"{DAYS}/{days[-1].isoformat()}.md",
                f"`{slug}` is linked on {len(days)} days, reaching the page threshold of "
                f"{thresholds.page_threshold}, but has no page",
                kind=CandidateKind.SLUG_WITHOUT_PAGE,
                slug=slug,
            )


def _is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return len(text) == 10


_RULES: tuple[Rule, ...] = (
    _observations,
    _pages,
    _markers,
    _web_citations,
    _cited_episodes_exist,
    _retired,
    _own_tasks,
)
