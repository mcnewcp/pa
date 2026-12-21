"""External facts on pages: lint holds every fact line to the research log (#219).

Through lint's entry point, given the log's answered records (`ExternalFacts`) as it is given
L0's metadata. Everything here is fictional.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from pa_core.action_items import action_items_page
from pa_core.librarian.lint import LintReport, Thresholds, lint
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research_log import ExternalFacts, Lookup, Outcome, Source
from pa_core.librarian.wiki import read_loops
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


def test_one_lookup_may_stand_on_two_pages(tmp_path: Path):
    # A question asked on two pages is answered once, and recorded on both.
    other = ROOFER_PAGE.replace("Summit Roofing\n", "Roof repair\n").replace(
        "type: organization", "type: topic"
    )
    other = other.replace("domains: []\n", "").replace(
        "## Open loops", "## Decisions\n\n## Open loops"
    )

    report = linted(tmp_path, {PAGE: ROOFER_PAGE, "topics/roof-repair.md": other})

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
