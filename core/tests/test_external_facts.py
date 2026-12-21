"""External facts on pages: lint holds every fact line to the research log, and the host holds
a session to the fact lines that stood before it (#219).

Through lint's entry point, given the log's answered records (`ExternalFacts`) as it is given
L0's metadata, and through the host's check of a session, given the wiki before and after it
(`session.placed_facts`, `session.written_fact_findings`). Everything here is fictional.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime
from itertools import combinations, product
from pathlib import Path

import pytest

from pa_core.action_items import action_items_page
from pa_core.librarian.lint import LintReport, Thresholds, external_fact_findings, lint
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research_log import ExternalFacts, Lookup, Outcome, Source
from pa_core.librarian.session import placed_facts, written_fact_findings
from pa_core.librarian.wiki import pages, read_loops, read_page
from pa_core.owner import Owner

DAY = date(2027, 3, 30)
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
EPISODE = "gmail_2222222222222222"
L0 = L0Metadata(episode_ids=frozenset({EPISODE}), addresses=frozenset())


def answered(id: str, answer: str, retrieved: date, question: str = "A question?") -> Lookup:
    return Lookup(
        id=id,
        question=question,
        sent_at=datetime(2027, 3, 28, 8, tzinfo=UTC),
        outcome=Outcome.ANSWERED,
        answer=answer,
        retrieved=retrieved,
        sources=(Source(title="About", url="https://summit.example.com/about"),),
    )


ROOFER = answered(
    "W12",
    "Summit Roofing is a residential roofing contractor based in Franklin, Tennessee.",
    date(2027, 3, 28),
    "What kind of business is Summit Roofing in Franklin, Tennessee?",
)
LOG = ExternalFacts.of(
    [
        ROOFER,
        Lookup(
            id="W13",
            question="Is Summit Roofing open on Sundays?",
            sent_at=datetime(2027, 3, 29, 8, tzinfo=UTC),
            outcome=Outcome.NO_ANSWER,
        ),
    ]
)
"""The research log: one answer, and one lookup that found nothing."""
FACT = (
    "- Summit Roofing is a residential roofing contractor based in Franklin, Tennessee · "
    "retrieved 2027-03-28 [web:W12]"
)
"""W12's fact line, as the host writes it from the log."""
QUESTION = (
    "- [needs lookup: When was Summit Roofing in Franklin, Tennessee founded?] · asked "
    f"2027-03-30 [ep:{EPISODE}]"
)

PAGE = "orgs/summit-roofing.md"
ROOFER_PAGE = f"""\
---
type: organization
aliases: []
status: active
summary: The roofer the owner wrote to.
updated: 2027-03-28
domains: []
---
# Summit Roofing

## Current state
The owner asked for a quote [ep:{EPISODE}].

## Open loops

## Notes

## External facts
{FACT}
"""
DAY_LOG_PATH = "days/2027-03-28.md"
DAY_LOG = f"- The owner asked [[summit-roofing]] for a quote [ep:{EPISODE}]\n"


def wiki(tmp_path: Path, files: dict[str, str]) -> Path:
    tree = tmp_path / "wiki"
    for name, text in {"index.md": "# Index\n", DAY_LOG_PATH: DAY_LOG, **files}.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    return tree


def linted(tmp_path: Path, files: dict[str, str], facts: ExternalFacts = LOG) -> LintReport:
    thresholds = Thresholds(today=DAY, page_threshold=3, loop_age_days=30)
    return lint(wiki(tmp_path, files), l0=L0, owner=OWNER, thresholds=thresholds, facts=facts)


def errors(report: LintReport) -> list[str]:
    return [str(finding) for finding in report.errors]


def test_a_fact_line_that_matches_the_log_lints_clean(tmp_path: Path):
    report = linted(tmp_path, {PAGE: ROOFER_PAGE})

    assert errors(report) == []
    assert report.warnings == ()


def test_a_fact_line_and_a_question_line_share_the_section(tmp_path: Path):
    report = linted(tmp_path, {PAGE: ROOFER_PAGE.replace(FACT, f"{FACT}\n{QUESTION}")})

    assert errors(report) == []


def test_the_fact_line_drops_the_answers_closing_full_stop():
    fact = ROOFER.fact

    assert fact is not None and fact.line == FACT


def topic(title: str, page: str = ROOFER_PAGE) -> str:
    """`page`, an organization's, as a topic's page titled `title`: its fact lines kept."""
    other = page.replace("Summit Roofing\n", f"{title}\n").replace(
        "type: organization", "type: topic"
    )
    return other.replace("domains: []\n", "").replace(
        "## Open loops", "## Decisions\n\n## Open loops"
    )


def test_one_lookup_may_stand_on_two_pages(tmp_path: Path):
    # A question asked on two pages is answered once, and recorded on both.
    report = linted(tmp_path, {PAGE: ROOFER_PAGE, "topics/roof-repair.md": topic("Roof repair")})

    assert errors(report) == []


LINT_ERRORS = {
    "a citation of a lookup outside the section": (
        {PAGE: ROOFER_PAGE.replace("a quote [ep:", "a quote [web:W12] [ep:")},
        f"{PAGE}:12: a `[web:…]` outside a fact line: ",
    ),
    "a fact line in another section": (
        {PAGE: ROOFER_PAGE.replace("## Notes\n", f"## Notes\n{FACT}\n")},
        f"{PAGE}:17: a `[web:…]` outside a fact line: ",
    ),
    "a citation of a lookup in the summary": (
        {PAGE: ROOFER_PAGE.replace("wrote to.", "wrote to [web:W12].")},
        f"{PAGE}:5: a `[web:…]` outside a fact line: ",
    ),
    "a citation of a lookup in a day log": (
        {
            PAGE: ROOFER_PAGE,
            DAY_LOG_PATH: DAY_LOG.replace("quote [ep:", "quote [web:W12] [ep:"),
        },
        f"{DAY_LOG_PATH}:1: a `[web:…]` in a day log: ",
    ),
    "a citation of a lookup in the own-tasks file": (
        {
            PAGE: ROOFER_PAGE,
            "own-tasks.md": (
                "# Own tasks\n\n- [ ] me → me: call the roofer back [web:W12] · promised "
                f"2027-03-28 [ep:{EPISODE}]\n"
            ),
        },
        "own-tasks.md:3: a `[web:…]` outside a fact line: ",
    ),
    "an id the log doesn't hold": (
        {PAGE: ROOFER_PAGE.replace("[web:W12]", "[web:W14]")},
        f"{PAGE}:19: a fact line citing W14, which the research log holds no answer for: ",
    ),
    "an id the log holds no answer for": (
        {PAGE: ROOFER_PAGE.replace("[web:W12]", "[web:W13]")},
        f"{PAGE}:19: a fact line citing W13, which the research log holds no answer for: ",
    ),
    "a fact line whose text differs from the log's": (
        {PAGE: ROOFER_PAGE.replace("residential roofing", "commercial roofing")},
        f"{PAGE}:19: a fact line whose text isn't the research log's for W12: ",
    ),
    "a fact line whose date differs from the log's": (
        {PAGE: ROOFER_PAGE.replace("retrieved 2027-03-28", "retrieved 2027-03-29")},
        f"{PAGE}:19: a fact line whose date isn't the research log's for W12: ",
    ),
    "a fact line citing an episode too": (
        {PAGE: ROOFER_PAGE.replace("[web:W12]", f"[web:W12] [ep:{EPISODE}]")},
        f"{PAGE}:19: a malformed fact line: expected "
        "`- <answer> · retrieved YYYY-MM-DD [web:W<number>]`, ",
    ),
    "a line that is neither a question line nor a fact line": (
        {PAGE: ROOFER_PAGE.replace(FACT, f"- The roofer is local [ep:{EPISODE}]")},
        f"{PAGE}:19: neither a question line nor a fact line: expected ",
    ),
}


@pytest.mark.parametrize("flaw", LINT_ERRORS, ids=list(LINT_ERRORS))
def test_lint_reports_each_flaw_in_an_external_fact_as_one_error(tmp_path: Path, flaw: str):
    files, expected = LINT_ERRORS[flaw]

    [error] = errors(linted(tmp_path, files))

    assert error.startswith(expected), error


@pytest.mark.parametrize("flaw", LINT_ERRORS, ids=list(LINT_ERRORS))
def test_the_rules_for_external_facts_alone_find_what_lint_finds_of_a_lookups_citation(
    tmp_path: Path, flaw: str
):
    files, _expected = LINT_ERRORS[flaw]
    tree = wiki(tmp_path, files)

    found = [str(finding) for finding in external_fact_findings(tree, LOG)]

    # A line that cites no lookup is another rule's: the rules held when a wiki was written.
    cites_a_lookup = "[web:" in "".join(files.values())
    assert found == (errors(linted(tmp_path / "again", files)) if cites_a_lookup else [])


def test_the_rules_for_external_facts_alone_leave_every_other_rule_out(tmp_path: Path):
    uncited = ROOFER_PAGE.replace(f"a quote [ep:{EPISODE}]", "a quote")

    assert errors(linted(tmp_path, {PAGE: uncited})) != []
    assert external_fact_findings(wiki(tmp_path / "again", {PAGE: uncited}), LOG) == ()


def test_a_wiki_with_a_fact_line_fails_lint_without_its_log(tmp_path: Path):
    thresholds = Thresholds(today=DAY, page_threshold=3, loop_age_days=30)

    report = lint(wiki(tmp_path, {PAGE: ROOFER_PAGE}), l0=L0, owner=OWNER, thresholds=thresholds)

    assert errors(report) == [
        f"{PAGE}:19: a fact line citing W12, which the research log holds no answer for: the "
        "host writes a fact line from the log alone, and no session writes one; remove it"
    ]


def test_a_text_that_differs_is_told_what_the_log_says(tmp_path: Path):
    [error] = errors(
        linted(tmp_path, {PAGE: ROOFER_PAGE.replace("residential roofing", "commercial roofing")})
    )

    assert error.endswith(f"put it back exactly as {FACT!r}, or remove it")


# The host's check of a session: it may remove a fact line, and carry one only with its page,
# moved to another folder or merged into another page

SAME_SLUG = "topics/summit-roofing.md"
"""A page in another folder by the slug of `PAGE`."""


def written(tmp_path: Path, before: dict[str, str], after: dict[str, str]) -> list[str]:
    """What the host tells a session that left the wiki as `after`, found as `before`, about
    the fact lines it wrote (`session.written_fact_findings`)."""
    placed = placed_facts(wiki(tmp_path / "before", before))
    return [str(finding) for finding in written_fact_findings(placed, pages(wiki(tmp_path, after)))]


def test_a_page_moved_to_another_folder_keeps_its_fact_lines(tmp_path: Path):
    assert written(tmp_path, {PAGE: ROOFER_PAGE}, {SAME_SLUG: topic("Summit Roofing")}) == []


def test_a_fact_line_copied_to_a_new_page_by_the_same_slug_is_found(tmp_path: Path):
    # Lint warns of a duplicate candidate, and every word of the copy is the log's.
    after = {PAGE: ROOFER_PAGE, SAME_SLUG: topic("Summit Roofing")}

    [finding] = written(tmp_path, {PAGE: ROOFER_PAGE}, after)

    assert finding.startswith(f"{SAME_SLUG}:20: a fact line this session wrote, citing W12: ")


BARE = ROOFER_PAGE.replace(FACT + "\n", "").replace("\n## External facts\n", "")
"""`ROOFER_PAGE` without its fact line."""


def test_a_fact_line_moved_to_a_new_page_by_the_same_slug_is_found(tmp_path: Path):
    # The page it stood on stays, so it moved nowhere with its page.
    after = {PAGE: BARE, SAME_SLUG: topic("Summit Roofing")}

    [finding] = written(tmp_path, {PAGE: ROOFER_PAGE}, after)

    assert finding.startswith(f"{SAME_SLUG}:20: a fact line this session wrote, citing W12: ")


def test_a_fact_line_moved_between_two_pages_by_one_slug_is_found(tmp_path: Path):
    before = {PAGE: ROOFER_PAGE, SAME_SLUG: topic("Summit Roofing", BARE)}
    after = {PAGE: BARE, SAME_SLUG: topic("Summit Roofing")}

    [finding] = written(tmp_path, before, after)

    assert finding.startswith(f"{SAME_SLUG}:20: a fact line this session wrote, citing W12: ")


def test_a_fact_line_gathered_from_a_page_by_its_slug_is_found(tmp_path: Path):
    # Each page held the line once; afterwards one holds it twice, and the other none.
    before = {PAGE: ROOFER_PAGE, SAME_SLUG: topic("Summit Roofing")}
    after = {PAGE: f"{ROOFER_PAGE}{FACT}\n", SAME_SLUG: topic("Summit Roofing", BARE)}

    [finding] = written(tmp_path, before, after)

    assert finding.startswith(f"{PAGE}:20: a fact line this session wrote, citing W12: ")


def merged_into(title: str) -> str:
    """A topic's page titled `title` that took `PAGE` in a merge: its name as an alias, and its
    fact line."""
    return topic(title).replace("aliases: []", "aliases: [Summit Roofing]")


def test_a_merge_carries_a_fact_line_to_the_page_that_takes_the_name(tmp_path: Path):
    after = {PAGE: "", "topics/roof-repair.md": merged_into("Roof repair")}

    assert written(tmp_path, {PAGE: ROOFER_PAGE}, after) == []


def test_two_pages_that_take_a_merged_pages_name_share_its_fact_lines(tmp_path: Path):
    # Lint warns that they share an alias. Only one of them holds the merged page's line.
    after = {
        PAGE: "",
        "topics/roof-quote.md": merged_into("Roof quote"),
        "topics/roof-repair.md": merged_into("Roof repair"),
    }

    [finding] = written(tmp_path, {PAGE: ROOFER_PAGE}, after)

    assert finding.startswith(
        "topics/roof-repair.md:20: a fact line this session wrote, citing W12: "
    )


def test_two_pages_merged_into_a_third_carry_both_their_fact_lines(tmp_path: Path):
    # One lookup on two pages, since the question was asked on both: the merge keeps both.
    before = {PAGE: ROOFER_PAGE, "topics/roof-repair.md": topic("Roof repair")}
    kept = topic("Roofing").replace("aliases: []", "aliases: [Summit Roofing, Roof repair]")
    after = {PAGE: "", "topics/roof-repair.md": "", "topics/roofing.md": f"{kept}{FACT}\n"}

    assert written(tmp_path, before, after) == []


def test_a_merge_carries_no_more_of_a_fact_line_than_its_pages_held(tmp_path: Path):
    before = {PAGE: ROOFER_PAGE, "topics/roof-repair.md": topic("Roof repair")}
    kept = topic("Roofing").replace("aliases: []", "aliases: [Summit Roofing, Roof repair]")
    after = {PAGE: "", "topics/roof-repair.md": "", "topics/roofing.md": f"{kept}{FACT}\n{FACT}\n"}

    [finding] = written(tmp_path, before, after)

    assert finding.startswith("topics/roofing.md:22: a fact line this session wrote, citing W12")


def test_a_fact_line_repeated_on_its_page_is_found(tmp_path: Path):
    [finding] = written(tmp_path, {PAGE: ROOFER_PAGE}, {PAGE: f"{ROOFER_PAGE}{FACT}\n"})

    assert finding.startswith(f"{PAGE}:20: a fact line this session wrote, citing W12: ")


def test_a_renamed_page_whose_old_name_has_a_page_again_keeps_one_of_its_fact_lines(
    tmp_path: Path,
):
    # The old name stands again, so the renamed page took nothing in a merge: one of the two
    # holds the line that stood, and the other wrote it.
    renamed = ROOFER_PAGE.replace("aliases: []", "aliases: [Summit Roofing]")
    after = {PAGE: ROOFER_PAGE, "orgs/summit-roofers.md": renamed}

    [finding] = written(tmp_path, {PAGE: ROOFER_PAGE}, after)

    assert finding.startswith(
        "orgs/summit-roofers.md:19: a fact line this session wrote, citing W12: "
    )


def test_a_page_moved_to_another_folder_gives_its_fact_lines_to_no_page_taking_its_name(
    tmp_path: Path,
):
    # Its name still has a page, in the other folder, so no page was merged into another.
    taker = merged_into("Roof repair")
    after = {SAME_SLUG: topic("Summit Roofing", BARE), "topics/roof-repair.md": taker}

    [finding] = written(tmp_path, {PAGE: ROOFER_PAGE}, after)

    assert finding.startswith("topics/roof-repair.md:20: a fact line this session wrote, citing")


# The rule as a whole, over every small wiki: each fact line after a session stands for one
# that stood before, one to one, at the same path, or at a path that is no longer a page by
# the page's slug (a move) or by a slug it takes as an alias that no page holds (a merge).

NAMES = {
    "summit-roofing": "Summit Roofing",
    "roof-repair": "Roof repair",
    "roof-quote": "Roof quote",
}

type Small = tuple[int, tuple[str, ...]]
"""A small page: how many times it holds W12's fact line, and the slugs whose names it takes
as aliases."""


def stem(path: str) -> str:
    return path.rpartition("/")[2].removesuffix(".md")


def small_page(path: str, copies: int, aliases: tuple[str, ...]) -> str:
    """A page at `path` holding W12's fact line `copies` times, taking the names of the slugs
    `aliases` as aliases."""
    title = NAMES[stem(path)]
    text = BARE.replace("# Summit Roofing\n", f"# {title}\n")
    text = text if path.startswith("orgs/") else topic(title, BARE)
    names = ", ".join(NAMES[slug] for slug in aliases)
    return text.replace("aliases: []", f"aliases: [{names}]") + (
        f"\n## External facts\n{f'{FACT}\n' * copies}" if copies else ""
    )


def test_the_small_pages_hold_what_they_are_built_to(tmp_path: Path):
    files = {
        "orgs/roof-quote.md": small_page("orgs/roof-quote.md", 2, ("summit-roofing",)),
        "topics/roof-repair.md": small_page("topics/roof-repair.md", 1, ()),
    }
    tree = wiki(tmp_path, files)

    assert placed_facts(tree) == {
        path: Counter({"W12": 2 if "quote" in path else 1}) for path in files
    }
    assert [(page.path, page.aliases) for page in pages(tree)] == [
        ("orgs/roof-quote.md", ("Summit Roofing",)),
        ("topics/roof-repair.md", ()),
    ]
    assert errors(linted(tmp_path / "linted", files)) == []


def fewest_written(before: dict[str, int], after: dict[str, Small]):
    """By brute force, from the rule: the fewest fact lines the session wrote, and each way
    the lines it wrote can lie across the pages (their counts, by path) with that few."""
    slugs = {stem(path) for path in after}

    def may_stand_for(page: str, was: str) -> bool:
        if was == page:
            return True
        merged = stem(was) in after[page][1] and stem(was) not in slugs
        return was not in after and (stem(was) == stem(page) or merged)

    lines = [page for page, (copies, _) in after.items() for _ in range(copies)]
    ways: dict[int, set[tuple[tuple[str, int], ...]]] = {}

    def assign(index: int, left: dict[str, int], unmatched: tuple[str, ...]) -> None:
        if index == len(lines):
            counts = tuple(sorted(Counter(unmatched).items()))
            ways.setdefault(len(unmatched), set()).add(counts)
            return
        page = lines[index]
        assign(index + 1, left, (*unmatched, page))
        for was in left:
            if left[was] and may_stand_for(page, was):
                assign(index + 1, {**left, was: left[was] - 1}, unmatched)

    assign(0, before, ())
    fewest = min(ways)
    return fewest, ways[fewest]


def every_small_wiki(paths: tuple[str, ...], states: Callable[[str], list[Small]], most: int):
    """Checks the host against the rule for every wiki in which each of `paths` holds, after
    a session, no page or a page in one of its `states`, and before it held W12's line up to
    `most` times."""
    parsed = {
        (path, state): read_page(path, small_page(path, *state))
        for path in paths
        for state in states(path)
    }
    for chosen in product(*([None, *states(path)] for path in paths)):
        after = {
            path: state for path, state in zip(paths, chosen, strict=True) if state is not None
        }
        found = [parsed[path, state] for path, state in after.items()]
        for held in product(range(most + 1), repeat=len(paths)):
            before = {path: copies for path, copies in zip(paths, held, strict=True) if copies}
            placed = {path: Counter({"W12": copies}) for path, copies in before.items()}
            findings = written_fact_findings(placed, found)
            counts = tuple(sorted(Counter(finding.path for finding in findings).items()))
            fewest, ways = fewest_written(before, after)
            case = f"before {before}, after {after}: {counts}"
            assert len(findings) == fewest, case
            assert counts in ways, case


def test_the_host_finds_the_fewest_fact_lines_the_rule_allows_over_two_slugs():
    # A page may hold the line twice, and take the other slug's name.
    paths = ("orgs/summit-roofing.md", "topics/summit-roofing.md", "topics/roof-repair.md")

    def states(path: str) -> list[Small]:
        other = "roof-repair" if stem(path) == "summit-roofing" else "summit-roofing"
        return [(copies, aliases) for copies in (0, 1, 2) for aliases in ((), (other,))]

    every_small_wiki(paths, states, most=2)


def test_the_host_finds_the_fewest_fact_lines_the_rule_allows_over_three_slugs():
    # Where pages taking different names compete for one merged page's line, a first claim
    # may have to give way.
    paths = (
        "orgs/summit-roofing.md",
        "orgs/roof-quote.md",
        "topics/summit-roofing.md",
        "topics/roof-repair.md",
    )

    def states(path: str) -> list[Small]:
        others = [slug for slug in NAMES if slug != stem(path)]
        held: list[Small] = [
            (1, names) for size in (0, 1, 2) for names in combinations(others, size)
        ]
        return [(0, ()), *held]

    every_small_wiki(paths, states, most=1)


# What an external fact may support: an estimate, which is never overdue

FILING = answered(
    "W20",
    "The federal income tax filing deadline for tax year 2026 is 2027-04-15.",
    date(2027, 3, 1),
    "When is the federal income tax filing deadline for tax year 2026?",
)
TAX_FACT = (
    "- The federal income tax filing deadline for tax year 2026 is 2027-04-15 · retrieved "
    "2027-03-01 [web:W20]"
)
TAXES_PAGE = f"""\
---
type: topic
aliases: []
status: active
summary: The owner's 2026 taxes.
updated: 2027-03-01
---
# Taxes 2026

## Current state
The owner's accountant asked for the documents [ep:{EPISODE}].

## Decisions

## Open loops
- [ ] me → me: file the 2026 tax return · promised 2027-02-20 · due ~2027-04-15 [ep:{EPISODE}]

## Notes

## External facts
{TAX_FACT}
"""
"""A loop whose estimated due date rests on the page's external fact: nothing in L0 dates it."""


def test_a_loop_estimated_from_an_external_fact_is_never_listed_as_overdue(tmp_path: Path):
    tree = wiki(tmp_path, {"topics/taxes-2026.md": TAXES_PAGE})
    thresholds = Thresholds(today=date(2027, 4, 20), page_threshold=3, loop_age_days=30)
    assert (
        errors(
            lint(tree, l0=L0, owner=OWNER, thresholds=thresholds, facts=ExternalFacts.of([FILING]))
        )
        == []
    )

    page = action_items_page(read_loops(tree), day=date(2027, 4, 20))

    assert "File the 2026 tax return" in page.text
    assert "about Apr 15" in page.text
    assert "Overdue" not in page.text
    assert page.counts.overdue == 0
