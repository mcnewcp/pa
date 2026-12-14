"""The view publisher: the host's copy of the wiki in the view's folder of the vault copy.

The wiki view is one folder of the owner's vault, which the Sync client carries to their devices
(ADR-0011). A publish mirrors the wiki's tree into it: the index, the root files, the day logs
and the pages.

- It writes what changed and leaves a file it would write unchanged alone, so the Sync client
  has nothing to send.
- It copies and never links, and reads only the regular files of the wiki's layout.
- A published file differs from the wiki's in two ways (`pa_home.view_text`): its links carry
  the folder's path, and its text is inert. Both follow from the wiki and the folder's name
  alone, so a second publish still writes nothing. The wiki's own files stay as they are.
- It adds one file of its own at the folder's root, the action items page
  (`pa_core.action_items`), generated from the wiki's loop lines for the day of the publish in
  the owner's time zone. The page is published as every file is, and the ids it holds are kept
  in the host's state (`DataRoot.published_items`). The wiki never holds it.
- A file is replaced by a rename over it. Its new bytes are first written whole under a hidden
  directory of the view's folder (`STAGING`), which the Sync client never scans, so no device
  ever gets part of a file or a temporary one.

`publish_view` is the step the capture cycle, the nightly job and `pa view publish` run, under
the data root's lock: it publishes and records the outcome in the status, with the counts of
the page's open items.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, tzinfo
from pathlib import Path, PurePosixPath

from pa_core.action_items import PAGE, action_items_page, write_published_items
from pa_core.errors import PaError
from pa_core.librarian.wiki import (
    DAYS,
    FOLDERS,
    INDEX,
    ROOT_FILES,
    day_of,
    folder_files,
    is_page_name,
    read_loops,
)
from pa_core.status import ActionItemCounts, Failure, read_status, write_status
from pa_home.config import DataRoot, ViewConfig
from pa_home.view_text import published_text

STAGING = ".pa-publish"
"""The hidden directory of the view's folder a publish writes its files under before it renames
them into place. It is there only while a publish runs."""


class PublishError(PaError):
    """A publish that can't be made. Its message is its reason, written without content."""


@dataclass(frozen=True)
class Publish:
    """What one publish did, in counts and a reason, never content."""

    written: int = 0
    """How many files it wrote: new ones, and ones whose bytes had changed."""
    removed: int = 0
    """How many files it removed."""
    failure: str | None = None
    """Why it failed, leaving the view as it was; None when it published."""
    items: ActionItemCounts | None = None
    """How many open items the action items page it published lists; None when it failed."""


def publish_view(
    data_root: DataRoot, view: ViewConfig, *, time_zone: tzinfo, now: Callable[[], datetime]
) -> Publish:
    """Publish the data root's wiki into `view`, with the action items page for the day it is
    in `time_zone`, the owner's, and record it in the status: when it published and how many
    items are open, or why it failed, as a reason without content. The caller holds the data
    root's lock. A failed publish fails nothing else, so it is returned and never raised, and
    the next publish tries again."""
    started = now()
    try:
        done = _publish(data_root, view, started.astimezone(time_zone).date())
    except Exception as error:
        done = Publish(failure=_failure_reason(error))
    status = read_status(data_root.status)
    if done.failure is None:
        counted = {"last_published": started, "action_items": done.items}
        recorded = status.view.model_copy(update=counted)
    else:
        failure = Failure(at=started, reason=done.failure)
        recorded = status.view.model_copy(update={"last_failure": failure})
    write_status(data_root.status, status.model_copy(update={"view": recorded}), at=now())
    return done


def _failure_reason(error: Exception) -> str:
    """Why a publish failed, without content: an error of the system's is named by its type
    and description alone, never its message, which names a file."""
    if isinstance(error, PublishError):
        return str(error)
    if isinstance(error, OSError) and error.strerror:
        return f"{type(error).__name__}: {error.strerror}"
    return f"unexpected {type(error).__name__}"


def _folder(view: ViewConfig) -> Path:
    """The view's folder, once it's known to be a directory of the vault copy itself: a link
    there would take the publish, and what it removes, somewhere else. A folder that is missing
    is never made: install-schedules.sh makes it, with the units' grant of it, so one that
    has gone was taken away."""
    folder = view.folder
    if folder.is_symlink() or folder.resolve() != view.vault.resolve() / view.path:
        raise PublishError("the view's folder is a link, or is reached through one")
    if not folder.is_dir():
        raise PublishError("the view's folder isn't in the vault copy")
    return folder


def _wiki_files(tree: Path) -> dict[PurePosixPath, bytes]:
    """What a publish of the wiki at `tree` holds: each file of the wiki's layout, by its path
    in the view's folder. Anything else in the tree, and anything that isn't a regular file, is
    left out. A wiki without its index is missing (its directory is there, empty, while its
    filesystem isn't mounted): nothing is read, so the view is never emptied."""
    if not (tree / INDEX).is_file() or (tree / INDEX).is_symlink():
        raise PublishError("the wiki is missing")
    names = [PurePosixPath(name) for name in (INDEX, *ROOT_FILES)]
    for folder in FOLDERS:
        for entry in folder_files(tree, folder):
            named = day_of(entry.name) is not None if folder == DAYS else is_page_name(entry.name)
            if named:
                names.append(PurePosixPath(folder, entry.name))
    return {
        name: (tree / name).read_bytes()
        for name in names
        if (tree / name).is_file() and not (tree / name).is_symlink()
    }


def _publish(data_root: DataRoot, view: ViewConfig, day: date) -> Publish:
    """Publish the data root's wiki into `view`, with the action items page for `day`.

    The page's published-items record goes into the host's state before anything in the folder
    changes, so the view never holds an id the record lacks. A publish that then fails leaves
    the record ahead of the page, which costs nothing: an id is a digest of its loop's
    reference, so every id the older page holds still names its loop.
    """
    folder, files = _folder(view), _wiki_files(data_root.wiki)
    page = action_items_page(read_loops(data_root.wiki), day=day, thresholds=view.thresholds)
    files[PurePosixPath(PAGE)] = page.text.encode()
    published = _published(files, view.path)
    write_published_items(data_root.published_items, page.published)
    return replace(_mirror(folder, published), items=page.counts)


def _published(files: Mapping[PurePosixPath, bytes], path: str) -> dict[PurePosixPath, bytes]:
    """`files` as the view's folder at `path` in the vault holds them: each file's text with
    the two changes a publish makes (`published_text`). Bytes that are no text are published
    as the character that stands for them, so one bad file never stops a publish."""
    return {
        name: published_text(data.decode(errors="replace"), folder=path, files=files).encode()
        for name, data in files.items()
    }


@dataclass
class _Held:
    """What the view's folder holds, hidden files and folders aside, links never followed."""

    files: dict[PurePosixPath, Path] = field(default_factory=dict)
    """Its regular files, by their paths in the folder."""
    others: list[Path] = field(default_factory=list)
    """What is neither a regular file nor a directory, such as a symbolic link."""
    directories: list[Path] = field(default_factory=list)
    """Its directories, each after every directory in it."""


def _held(folder: Path) -> _Held:
    held = _Held()

    def walk(directory: Path) -> None:
        for entry in sorted(os.scandir(directory), key=lambda entry: entry.name):
            path = Path(entry.path)
            if entry.name.startswith("."):
                continue
            if entry.is_dir(follow_symlinks=False):
                walk(path)
                held.directories.append(path)
            elif entry.is_file(follow_symlinks=False):
                held.files[PurePosixPath(path.relative_to(folder).as_posix())] = path
            else:
                held.others.append(path)

    walk(folder)
    return held


def _mirror(folder: Path, files: Mapping[PurePosixPath, bytes]) -> Publish:
    """Make `folder` hold `files`, each by its path there, and nothing else, hidden files
    aside. Every changed file is written under `STAGING` before anything in the folder changes,
    so a publish that can't write leaves the folder as it was."""
    held = _held(folder)
    changed = {
        name: data
        for name, data in files.items()
        if name not in held.files or held.files[name].read_bytes() != data
    }
    stale = [path for name, path in held.files.items() if name not in files] + held.others
    staging = folder / STAGING
    _clear(staging)
    try:
        for name, data in changed.items():
            _make((staging / name).parent, folder)
            staged = os.open(staging / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(staged, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
        for path in stale:
            path.unlink()
        # A directory left with nothing in it goes; one the wiki has is made again below.
        for directory in held.directories:
            if not any(directory.iterdir()):
                directory.rmdir()
        for name in changed:
            _make((folder / name).parent, folder)
            (staging / name).replace(folder / name)
    finally:
        _clear(staging)
    return Publish(written=len(changed), removed=len(stale))


def _make(directory: Path, folder: Path) -> None:
    """Make `directory`, in `folder`, and each directory between them that is missing. Like
    the files a publish writes, they are the devbox user's alone, as what the Sync client
    writes in the copy is."""
    for missing in reversed([directory, *directory.parents]):
        if missing.is_relative_to(folder) and missing != folder:
            missing.mkdir(mode=0o700, exist_ok=True)


def _clear(staging: Path) -> None:
    """Remove the staging directory, whatever an interrupted publish left of it."""
    if staging.is_dir() and not staging.is_symlink():
        shutil.rmtree(staging)
    else:
        staging.unlink(missing_ok=True)
