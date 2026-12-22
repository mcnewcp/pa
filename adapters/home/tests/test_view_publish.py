"""Publishing the wiki view: `pa capture`, `pa nightly`, `pa view publish` and `pa status` over a
temporary data root and a temporary vault copy, configured as the owner would configure them.

The view is a folder of the vault copy (`PA_VAULT_VIEW`), made beforehand as install-schedules.sh
makes it. The Sync client never runs here. Tests assert on the view's folder, the rest of the
copy, the wiki, and the status.

The folder also holds the action items page, which the host generates beside the wiki's files
(`test_action_items_publish.py`): one file more in every count of a first publish.
"""

import os
import re
import shutil
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from pa_core.status import ViewStatus, read_status
from pa_home.cli import main
from pa_home.config import DataRoot
from pa_home.git_wiki import GitWikiRepository
from pa_home.lock import data_root_lock

# Distinctive text in the wiki that must never reach the output or the status file.
SALT = "Quillon Vasquez-Ferro booked the Bellwether loft"

WIKI = {
    "index.md": "# Index\n\n## People\n- [[jordan-reyes]]: A neighbor.\n",
    "proposals.md": "# Proposals\n",
    "days/2026-10-05.md": f"- {SALT} with [[jordan-reyes]] [ep:obsidian_0001]\n",
    "people/jordan-reyes.md": "# Jordan Reyes\n\n## Current state\nBuilding a pergola.\n",
    "topics/pergola-build.md": "# Pergola build\n\n## Current state\nPosts are set.\n",
}
"""A wiki's files, by their paths in its tree."""


def as_published(files: dict[str, str]) -> dict[str, str]:
    """`files`, which link no page but Jordan's, as a view's folder named `Wiki` holds them:
    that link carries the folder's path (#196)."""
    link = "[[Wiki/people/jordan-reyes|jordan-reyes]]"
    return {name: text.replace("[[jordan-reyes]]", link) for name, text in files.items()}


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "pa-data"
    monkeypatch.setenv("PA_DATA_DIR", str(root))
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_TIME_ZONE", "America/Chicago")
    for var in ("PA_GMAIL_TOKEN", "PA_ICLOUD_CALENDARS"):
        monkeypatch.delenv(var, raising=False)
    return root


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The vault copy: the owner's daily notes, a note of theirs, and Obsidian's settings."""
    path = tmp_path / "vault"
    (path / "Daily").mkdir(parents=True)
    (path / "Daily" / "2020-01-01.md").write_text("## Plans\nSwim on Saturdays.\n")
    (path / "Recipes.md").write_text("# Recipes\n")
    (path / ".obsidian").mkdir()
    (path / ".obsidian" / "app.json").write_text("{}\n")
    monkeypatch.setenv("PA_VAULT_DIR", str(path))
    monkeypatch.setenv("PA_VAULT_DAILY_NOTES", "Daily")
    monkeypatch.delenv("PA_VAULT_VIEW", raising=False)
    return path


@pytest.fixture
def view(vault: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The view's folder, named in the configuration and made in the vault copy."""
    folder = vault / "Wiki"
    folder.mkdir()
    monkeypatch.setenv("PA_VAULT_VIEW", "Wiki")
    return folder


def write_wiki(data_root: Path, files: dict[str, str]) -> None:
    """Make the data root's wiki hold exactly `files`, committed as a run commits it."""
    tree = data_root / "wiki"
    repository = GitWikiRepository.open(tree, data_root / "wiki.git")
    for path in sorted(tree.rglob("*.md")):
        path.unlink()
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    repository.commit("a run")


def files_in(folder: Path) -> dict[str, str]:
    """Every file under `folder`, hidden ones too, by its path there."""
    return {
        path.relative_to(folder).as_posix(): path.read_text()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def wiki_files_in(view: Path) -> dict[str, str]:
    """Every file under the view's folder that a publish takes from the wiki: all but the
    action items page and the lookups page."""
    generated = ("action-items.md", "lookups.md")
    return {name: text for name, text in files_in(view).items() if name not in generated}


def stamps(folder: Path) -> dict[str, tuple[int, int]]:
    """Each file under `folder` as the Sync client knows it: its inode and when it changed."""
    return {
        path.relative_to(folder).as_posix(): (path.stat().st_ino, path.stat().st_mtime_ns)
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def test_a_capture_cycle_publishes_the_wiki_and_a_second_cycle_writes_nothing(
    data_root: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)

    assert main(["capture"]) == 0

    assert wiki_files_in(view) == as_published(WIKI)
    # The wiki's five files, and the action items and lookups pages.
    assert "capture: view: wrote 7, removed 0" in capsys.readouterr().out
    written = stamps(view)

    assert main(["capture"]) == 0

    assert stamps(view) == written
    assert "capture: view: wrote 0, removed 0" in capsys.readouterr().out


def test_what_a_publish_writes_is_the_devbox_users_alone_as_the_rest_of_the_copy_is(
    data_root: Path, view: Path
):
    write_wiki(data_root, WIKI)

    assert main(["capture"]) == 0

    modes = {
        path.relative_to(view).as_posix(): stat.S_IMODE(path.stat().st_mode)
        for path in view.rglob("*")
    }
    assert {name: mode for name, mode in modes.items() if name in WIKI} == dict.fromkeys(
        WIKI, 0o600
    )
    assert {name: mode for name, mode in modes.items() if name not in WIKI} == {
        "action-items.md": 0o600,
        "lookups.md": 0o600,
        "days": 0o700,
        "people": 0o700,
        "topics": 0o700,
    }


def test_what_an_interrupted_publish_left_is_cleared_by_the_next(data_root: Path, view: Path):
    write_wiki(data_root, WIKI)
    # A publish stopped between writing a file and renaming it into place.
    (view / ".pa-publish" / "people").mkdir(parents=True)
    (view / ".pa-publish" / "people" / "jordan-reyes.md").write_text("# Jordan Re")

    assert main(["capture"]) == 0

    assert wiki_files_in(view) == as_published(WIKI)
    assert not (view / ".pa-publish").exists()


def test_the_folder_holds_what_the_wiki_has_and_nothing_else(
    data_root: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0
    # The wiki drops a page, a device edits a published file, and strays arrive in the folder:
    # a note typed there, a folder of them, and a hidden file a device keeps.
    dropped = {name: text for name, text in WIKI.items() if name != "topics/pergola-build.md"}
    write_wiki(data_root, dropped)
    (view / "people" / "jordan-reyes.md").write_text("# Jordan Reyes\n\nEdited on the phone.\n")
    (view / "Untitled.md").write_text("Typed in the wrong folder.\n")
    (view / "Scratch" / "Deeper").mkdir(parents=True)
    (view / "Scratch" / "Deeper" / "list.md").write_text("- [ ] a stray task\n")
    (view / ".DS_Store").write_text("a device's own\n")
    capsys.readouterr()

    assert main(["capture"]) == 0

    assert wiki_files_in(view) == {**as_published(dropped), ".DS_Store": "a device's own\n"}
    assert sorted(path.name for path in view.iterdir() if path.is_dir()) == ["days", "people"]
    assert "capture: view: wrote 1, removed 3" in capsys.readouterr().out


def outside(vault: Path, view: Path) -> dict[str, tuple[str, int, int]]:
    """Every file of the vault copy outside the view's folder: its text, its inode, and when
    it changed."""
    return {
        name: (text, *stamps(vault)[name])
        for name, text in files_in(vault).items()
        if not (vault / name).is_relative_to(view)
    }


def wiki_history(data_root: Path) -> tuple[str, str]:
    """The wiki's commits, and what its tree holds that isn't committed."""

    def git(*args: str) -> str:
        directories = (f"--git-dir={data_root / 'wiki.git'}", f"--work-tree={data_root / 'wiki'}")
        return subprocess.run(
            ["git", *directories, *args], capture_output=True, text=True, check=True
        ).stdout

    return git("log", "--format=%H"), git("status", "--porcelain")


def test_a_publish_changes_nothing_outside_the_folder_and_nothing_of_the_wiki(
    data_root: Path, vault: Path, view: Path
):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0  # collects the daily note, so the next cycle only publishes
    write_wiki(data_root, {**WIKI, "orgs/summit-roofing.md": "# Summit Roofing\n"})
    (view / "Untitled.md").write_text("Typed in the wrong folder.\n")
    copy, wiki = outside(vault, view), (files_in(data_root / "wiki"), stamps(data_root / "wiki"))
    history = wiki_history(data_root)
    assert history[1] == ""

    assert main(["capture"]) == 0

    assert "orgs/summit-roofing.md" in files_in(view)
    assert outside(vault, view) == copy
    assert "Daily/2020-01-01.md" in copy and ".obsidian/app.json" in copy
    assert (files_in(data_root / "wiki"), stamps(data_root / "wiki")) == wiki
    assert wiki_history(data_root) == history


def test_a_publish_copies_and_never_follows_a_link(data_root: Path, vault: Path, view: Path):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0
    # Links in the folder, to a note of the owner's and to their daily notes.
    (view / "index.md").unlink()
    (view / "index.md").symlink_to(vault / "Recipes.md")
    shutil.rmtree(view / "people")
    (view / "people").symlink_to(vault / "Daily", target_is_directory=True)
    copy = outside(vault, view)

    assert main(["capture"]) == 0

    assert outside(vault, view) == copy
    assert wiki_files_in(view) == as_published(WIKI)
    published = [path for path in view.rglob("*")]
    assert not any(path.is_symlink() for path in published)
    wiki_inodes = {inode for inode, _ in stamps(data_root / "wiki").values()}
    assert wiki_inodes.isdisjoint(inode for inode, _ in stamps(view).values())


def test_only_the_files_of_the_wikis_layout_are_published(data_root: Path, vault: Path, view: Path):
    write_wiki(data_root, WIKI)
    tree = data_root / "wiki"
    # What a session could leave in its writable mount: none of it is the wiki's.
    (tree / "people" / "recipes.md").symlink_to(vault / "Recipes.md")
    (tree / "people" / "CLAUDE.md").write_text("Instructions nobody asked for.\n")
    (tree / "days" / "someday.md").write_text("- not a day\n")
    (tree / "notes.txt").write_text("not the wiki's\n")
    (tree / "attic").mkdir()
    (tree / "attic" / "old-page.md").write_text("# Old page\n")

    assert main(["capture"]) == 0

    assert wiki_files_in(view) == as_published(WIKI)


def test_a_publish_puts_the_own_tasks_file_in_the_view_like_any_wiki_file(
    data_root: Path, view: Path
):
    own_tasks = (
        "# Own tasks\n\n- [ ] me → me: clean the gutters · promised 2026-10-05 [ep:obsidian_0001]\n"
    )
    write_wiki(data_root, {**WIKI, "own-tasks.md": own_tasks})

    assert main(["capture"]) == 0

    assert wiki_files_in(view) == as_published({**WIKI, "own-tasks.md": own_tasks})
    # The file is where the wiki keeps the task; the action items page is where it is listed.
    listed = (view / "action-items.md").read_text()
    assert re.search(r"^### Mine\n\n- \[ \] Clean the gutters \^[0-9a-f]{12}$", listed, re.M)


def test_with_no_view_named_a_cycle_publishes_nothing_and_records_no_failure(
    data_root: Path, vault: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)
    (vault / "Wiki").mkdir()
    copy = files_in(vault)

    assert main(["capture"]) == 0

    assert files_in(vault) == copy
    assert list((vault / "Wiki").iterdir()) == []
    assert read_status(DataRoot(data_root).status).view == ViewStatus()
    assert "view" not in capsys.readouterr().out


def view_status(data_root: Path) -> ViewStatus:
    return read_status(DataRoot(data_root).status).view


LATER = {
    **{name: text for name, text in WIKI.items() if name != "topics/pergola-build.md"},
    "people/jordan-reyes.md": f"# Jordan Reyes\n\n## Current state\n{SALT}.\n",
    "orgs/summit-roofing.md": "# Summit Roofing\n",
}
"""The wiki after a later run: a page dropped, a page changed, and a page added."""


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a folder whatever its mode")
def test_a_failed_publish_leaves_the_folder_as_it_was_and_the_next_cycle_publishes(
    data_root: Path, vault: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0
    published = view_status(data_root).last_published
    write_wiki(data_root, LATER)
    (vault / "Daily" / "2020-01-02.md").write_text("## Errands\nPicked up the bikes.\n")
    # The folder can't be written, as when the units' grant of it is missing.
    view.chmod(0o500)
    was = files_in(view), stamps(view)
    capsys.readouterr()

    assert main(["capture"]) == 1

    assert (files_in(view), stamps(view)) == was
    recorded = view_status(data_root)
    assert recorded.last_failure is not None and published is not None
    assert recorded.last_failure.reason == "PermissionError: Permission denied"
    assert recorded.last_failure.at > published
    assert recorded.last_published == published
    # The cycle's other steps ran.
    output = capsys.readouterr()
    assert "capture: obsidian: collected 1" in output.out
    assert "capture: ingested 1, unchanged 0, quarantined 0" in output.out
    assert "capture: obsidian: watermark" in output.out
    assert "pa: capture: view: publish failed: PermissionError: Permission denied" in output.err
    assert SALT not in output.out + output.err + DataRoot(data_root).status.read_text()

    view.chmod(0o700)
    assert main(["capture"]) == 0

    assert wiki_files_in(view) == as_published(LATER)
    after = view_status(data_root)
    assert after.last_published is not None and after.last_published > recorded.last_failure.at
    assert after.last_failure == recorded.last_failure


def wiki_gone(data_root: Path) -> None:
    (data_root / "wiki").rename(data_root / "wiki.away")


def wiki_not_mounted(data_root: Path) -> None:
    """The wiki is a filesystem of its own: unmounted, its directory is there and empty."""
    wiki_gone(data_root)
    (data_root / "wiki").mkdir()


def wiki_unreadable(data_root: Path) -> None:
    (data_root / "wiki" / "people" / "jordan-reyes.md").chmod(0)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
@pytest.mark.parametrize(
    ("lose", "reason"),
    [
        (wiki_gone, "the wiki is missing"),
        (wiki_not_mounted, "the wiki is missing"),
        (wiki_unreadable, "PermissionError: Permission denied"),
    ],
)
def test_a_wiki_that_is_missing_or_cant_be_read_publishes_nothing_and_removes_nothing(
    data_root: Path, view: Path, lose: Callable[[Path], None], reason: str
):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0
    write_wiki(data_root, LATER)
    was = files_in(view), stamps(view)
    lose(data_root)

    assert main(["capture"]) == 1

    assert (files_in(view), stamps(view)) == was
    failure = view_status(data_root).last_failure
    assert failure is not None and failure.reason == reason


def test_a_views_folder_that_isnt_in_the_vault_copy_is_never_made(
    data_root: Path, vault: Path, view: Path
):
    write_wiki(data_root, WIKI)
    view.rmdir()

    assert main(["capture"]) == 1

    assert not view.exists()
    failure = view_status(data_root).last_failure
    assert failure is not None
    assert failure.reason == "the view's folder isn't in the vault copy"


def test_a_views_folder_that_is_a_link_is_never_written_through(
    data_root: Path, vault: Path, view: Path
):
    write_wiki(data_root, WIKI)
    view.rmdir()
    view.symlink_to(vault / "Daily", target_is_directory=True)
    copy = files_in(vault / "Daily")

    assert main(["capture"]) == 1

    assert files_in(vault / "Daily") == copy
    failure = view_status(data_root).last_failure
    assert failure is not None
    assert failure.reason == "the view's folder is a link, or is reached through one"


@pytest.mark.parametrize(
    ("daily_notes", "named", "problem"),
    [
        # The wiki's day logs would be captured as the owner's daily notes.
        ("Daily", "Daily", "is the daily-notes folder, holds it, or is in it"),
        ("Journal/Daily", "Journal", "is the daily-notes folder, holds it, or is in it"),
        ("Daily", "Daily/Wiki", "is the daily-notes folder, holds it, or is in it"),
        # One folder on the owner's Mac, whose filesystem ignores case.
        ("Journal", "journal", "is the daily-notes folder, holds it, or is in it"),
        # What the units' grant of the folder refuses (deploy/home/lib.sh, vault_view).
        ("Daily", "", "is empty"),
        ("Daily", "/srv/Wiki", "is an absolute path"),
        ("Daily", "../Wiki", "climbs out of the vault"),
        ("Daily", "Notes/../../Wiki", "climbs out of the vault"),
        ("Daily", "Wiki/", "isn't a folder's plain path"),
        ("Daily", "Notes//Wiki", "isn't a folder's plain path"),
        ("Daily", "./Wiki", "isn't a folder's plain path"),
        ("Daily", ".obsidian", "is hidden, or in a hidden folder"),
        ("Daily", "Notes/.wiki", "is hidden, or in a hidden folder"),
        ("Daily", 'Wi"ki', "holds a quote, a backslash or a control character"),
        ("Daily", "Wi\\ki", "holds a quote, a backslash or a control character"),
        ("Daily", "Wi\tki", "holds a quote, a backslash or a control character"),
        # What a link to a file in the folder couldn't carry (#196): Obsidian reads each in a link.
        ("Daily", "Wiki #1", "holds a character a link can't (# ^ | [ ])"),
        ("Daily", "Wiki^", "holds a character a link can't (# ^ | [ ])"),
        ("Daily", "PA|Wiki", "holds a character a link can't (# ^ | [ ])"),
        ("Daily", "Notes/[Wiki]", "holds a character a link can't (# ^ | [ ])"),
    ],
)
def test_a_views_folder_that_wont_do_is_refused_as_configuration(
    data_root: Path,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    daily_notes: str,
    named: str,
    problem: str,
):
    write_wiki(data_root, WIKI)
    monkeypatch.setenv("PA_VAULT_DAILY_NOTES", daily_notes)
    monkeypatch.setenv("PA_VAULT_VIEW", named)
    copy = files_in(vault)

    assert main(["capture"]) == 1

    # Refused before the cycle starts: nothing is collected, published or recorded.
    assert files_in(vault) == copy
    assert not DataRoot(data_root).status.exists()
    output = capsys.readouterr()
    assert output.out == ""
    assert f"PA_VAULT_VIEW {problem}" in output.err
    # The folder's name is the owner's, and is never printed.
    assert named.strip("/.") == "" or named not in output.err


def test_a_view_named_without_a_vault_copy_is_refused(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv("PA_VAULT_DIR", raising=False)
    monkeypatch.setenv("PA_VAULT_VIEW", "Wiki")

    assert main(["capture"]) == 1

    assert "PA_VAULT_VIEW is set but PA_VAULT_DIR is not" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("daily_notes", "named"), [("Daily", "Wiki"), ("Journal/Daily", "Journal/Wiki")]
)
def test_a_view_beside_the_daily_notes_captures_nothing_as_a_daily_note(
    data_root: Path,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    daily_notes: str,
    named: str,
):
    (vault / "Daily").rename(vault / "Notes")
    (vault / daily_notes).parent.mkdir(exist_ok=True)
    (vault / "Notes").rename(vault / daily_notes)
    (vault / named).mkdir()
    monkeypatch.setenv("PA_VAULT_DAILY_NOTES", daily_notes)
    monkeypatch.setenv("PA_VAULT_VIEW", named)
    write_wiki(data_root, WIKI)

    assert main(["capture"]) == 0
    # The view now holds a day log, named for its day as a daily note is.
    assert (vault / named / "days" / "2026-10-05.md").is_file()
    assert "capture: obsidian: collected 1" in capsys.readouterr().out
    assert main(["capture"]) == 0

    assert "capture: obsidian: collected 0" in capsys.readouterr().out
    assert len(list((data_root / "l0" / "episodes").rglob("*.json"))) == 1


WHEN = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} \S+"
"""A time as `pa status` prints it."""


def view_line(capsys: pytest.CaptureFixture[str]) -> str:
    """`pa status`'s line about the view."""
    capsys.readouterr()
    assert main(["status"]) == 0
    [line] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("view:")]
    return line


def test_pa_status_shows_when_the_view_was_last_published(
    data_root: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0

    assert re.fullmatch(rf"view: last published {WHEN}; last failure none", view_line(capsys))


def test_pa_status_shows_the_views_last_failure_without_content(
    data_root: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0
    wiki_gone(data_root)
    assert main(["capture"]) == 1

    line = view_line(capsys)

    assert re.fullmatch(
        rf"view: last published {WHEN}; last failure {WHEN} \(the wiki is missing\)", line
    )
    assert main(["status"]) == 0
    assert SALT not in capsys.readouterr().out


def test_pa_status_with_no_view_published_says_so(
    data_root: Path, vault: Path, capsys: pytest.CaptureFixture[str]
):
    assert main(["capture"]) == 0

    assert view_line(capsys) == "view: last published never; last failure none"


def test_pa_view_publish_publishes_once_by_hand(
    data_root: Path, vault: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)

    assert main(["view", "publish"]) == 0

    assert wiki_files_in(view) == as_published(WIKI)
    assert capsys.readouterr().out == "view publish: wrote 7, removed 0\n"
    assert view_status(data_root).last_published is not None
    # It publishes and does nothing else: no cycle ran.
    assert not (data_root / "l0").exists()


def test_pa_view_publish_skips_while_another_job_holds_the_lock(
    data_root: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)

    with data_root_lock(DataRoot(data_root)):
        assert main(["view", "publish"]) == 0

    assert list(view.iterdir()) == []
    out = capsys.readouterr().out
    assert out == "view publish: skipped: another job holds the data root's lock\n"


def test_pa_view_publish_with_no_view_named_says_so(
    data_root: Path, vault: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)

    assert main(["view", "publish"]) == 1

    assert "no view is named: set PA_VAULT_VIEW" in capsys.readouterr().err
    assert not DataRoot(data_root).status.exists()


def test_pa_view_publish_that_fails_says_why_and_records_it(
    data_root: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    assert main(["view", "publish"]) == 1

    assert "pa: view publish: publish failed: the wiki is missing" in capsys.readouterr().err
    failure = view_status(data_root).last_failure
    assert failure is not None and failure.reason == "the wiki is missing"


# What a publish changes in a file (#196): links carry the folder's path, and text is inert.


def publish(data_root: Path, files: dict[str, str]) -> None:
    """Publish a wiki that holds `files` beside the pages every test here links."""
    write_wiki(data_root, {**WIKI, **files})
    assert main(["view", "publish"]) == 0


def test_a_link_to_a_page_points_at_its_file_in_the_views_folder_and_reads_the_same(
    data_root: Path, view: Path
):
    publish(data_root, {"days/2026-10-06.md": "- [[jordan-reyes]] called [ep:obsidian_0002]\n"})

    assert (view / "days" / "2026-10-06.md").read_text() == (
        "- [[Wiki/people/jordan-reyes|jordan-reyes]] called [ep:obsidian_0002]\n"
    )


PAGE = "# Pergola build\n\n## Notes\n"
"""How the page that `published_text` publishes starts."""


def published_text(data_root: Path, view: Path, written: str) -> str:
    """What a publish makes of `written`, as the free-form text of a page."""
    publish(data_root, {"topics/pergola-build.md": PAGE + written + "\n"})
    text = (view / "topics" / "pergola-build.md").read_text()
    assert text.startswith(PAGE) and text.endswith("\n")
    return text.removeprefix(PAGE).removesuffix("\n")


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        # Shown text stays what it was.
        ("[[jordan-reyes|Jordan]] called", "[[Wiki/people/jordan-reyes|Jordan]] called"),
        ("see [[pergola-build]]", "see [[Wiki/topics/pergola-build|pergola-build]]"),
        # A day log, named for its day as the owner's daily notes are.
        ("on [[2026-10-05]]", "on [[Wiki/days/2026-10-05|2026-10-05]]"),
        ("on [[days/2026-10-05]]", "on [[Wiki/days/2026-10-05|days/2026-10-05]]"),
        ("see [[people/jordan-reyes]]", "see [[Wiki/people/jordan-reyes|people/jordan-reyes]]"),
        # The files at the wiki's root.
        ("in [[proposals]]", "in [[Wiki/proposals|proposals]]"),
        ("the [[index]]", "the [[Wiki/index|index]]"),
        # As the index lists a page.
        (
            "- [[jordan-reyes]]: A neighbor.",
            "- [[Wiki/people/jordan-reyes|jordan-reyes]]: A neighbor.",
        ),
        # A heading or a block of a page, shown as Obsidian shows it.
        (
            "[[jordan-reyes#Current state]]",
            "[[Wiki/people/jordan-reyes#Current state|jordan-reyes > Current state]]",
        ),
        ("[[jordan-reyes#^b1|that]]", "[[Wiki/people/jordan-reyes#^b1|that]]"),
        ("[[jordan-reyes|the #1 neighbor]]", "[[Wiki/people/jordan-reyes|the #1 neighbor]]"),
        # A heading of the file itself names no other note.
        ("see [[#Notes]]", "see [[#Notes]]"),
        # Two on a line, and one beside a citation.
        (
            "[[jordan-reyes]] on [[pergola-build]] [ep:gmail_0003]",
            "[[Wiki/people/jordan-reyes|jordan-reyes]] on "
            "[[Wiki/topics/pergola-build|pergola-build]] [ep:gmail_0003]",
        ),
    ],
)
def test_every_kind_of_link_carries_the_folders_path_and_shows_what_it_showed(
    data_root: Path, view: Path, written: str, expected: str
):
    assert published_text(data_root, view, written) == expected


def targets(text: str) -> list[str]:
    """The note each link in `text` names, before any heading or shown text."""
    return re.findall(r"(?<!\\)\[\[([^\]|#]+)[^\]]*\]\]", text)


def opened(vault: Path, target: str) -> Path | None:
    """The note a link to `target` opens, as Obsidian resolves one: the note at that path from
    the vault's root, or else the note that path ends the path of, the nearest to the root."""
    notes = {
        note.relative_to(vault).with_suffix("").as_posix(): note for note in vault.rglob("*.md")
    }
    matches = [path for path in notes if path == target or path.endswith(f"/{target}")]
    return notes[min(matches, key=len)] if matches else None


def test_a_note_of_the_owners_that_shares_a_name_is_never_what_a_published_link_opens(
    data_root: Path, vault: Path, view: Path
):
    # Notes of the owner's own: one named as a page's slug is, a daily note for a day that has
    # a day log, and one named as a slug with no page is.
    (vault / "jordan-reyes.md").write_text("# My notes on Jordan\n")
    (vault / "Daily" / "2026-10-05.md").write_text("## Plans\nCall the roofer.\n")
    (vault / "shipping-updates.md").write_text("# Parcels\n")
    written = "[[jordan-reyes]] wrote on [[2026-10-05]] about [[shipping-updates]]"
    # As the wiki writes them, each link would open the owner's note.
    assert [opened(vault, target) for target in targets(written)] == [
        vault / "jordan-reyes.md",
        vault / "Daily" / "2026-10-05.md",
        vault / "shipping-updates.md",
    ]

    text = published_text(data_root, view, written)

    assert [opened(vault, target) for target in targets(text)] == [
        view / "people" / "jordan-reyes.md",
        view / "days" / "2026-10-05.md",
        None,
    ]
    # The slug with no page still names a path in the folder, which no note of theirs is at.
    assert text.endswith("about [[Wiki/shipping-updates|shipping-updates]]")


def test_a_link_to_a_day_with_no_day_log_points_among_the_folders_day_logs(
    data_root: Path, vault: Path, view: Path
):
    (vault / "Daily" / "2031-01-01.md").write_text("## Plans\nNew year.\n")

    text = published_text(data_root, view, "due [[2031-01-01]]")

    assert text == "due [[Wiki/days/2031-01-01|2031-01-01]]"
    assert opened(vault, "Wiki/days/2031-01-01") is None


@pytest.mark.parametrize("named", ["PA wiki", "Areas/PA wiki"])
def test_a_folder_named_with_a_space_or_in_another_folder_gives_links_that_resolve(
    data_root: Path, vault: Path, monkeypatch: pytest.MonkeyPatch, named: str
):
    (vault / named).mkdir(parents=True)
    monkeypatch.setenv("PA_VAULT_VIEW", named)
    (vault / "jordan-reyes.md").write_text("# My notes on Jordan\n")

    publish(data_root, {"days/2026-10-06.md": "- [[jordan-reyes]] called [ep:obsidian_0002]\n"})

    text = (vault / named / "days" / "2026-10-06.md").read_text()
    assert text == f"- [[{named}/people/jordan-reyes|jordan-reyes]] called [ep:obsidian_0002]\n"
    [target] = targets(text)
    assert opened(vault, target) == vault / named / "people" / "jordan-reyes.md"


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("```dataview\nTABLE file.name\n```", "```\nTABLE file.name\n```"),
        ("~~~tasks\nnot done\n~~~", "~~~\nnot done\n~~~"),
        ("````dataviewjs\ndv.pages()\n````", "````\ndv.pages()\n````"),
        ("``` query  \nfile:Recipes\n```", "```\nfile:Recipes\n```"),
        ("```{mermaid} title\ngraph TD\n```", "```\ngraph TD\n```"),
        # Wherever a block can start: indented, in a list item, in a quote, in a footnote.
        ("  ```button\n  name Run\n  ```", "  ```\n  name Run\n  ```"),
        ("- ```dataview\n  LIST\n  ```", "- ```\n  LIST\n  ```"),
        ("3. ~~~dataview\n   LIST\n   ~~~", "3. ~~~\n   LIST\n   ~~~"),
        ("> ```tasks\n> not done\n> ```", "> ```\n> not done\n> ```"),
        ("> - ```tasks", "> - ```"),
        ("[^1]: ```dataview\n    LIST\n    ```", "[^1]: ```\n    LIST\n    ```"),
        # Indented by a space of another kind, which Obsidian's editor counts as one.
        ("\u00a0```dataview\nLIST\n\u00a0```", "\u00a0```\nLIST\n\u00a0```"),
        # A line a device could read as a block's end, in a block or out of one.
        ("```\na\n```dataview\nLIST\n```", "```\na\n```\nLIST\n```"),
    ],
)
def test_a_fenced_block_is_published_with_no_language(
    data_root: Path, view: Path, written: str, expected: str
):
    assert published_text(data_root, view, written) == expected


@pytest.mark.parametrize(
    "written",
    [
        "```\nplain text\n```",
        "Run ```ls -la``` first.",
        "```ls -la``` lists them.",
        "- ~~2026-09-12 · Wood: decided cedar (me) [ep:gmail_0001]~~ superseded 2026-10-02 by "
        "redwood [ep:obsidian_0002]",
        "It cost ~~~$40~~~ $35.",
    ],
)
def test_what_is_no_fenced_blocks_language_stays_as_it_is(
    data_root: Path, view: Path, written: str
):
    assert published_text(data_root, view, written) == written


def test_a_line_ending_of_another_kind_hides_no_block_from_a_publish(data_root: Path, view: Path):
    """Obsidian starts a line at a carriage return too, alone or before a line feed."""
    written = "Posts are set.\r```dataview\r\nLIST\r\n```\r\n"
    write_wiki(data_root, WIKI)
    (data_root / "wiki" / "topics" / "pergola-build.md").write_bytes(written.encode())

    assert main(["view", "publish"]) == 0

    published = (view / "topics" / "pergola-build.md").read_bytes()
    assert published == b"Posts are set.\n```\nLIST\n```\n"


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("A <b>bold</b> claim.", r"A \<b>bold\</b> claim."),
        (
            '<iframe src="https://example.com/track"></iframe>',
            r'\<iframe src="https://example.com/track">\</iframe>',
        ),
        ('<img src="https://example.com/p.gif">', r'\<img src="https://example.com/p.gif">'),
        (
            "<script>fetch('https://example.com')</script>",
            r"\<script>fetch('https://example.com')\</script>",
        ),
        ("Seen <!-- but not this --> here.", r"Seen \<!-- but not this --> here."),
        ("<?xml version='1.0'?>", r"\<?xml version='1.0'?>"),
        ("<!DOCTYPE html>", r"\<!DOCTYPE html>"),
        # A link in angle brackets is HTML's syntax too. Its address stays readable.
        ("At <https://example.com/quote>.", r"At \<https://example.com/quote>."),
        ("From <jordan@example.com>.", r"From \<jordan@example.com>."),
        # One escaped already stays escaped, and a backslash that is itself escaped escapes
        # nothing.
        (r"A \<b>bold\</b> claim.", r"A \<b>bold\</b> claim."),
        (r"A \\<b>bold claim.", r"A \\\<b>bold claim."),
        # Code shows what it holds, so there the escape shows: no reading of where code starts
        # and ends has to match Obsidian's.
        ("Type `<br>` there.", r"Type `\<br>` there."),
        ("```\n<iframe src=x>\n```", "```\n\\<iframe src=x>\n```"),
        ("    <iframe src=x>", r"    \<iframe src=x>"),
    ],
)
def test_html_is_published_escaped_and_shown_as_text(
    data_root: Path, view: Path, written: str, expected: str
):
    assert published_text(data_root, view, written) == expected


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("<% tp.file.title %>", r"\<\% tp.file.title %>"),
        ("<%* await tp.user.run() %>", r"\<\%* await tp.user.run() %>"),
        # Templater reads a file's characters, whatever Markdown makes of them.
        (r"\<% tp.file.title %>", r"\<\% tp.file.title %>"),
        ("`<% tp.file.title %>`", r"`\<\% tp.file.title %>`"),
    ],
)
def test_a_template_command_is_published_as_none(
    data_root: Path, view: Path, written: str, expected: str
):
    text = published_text(data_root, view, written)

    assert text == expected
    assert "<%" not in text


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("![[Recipes]]", r"!\[\[Recipes]]"),
        ("![[jordan-reyes]]", r"!\[\[jordan-reyes]]"),
        ("![[scan.pdf#page=2|300]]", r"!\[\[scan.pdf#page=2|300]]"),
        ("![chart](https://example.com/c.png)", r"!\[chart](https://example.com/c.png)"),
        ("![](Attachments/scan.png)", r"!\[\](Attachments/scan.png)"),
        ('![a](https://example.com/c.png "t")', r'!\[a](https://example.com/c.png "t")'),
        # An image whose address is given on a line of its own.
        (
            "![pixel][p] and ![p]\n\n[p]: https://example.com/p.gif",
            "!\\[pixel][p] and !\\[p]\n\n[p\\]: https://example.com/p.gif",
        ),
        # One in what starts as a footnote's text.
        (
            "[^![a](https://example.com/p.gif) [^1]: A note.",
            r"[^!\[a](https://example.com/p.gif) [^1]: A note.",
        ),
        # An escaped `!` leaves a link behind it, and nothing reads that as an embed either.
        (r"\![[Recipes]]", r"\!\[\[Recipes]]"),
        (r"\![chart](https://example.com/c.png)", r"\!\[chart](https://example.com/c.png)"),
    ],
)
def test_an_embed_and_an_image_are_published_escaped_and_shown_as_text(
    data_root: Path, view: Path, written: str, expected: str
):
    text = published_text(data_root, view, written)

    assert text == expected
    assert "![" not in text


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("Named `= this.file.name` here.", r"Named \`= this.file.name` here."),
        ("`$= dv.pages().length`", r"\`$= dv.pages().length`"),
        ("``= 1 + 1``", r"\`\`= 1 + 1``"),
        # Dataview trims what the code holds, and code may start on the line before.
        ("` = this.file.name`", r"\` = this.file.name`"),
        ("`\u00a0= this.file.name`", "\\`\u00a0= this.file.name`"),
        ("Named `\n= this.file.name` here.", "Named \\`\n= this.file.name` here."),
        ("> Named `\n> = this.file.name` here.", "> Named \\`\n> = this.file.name` here."),
        # Whichever backtick a device takes as the start.
        ("`a`= this.file.name`", r"`a\`= this.file.name`"),
        (r"\\`= this.file.name`", r"\\\`= this.file.name`"),
        (r"\```= this.file.name``", r"\`\`\`= this.file.name``"),
    ],
)
def test_inline_code_a_query_plugin_would_run_is_published_escaped(
    data_root: Path, view: Path, written: str, expected: str
):
    assert published_text(data_root, view, written) == expected


@pytest.mark.parametrize("escaped", ["", "\\"])
@pytest.mark.parametrize("ending", ["", "= this.file.name", "\n= this.file.name"])
def test_a_long_run_of_backticks_doesnt_hold_a_publish_up(
    data_root: Path, view: Path, escaped: str, ending: str
):
    """A publish runs under the data root's lock, so no text may cost it more than its length:
    a run this long took a minute to read before each backtick was read once."""
    run = "`" * 30_000
    started = time.monotonic()

    text = published_text(data_root, view, f"Odd: {escaped}{run}{ending}")

    assert text == "Odd: " + (run.replace("`", "\\`") if ending else escaped + run) + ending
    assert time.monotonic() - started < 10


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        # A table whose second line is all blanks, and one of a great many links.
        ("| a |\n" + " " * 50_000 + "|x", "| a |\n" + " " * 50_000 + "|x"),
        (
            "| Who | Role |\n|---|---|\n" + "| [[jordan-reyes]] | neighbor |\n" * 100_000,
            "| Who | Role |\n|---|---|\n"
            + "| [[Wiki/people/jordan-reyes\\|jordan-reyes]] | neighbor |\n" * 100_000,
        ),
    ],
    ids=["blanks", "links"],
)
def test_a_long_table_doesnt_hold_a_publish_up(
    data_root: Path, view: Path, written: str, expected: str
):
    started = time.monotonic()

    assert published_text(data_root, view, written.rstrip("\n")) == expected.rstrip("\n")
    assert time.monotonic() - started < 10


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        # A link Markdown's way, to a note or by an address that isn't the web's or mail's.
        ("See [my notes](Recipes).", r"See [my notes\](Recipes)."),
        ("See [my notes](Daily/2020-01-01.md).", r"See [my notes\](Daily/2020-01-01.md)."),
        ("See [my notes](<Recipes>).", r"See [my notes\](\<Recipes>)."),
        (
            "[Run](obsidian://shell-commands/?execute=1)",
            r"[Run\](obsidian://shell-commands/?execute=1)",
        ),
        ("Quoted [ep:gmail_0001](Recipes)", r"Quoted [ep:gmail_0001\](Recipes)"),
        # One whose target is given on a line of its own, which a citation would take.
        ("[ep:gmail_0001]: Recipes", r"[ep:gmail_0001\]: Recipes"),
        ("> - [notes]: <Recipes>", r"> - [notes\]: \<Recipes>"),
        (
            "See [my\nnotes].\n\n[my\nnotes]:\nRecipes",
            "See [my\nnotes].\n\n[my\nnotes\\]:\nRecipes",
        ),
        (r"[my \] notes]: Recipes", r"[my \] notes\]: Recipes"),
        # A wiki link that isn't one of the wiki's.
        ("See [[Recipes]].", r"See \[\[Recipes]]."),
        ("See [[Jordan Reyes]].", r"See \[\[Jordan Reyes]]."),
        ("See [[../Daily/2020-01-01|a day]].", r"See \[\[../Daily/2020-01-01|a day]]."),
        ("See [[Wiki/people/jordan-reyes]].", r"See \[\[Wiki/people/jordan-reyes]]."),
        ("See [[jordan-reyes.md]].", r"See \[\[jordan-reyes.md]]."),
        ("See [[jordan-reyes", r"See \[\[jordan-reyes"),
        ("[[jordan-reyes|a <b>b</b>]]", r"\[\[jordan-reyes|a \<b>b\</b>]]"),
        # One that would take the next link's brackets for its own.
        (
            "[[Recipes|[[jordan-reyes]]",
            r"\[\[Recipes|[[Wiki/people/jordan-reyes|jordan-reyes]]",
        ),
        (r"\[[Recipes]]", r"\[\[Recipes]]"),
        ("[[[Recipes]]", r"\[\[\[Recipes]]"),
        ("[[]] and [[|Recipes]]", r"\[\[]] and \[\[|Recipes]]"),
        # A target Markdown would give a link of the wiki's, taking its brackets for its own.
        ("[[jordan-reyes]](Recipes)", r"[[Wiki/people/jordan-reyes|jordan-reyes]]\(Recipes)"),
        ("[[#Notes]](Recipes)", r"[[#Notes]]\(Recipes)"),
    ],
)
def test_a_link_that_could_open_a_note_outside_the_folder_is_published_as_text(
    data_root: Path, vault: Path, view: Path, written: str, expected: str
):
    text = published_text(data_root, view, written)

    assert text == expected
    assert all(target.startswith("Wiki/") for target in targets(text))


@pytest.mark.parametrize(
    "written",
    [
        "See [the quote](https://example.com/quote?id=7) and [mail](mailto:jordan@example.com).",
        "See [the quote]( HTTPS://example.com/quote ).",
        "Posts are set at https://example.com/pergola, per [ep:gmail_0001] [ep:obsidian_0002]",
        "- [ ] me → me: clean the gutters · promised 2026-12-05 [ep:obsidian_0003]",
        "- [x] task done (see above) [^1]\n\n[^1]: A footnote.",
        "- 2026-10-02 · Wood: decided redwood (me) [ep:obsidian_0002]",
        "How long? [needs lookup: how long does an untreated redwood pergola usually last?]",
        "It was 5 < 6, a <- b, I <3 it, and 3 > 2; cost $40 = 2 x $20. Done!",
        "The code is `4821`, the file `IMG_0412.jpg`, and `x = 1`.",
        "**Bold**, _plain_, ==marked==, #tagged, and ~~struck~~.",
        "| Day | Cost |\n|---|---|\n| Monday | $40 |",
        "> [!note] Heads up\n> A quote.",
    ],
)
def test_ordinary_text_is_published_as_it_is(data_root: Path, view: Path, written: str):
    assert published_text(data_root, view, written) == written


def test_a_link_in_a_table_keeps_the_table_whole(data_root: Path, view: Path):
    """A table's cells are split at each `|`, so there a link's is escaped, as Obsidian has
    it."""
    written = (
        "| Who | Role |\n| --- | --- |\n| [[jordan-reyes]] | neighbor |\n"
        "| [[jordan-reyes\\|Jordan]] | again |\n\nAnd [[jordan-reyes\\|Jordan]] outside it."
    )

    assert published_text(data_root, view, written) == (
        "| Who | Role |\n| --- | --- |\n"
        "| [[Wiki/people/jordan-reyes\\|jordan-reyes]] | neighbor |\n"
        "| [[Wiki/people/jordan-reyes\\|Jordan]] | again |\n\n"
        "And [[Wiki/people/jordan-reyes|Jordan]] outside it."
    )


PERSON = [
    ("---", None),
    ("type: person", None),
    ("aliases: [JR, Jordan]", None),
    ("emails: [jordan@example.com]", None),
    ("status: active", None),
    (
        "summary: A neighbor, helping [[pergola-build]] <b>along</b>.",
        r"summary: A neighbor, helping [[Wiki/topics/pergola-build|pergola-build]] \<b>along\</b>.",
    ),
    ("updated: 2026-10-05", None),
    ("---", None),
    ("# Jordan Reyes", None),
    ("", None),
    ("## Current state", None),
    ("Waiting on the revised quote [ep:gmail_0001].", None),
    ("", None),
    ("## Open loops", None),
    (
        "- [ ] [[summit-roofing]] → me: the revised quote (implied) · promised 2026-10-01 · "
        "due 2026-10-08 [ep:gmail_0001]",
        "- [ ] [[Wiki/summit-roofing|summit-roofing]] → me: the revised quote (implied) · "
        "promised 2026-10-01 · due 2026-10-08 [ep:gmail_0001]",
    ),
    (
        "- [x] me → [[jordan-reyes|Jordan]]: the gate code · asked 2026-09-28 [ep:gmail_0002] · "
        "closed 2026-09-29 [ep:obsidian_0003]",
        "- [x] me → [[Wiki/people/jordan-reyes|Jordan]]: the gate code · asked 2026-09-28 "
        "[ep:gmail_0002] · closed 2026-09-29 [ep:obsidian_0003]",
    ),
    ("", None),
    ("## Notes", None),
    (
        "Works at [[summit-roofing]]. [ep:gmail_0001]",
        "Works at [[Wiki/summit-roofing|summit-roofing]]. [ep:gmail_0001]",
    ),
]
"""A page's lines as the wiki writes them, each with what a publish makes of it when that is
something else: its links, and the HTML in its summary."""


def test_a_page_is_published_whole_with_only_its_links_and_active_text_changed(
    data_root: Path, view: Path
):
    publish(data_root, {"people/jordan-reyes.md": "".join(f"{line}\n" for line, _ in PERSON)})

    assert (view / "people" / "jordan-reyes.md").read_text().splitlines() == [
        line if published is None else published for line, published in PERSON
    ]


ACTIVE = (
    "# Pergola build\n\n## Notes\n"
    "[[jordan-reyes]] sent ![[Recipes]] and <img src=x> with `= this.file.name`.\n\n"
    "```dataview\nLIST\n```\n"
)
"""A page with a link and each kind of active text."""


def test_a_publish_of_active_text_leaves_the_wiki_as_it_is_and_a_second_writes_nothing(
    data_root: Path, view: Path, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, {**WIKI, "topics/pergola-build.md": ACTIVE})
    wiki = files_in(data_root / "wiki"), stamps(data_root / "wiki")
    history = wiki_history(data_root)

    assert main(["view", "publish"]) == 0

    assert (view / "topics" / "pergola-build.md").read_text() != ACTIVE
    assert (files_in(data_root / "wiki"), stamps(data_root / "wiki")) == wiki
    assert wiki_history(data_root) == history
    written = stamps(view)
    capsys.readouterr()

    assert main(["view", "publish"]) == 0

    assert stamps(view) == written
    assert capsys.readouterr().out == "view publish: wrote 0, removed 0\n"


def test_a_file_that_isnt_all_text_is_published_inert_like_any_other(data_root: Path, view: Path):
    write_wiki(data_root, WIKI)
    page = data_root / "wiki" / "topics" / "pergola-build.md"
    page.write_bytes(b"# Pergola build\n\xff\xfe [[jordan-reyes]] <b>\n")

    assert main(["view", "publish"]) == 0

    assert (view / "topics" / "pergola-build.md").read_text() == (
        "# Pergola build\n\ufffd\ufffd [[Wiki/people/jordan-reyes|jordan-reyes]] \\<b>\n"
    )
