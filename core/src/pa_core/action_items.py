"""The action items page: every open loop of the wiki on one page, in order of when it is due
(spec #183).

The host generates the page from the wiki's loop lines at every publish; no model writes it.
It belongs to the wiki view (ADR-0011), not the wiki: it is never committed, linted as a wiki
file, or mounted for the assistant, and lint keeps its name from every wiki page.

`action_items_page` is the one entry point. This module alone knows the grouping, the ordering,
the line format and the ids:

- **Groups.** Near term is anything overdue or due within 7 days, mid term anything due within
  60, long term the rest, and Unsure holds the loops with no due date. Each group lists what the
  owner owes under Mine, then what others owe under Waiting on, soonest first.
- **Estimates.** A loop with an estimated due date is placed by it, in its group and in the
  order, and reads `about Dec 12` where a given date reads `due Dec 12`. Nothing is overdue by
  an estimate: once it has passed, its item stays in near term, after the overdue ones and
  before the rest, unmarked.
- **The day.** A page is for one day, the day of the publish in the owner's time zone, and says
  which. It shows no time of day: the same loops on the same day give the same page, so a
  publish with nothing new leaves the file alone and the Sync client has nothing to send.
- **A line** is a Markdown task line: what the loop is, a link to the other party and to the
  topic whose page it is on, and its date, given or estimated. It shows no citation.
- **An item's id** is a digest of its loop's reference (`LoopReference`), written as an Obsidian
  block id at the end of the line, where reading view hides it. A device that ticks a line may
  change more of it than its box, so nothing reads the id by its place: `find_item_id` finds it
  wherever it is.
- **The published-items record** (`PublishedItems`) maps each id on the page to its reference,
  for the check-off collector. An id is a digest of its reference, so a record never maps one
  to another loop, however old the page a device still shows. It also names the open items
  whose tick is spent, which the publisher works out.
- **The owner's marks** (`Mark`). The page shows the marks it is given, each on its item: a
  ticked item checked, in place, and a note under its item (`with_marks`). `read_marks` reads
  them back from the page as a device left it, for the check-off collector and for a publish,
  and says how many lines it ignored. Which marks a page is given is the publisher's to say
  (`pa_home.view`): a tick holds its item's box while its check-off waits for the librarian.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pa_core.atomic import write_atomically
from pa_core.librarian.wiki import ACTION_ITEMS, OWNER, TOPIC, Loop, WikiLoop
from pa_core.status import ActionItemCounts

PAGE = ACTION_ITEMS
"""The page's file, at the root of the view's folder. A link to it goes by its name, which lint
keeps from every wiki page."""

_NEAR_TERM, _MID_TERM, _LONG_TERM, _UNSURE = "Near term", "Mid term", "Long term", "Unsure"
"""The groups of open items, in the page's order."""
_MINE, _WAITING_ON = "Mine", "Waiting on"
"""The two headings of a group: what the owner owes, then what others owe."""
_TITLE = "# Action items"
_HOW_TO_MARK = "Tick an item's box when it's done. To add a note, indent a line under the item."
"""The page's opening: its title, and how the owner marks an item."""
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_ID_LENGTH = 12
_ITEM_ID = re.compile(rf"(?<!\S)\^([0-9a-f]{{{_ID_LENGTH}}})(?![\w-])")
"""An item's id as its line holds it: a block id, `^` and the id, apart from the text around
it. An item's own text never holds one, since its carets are written escaped."""
_RECORD_VERSION = 1


@dataclass(frozen=True)
class Thresholds:
    """Where the page's groups end and how far back its closed section goes, in days from the
    day of the publish."""

    near_days: int = 7
    """Near term is anything overdue, or due within this many days."""
    mid_days: int = 60
    """Mid term is anything later that is due within this many days. Long term is the rest."""
    closed_days: int = 7
    """The closed section lists the loops closed within this many days."""


THRESHOLDS = Thresholds()
"""The page's thresholds unless configured otherwise: 7, 60 and 7 days."""


@dataclass(frozen=True)
class LoopReference:
    """Which loop an item is: what a check-off names its loop by. It holds no text of the
    loop's, which may derive from mail, only a digest of it."""

    page: str
    """The path in the wiki of the file the loop's line is in: a page, such as
    `topics/pergola-build.md`, or `own-tasks.md` for an own task that belongs to no topic."""
    owed_by: str
    """`me`, or a slug."""
    owed_to: str
    episodes: tuple[str, ...]
    """The episodes that opened the loop, as its line cites them."""
    text: str
    """A digest of what the loop is, as its line words it."""

    @classmethod
    def of(cls, found: WikiLoop) -> LoopReference:
        """The reference of a loop of the wiki. A loop keeps it while its line keeps its page,
        its parties, its opening citations and its wording: through a new due date, and through
        closing."""
        loop = found.loop
        text = hashlib.sha256(loop.what.encode()).hexdigest()[:16]
        return cls(found.path, loop.owed_by, loop.owed_to, loop.citations, text)

    @property
    def id(self) -> str:
        """The id of the item for this loop: a digest of the whole reference, so it depends on
        nothing else the wiki or the page holds."""
        whole = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(whole.encode()).hexdigest()[:_ID_LENGTH]

    def to_json(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "owed_by": self.owed_by,
            "owed_to": self.owed_to,
            "episodes": list(self.episodes),
            "text": self.text,
        }

    @classmethod
    def from_json(cls, value: Mapping[str, Any]) -> LoopReference:
        return cls(
            page=str(value["page"]),
            owed_by=str(value["owed_by"]),
            owed_to=str(value["owed_to"]),
            episodes=tuple(str(episode) for episode in value["episodes"]),
            text=str(value["text"]),
        )


@dataclass(frozen=True)
class CheckOff:
    """The owner's latest mark on an item, as L0 holds it: a tick, a note, or both."""

    reference: LoopReference
    ticked: bool
    note: str = ""


@dataclass(frozen=True)
class PublishedItems:
    """The published-items record: each id the page holds, with the reference of its loop."""

    open: Mapping[str, LoopReference] = field(default_factory=dict)
    """The open items, which take a tick."""
    closed: Mapping[str, LoopReference] = field(default_factory=dict)
    """The lines of the closed section, which the host wrote checked: no tick of the owner's."""
    spent: Mapping[str, datetime] = field(default_factory=dict)
    """The open items whose latest check-off is a spent tick, each with when that check-off
    was captured. A tick is spent once a librarian run has read it and its loop is open all the
    same: the page shows the item open again, by the host's hand and not the owner's. The
    publisher says which are (`pa_home.view`); a page generated here names none."""

    def to_json(self) -> dict[str, Any]:
        return {
            "version": _RECORD_VERSION,
            "open": {item: reference.to_json() for item, reference in self.open.items()},
            "closed": {item: reference.to_json() for item, reference in self.closed.items()},
            "spent": {item: captured.isoformat() for item, captured in self.spent.items()},
        }

    @classmethod
    def from_json(cls, value: Mapping[str, Any]) -> PublishedItems:
        if value.get("version") != _RECORD_VERSION:
            raise ValueError("a published-items record of another version")
        # A record written before a tick could be spent names none.
        spent = value.get("spent", {})
        return cls(
            open={item: LoopReference.from_json(ref) for item, ref in value["open"].items()},
            closed={item: LoopReference.from_json(ref) for item, ref in value["closed"].items()},
            spent={item: datetime.fromisoformat(captured) for item, captured in spent.items()},
        )


def read_published_items(path: Path) -> PublishedItems:
    """The published-items record at `path`, or an empty one if nothing was published yet."""
    if not path.exists():
        return PublishedItems()
    return PublishedItems.from_json(json.loads(path.read_bytes()))


def write_published_items(path: Path, items: PublishedItems) -> None:
    """Replace the published-items record at `path` with `items`, in one step. It names pages,
    parties and episodes, so it is the owner's alone to read."""
    write_atomically(path, (json.dumps(items.to_json(), indent=2) + "\n").encode(), mode=0o600)


def find_item_id(line: str) -> str | None:
    """The id of the item a line of the page holds, wherever it is on the line; None when the
    line holds none. The last one counts when a line holds more than one."""
    found = _ITEM_ID.findall(line)
    return found[-1] if found else None


@dataclass(frozen=True)
class ActionItems:
    """One generated page."""

    text: str
    """The page's text, before the changes a publish makes to every file of the view."""
    published: PublishedItems
    """The published-items record of this page."""
    counts: ActionItemCounts
    """How many open items the page lists, for the status."""


def action_items_page(
    loops: Iterable[WikiLoop],
    check_offs: Iterable[CheckOff] = (),
    *,
    day: date,
    thresholds: Thresholds = THRESHOLDS,
) -> ActionItems:
    """The action items page for the wiki's `loops`, open and closed, generated on `day`: the
    day of the publish in the owner's time zone.

    `check_offs` are the marks to show, each the owner's on one item: a ticked item is
    checked, in place, and its note is under it (`with_marks`). The same loops, check-offs, day
    and thresholds give the same page and the same record. A loop line the wiki holds twice is
    one item, and an open one where the wiki holds it both open and closed.
    """
    items: dict[str, _Item] = {}
    for found in sorted(loops, key=lambda found: not found.loop.is_open):
        reference = LoopReference.of(found)
        items.setdefault(reference.id, _Item(reference.id, reference, found))
    lines = [
        _TITLE,
        "",
        _HOW_TO_MARK,
        "",
        f"Generated {_day(day, day)}.",
    ]
    # Each group's items, in the page's order.
    listed: dict[str, list[_Item]] = {}
    for group in (_NEAR_TERM, _MID_TERM, _LONG_TERM, _UNSURE):
        listed[group] = []
        for side in (_MINE, _WAITING_ON):
            under = sorted(
                (
                    item
                    for item in items.values()
                    if item.loop.is_open
                    and (_group(item.loop, day, thresholds), _side(item.loop)) == (group, side)
                ),
                key=lambda item: _order(item, day),
            )
            if under:
                lines += [] if listed[group] else ["", f"## {group}"]
                lines += ["", f"### {side}", "", *(_open_line(item, day) for item in under)]
                listed[group] += under
    closed = sorted(
        (item for item in items.values() if _closed_within(item.loop, day, thresholds)),
        key=_latest,
    )
    if closed:
        days = "day" if thresholds.closed_days == 1 else f"{thresholds.closed_days} days"
        lines += ["", f"## Closed in the last {days}", ""]
        lines += [_closed_line(item, day) for item in closed]
    dated = [*listed[_NEAR_TERM], *listed[_MID_TERM], *listed[_LONG_TERM]]
    return ActionItems(
        text=with_marks("".join(f"{line}\n" for line in lines), marks_of(check_offs)),
        published=PublishedItems(
            open={item.id: item.reference for group in listed.values() for item in group},
            closed={item.id: item.reference for item in closed},
        ),
        counts=ActionItemCounts(
            near_term=len(listed[_NEAR_TERM]),
            mid_term=len(listed[_MID_TERM]),
            long_term=len(listed[_LONG_TERM]),
            unsure=len(listed[_UNSURE]),
            overdue=sum(_is_overdue(item.loop, day) for item in listed[_NEAR_TERM]),
            given=sum(item.loop.due is not None for item in dated),
            estimated=sum(item.loop.due is None for item in dated),
        ),
    )


@dataclass(frozen=True)
class _Item:
    """A loop as the page lists it."""

    id: str
    reference: LoopReference
    found: WikiLoop

    @property
    def loop(self) -> Loop:
        return self.found.loop


def _placed_by(loop: Loop) -> date | None:
    """The day a loop is placed by on the page: the day it was given as due, or else its
    estimate. None for a loop with neither."""
    return loop.due or loop.estimate


def _group(loop: Loop, day: date, thresholds: Thresholds) -> str:
    """The group an open loop is listed in on `day`."""
    placed_by = _placed_by(loop)
    if placed_by is None:
        return _UNSURE
    ahead = (placed_by - day).days
    if ahead <= thresholds.near_days:
        return _NEAR_TERM
    return _MID_TERM if ahead <= thresholds.mid_days else _LONG_TERM


def _side(loop: Loop) -> str:
    """Whose a loop is to settle: the owner's own, or one they wait on."""
    return _MINE if loop.owed_by == OWNER else _WAITING_ON


def _is_overdue(loop: Loop, day: date) -> bool:
    """Whether the day a loop was given as due has passed. Nothing is overdue by an estimate."""
    return loop.due is not None and loop.due < day


def _closed_within(loop: Loop, day: date, thresholds: Thresholds) -> bool:
    """Whether a loop closed inside the closed section's window, which ends on `day`."""
    return loop.closed is not None and (day - loop.closed.day).days <= thresholds.closed_days


def _order(item: _Item, day: date) -> tuple[bool, date, date, str, str]:
    """What a group's items are sorted by: the overdue ones first; then the day each is placed
    by, soonest first, so an item whose estimate has passed comes before every other that
    isn't overdue; then the day opened, which alone orders undated items."""
    loop = item.loop
    placed_by = _placed_by(loop) or date.min
    return not _is_overdue(loop, day), placed_by, loop.opened, loop.what.casefold(), item.id


def _latest(item: _Item) -> tuple[int, str, str]:
    """What the closed section's lines are sorted by: the day closed, latest first."""
    closed = item.loop.closed
    return -closed.day.toordinal() if closed else 0, item.loop.what.casefold(), item.id


def _open_line(item: _Item, day: date) -> str:
    """An open loop's task line."""
    loop = item.loop
    parts = ["**Overdue**"] if _is_overdue(loop, day) else []
    parts += _what(item.found)
    if loop.due is not None:
        parts.append(f"due {_day(loop.due, day)}")
    elif loop.estimate is not None:
        parts.append(f"about {_day(loop.estimate, day)}")
    return f"- [ ] {' · '.join(parts)} ^{item.id}"


def _closed_line(item: _Item, day: date) -> str:
    """A closed loop's line: checked, with the day it closed in place of the day it was due."""
    closed = item.loop.closed
    parts = [*_what(item.found), *([f"closed {_day(closed.day, day)}"] if closed else [])]
    return f"- [x] {' · '.join(parts)} ^{item.id}"


def _what(found: WikiLoop) -> list[str]:
    """What a loop is and whom it is with, as the parts of its line: for a loop the owner
    owes, what it is, then a link to the other party; for one owed to the owner, the party's
    link, then what it is; for one between two others, both; for an own task, what it is,
    with no party to link. A loop on a topic's page links the topic too."""
    loop = found.loop
    # A caret is written escaped, so no text reads as an item's id. Markdown shows it the same.
    what = (loop.what[:1].upper() + loop.what[1:]).replace("^", "\\^")
    if loop.owed_by == OWNER:
        parts = [what] if loop.owed_to == OWNER else [what, f"[[{loop.owed_to}]]"]
    elif loop.owed_to == OWNER:
        parts = [f"[[{loop.owed_by}]]: {what}"]
    else:
        parts = [f"[[{loop.owed_by}]] → [[{loop.owed_to}]]: {what}"]
    folder, _, name = found.path.partition("/")
    if folder == TOPIC.folder:
        parts.append(f"[[{name.removesuffix('.md')}]]")
    return parts


def _day(shown: date, today: date) -> str:
    """`shown` as the page writes a day: `Dec 9`, with its year when that isn't `today`'s."""
    year = "" if shown.year == today.year else f", {shown.year}"
    return f"{_MONTHS[shown.month - 1]} {shown.day}{year}"


# The owner's marks: what a publish writes on the page, and what a device leaves there.

_UNTICKED, _TICKED = "- [ ] ", "- [x] "
"""How an item's line starts as this module writes it: an open one, and one the owner ticked
or the wiki closed."""
_NOTE = "    - "
"""How a line of a note starts, under its item."""
_BOX = re.compile(r"\s*[-*+]\s+\[(?P<box>.)\]")
"""The start of a task line as a device may leave it, with what its box holds."""
_LIST_MARKERS = re.compile(r"^(?:(?:[-*+]|\[.\])(?:\s+|$))*")
"""What a line of a note may start with on a device, which is no part of the note: the marker
of a list item, and the box of a task."""


@dataclass(frozen=True)
class Mark:
    """The owner's mark on one item, as the page shows it: its box, and the note under it."""

    ticked: bool = False
    note: str = ""
    """The note's lines, each as `_note_line` leaves it."""


def marks_of(check_offs: Iterable[CheckOff]) -> dict[str, Mark]:
    """The mark each of `check_offs` is, by its item's id: the owner's latest on each item, as
    L0 holds them. A note is taken a line at a time, as `read_marks` takes one from the page,
    so a mark reads back from the page as it was written there."""
    marks: dict[str, Mark] = {}
    for check_off in check_offs:
        note = [line for raw in check_off.note.split("\n") if (line := _note_line(raw))]
        marks[check_off.reference.id] = Mark(check_off.ticked, "\n".join(note))
    return marks


def with_marks(text: str, marks: Mapping[str, Mark]) -> str:
    """The page `text`, as this module wrote it, showing `marks`, each by its item's id: a
    ticked item is checked, in place, and a note's lines are under its item, each a list item
    of its own.

    A publish changes a file's text before it writes it (`pa_home.view_text`), and those
    changes leave an item's line where it was, starting as it did and holding its id. So the
    marks may be put on the page as it is published, which keeps a note as the owner wrote
    it: it is their own word, typed into this file, and nothing derived from mail.
    """
    lines: list[str] = []
    for line in text.split("\n"):
        mark = marks.get(find_item_id(line) or "")
        if mark is None or not line.startswith((_UNTICKED, _TICKED)):
            lines.append(line)
            continue
        if mark.ticked:
            line = _TICKED + line.removeprefix(_UNTICKED).removeprefix(_TICKED)
        lines += [line, *(f"{_NOTE}{note}" for note in mark.note.split("\n") if note)]
    return "\n".join(lines)


def _note_line(line: str) -> str:
    """A line of a note, without what a device put around it: its indentation, and a list
    item's marker or a task's box, which Obsidian starts a line under a task with."""
    return _LIST_MARKERS.sub("", line.strip(), count=1).strip()


@dataclass(frozen=True)
class PageMarks:
    """What a page in the view's folder holds of the owner's, read as a device left it."""

    marks: Mapping[str, Mark]
    """The mark on each open item whose line the page holds, by the item's id."""
    ignored: int = 0
    """How many lines the page holds that are neither the host's nor a mark."""


def read_marks(text: str, published: PublishedItems) -> PageMarks:
    """The owner's marks on the page `text`, whose items `published` records: the box of each
    open item, and the lines indented under it, which are its note.

    - **An item is found by its id**, wherever a device left it on the line: a device that
      ticks a line may change more of it than its box.
    - **Only an open item takes a mark.** A line of the closed section is the host's own, and
      so is what is under it.
    - **A line that holds an id is never a note**, so an item's text, which may derive from
      mail, never becomes the owner's word.
    - **Everything else is ignored and counted**, the page's own opening and headings aside: a
      line with an id the record doesn't hold, a line typed on the page, text under no item,
      and an item's line left with no box to read.

    An item whose line the page holds twice, as a merge may leave it, is ticked if either line
    is, and its note is the lines under both.
    """
    ticked: dict[str, bool] = {}
    notes: dict[str, list[str]] = {}
    ignored = 0
    # Whose the indented lines that follow are: an open item's, the host's, or nobody's.
    under: str | None = None
    for line in text.split("\n"):
        if not line.strip():
            continue
        item, box = find_item_id(line), _BOX.match(line)
        if item is None:
            if line[0] in " \t" and under is not None:
                note = _note_line(line)
                if under != _HOSTS and note and note not in notes[under]:
                    notes[under].append(note)
            elif _OWN_LINE.fullmatch(line.rstrip()) is not None:
                under = None
            else:
                ignored += 1
                under = None
        elif item in published.open and box is not None:
            ticked[item] = ticked.get(item, False) or box["box"] in "xX"
            notes.setdefault(item, [])
            under = item
        elif item in published.closed:
            under = _HOSTS
        else:
            ignored += 1
            under = None
    marks = {item: Mark(ticked[item], "\n".join(notes[item])) for item in ticked}
    return PageMarks(marks, ignored)


_HOSTS = ""
"""What stands for a line of the host's own in `read_marks`, where an item's id would."""
_OWN_LINE = re.compile(
    rf"{re.escape(_TITLE)}|{re.escape(_HOW_TO_MARK)}"
    r"|Generated [A-Z][a-z]{2} \d{1,2}(?:, \d{4})?\."
    rf"|## (?:{_NEAR_TERM}|{_MID_TERM}|{_LONG_TERM}|{_UNSURE})|### (?:{_MINE}|{_WAITING_ON})"
    r"|## Closed in the last (?:day|\d+ days)"
)
"""A line of the page that is neither an item nor under one: its opening, and its headings."""
