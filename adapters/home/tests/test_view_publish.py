"""Publishing the wiki view: `pa capture`, `pa nightly`, `pa view publish` and `pa status` over a
temporary data root and a temporary vault copy, configured as the owner would configure them.

The view is a folder of the vault copy (`PA_VAULT_VIEW`), made beforehand as install-schedules.sh
makes it. The Sync client never runs here. Tests assert on the view's folder, the rest of the
copy, the wiki, and the status.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from pa_core.status import ViewStatus, read_status
from pa_home.cli import main
from pa_home.config import DataRoot
from pa_home.git_wiki import GitWikiRepository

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

    assert files_in(view) == WIKI
    assert "capture: view: wrote 5, removed 0" in capsys.readouterr().out
    written = stamps(view)

    assert main(["capture"]) == 0

    assert stamps(view) == written
    assert "capture: view: wrote 0, removed 0" in capsys.readouterr().out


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

    assert files_in(view) == {**dropped, ".DS_Store": "a device's own\n"}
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
    assert files_in(view) == WIKI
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

    assert files_in(view) == WIKI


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
