"""Own tasks: loops the owner owes themselves, on a topic's page or in `own-tasks.md` at the
wiki's root (#203).

Through the wiki model (a wiki's tree in, its loops out), lint, and the action items module.
Everything here is fictional.
"""

from __future__ import annotations

import textwrap
from datetime import date
from pathlib import Path

import pytest

from pa_core.action_items import LoopReference, action_items_page
from pa_core.librarian.kinds import CandidateKind
from pa_core.librarian.lint import LintReport, Thresholds, lint
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.wiki import read_loops
from pa_core.owner import Owner

DAY = date(2026, 12, 5)
"""The day everything here is read on, a Saturday."""

GUTTERS = "- [ ] me → me: clean the gutters · promised 2026-12-01 · due 2026-12-12 [ep:obsidian_01]"
EYE_EXAM = "- [ ] me → me: schedule my next eye exam · promised 2026-12-02 [ep:obsidian_02]"
POSTS = "- [ ] me → me: stain the posts · promised 2026-12-01 · due 2026-12-09 [ep:obsidian_03]"
GATE_CODE = (
    "- [ ] me → [[jordan-reyes]]: send the gate code · promised 2026-12-01 · due 2026-12-09 "
    "[ep:gmail_04]"
)


def pergola(*loops: str) -> str:
    """The pergola's topic page, with `loops` as its open loops."""
    return textwrap.dedent(
        """\
        ---
        type: topic
        aliases: []
        status: active
        summary: Pergola for the backyard.
        updated: 2026-12-02
        ---
        # Pergola build

        ## Current state
        The posts are set [ep:obsidian_03].

        ## Decisions

        ## Open loops
        {loops}

        ## Notes
        """
    ).format(loops="\n".join(loops))


def wiki(tmp_path: Path, files: dict[str, str]) -> Path:
    """A wiki's tree holding `files`."""
    tree = tmp_path / "wiki"
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    return tree


def test_the_wikis_loops_are_its_pages_and_then_those_of_its_own_tasks_file(tmp_path: Path):
    tree = wiki(
        tmp_path,
        {
            "topics/pergola-build.md": pergola(POSTS, GATE_CODE),
            "own-tasks.md": f"# Own tasks\n\n{GUTTERS}\n{EYE_EXAM}\n",
        },
    )

    found = read_loops(tree)

    assert [
        (loop.path, loop.loop.owed_by, loop.loop.owed_to, loop.loop.what) for loop in found
    ] == [
        ("topics/pergola-build.md", "me", "me", "stain the posts"),
        ("topics/pergola-build.md", "me", "jordan-reyes", "send the gate code"),
        ("own-tasks.md", "me", "me", "clean the gutters"),
        ("own-tasks.md", "me", "me", "schedule my next eye exam"),
    ]


def test_a_wiki_with_no_own_tasks_file_reads_as_its_pages_loops(tmp_path: Path):
    tree = wiki(tmp_path, {"topics/pergola-build.md": pergola(GATE_CODE)})

    assert [loop.path for loop in read_loops(tree)] == ["topics/pergola-build.md"]


def reading_view(text: str) -> list[str]:
    """The page's lines from its first heading on, as reading view shows them: no block ids."""
    lines = [line.rpartition(" ^")[0] if " ^" in line else line for line in text.splitlines()]
    return [line for line in lines[lines.index("## Near term") :] if line]


def test_an_own_task_is_listed_under_mine_with_no_party_and_one_on_a_topics_page_links_the_topic(
    tmp_path: Path,
):
    tree = wiki(
        tmp_path,
        {
            "topics/pergola-build.md": pergola(POSTS, GATE_CODE),
            "own-tasks.md": f"# Own tasks\n\n{GUTTERS}\n{EYE_EXAM}\n",
        },
    )

    page = action_items_page(read_loops(tree), day=DAY)

    assert reading_view(page.text) == [
        "## Near term",
        "### Mine",
        "- [ ] Send the gate code · [[jordan-reyes]] · [[pergola-build]] · due Dec 9",
        "- [ ] Stain the posts · [[pergola-build]] · due Dec 9",
        "- [ ] Clean the gutters · due Dec 12",
        "## Unsure",
        "### Mine",
        "- [ ] Schedule my next eye exam",
    ]
    # An item's reference names the file its loop is in: the root file, or the topic's page.
    named = {reference.page for reference in page.published.open.values()}
    assert named == {"own-tasks.md", "topics/pergola-build.md"}
    [gutters] = [found for found in read_loops(tree) if found.loop.what == "clean the gutters"]
    assert LoopReference.of(gutters).page == "own-tasks.md"


# Lint

OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
L0 = L0Metadata(
    episode_ids=frozenset({"obsidian_01", "obsidian_02", "obsidian_03", "gmail_04"}),
    addresses=frozenset(),
)
"""The episodes the lines above cite."""
INDEX = "# Index\n"
RAKED = (
    "- [x] me → me: rake the leaves · promised 2026-11-01 [ep:obsidian_01] · closed 2026-11-08 "
    "[ep:obsidian_02]"
)
"""An own task that was closed."""


def linted(tmp_path: Path, files: dict[str, str], *, today: date = DAY) -> LintReport:
    tree = wiki(tmp_path, {"index.md": INDEX, **files})
    thresholds = Thresholds(today=today, page_threshold=3, loop_age_days=30)
    return lint(tree, l0=L0, owner=OWNER, thresholds=thresholds)


def errors(report: LintReport) -> list[str]:
    return [str(finding) for finding in report.errors]


@pytest.mark.parametrize(
    "own_tasks",
    [
        f"# Own tasks\n\n{GUTTERS}\n{EYE_EXAM}\n{RAKED}\n",
        # The title is optional, and so is having any task.
        f"{GUTTERS}\n",
        "# Own tasks\n",
    ],
    ids=["a title and tasks, open and closed", "no title", "no task"],
)
def test_a_wiki_with_an_own_tasks_file_passes_lint(tmp_path: Path, own_tasks: str):
    report = linted(
        tmp_path, {"topics/pergola-build.md": pergola(POSTS), "own-tasks.md": own_tasks}
    )

    assert errors(report) == []


def test_a_wiki_with_no_own_task_has_no_such_file_and_passes_lint(tmp_path: Path):
    report = linted(tmp_path, {"topics/pergola-build.md": pergola(GATE_CODE)})

    assert errors(report) == []


NOT_OWN_TASKS = {
    "a line that isn't a loop line": (
        f"# Own tasks\n\n{GUTTERS}\nRemember the ladder [ep:obsidian_01].\n",
        "own-tasks.md:4: malformed loop: expected `- [ ] <owed by> → <owed to>: ",
    ),
    "a plain checkbox": (
        f"# Own tasks\n\n- [ ] clean the gutters\n{EYE_EXAM}\n",
        "own-tasks.md:3: malformed loop: ",
    ),
    "a closed task that doesn't say what closed it": (
        f"# Own tasks\n\n{GUTTERS.replace('[ ]', '[x]')}\n",
        "own-tasks.md:3: malformed loop: ",
    ),
    "a loop with another party": (
        f"# Own tasks\n\n{GUTTERS}\n{GATE_CODE}\n",
        "own-tasks.md:4: a loop with another party: `own-tasks.md` holds only own tasks, "
        "`me → me`. A loop with [[jordan-reyes]] goes on its topic's page, or else on "
        "[[jordan-reyes]]'s",
    ),
    "a loop another party owes the owner": (
        f"{GUTTERS.replace('me → me', '[[summit-roofing]] → me')}\n",
        "own-tasks.md:1: a loop with another party: ",
    ),
    "another title": (
        f"# My tasks\n\n{GUTTERS}\n",
        "own-tasks.md:1: its title is `# Own tasks`, and nothing else, got '# My tasks'",
    ),
    "a title after the tasks": (
        f"{GUTTERS}\n# Own tasks\n",
        "own-tasks.md:2: malformed loop: ",
    ),
    "a section heading": (
        f"# Own tasks\n\n## Open\n{GUTTERS}\n",
        "own-tasks.md:3: malformed loop: ",
    ),
    "a task citing an episode that isn't in L0": (
        f"# Own tasks\n\n{GUTTERS.replace('obsidian_01', 'obsidian_99')}\n",
        "own-tasks.md:3: cites obsidian_99, which isn't in L0",
    ),
}


@pytest.mark.parametrize("flaw", NOT_OWN_TASKS, ids=list(NOT_OWN_TASKS))
def test_the_own_tasks_file_holds_only_its_title_and_well_formed_own_tasks(
    tmp_path: Path, flaw: str
):
    own_tasks, expected = NOT_OWN_TASKS[flaw]

    [error] = errors(linted(tmp_path, {"own-tasks.md": own_tasks}))

    assert error.startswith(expected), error


def test_no_page_takes_the_own_tasks_files_name(tmp_path: Path):
    page = pergola(POSTS).replace("# Pergola build", "# Own tasks")

    found = errors(linted(tmp_path, {"topics/own-tasks.md": page}))

    assert found == [
        "topics/own-tasks.md: a page can't be named `own-tasks`: own-tasks.md is a file at the "
        "wiki's top level, and [[own-tasks]] links it"
    ]


def test_an_own_task_in_the_file_is_flagged_past_due_or_long_open_as_one_on_a_page_is(
    tmp_path: Path,
):
    files = {
        "topics/pergola-build.md": pergola(POSTS),
        "own-tasks.md": f"# Own tasks\n\n{GUTTERS}\n{EYE_EXAM}\n{RAKED}\n",
    }

    early = linted(tmp_path / "early", files, today=date(2026, 12, 9))
    late = linted(tmp_path / "late", files, today=date(2027, 1, 2))

    # Neither is late on the 9th; the closed one never is.
    assert [str(warning) for warning in early.warnings if "loop" in warning.message] == []
    flagged = [warning for warning in late.warnings if warning.path == "own-tasks.md"]
    assert [
        (str(warning), warning.kind, warning.pages, warning.episodes) for warning in flagged
    ] == [
        (
            "own-tasks.md:3: a loop past due: due 2026-12-12, 21 days ago",
            CandidateKind.LOOP_PAST_DUE,
            ("own-tasks.md",),
            ("obsidian_01",),
        ),
        (
            "own-tasks.md:4: a loop open 31 days, more than 30: is it settled, or still owed?",
            CandidateKind.LOOP_AGING,
            ("own-tasks.md",),
            ("obsidian_02",),
        ),
    ]
