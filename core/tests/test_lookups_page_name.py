"""The name lint reserves for the wiki view's lookups page (#227).

`adapters/home/tests/test_lookups_page.py` publishes the page, and holds it to its inertness
over generated hostile records. Everything here is fictional.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pa_core.librarian.lint import LintReport, Thresholds, lint
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research_log import NO_FACTS
from pa_core.owner import Owner

DAY = date(2026, 12, 5)
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
EPISODE = "gmail_2222222222222222"
L0 = L0Metadata(episode_ids=frozenset({EPISODE}), addresses=frozenset())

TOPIC = f"""\
---
type: topic
aliases: []
status: active
summary: A page.
updated: 2026-12-01
---
# Lookups

## Current state
The owner keeps a list of what to look up [ep:{EPISODE}].

## Decisions

## Open loops

## Notes
"""


def linted(tmp_path: Path, files: dict[str, str]) -> LintReport:
    tree = tmp_path / "wiki"
    for name, text in {"index.md": "# Index\n", **files}.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    thresholds = Thresholds(today=DAY, page_threshold=3, loop_age_days=30)
    return lint(tree, l0=L0, owner=OWNER, thresholds=thresholds, facts=NO_FACTS)


def errors(report: LintReport) -> list[str]:
    return [str(finding) for finding in report.errors]


def test_no_page_takes_the_lookups_pages_name(tmp_path: Path):
    assert errors(linted(tmp_path, {"topics/lookups.md": TOPIC})) == [
        "topics/lookups.md: a page can't be named `lookups`: lookups.md is the wiki view's "
        "lookups page, and [[lookups]] links it"
    ]


def test_no_file_at_the_wikis_top_level_takes_the_lookups_pages_name(tmp_path: Path):
    [error] = errors(linted(tmp_path, {"lookups.md": "# Lookups\n"}))

    assert error.startswith("lookups.md: isn't part of the wiki's layout"), error
