"""The check-off collector: the owner's marks on the action items page (spec #183).

The page is a file of the wiki view, the one folder of the vault copy the host publishes
(ADR-0011). The Sync client brings back what the owner's devices did to it: a box ticked, a
note indented under an item. The collector only reads it.

- **What it reads**: the page, the published-items record the publish left in the host's state
  (`DataRoot.published_items`), and its own state of what it last captured for each item.
  `pa_core.action_items.read_marks` says what on the page is a mark.
- **What it writes**: a check-off payload for each item whose mark differs from that state. A
  mark is captured when it changes, never again while it stands, since a check-off's capture
  time is part of its episode's id (`pa_core.normalizers.check_off`).
- **A payload names its loop by reference** and holds the owner's note. It never holds the
  item's text, which may derive from mail.
- **An item unticked again** is a mark that changed, so it is captured as a version that says
  the item isn't ticked, and the librarian reads that one. It reopens nothing: once the wiki
  has closed the loop, its line is the host's and takes no mark.
- **A spent tick is unticked by the host**, not the owner: a librarian run read the check-off
  and its loop is open all the same, so the publish shows the item open again and names it in
  the record (`PublishedItems.spent`). The mark last captured stands while the box stays
  unticked, so no version says the owner unticked it. A tick in the box is a new mark: the
  owner ticked the item again, or a device brought the old line back, which the page can't
  tell apart. Either is captured once, as a new version.
- **What it ignores** is counted and nothing more (`CheckOffCollector.ignored`): a tick on a
  line whose id the record doesn't hold, a line typed on the page, text under no item. The
  capture cycle keeps the count in the status.

Its state is `check-offs.json` in its state directory: each marked item's id with a digest of
the mark last captured and when it was captured, and never a note.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel

from pa_core.action_items import PAGE, CheckOff, Mark, read_marks, read_published_items
from pa_core.envelope import Source
from pa_core.errors import MalformedPayloadError
from pa_core.normalizers.check_off import encode_check_off
from pa_home.collectors import CollectionError, SourceInbox, read_state, write_state

_STATE = "check-offs.json"


class CheckOffState(BaseModel):
    captured: dict[str, str] = {}
    """Each item a mark was captured for, by its id, and a digest of the mark last captured."""
    captured_at: dict[str, AwareDatetime] = {}
    """When each of those marks was captured, which is what the published-items record names
    a check-off by."""


class CheckOffCollector:
    """Collects the owner's marks on the action items page in `view`, the view's folder, whose
    items the published-items record at `published_items` names."""

    source = Source.ACTION_ITEMS

    def __init__(self, view: Path, published_items: Path, time_zone: ZoneInfo) -> None:
        self.view = view
        self.published_items = published_items
        self.time_zone = time_zone
        self.ignored: int | None = None
        """How many lines of the page the last collection ignored; None before the first."""

    def collect(self, inbox: SourceInbox, state: Path, *, now: Callable[[], datetime]) -> None:
        page = self.view / PAGE
        # A link could point outside the view; the page is a file the host published. Before
        # the first publish there is none, and nothing to collect.
        if page.is_symlink() or not page.is_file():
            self.ignored = 0
            return
        published = read_published_items(self.published_items)
        found = read_marks(page.read_bytes().decode(errors="replace"), published)
        self.ignored = found.ignored
        saved = read_state(state / _STATE, CheckOffState)
        captured, captured_at = dict(saved.captured), dict(saved.captured_at)
        unnamed = 0
        for item, mark in found.marks.items():
            # The host took a spent tick off the page. So while the box is unticked the mark
            # stands as it was captured, ticked, and a tick in the box is a new one.
            spent = item in captured and _is_spent(published.spent.get(item), captured_at.get(item))
            as_captured = Mark(not mark.ticked, mark.note) if spent else mark
            if captured.get(item, _UNMARKED) == _digest(as_captured):
                continue
            # To the clock's precision: a librarian run takes what was captured up to its
            # cursor, and a time rounded down could fall behind one.
            read_at = now().astimezone(self.time_zone)
            check_off = CheckOff(published.open[item], mark.ticked, mark.note)
            try:
                raw = encode_check_off(check_off, captured_at=read_at)
            except MalformedPayloadError:
                unnamed += 1
                continue
            inbox.write(item, raw)
            captured[item], captured_at[item] = _digest(mark), read_at
        write_state(
            state / _STATE,
            saved.model_copy(update={"captured": captured, "captured_at": captured_at}),
        )
        if unnamed:
            raise CollectionError(
                f"the published-items record names the loop of {unnamed} marked "
                f"{'item' if unnamed == 1 else 'items'} as no check-off can"
            )

    def backfill(
        self,
        inbox: SourceInbox,
        state: Path,
        *,
        window_start: datetime,
        now: Callable[[], datetime],
    ) -> None:
        """The page holds the owner's marks as they stand and no history, so a backfill
        collects."""
        self.collect(inbox, state, now=now)


def _is_spent(spent: datetime | None, captured_at: datetime | None) -> bool:
    """Whether the mark last captured for an item is the spent tick the record names for it,
    by `spent`, when that check-off was captured. The mark was captured at `captured_at`: a
    later capture is another check-off, whatever a record no publish has replaced since still
    says. State kept before the time was recorded holds none, and then the mark last captured
    is the one the record names, since any capture since would have recorded its time."""
    return spent is not None and captured_at in (None, spent)


def _digest(mark: Mark) -> str:
    whole = json.dumps([mark.ticked, mark.note], ensure_ascii=False)
    return hashlib.sha256(whole.encode()).hexdigest()


_UNMARKED = _digest(Mark())
"""An item nothing was captured for stands as one with no mark: not ticked, no note."""
