"""The owner's marks on the action items page, from a device to L0 and back onto the page:
capture cycles over a temporary data root and a temporary vault copy (#199).

A test plays the owner's device by editing the page in the view's folder, as the Sync client
would leave it, then runs a cycle as `pa capture` configures one. It asserts on L0, the page,
the collector's inbox and the status. Everything here is fictional.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.action_items import (
    CheckOff,
    LoopReference,
    Mark,
    PublishedItems,
    read_published_items,
    write_published_items,
)
from pa_core.envelope import Envelope, Kind, Source
from pa_core.normalizers.check_off import read_check_off
from pa_core.owner import Owner
from pa_core.selection import latest_versions
from pa_core.status import CheckOffCounts, read_status, write_status
from pa_home.capture import CycleOutcome, capture_cycle
from pa_home.cli import build_collectors, main
from pa_home.collectors import SourceInbox
from pa_home.config import DataRoot, ViewConfig, load_capture_config
from pa_home.filesystem_l0 import FilesystemL0
from pa_home.git_wiki import GitWikiRepository

CHICAGO = ZoneInfo("America/Chicago")
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
NOON = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)
"""Noon in Chicago on Saturday, December 5."""
CADENCE = timedelta(minutes=15)

# Distinctive text in a loop, which derives from mail and must never reach a payload.
SALT = "the Bellwether loft deposit"


def frontmatter(kind: str) -> str:
    fields = f"type: {kind}\naliases: []\nstatus: active\nsummary: A page.\nupdated: 2026-12-01"
    return f"---\n{fields}\n---\n"


def page(title: str, *loops: str) -> str:
    """A wiki page's text, with `loops` as its loop lines."""
    return "\n".join([f"# {title}", "", "## Open loops", *loops, ""])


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
"""A wiki with three open loops (the deposit, the gate code, the spare key) and one closed
yesterday (the estimate)."""

DEPOSIT = LoopReference(
    page="orgs/summit-roofing.md",
    owed_by="me",
    owed_to="summit-roofing",
    episodes=("gmail_0001",),
    what_digest=hashlib.sha256(f"pay {SALT}".encode()).hexdigest()[:16],
)
"""The deposit's loop, as a check-off names it."""


class Clock:
    """A clock the test moves by hand."""

    def __init__(self, now: datetime = NOON) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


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


class Device:
    """The owner's device, standing in a cycle as the collector after the check-off collector:
    its collection is an edit to the page, which the Sync client brings after the marks were
    collected and before the publish."""

    source = Source.OBSIDIAN

    def __init__(self, edit: Callable[[], object]) -> None:
        self.edit = edit

    def collect(self, inbox: SourceInbox, state: Path, *, now: Callable[[], datetime]) -> None:
        self.edit()

    def backfill(
        self,
        inbox: SourceInbox,
        state: Path,
        *,
        window_start: datetime,
        now: Callable[[], datetime],
    ) -> None:
        raise NotImplementedError


def cycle(
    data_root: DataRoot, clock: Clock, *, then: Callable[[], object] | None = None
) -> CycleOutcome:
    """A capture cycle at the clock's time, with the collectors and the view the environment
    configures, as `pa capture` runs one. With `then`, the owner's device makes that edit
    once the cycle has collected."""
    config = load_capture_config()
    device = [] if then is None else [Device(then)]
    return capture_cycle(
        data_root,
        collectors=[*build_collectors(config, CHICAGO, data_root), *device],
        owner=OWNER,
        time_zone=CHICAGO,
        cadences=config.cadences,
        view=config.view,
        now=clock,
    )


def next_cycle(
    data_root: DataRoot, clock: Clock, *, then: Callable[[], object] | None = None
) -> CycleOutcome:
    """The cycle a quarter of an hour on."""
    clock.now += CADENCE
    return cycle(data_root, clock, then=then)


def the_page(view: ViewConfig) -> Path:
    return view.folder / "action-items.md"


def on_the_device(view: ViewConfig, item: str, change: str = "- [x]", *under: str) -> None:
    """Edit the page as the owner's device does: the line of the item that says `item` gets
    `change` for its box, and the lines `under` are put under it."""
    lines = the_page(view).read_text().splitlines()
    [at] = [number for number, line in enumerate(lines) if item in line]
    lines[at] = change + lines[at][len("- [ ]") :]
    lines[at + 1 : at + 1] = under
    the_page(view).write_text("".join(f"{line}\n" for line in lines))


def envelopes(data_root: DataRoot) -> list[Envelope]:
    """The check-off episodes in L0, by capture time."""
    found = [e for e in FilesystemL0(data_root.l0).envelopes() if e.source == Source.ACTION_ITEMS]
    return sorted(found, key=lambda envelope: envelope.captured_at)


def check_offs(data_root: DataRoot) -> list[CheckOff]:
    """What each check-off episode in L0 holds, by capture time."""
    store = FilesystemL0(data_root.l0)
    return [read_check_off(store.get_raw(e.raw_ref) or b"") for e in envelopes(data_root)]


def test_a_tick_on_a_published_item_is_collected_once_as_the_owners_check_off(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    assert check_offs(data_root) == []

    on_the_device(view, "Pay the Bellwether")
    ticked = next_cycle(data_root, clock)

    assert ticked.collected[Source.ACTION_ITEMS] == 1 and not ticked.failed
    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True, note=""))]
    [envelope] = envelopes(data_root)
    assert envelope.kind == Kind.CHECK_OFF
    assert envelope.captured_at == NOON + CADENCE
    assert envelope.thread_ref == DEPOSIT.id

    unchanged = next_cycle(data_root, clock)

    assert unchanged.collected[Source.ACTION_ITEMS] == 0 and not unchanged.failed
    assert len(envelopes(data_root)) == 1


GATE_CODE = LoopReference(
    page="topics/pergola-build.md",
    owed_by="me",
    owed_to="jordan-reyes",
    episodes=("gmail_0002",),
    what_digest=hashlib.sha256(b"send the gate code").hexdigest()[:16],
)


def stored(data_root: DataRoot) -> str:
    """Everything a check-off left in the inbox and in L0, payloads and envelopes alike."""
    kept = [data_root.inbox, data_root.l0 / "raw" / "action_items", data_root.l0 / "episodes"]
    files = [path for directory in kept for path in directory.rglob("*") if path.is_file()]
    return "\n".join(path.read_text() for path in sorted(files))


def test_a_tick_with_a_note_and_a_note_under_an_unticked_item_are_each_collected(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)

    # A line under a task starts as a task on a device, indented by a tab or by spaces.
    on_the_device(
        view,
        "Pay the Bellwether",
        "- [x]",
        "\t- paid by check",
        "\t- [ ] they'll send a receipt",
    )
    on_the_device(view, "Send the gate code", "- [ ]", "    pushed to January")
    outcome = next_cycle(data_root, clock)

    assert outcome.collected[Source.ACTION_ITEMS] == 2 and not outcome.failed
    assert sorted(check_offs(data_root), key=lambda check_off: check_off.mark.ticked) == [
        CheckOff(GATE_CODE, Mark(ticked=False, note="pushed to January")),
        CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check\nthey'll send a receipt")),
    ]
    # A payload names its loop and holds the owner's note, never the item's text.
    kept = stored(data_root)
    assert "paid by check" in kept and "pushed to January" in kept
    assert "Bellwether" not in kept and "gate code" not in kept


def rewrite_on_the_device(view: ViewConfig, old: str, new: str) -> None:
    """Edit the page as the owner's device does: `old`, which it holds once, becomes `new`."""
    text = the_page(view).read_text()
    assert text.count(old) == 1
    the_page(view).write_text(text.replace(old, new))


def test_a_later_edit_to_the_note_is_collected_as_a_new_version_of_the_items_check_off(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)

    rewrite_on_the_device(view, "paid by check", "paid by check, they'll send a receipt")
    outcome = next_cycle(data_root, clock)

    assert outcome.collected[Source.ACTION_ITEMS] == 1
    assert check_offs(data_root) == [
        CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check")),
        CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check, they'll send a receipt")),
    ]
    first, second = envelopes(data_root)
    assert first.thread_ref == second.thread_ref == DEPOSIT.id
    assert latest_versions([first, second]) == [second]


def reading_view(view: ViewConfig) -> str:
    """The page as Obsidian's reading view shows it: no block ids."""
    return re.sub(r" \^[0-9a-z-]+$", "", the_page(view).read_text(), flags=re.MULTILINE)


def test_the_page_shows_a_ticked_item_with_its_note_through_every_later_publish(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)

    # The note is the owner's own word, with a link to a note of theirs.
    on_the_device(
        view, "Pay the Bellwether", "- [x]", "\t- [ ] paid by check, see [[Receipts 2026]] <soon>"
    )
    next_cycle(data_root, clock)

    marked = (
        f"- [x] **Overdue** · Pay {SALT} · [[Wiki/orgs/summit-roofing|summit-roofing]] "
        "· due Dec 3\n"
        "    - paid by check, see [[Receipts 2026]] <soon>\n"
        "- [ ] Send the gate code"
    )
    assert marked in reading_view(view)
    published = the_page(view).read_bytes(), the_page(view).stat().st_mtime_ns

    later = next_cycle(data_root, clock)

    assert later.collected[Source.ACTION_ITEMS] == 0
    assert later.view is not None and (later.view.written, later.view.removed) == (0, 0)
    assert (the_page(view).read_bytes(), the_page(view).stat().st_mtime_ns) == published

    # The next day's page is another page, and holds the mark still.
    clock.now += timedelta(days=1)
    tomorrow = cycle(data_root, clock)

    assert tomorrow.collected[Source.ACTION_ITEMS] == 0
    assert "Generated Dec 6." in reading_view(view) and marked in reading_view(view)
    assert len(envelopes(data_root)) == 1


def ignored(data_root: DataRoot) -> int | None:
    """How many lines the status says the collector's last collection ignored."""
    return read_status(data_root.status).check_offs.ignored


def test_what_is_no_mark_on_a_published_item_is_ignored_and_counted(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    assert next_cycle(data_root, clock).collected[Source.ACTION_ITEMS] == 0
    # The page as the host writes it holds nothing to ignore.
    assert ignored(data_root) == 0
    published = the_page(view).read_text()

    typed = [
        "- [x] Call the plumber ^0123456789ab",  # a tick on a line with an id nobody published
        "- [ ] Buy stamps",  # a task typed on the page
        "    - at the post office",  # and what is under it, which is under no item
        "",
        "Something to remember",  # text under no item
    ]
    the_page(view).write_text(published + "".join(f"{line}\n" for line in typed))
    outcome = next_cycle(data_root, clock)

    assert outcome.collected[Source.ACTION_ITEMS] == 0 and not outcome.failed
    assert check_offs(data_root) == []
    assert ignored(data_root) == 4
    # The publish put the page back as the host writes it, so nothing is left to ignore.
    assert the_page(view).read_text() == published
    next_cycle(data_root, clock)
    assert ignored(data_root) == 0


def test_a_ticked_line_a_device_changed_is_found_by_its_id_and_is_not_ignored(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    published = the_page(view).read_text()
    deposit, gate_code = [line for line in published.splitlines() if "· due " in line]
    deposit_id, gate_code_id = deposit[-13:], gate_code[-13:]
    assert deposit_id.startswith("^") and gate_code_id.startswith("^")

    # A task plugin stamps a completed task, before the id or after it, and a device may move
    # the id anywhere on the line.
    stamped = f"- [x]{deposit[5:-14]} ✅ 2026-12-05 {deposit_id}"
    moved = f"* [X] {gate_code_id} {gate_code[6:-14]} ✅ 2026-12-05"
    the_page(view).write_text(published.replace(deposit, stamped).replace(gate_code, moved))
    outcome = next_cycle(data_root, clock)

    assert outcome.collected[Source.ACTION_ITEMS] == 2
    assert ignored(data_root) == 0
    assert sorted(check_offs(data_root), key=lambda mark: mark.reference.page) == [
        CheckOff(DEPOSIT, Mark(ticked=True)),
        CheckOff(GATE_CODE, Mark(ticked=True)),
    ]
    # The publish wrote both lines as the host writes them, ticked.
    as_ticked = published.replace(deposit, f"- [x]{deposit[5:]}")
    assert the_page(view).read_text() == as_ticked.replace(gate_code, f"- [x]{gate_code[5:]}")


def test_a_line_of_the_closed_section_is_the_hosts_and_takes_no_mark(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    published = the_page(view).read_text()
    assert "- [x] Sign the estimate" in published

    # The host wrote the box checked: it is no tick of the owner's, and unticking reopens nothing.
    on_the_device(view, "Sign the estimate", "- [ ]", "    - not signed after all")
    outcome = next_cycle(data_root, clock)

    assert outcome.collected[Source.ACTION_ITEMS] == 0
    assert (check_offs(data_root), ignored(data_root)) == ([], 0)
    assert the_page(view).read_text() == published


# The carry-over: a publish keeps what the page holds that L0 doesn't yet


def test_a_mark_made_after_the_collection_is_kept_by_the_publish_and_collected_by_the_next_cycle(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)

    def tick() -> None:
        on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
        on_the_device(view, "Send the gate code", "- [ ]", "\t- [ ] pushed to January")

    outcome = next_cycle(data_root, clock, then=tick)

    assert outcome.collected[Source.ACTION_ITEMS] == 0 and check_offs(data_root) == []
    # The publish kept the marks, each as the host writes one.
    assert outcome.view is not None and outcome.view.failure is None
    marked = (
        f"- [x] **Overdue** · Pay {SALT} · [[Wiki/orgs/summit-roofing|summit-roofing]] "
        "· due Dec 3\n"
        "    - paid by check\n"
        "- [ ] Send the gate code · [[Wiki/people/jordan-reyes|jordan-reyes]] · "
        "[[Wiki/topics/pergola-build|pergola-build]] · due Dec 9\n"
        "    - pushed to January\n"
    )
    assert marked in reading_view(view)

    collected = next_cycle(data_root, clock)

    assert collected.collected[Source.ACTION_ITEMS] == 2
    assert sorted(check_offs(data_root), key=lambda check_off: check_off.mark.ticked) == [
        CheckOff(GATE_CODE, Mark(ticked=False, note="pushed to January")),
        CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check")),
    ]
    assert marked in reading_view(view)


def test_a_publish_never_takes_a_mark_off_the_page_on_the_strength_of_the_page_alone(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    unmarked = the_page(view).read_text()
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)
    marked = the_page(view).read_text()
    assert "- [x] **Overdue**" in marked and "    - paid by check\n" in marked

    # After the collection, the page comes back as a device held it before the tick: the tick
    # is in L0, and a page without it is no word of the owner's that they took it back.
    outcome = next_cycle(data_root, clock, then=lambda: the_page(view).write_text(unmarked))

    assert outcome.collected[Source.ACTION_ITEMS] == 0
    assert the_page(view).read_text() == marked
    assert next_cycle(data_root, clock).collected[Source.ACTION_ITEMS] == 0
    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check"))]


def test_an_item_unticked_on_a_device_is_a_new_version_and_the_page_shows_it_open_again(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)

    # The owner ticked the wrong item, and takes the tick back before a collection.
    rewrite_on_the_device(view, "- [x] **Overdue**", "- [ ] **Overdue**")
    unticked = next_cycle(data_root, clock)

    assert unticked.collected[Source.ACTION_ITEMS] == 1
    assert check_offs(data_root)[1:] == [
        CheckOff(DEPOSIT, Mark(ticked=False, note="paid by check"))
    ]
    assert "- [ ] **Overdue** · Pay" in reading_view(view)
    assert "    - paid by check\n" in reading_view(view)
    assert next_cycle(data_root, clock).collected[Source.ACTION_ITEMS] == 0

    # And then the note.
    rewrite_on_the_device(view, "    - paid by check\n", "")
    cleared = next_cycle(data_root, clock)

    assert cleared.collected[Source.ACTION_ITEMS] == 1
    assert check_offs(data_root)[2:] == [CheckOff(DEPOSIT, Mark(ticked=False, note=""))]
    assert "paid by check" not in reading_view(view)
    assert next_cycle(data_root, clock).collected[Source.ACTION_ITEMS] == 0
    assert latest_versions(envelopes(data_root)) == envelopes(data_root)[2:]


# A tick holds its item's box while its check-off waits for the librarian, and no longer


TICKED = "- [x] **Overdue** · Pay"
OPEN = "- [ ] **Overdue** · Pay"
"""How the deposit's line starts on the page, ticked and open."""
NOTE = "    - paid by check\n"


def test_a_tick_the_librarian_read_holds_the_box_no_longer_and_the_item_shows_open_with_its_note(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)
    assert TICKED in reading_view(view) and waiting(data_root) == 1

    # The night's run read the check-off and left the loop open: it placed the tick on no
    # loop, or the owner has since said the tick was wrong and the loop is open again.
    read_by_the_librarian(data_root, clock)
    released = next_cycle(data_root, clock)

    assert OPEN in reading_view(view) and TICKED not in reading_view(view)
    assert NOTE in reading_view(view)
    assert waiting(data_root) == 0
    # The owner unticked nothing, so no version says they did.
    assert released.collected[Source.ACTION_ITEMS] == 0
    page = the_page(view).read_bytes(), the_page(view).stat().st_mtime_ns

    later = next_cycle(data_root, clock)

    assert later.collected[Source.ACTION_ITEMS] == 0
    assert later.view is not None and (later.view.written, later.view.removed) == (0, 0)
    assert (the_page(view).read_bytes(), the_page(view).stat().st_mtime_ns) == page
    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check"))]
    assert DEPOSIT.id in read_published_items(data_root.published_items).open


def spend_the_tick(data_root: DataRoot, view: ViewConfig, clock: Clock) -> None:
    """The owner ticks the deposit's item with a note, a cycle captures it, a librarian run
    reads it and leaves the loop open, and the next cycle publishes the item open again."""
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)
    read_by_the_librarian(data_root, clock)
    next_cycle(data_root, clock)
    assert OPEN in reading_view(view) and len(envelopes(data_root)) == 1


def test_an_item_ticked_again_after_its_tick_was_spent_is_a_new_version_and_holds_the_box(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    spend_the_tick(data_root, view, clock)

    rewrite_on_the_device(view, OPEN, TICKED)
    again = next_cycle(data_root, clock)

    assert again.collected[Source.ACTION_ITEMS] == 1
    first, second = envelopes(data_root)
    assert first.episode_id != second.episode_id and latest_versions([first, second]) == [second]
    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check"))] * 2
    # The new check-off waits for the librarian, so its tick holds the box through every
    # later publish.
    assert TICKED in reading_view(view) and NOTE in reading_view(view)
    assert waiting(data_root) == 1
    later = next_cycle(data_root, clock)
    assert later.collected[Source.ACTION_ITEMS] == 0
    assert later.view is not None and later.view.written == 0
    assert TICKED in reading_view(view)


def test_a_tick_made_after_the_collection_on_an_item_whose_tick_was_spent_is_kept_and_collected(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    spend_the_tick(data_root, view, clock)

    # The owner ticks the item again once the cycle has collected: L0 doesn't hold this tick.
    kept = next_cycle(data_root, clock, then=lambda: rewrite_on_the_device(view, OPEN, TICKED))

    assert kept.collected[Source.ACTION_ITEMS] == 0
    assert TICKED in reading_view(view) and NOTE in reading_view(view)

    collected = next_cycle(data_root, clock)

    assert collected.collected[Source.ACTION_ITEMS] == 1
    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check"))] * 2
    assert TICKED in reading_view(view) and waiting(data_root) == 1
    assert next_cycle(data_root, clock).collected[Source.ACTION_ITEMS] == 0


def both_lines(view: ViewConfig) -> None:
    """A merge that keeps both sides leaves the item's line twice: the device's, ticked, and
    the host's, open, each with the note under it."""
    lines = the_page(view).read_text().splitlines(keepends=True)
    [at] = [number for number, line in enumerate(lines) if line.startswith(OPEN)]
    lines[at:at] = ["- [x]" + lines[at][len("- [ ]") :], NOTE]
    the_page(view).write_text("".join(lines))


STALE_TICK_ARRIVES = {
    "in place of the open line": lambda view: rewrite_on_the_device(view, OPEN, TICKED),
    "beside the open line": both_lines,
}


@pytest.mark.parametrize("arrives", STALE_TICK_ARRIVES, ids=list(STALE_TICK_ARRIVES))
def test_a_device_that_brings_a_spent_tick_back_is_one_new_version_and_never_one_each_cycle(
    data_root: DataRoot, view: ViewConfig, clock: Clock, arrives: str
):
    spend_the_tick(data_root, view, clock)

    # A device held the ticked line unsynced when the host wrote it open, and Sync merged the
    # two. The page can't tell that from the owner ticking the item again.
    STALE_TICK_ARRIVES[arrives](view)
    merged = next_cycle(data_root, clock)

    assert merged.collected[Source.ACTION_ITEMS] == 1
    assert reading_view(view).count("Pay the Bellwether") == 1
    assert TICKED in reading_view(view) and reading_view(view).count(NOTE) == 1
    page = the_page(view).read_bytes()
    for _ in range(3):
        settled = next_cycle(data_root, clock)
        assert settled.collected[Source.ACTION_ITEMS] == 0
        assert settled.view is not None and settled.view.written == 0
    assert the_page(view).read_bytes() == page
    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check"))] * 2
    assert waiting(data_root) == 1


def test_a_tick_after_a_spent_one_is_captured_once_while_no_publish_succeeds(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    spend_the_tick(data_root, view, clock)
    # The wiki's filesystem isn't mounted: every publish fails, and the record stays as the
    # last one left it, saying the item's tick is spent.
    (data_root.wiki / "index.md").unlink()

    rewrite_on_the_device(view, OPEN, TICKED)
    outcomes = [next_cycle(data_root, clock) for _ in range(3)]

    assert all(outcome.view and outcome.view.failure for outcome in outcomes)
    assert [outcome.collected[Source.ACTION_ITEMS] for outcome in outcomes] == [1, 0, 0]
    assert len(envelopes(data_root)) == 2


def test_a_note_changed_under_an_item_whose_tick_was_spent_is_a_version_that_isnt_ticked(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    spend_the_tick(data_root, view, clock)

    rewrite_on_the_device(view, "paid by check", "not paid, the check bounced")
    outcome = next_cycle(data_root, clock)

    assert outcome.collected[Source.ACTION_ITEMS] == 1
    assert check_offs(data_root)[1:] == [
        CheckOff(DEPOSIT, Mark(ticked=False, note="not paid, the check bounced"))
    ]
    assert OPEN in reading_view(view) and "    - not paid, the check bounced\n" in reading_view(
        view
    )
    assert next_cycle(data_root, clock).collected[Source.ACTION_ITEMS] == 0


def test_a_spent_tick_a_publish_couldnt_take_off_the_page_is_no_new_tick_and_comes_off_later(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)
    read_by_the_librarian(data_root, clock)

    # The folder can't be written: the page still shows the tick the run read.
    view.folder.chmod(0o500)
    try:
        failed = [next_cycle(data_root, clock) for _ in range(2)]
    finally:
        view.folder.chmod(0o700)

    assert [outcome.collected[Source.ACTION_ITEMS] for outcome in failed] == [0, 0]
    assert all(outcome.view and outcome.view.failure for outcome in failed)
    assert TICKED in reading_view(view)

    published = [next_cycle(data_root, clock) for _ in range(2)]

    assert not any(outcome.failed for outcome in published)
    assert [outcome.collected[Source.ACTION_ITEMS] for outcome in published] == [0, 0]
    assert OPEN in reading_view(view) and NOTE in reading_view(view)
    assert len(envelopes(data_root)) == 1


def test_state_kept_before_a_tick_could_be_spent_is_read_and_the_tick_comes_off_all_the_same(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)
    # The record and the collector's state as they were kept before: no spent ticks, and no
    # time of a capture.
    record = json.loads(data_root.published_items.read_text())
    del record["spent"]
    data_root.published_items.write_text(json.dumps(record))
    state = data_root.state / "action_items" / "check-offs.json"
    kept = json.loads(state.read_text())
    del kept["captured_at"]
    state.write_text(json.dumps(kept))

    read_by_the_librarian(data_root, clock)
    outcomes = [next_cycle(data_root, clock) for _ in range(2)]

    assert not any(outcome.failed for outcome in outcomes)
    assert [outcome.collected[Source.ACTION_ITEMS] for outcome in outcomes] == [0, 0]
    assert OPEN in reading_view(view) and NOTE in reading_view(view)
    assert len(envelopes(data_root)) == 1


# The status, and what a cycle leaves alone


def test_the_new_sources_watermark_is_published_at_its_configured_cadence(
    data_root: DataRoot, view: ViewConfig, clock: Clock, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_ACTION_ITEMS_CADENCE_MINUTES", "30")
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    on_the_device(view, "Pay the Bellwether")

    outcome = next_cycle(data_root, clock)

    assert outcome.published[Source.ACTION_ITEMS] == NOON + CADENCE
    source = read_status(data_root.status).sources[Source.ACTION_ITEMS]
    assert source.watermark == source.last_attempt == NOON + CADENCE
    assert (source.cadence, source.last_failure, source.quarantined) == (
        timedelta(minutes=30),
        None,
        0,
    )


def waiting(data_root: DataRoot) -> int | None:
    """How many check-offs the status says wait for the librarian."""
    return read_status(data_root.status).check_offs.waiting


def read_by_the_librarian(data_root: DataRoot, clock: Clock) -> None:
    """A librarian run took everything captured up to now: the wiki is current through it."""
    status = read_status(data_root.status)
    wiki = status.wiki.model_copy(update={"current_through": clock.now})
    write_status(data_root.status, status.model_copy(update={"wiki": wiki}), at=clock.now)


def test_the_status_counts_the_items_whose_check_off_the_librarian_hasnt_read(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    assert waiting(data_root) == 0

    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    on_the_device(view, "Send the gate code", "- [ ]", "    - pushed to January")
    next_cycle(data_root, clock)
    # A second version of an item's check-off is the same item waiting.
    rewrite_on_the_device(view, "paid by check", "paid by check, receipt to come")
    next_cycle(data_root, clock)

    assert len(envelopes(data_root)) == 3
    assert waiting(data_root) == 2

    read_by_the_librarian(data_root, clock)
    on_the_device(view, "The spare key")
    next_cycle(data_root, clock)

    assert waiting(data_root) == 1


def test_pa_capture_and_pa_status_show_the_check_offs_in_counts_without_content(
    data_root: DataRoot, view: ViewConfig, capsys: pytest.CaptureFixture[str]
):
    write_wiki(data_root, WIKI)
    assert main(["capture"]) == 0
    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    with the_page(view).open("a") as device:
        device.write("- [ ] Buy stamps\n")
    capsys.readouterr()

    assert main(["capture"]) == 0

    captured = capsys.readouterr()
    assert "capture: action_items: collected 1\n" in captured.out
    assert "capture: action_items: ignored 1 line of the action items page\n" in captured.out
    assert re.search(
        r"capture: action_items: watermark \d{4}-\d{2}-\d{2} \d{2}:\d{2}", captured.out
    )

    assert main(["status"]) == 0

    shown = capsys.readouterr()
    [line] = [line for line in shown.out.splitlines() if line.startswith("action_items:")]
    assert re.search(r"watermark \d{4}-\d{2}-\d{2} \d{2}:\d{2} \w+, expected every 15 min", line)
    assert line.endswith("; quarantined 0; check-offs waiting for the librarian 1; lines ignored 1")
    status = data_root.status.read_text()
    assert json.loads(status)["check_offs"] == {"waiting": 1, "ignored": 1}
    for text in (captured.out, captured.err, shown.out, shown.err, status):
        for content in ("Bellwether", "paid by check", "stamps", "summit", "gmail_000"):
            assert content not in text


def outside(view: ViewConfig) -> dict[str, tuple[bytes, int, int]]:
    """Every file of the vault copy outside the view's folder: its bytes, its inode, and when
    it changed."""
    files = [path for path in view.vault.rglob("*") if path.is_file()]
    return {
        path.relative_to(view.vault).as_posix(): (
            path.read_bytes(),
            path.stat().st_ino,
            path.stat().st_mtime_ns,
        )
        for path in files
        if not path.is_relative_to(view.folder)
    }


def test_a_check_off_writes_nothing_in_the_vault_copy_outside_the_views_folder(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    # The deposit is a task in a daily note too, and a check-off on the page leaves its box.
    (view.vault / "Daily" / "2026-11-20.md").write_text(f"- [ ] pay {SALT}\n")
    (view.vault / "Receipts 2026.md").write_text("A note of the owner's.\n")
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    before = outside(view)
    assert len(before) == 2

    on_the_device(view, "Pay the Bellwether", "- [x]", "    - paid by check")
    next_cycle(data_root, clock)
    next_cycle(data_root, clock)

    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True, note="paid by check"))]
    assert outside(view) == before
    assert sorted(path.name for path in view.folder.iterdir()) == [
        "action-items.md",
        "index.md",
        "lookups.md",
        "orgs",
        "people",
        "topics",
    ]


def test_with_no_view_named_the_collector_doesnt_run_and_no_failure_is_recorded(
    data_root: DataRoot, view: ViewConfig, clock: Clock, monkeypatch: pytest.MonkeyPatch
):
    write_wiki(data_root, WIKI)
    monkeypatch.delenv("PA_VAULT_VIEW")

    outcome = cycle(data_root, clock)

    assert not outcome.failed and outcome.failures == {}
    assert Source.ACTION_ITEMS not in outcome.collected and outcome.ignored_lines is None
    status = read_status(data_root.status)
    assert Source.ACTION_ITEMS not in status.sources
    assert status.check_offs == CheckOffCounts()
    assert not (data_root.inbox / "action_items").exists()
    assert not (data_root.state / "action_items").exists()


def test_before_the_first_publish_there_is_no_page_and_the_collection_succeeds(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)

    outcome = cycle(data_root, clock)

    assert outcome.collected[Source.ACTION_ITEMS] == 0 and not outcome.failed
    assert outcome.published[Source.ACTION_ITEMS] == NOON
    assert ignored(data_root) == 0


def test_a_mark_whose_loop_the_record_cant_name_fails_the_collection_and_the_others_land(
    data_root: DataRoot, view: ViewConfig, clock: Clock
):
    write_wiki(data_root, WIKI)
    cycle(data_root, clock)
    # The record names the gate code's loop by a page that is no file of the wiki's: a
    # check-off may hold a wiki path, slugs, episode ids and a digest, and nothing else.
    record = read_published_items(data_root.published_items)
    broken = LoopReference("Not a page.md", "me", "jordan-reyes", ("gmail_0002",), "0" * 16)
    named = {item: broken if ref == GATE_CODE else ref for item, ref in record.open.items()}
    write_published_items(data_root.published_items, PublishedItems(named, record.closed))
    on_the_device(view, "Send the gate code")
    on_the_device(view, "Pay the Bellwether")

    outcome = next_cycle(data_root, clock)

    assert outcome.failures == {
        Source.ACTION_ITEMS: "the published-items record names the loop of 1 marked item as "
        "no check-off can"
    }
    assert outcome.collected[Source.ACTION_ITEMS] == 1
    assert check_offs(data_root) == [CheckOff(DEPOSIT, Mark(ticked=True))]
    # The publish kept both ticks and named the loop again, so the next cycle collects it.
    assert next_cycle(data_root, clock).failures == {}
    assert sorted(check_offs(data_root), key=lambda mark: mark.reference.page) == [
        CheckOff(DEPOSIT, Mark(ticked=True)),
        CheckOff(GATE_CODE, Mark(ticked=True)),
    ]
