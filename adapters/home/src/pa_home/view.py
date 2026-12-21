"""The view publisher: the host's copy of the wiki in the view's folder of the vault copy.

The wiki view is one folder of the owner's vault, which the Sync client carries to their devices
(ADR-0011). A publish copies the wiki's tree into it: the index, the root files, the day logs
and the pages.

- It writes what changed and leaves a file it would write unchanged alone, so the Sync client
  has nothing to send.
- It copies and never links, and reads only the regular files of the wiki's layout.
- A published file differs from the wiki's in two ways (`pa_home.view_text`): its links carry
  the folder's path, and its text is inert. Both follow from the wiki and the folder's name
  alone, so a second publish still writes nothing. The wiki's own files stay as they are.
- It adds two files of its own at the folder's root. One is the action items page
  (`pa_core.action_items`), generated from the wiki's loop lines for the day of the publish in
  the owner's time zone. The page is published as every file is, and the ids it holds are kept
  in the host's state (`DataRoot.published_items`). The wiki never holds it.
- The other is the lookups page (`pa_core.lookups_page`): every question the research step
  sent to the web, with what came back, and the questions waiting, generated from the
  research log and the wiki's question lines. It has no day of its own, so it is written only
  when one of them changes. Its text from the web is made inert by the page itself, since a
  publish's own pass leaves an address or a tag as it is.
- The action items page shows the owner's marks on its items: each item's latest check-off
  in L0, and the carry-over, which is whatever the page in the folder holds that L0 doesn't
  yet (`_kept`). So a mark made on a device is never written over, whenever it arrives.
- A tick holds its item's box while its check-off waits for the librarian, and no longer. Once
  a run has read it and the loop is open all the same, the tick is spent: the item is published
  open again, with its note, and the record names it for the check-off collector.
- A file is replaced by a rename over it. Its new bytes are first written whole under a hidden
  directory of the view's folder (`STAGING`), which the Sync client never scans, so no device
  ever gets part of a file or a temporary one.

`publish_view` is the step the capture cycle, the nightly job and `pa view publish` run, under
the data root's lock: it publishes and records the outcome in the status, with the counts of
the page's open items and of the check-offs that wait for the librarian.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, tzinfo
from pathlib import Path, PurePosixPath

from pa_core.action_items import (
    PAGE,
    CheckOff,
    Mark,
    PublishedItems,
    action_items_page,
    marks_of,
    read_marks,
    read_published_items,
    with_marks,
    write_published_items,
)
from pa_core.catalog import open_catalog
from pa_core.envelope import Kind, Source
from pa_core.errors import PaError
from pa_core.librarian.lookups import asked_questions
from pa_core.librarian.research_log import Lookup, ResearchLogError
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
from pa_core.lookups_page import PAGE as LOOKUPS_PAGE
from pa_core.lookups_page import lookups_page
from pa_core.normalizers.check_off import read_check_off
from pa_core.selection import latest_versions
from pa_core.status import ActionItemCounts, Failure, read_status, write_status
from pa_home.config import DataRoot, ViewConfig
from pa_home.filesystem_l0 import FilesystemL0
from pa_home.research_log import FilesystemResearchLog
from pa_home.view_text import published_text

STAGING = ".pa-publish"
"""The hidden directory of the view's folder a publish writes its files under before it renames
them into place. It is there only while a publish runs."""


class PublishError(PaError):
    """A publish that can't be made. Its message is its reason, written without content."""


@dataclass(frozen=True)
class PublishOutcome:
    """What one publish did, in counts and a reason, never content."""

    written: int = 0
    """How many files it wrote: new ones, and ones whose bytes had changed."""
    removed: int = 0
    """How many files it removed."""
    failure: str | None = None
    """Why it failed, leaving the view as it was; None when it published."""
    items: ActionItemCounts | None = None
    """How many open items the action items page it published lists; None when it failed."""
    waiting: int | None = None
    """How many items held a check-off the librarian hadn't read; None when it failed."""


def publish_view(
    data_root: DataRoot, view: ViewConfig, *, time_zone: tzinfo, now: Callable[[], datetime]
) -> PublishOutcome:
    """Publish the data root's wiki into `view`, with the action items page for the day it is
    in `time_zone`, the owner's, and record it in the status: when it published, how many
    items are open and how many check-offs wait for the librarian, or why it failed, as a
    reason without content. The caller holds the data root's lock. A failed publish fails
    nothing else, so it is returned and never raised, and the next publish tries again."""
    started = now()
    status = read_status(data_root.status)
    try:
        day = started.astimezone(time_zone).date()
        done = _publish(data_root, view, day, status.wiki.current_through, time_zone)
    except Exception as error:
        done = PublishOutcome(failure=_failure_reason(error))
    check_offs = status.check_offs
    if done.failure is None:
        counted = {"last_published": started, "action_items": done.items}
        recorded = status.view.model_copy(update=counted)
        check_offs = check_offs.model_copy(update={"waiting": done.waiting})
    else:
        failure = Failure(at=started, reason=done.failure)
        recorded = status.view.model_copy(update={"last_failure": failure})
    updated = status.model_copy(update={"view": recorded, "check_offs": check_offs})
    write_status(data_root.status, updated, at=now())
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


def _publish(
    data_root: DataRoot,
    view: ViewConfig,
    day: date,
    current_through: datetime | None,
    time_zone: tzinfo,
) -> PublishOutcome:
    """Publish the data root's wiki into `view`, with the action items page for `day`. The
    wiki is current through `current_through`: a check-off captured since then waits for the
    librarian, and every one does before its first run.

    The page shows the owner's marks: the latest check-off of each item in L0, and whatever
    the page in the folder holds that L0 doesn't yet (`_kept`). They are put on the page as it
    is published, so a note stays as the owner wrote it.

    A tick holds its item's box only while its check-off waits. A ticked check-off a run has
    read closed its loop, and the item is under Closed. When the loop is open all the same (the
    owner had the assistant reopen it, or the run left the check-off unplaced), the tick is
    spent, and the item is published open again with its note, for the owner to tick afresh.

    The page's published-items record goes into the host's state before anything in the folder
    changes, so the view never holds an id the record lacks. A publish that then fails leaves
    the record ahead of the page, which costs nothing: an item keeps its id from page to page,
    and an id never passes to another loop, so every id the older page holds still names its
    loop. A check-off names its loop as it stood when the owner marked it, and is on the item
    that loop has grown into since (`PublishedItems.id_of`). The spent ticks are the
    one part of the record that follows the page: it names one only once the folder holds the
    page that shows its item open, since the check-off collector reads a tick on an item the
    record names as a new one.
    """
    folder, files = _folder(view), _wiki_files(data_root.wiki)
    # The record the page in the folder was published with, whose ids the items keep.
    before = read_published_items(data_root.published_items)
    loops = read_loops(data_root.wiki)
    page = action_items_page(loops, day=day, thresholds=view.thresholds, before=before)
    name = PurePosixPath(PAGE)
    files[name] = page.text.encode()
    files[PurePosixPath(LOOKUPS_PAGE)] = _lookups_page(data_root, time_zone).encode()
    published = _published(files, view.path)
    # Each item's latest check-off, wherever its loop has grown since the owner marked it.
    latest: dict[str, tuple[datetime, CheckOff]] = {}
    for captured_at, check_off in sorted(_check_offs(data_root), key=lambda held: held[0]):
        latest[page.published.id_of(check_off.reference)] = (captured_at, check_off)
    in_l0 = marks_of({item: check_off for item, (_, check_off) in latest.items()})
    captured = {item: captured_at for item, (captured_at, _) in latest.items()}
    waiting = {
        item for item, at in captured.items() if current_through is None or at > current_through
    }
    spent = {
        item: captured[item]
        for item in page.published.open
        if item in in_l0 and in_l0[item].ticked and item not in waiting
    }
    # The page in the folder is read by the record it was published with, as the check-off
    # collector read it.
    marks = _kept(in_l0, _held_marks(folder, before), page.published, spent, before.spent)
    published[name] = with_marks(published[name].decode(), marks).encode()
    # Until the folder holds this page, the record names only the spent ticks an earlier
    # publish took off: the collector reads a tick on an item the record names as a new one.
    off_already = {item: at for item, at in spent.items() if before.spent.get(item) == at}
    write_published_items(data_root.published_items, replace(page.published, spent=off_already))
    done = _write_folder(folder, published)
    if spent != off_already:
        write_published_items(data_root.published_items, replace(page.published, spent=spent))
    return replace(done, items=page.counts, waiting=len(waiting))


def _lookups_page(data_root: DataRoot, time_zone: tzinfo) -> str:
    """The lookups page: the wiki's question lines, and the research log's records. A log
    that can't be read, as the store finds it or as the system does, is said on the page,
    which fails no publish: the action items page still reaches the owner."""
    try:
        records: tuple[Lookup, ...] | ResearchLogError = FilesystemResearchLog(
            data_root.research_log
        ).records()
    except ResearchLogError as error:
        records = error
    except OSError as error:
        # The system's description alone: its message names a file, which is real content.
        records = ResearchLogError(f"the research log can't be read ({_failure_reason(error)})")
    return lookups_page(asked_questions(data_root.wiki), records, time_zone=time_zone)


def _check_offs(data_root: DataRoot) -> list[tuple[datetime, CheckOff]]:
    """The owner's latest mark on each item of the action items page, as L0 holds it, with
    when it was captured: of an item's check-offs, the latest version (`pa_core.selection`).
    The catalog names the source's episodes, so a publish doesn't read all of L0."""
    store = FilesystemL0(data_root.l0)
    with open_catalog(data_root.catalog, store) as catalog:
        entries = catalog.from_source(Source.ACTION_ITEMS)
    envelopes = [held for entry in entries if (held := store.get(entry.episode_id))]
    found: list[tuple[datetime, CheckOff]] = []
    for envelope in latest_versions(envelopes):
        raw = store.get_raw(envelope.raw_ref) if envelope.kind == Kind.CHECK_OFF else None
        if raw is not None:
            found.append((envelope.captured_at, read_check_off(raw)))
    return found


def _held_marks(folder: Path, record: PublishedItems) -> Mapping[str, Mark]:
    """The owner's marks on the action items page as `folder` holds it, by `record`, the
    record of the items it was published with. None before the first publish. A link is never
    followed."""
    page = folder / PAGE
    if page.is_symlink() or not page.is_file():
        return {}
    return read_marks(page.read_bytes().decode(errors="replace"), record).marks


def _kept(
    in_l0: Mapping[str, Mark],
    held: Mapping[str, Mark],
    published: PublishedItems,
    spent: Mapping[str, datetime],
    spent_before: Mapping[str, datetime],
) -> dict[str, Mark]:
    """The marks a publish writes on the page: those `in_l0`, and the carry-over, which is
    whatever the page `held` on an item still open that L0 doesn't hold yet. A mark made on a
    device after the cycle's collection is on the page and not in L0, and the next cycle
    collects it from the page this publish leaves.

    The page in the folder never takes a mark away. A tick can be minutes on its way from a
    device (#194), so a page that shows none isn't one the owner unticked:

    - **A tick** on the page or in L0 is written ticked. An item is written unticked again
      only once its latest check-off in L0 says so, which is the collector's reading of a
      device that unticked it, or once its tick is spent.
    - **A spent tick** (`spent`: each item whose latest check-off is one, with when it was
      captured) is written unticked, whatever the page holds: the tick there is the one this
      publish takes off. Once the record says a publish took it off (`spent_before`), a tick
      on the page is a new one, kept as any tick L0 doesn't hold yet. A device that brings the
      old line back, as a merge may, reads the same as the owner ticking the item again.
    - **A note** on the page is written as the page has it, since it is L0's or newer. With
      none on the page, L0's note is written.
    """
    kept = {
        item: replace(mark, ticked=mark.ticked and item not in spent)
        for item, mark in in_l0.items()
    }
    for item, on_page in held.items():
        if item in published.open:
            known = kept.get(item, Mark())
            taken_off = item in spent and spent_before.get(item) != spent[item]
            ticked = known.ticked or (on_page.ticked and not taken_off)
            kept[item] = Mark(ticked, on_page.note or known.note)
    return kept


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


def _write_folder(folder: Path, files: Mapping[PurePosixPath, bytes]) -> PublishOutcome:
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
    return PublishOutcome(written=len(changed), removed=len(stale))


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
