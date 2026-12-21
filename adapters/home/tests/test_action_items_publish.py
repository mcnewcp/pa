"""Publishing the action items page: a capture cycle, `pa capture` and `pa status` over a
temporary data root and a temporary vault copy (#197).

The page is the host's own file at the root of the view's folder, generated from the wiki's
loop lines at every publish. Tests assert on the view's folder, the wiki, the host's state and
the status. `core/tests/test_action_items.py` covers what the page says for which loops.
"""

import json
import re
import stat
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.action_items import THRESHOLDS, Thresholds, find_item_id, read_published_items
from pa_core.envelope import Source
from pa_core.owner import Owner
from pa_core.status import ActionItemCounts, read_status
from pa_home.capture import CycleOutcome, capture_cycle
from pa_home.cli import main
from pa_home.config import ConfigError, DataRoot, ViewConfig, load_capture_config
from pa_home.git_wiki import GitWikiRepository

CHICAGO = ZoneInfo("America/Chicago")
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
NOON = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)
"""Noon in Chicago on Saturday, December 5."""

# Distinctive text in a loop that must never reach the output or the status file.
SALT = "the Bellwether loft deposit"


def page(title: str, *loops: str) -> str:
    """A wiki page's text, with `loops` as its open loops."""
    return "\n".join([f"# {title}", "", "## Open loops", *loops, ""])


def frontmatter(kind: str) -> str:
    fields = f"type: {kind}\naliases: []\nstatus: active\nsummary: A page.\nupdated: 2026-12-01"
    return f"---\n{fields}\n---\n"


WIKI = {
    "index.md": "# Index\n",
    "people/jordan-reyes.md": frontmatter("person")
    + page(
        "Jordan Reyes",
        "- [ ] [[jordan-reyes]] → me: the spare key · promised 2026-11-20 [ep:gmail_0003]",
    ),
    "orgs/summit-roofing.md": frontmatter("organization")
    + page(
        "Summit Roofing",
        f"- [ ] me → [[summit-roofing]]: pay {SALT} · promised 2026-11-20 · due 2026-12-03 "
        "[ep:gmail_0001]",
        "- [x] me → [[summit-roofing]]: sign the estimate · promised 2026-11-20 "
        "[ep:gmail_0004] · closed 2026-12-04 [ep:gmail_0005]",
    ),
    "topics/pergola-build.md": frontmatter("topic")
    + page(
        "Pergola build",
        "- [ ] me → [[jordan-reyes]]: send the gate code · promised 2026-12-01 · due 2026-12-09 "
        "[ep:gmail_0002]",
    ),
}
"""A wiki with an overdue loop, one due this week on a topic's page, an undated one the owner
waits on, and one closed yesterday."""

PUBLISHED = f"""\
# Action items

Tick an item's box when it's done. To add a note, indent a line under the item.

Generated Dec 5.

## Near term

### Mine

- [ ] **Overdue** · Pay {SALT} · [[Wiki/orgs/summit-roofing|summit-roofing]] · due Dec 3
- [ ] Send the gate code · [[Wiki/people/jordan-reyes|jordan-reyes]] · \
[[Wiki/topics/pergola-build|pergola-build]] · due Dec 9

## Unsure

### Waiting on

- [ ] [[Wiki/people/jordan-reyes|jordan-reyes]]: The spare key

## Closed in the last 7 days

- [x] Sign the estimate · [[Wiki/orgs/summit-roofing|summit-roofing]] · closed Dec 4
"""
"""The page for `WIKI` at `NOON`, as reading view shows it in a view's folder named `Wiki`."""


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
    for name, text in files.items():
        (data_root.wiki / name).parent.mkdir(parents=True, exist_ok=True)
        (data_root.wiki / name).write_text(text)
    repository.commit("a run")


def cycle(data_root: DataRoot, view: ViewConfig, at: datetime = NOON) -> CycleOutcome:
    """A capture cycle at `at` that collects nothing and publishes the view."""
    return capture_cycle(
        data_root,
        collectors=[],
        owner=OWNER,
        time_zone=CHICAGO,
        cadences={Source.OBSIDIAN: timedelta(minutes=15)},
        view=view,
        now=lambda: at,
    )


def the_page(view: ViewConfig) -> str:
    return (view.folder / "action-items.md").read_text()


def reading_view(text: str) -> str:
    """The page as Obsidian's reading view shows it: no block ids."""
    return re.sub(r" \^[0-9a-z-]+$", "", text, flags=re.MULTILINE)


def wiki_history(data_root: DataRoot) -> tuple[str, str]:
    """The wiki's commits, and what its tree holds that isn't committed."""

    def git(*args: str) -> str:
        directories = (f"--git-dir={data_root.wiki_git}", f"--work-tree={data_root.wiki}")
        return subprocess.run(
            ["git", *directories, *args], capture_output=True, text=True, check=True
        ).stdout

    return git("log", "--format=%H"), git("status", "--porcelain")


def test_a_capture_cycle_leaves_the_page_at_the_views_root_and_nothing_of_it_in_the_wiki(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, WIKI)
    history = wiki_history(data_root)

    outcome = cycle(data_root, view)

    assert outcome.view is not None and outcome.view.failure is None
    assert reading_view(the_page(view)) == PUBLISHED
    assert sorted(path.name for path in data_root.wiki.rglob("*") if path.is_file()) == [
        "index.md",
        "jordan-reyes.md",
        "pergola-build.md",
        "summit-roofing.md",
    ]
    assert wiki_history(data_root) == history
    assert history[1] == ""


def test_a_publish_leaves_nothing_of_the_page_in_what_the_assistant_is_shared(
    data_root: DataRoot, view: ViewConfig
):
    """The assistant's VM is shared L0, the wiki, the status and its own inbox directory
    (`PA_SHARES` in deploy/home/lib.sh, which `test_store_check.py` holds to those four), so
    the page reaches it only as the loop lines it was made from."""
    write_wiki(data_root, WIKI)

    cycle(data_root, view)

    assert "# Action items" in the_page(view)
    record = data_root.published_items
    assert record.is_file()
    shared = [data_root.l0, data_root.wiki, data_root.status.parent, data_root.inbox]
    for directory in shared:
        # Neither the view's folder nor the host's record of the page is in it, or holds it.
        for kept_out in (view.folder, record):
            assert not kept_out.is_relative_to(directory), (kept_out, directory)
            assert not directory.is_relative_to(kept_out), (kept_out, directory)
        for path in directory.rglob("*"):
            assert path.name not in ("action-items.md", record.name), path
            assert not path.is_symlink(), path
            if path.is_file():
                assert "# Action items" not in path.read_text(errors="replace"), path


def test_a_second_publish_that_day_writes_nothing_and_another_days_writes_the_page(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, WIKI)
    assert cycle(data_root, view).view is not None
    first = the_page(view)

    later = cycle(data_root, view, NOON + timedelta(hours=5))

    assert later.view is not None and (later.view.written, later.view.removed) == (0, 0)
    assert the_page(view) == first

    next_week = cycle(data_root, view, NOON + timedelta(days=5))

    assert next_week.view is not None
    assert (next_week.view.written, next_week.view.removed) == (1, 0)
    assert "Generated Dec 10." in the_page(view)
    # The loop due on the 9th is overdue now, and still the item it was.
    assert "- [ ] **Overdue** · Send the gate code" in the_page(view)
    ids = [find_item_id(line) for line in first.splitlines() if line.startswith("- [")]
    assert [
        find_item_id(line) for line in the_page(view).splitlines() if line.startswith("- [ ]")
    ] == ids[:3]


def test_the_day_of_a_publish_is_the_owners(data_root: DataRoot, view: ViewConfig):
    write_wiki(data_root, WIKI)

    # Three in the morning on the 4th in UTC is still the evening of the 3rd in Chicago.
    cycle(data_root, view, datetime(2026, 12, 4, 3, 0, tzinfo=UTC))

    published = reading_view(the_page(view))
    assert "Generated Dec 3." in published
    assert (
        f"- [ ] Pay {SALT} · [[Wiki/orgs/summit-roofing|summit-roofing]] · due Dec 3" in published
    )
    assert "Overdue" not in published


def test_the_page_is_published_as_every_file_is_linked_inside_the_folder_and_inert(
    data_root: DataRoot, view: ViewConfig
):
    active = (
        "- [ ] me → [[jordan-reyes]]: send <img src=x> and ![[Recipes]] to [[dana-okafor]] "
        "· promised 2026-12-01 · due 2026-12-09 [ep:gmail_0001]"
    )
    write_wiki(
        data_root,
        {
            "index.md": "# Index\n\nSee [[action-items]].\n",
            "people/jordan-reyes.md": frontmatter("person") + page("Jordan Reyes", active),
        },
    )

    cycle(data_root, view)

    assert (
        "- [ ] Send \\<img src=x> and !\\[\\[Recipes]] to [[Wiki/dana-okafor|dana-okafor]] · "
        "[[Wiki/people/jordan-reyes|jordan-reyes]] · due Dec 9"
    ) in reading_view(the_page(view))
    index = (view.folder / "index.md").read_text()
    assert index == "# Index\n\nSee [[Wiki/action-items|action-items]].\n"


def test_a_file_of_the_pages_name_in_the_wikis_tree_is_never_what_is_published(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, WIKI)
    (data_root.wiki / "action-items.md").write_text("- [ ] Something a session left here\n")

    cycle(data_root, view)

    assert reading_view(the_page(view)) == PUBLISHED


def test_every_published_item_is_in_the_record_the_host_keeps_in_its_state(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, WIKI)

    cycle(data_root, view)

    lines = [line for line in the_page(view).splitlines() if line.startswith("- [")]
    ids = [find_item_id(line) for line in lines]
    assert len(ids) == 4 and None not in ids
    record = read_published_items(data_root.published_items)
    assert list(record.open) == ids[:3]
    assert list(record.closed) == ids[3:]
    overdue = record.open[str(ids[0])]
    assert (overdue.page, overdue.owed_by, overdue.owed_to, overdue.episodes) == (
        "orgs/summit-roofing.md",
        "me",
        "summit-roofing",
        ("gmail_0001",),
    )
    # It is the host's state: under the data root, the owner's alone, and no part of the view.
    assert data_root.published_items.is_relative_to(data_root.state)
    assert stat.S_IMODE(data_root.published_items.stat().st_mode) == 0o600
    assert "Bellwether" not in data_root.published_items.read_text()
    assert sorted(path.name for path in view.folder.iterdir()) == [
        "action-items.md",
        "index.md",
        "lookups.md",
        "orgs",
        "people",
        "topics",
    ]


def test_changed_thresholds_in_configuration_move_the_boundaries(
    data_root: DataRoot, view: ViewConfig, monkeypatch: pytest.MonkeyPatch
):
    write_wiki(data_root, WIKI)
    assert load_capture_config().view == ViewConfig(view.vault, "Wiki", thresholds=THRESHOLDS)
    monkeypatch.setenv("PA_ACTION_ITEMS_NEAR_DAYS", "3")
    monkeypatch.setenv("PA_ACTION_ITEMS_MID_DAYS", "4")
    monkeypatch.setenv("PA_ACTION_ITEMS_CLOSED_DAYS", "1")
    configured = load_capture_config().view
    assert configured is not None
    assert configured.thresholds == Thresholds(near_days=3, mid_days=4, closed_days=1)

    cycle(data_root, configured)

    # Due in 4 days, the gate code is mid term now.
    published = reading_view(the_page(view))
    assert "## Mid term\n\n### Mine\n\n- [ ] Send the gate code" in published
    assert "## Closed in the last day\n\n- [x] Sign the estimate" in published

    monkeypatch.setenv("PA_ACTION_ITEMS_NEAR_DAYS", "1")
    monkeypatch.setenv("PA_ACTION_ITEMS_MID_DAYS", "3")
    configured = load_capture_config().view
    assert configured is not None

    cycle(data_root, configured)

    assert "## Long term\n\n### Mine\n\n- [ ] Send the gate code" in reading_view(the_page(view))


@pytest.mark.parametrize(
    ("var", "value"),
    [
        ("PA_ACTION_ITEMS_NEAR_DAYS", "0"),
        ("PA_ACTION_ITEMS_NEAR_DAYS", "soon"),
        ("PA_ACTION_ITEMS_MID_DAYS", "-60"),
        ("PA_ACTION_ITEMS_MID_DAYS", "7"),
        ("PA_ACTION_ITEMS_CLOSED_DAYS", "0"),
    ],
)
def test_a_threshold_that_wont_do_is_refused_as_configuration(
    view: ViewConfig, monkeypatch: pytest.MonkeyPatch, var: str, value: str
):
    monkeypatch.setenv(var, value)

    with pytest.raises(ConfigError, match=var):
        load_capture_config()


def test_the_status_gains_the_counts_and_a_failed_publish_keeps_them(
    data_root: DataRoot, view: ViewConfig
):
    write_wiki(data_root, WIKI)

    cycle(data_root, view)

    counts = ActionItemCounts(
        near_term=2, mid_term=0, long_term=0, unsure=1, overdue=1, given=2, estimated=0
    )
    assert read_status(data_root.status).view.action_items == counts

    (data_root.wiki / "index.md").unlink()
    failed = cycle(data_root, view, NOON + timedelta(days=30))

    assert failed.view is not None and failed.view.failure == "the wiki is missing"
    assert read_status(data_root.status).view.action_items == counts
    assert reading_view(the_page(view)) == PUBLISHED


def test_pa_status_shows_the_counts_without_content(
    data_root: DataRoot, view: ViewConfig, capsys: pytest.CaptureFixture[str]
):
    # Dates no clock is near: long overdue, and long term.
    loops = [
        f"- [ ] me → [[summit-roofing]]: pay {SALT} · promised 2020-01-02 · due 2020-01-10 "
        "[ep:gmail_0001]",
        "- [ ] [[summit-roofing]] → me: the warranty papers · promised 2020-01-02 · "
        "due 2999-01-01 [ep:gmail_0002]",
        "- [ ] me → [[summit-roofing]]: pick a shingle color · promised 2020-01-02 [ep:gmail_0003]",
        "- [ ] [[summit-roofing]] → me: a call back · asked 2020-01-02 [ep:gmail_0004]",
        # Estimates: one long passed, which is overdue by nothing, and two far ahead.
        "- [ ] me → [[summit-roofing]]: clear the gutters · promised 2020-01-02 · "
        "due ~2020-01-20 [ep:gmail_0005]",
        "- [ ] me → [[summit-roofing]]: reseal the flashing · promised 2020-01-02 · "
        "due ~2999-01-01 [ep:gmail_0006]",
        "- [ ] [[summit-roofing]] → me: the ten-year inspection · promised 2020-01-02 · "
        "due ~2999-01-01 [ep:gmail_0007]",
    ]
    summit = frontmatter("organization") + page("Summit Roofing", *loops)
    write_wiki(data_root, {"index.md": "# Index\n", "orgs/summit-roofing.md": summit})
    assert main(["status"]) == 0
    assert "action items" not in capsys.readouterr().out

    assert main(["capture"]) == 0
    capsys.readouterr()
    assert main(["status"]) == 0

    output = capsys.readouterr()
    [line] = [line for line in output.out.splitlines() if line.startswith("action items:")]
    assert line == "action items: near term 2 (1 overdue), mid term 0, long term 3, unsure 2"
    # How the open loops are dated: by a date someone gave, by an estimate, or not at all.
    [dates] = [line for line in output.out.splitlines() if line.startswith("due dates:")]
    assert dates == "due dates: given 2, estimated 3, neither 2"
    status = data_root.status.read_text()
    assert json.loads(status)["view"]["action_items"] == {
        "near_term": 2,
        "mid_term": 0,
        "long_term": 3,
        "unsure": 2,
        "overdue": 1,
        "given": 2,
        "estimated": 3,
    }
    for text in (output.out, output.err, status):
        assert "Bellwether" not in text and "summit" not in text and "gmail_000" not in text


def test_pa_status_before_the_page_is_first_published_says_so(
    data_root: DataRoot, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("PA_VAULT_DIR", raising=False)
    assert main(["capture"]) == 0
    capsys.readouterr()

    assert main(["status"]) == 0

    assert "action items: not published yet\n" in capsys.readouterr().out
