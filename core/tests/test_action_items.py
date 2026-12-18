"""The action items page, through its one entry point: the wiki's loops in, the page's text
and the published-items record out (#197).

Loops are written as the wiki writes them and read by the wiki model. A test reads the page as
the owner does in reading view, which hides each item's id, unless it is about the ids.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import pytest

from pa_core.action_items import (
    ActionItems,
    CheckOff,
    LoopReference,
    Mark,
    PublishedItems,
    Thresholds,
    action_items_page,
    find_item_id,
    read_marks,
)
from pa_core.librarian.wiki import WikiLoop, parse_loop
from pa_core.status import ActionItemCounts

DAY = date(2026, 12, 5)
"""The day of every publish here, a Saturday."""

OPENING = (
    "# Action items\n"
    "\n"
    "Tick an item's box when it's done. To add a note, indent a line under the item.\n"
    "\n"
    "Generated Dec 5.\n"
)
"""What every page opens with: how to mark an item, and the day it was generated."""


def loops_on(page: str, *lines: str) -> list[WikiLoop]:
    """The loops `lines` hold, as loop lines of the wiki's file at `page`."""
    found = []
    for line in lines:
        loop = parse_loop(line)
        assert loop is not None, line
        found.append(WikiLoop(page, loop))
    return found


def due(days: int) -> str:
    """The day `days` after the publish, as a loop line writes it."""
    return (DAY + timedelta(days=days)).isoformat()


def reading_view(text: str) -> str:
    """The page as Obsidian's reading view shows it: no block ids."""
    return re.sub(r" \^[0-9a-z-]+$", "", text, flags=re.MULTILINE)


def test_an_open_loop_the_owner_owes_is_a_task_line_that_links_the_other_party():
    loops = loops_on(
        "people/jordan-reyes.md",
        "- [ ] me → [[jordan-reyes]]: send the gate code · promised 2026-12-01 · due 2026-12-09 "
        "[ep:gmail_0001]",
    )

    page = action_items_page(loops, day=DAY)

    assert reading_view(page.text) == OPENING + (
        "\n## Near term\n\n### Mine\n\n- [ ] Send the gate code · [[jordan-reyes]] · due Dec 9\n"
    )


def listed(text: str) -> dict[str, list[str]]:
    """The page's task lines as reading view shows them, each without its `- `, under the
    headings they stand under: `Near term / Mine`."""
    found: dict[str, list[str]] = {}
    group = heading = ""
    for line in reading_view(text).splitlines():
        if line.startswith("## "):
            group = heading = line.removeprefix("## ")
        elif line.startswith("### "):
            heading = f"{group} / {line.removeprefix('### ')}"
        elif line.startswith("- ["):
            found.setdefault(heading, []).append(line.removeprefix("- "))
    return found


def owed(what: str, *, due_in: int | None = None, to: str = "[[jordan-reyes]]") -> str:
    """A loop line the owner owes `to`, due `due_in` days after the publish, or undated."""
    when = "" if due_in is None else f" · due {due(due_in)}"
    return f"- [ ] me → {to}: {what} · promised 2026-11-20{when} [ep:gmail_0001]"


def test_each_groups_boundary_days_land_where_the_thresholds_say():
    loops = loops_on(
        "people/jordan-reyes.md",
        owed("due today", due_in=0),
        owed("due in 7 days", due_in=7),
        owed("due in 8 days", due_in=8),
        owed("due in 60 days", due_in=60),
        owed("due in 61 days", due_in=61),
        owed("undated"),
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": [
            "[ ] Due today · [[jordan-reyes]] · due Dec 5",
            "[ ] Due in 7 days · [[jordan-reyes]] · due Dec 12",
        ],
        "Mid term / Mine": [
            "[ ] Due in 8 days · [[jordan-reyes]] · due Dec 13",
            "[ ] Due in 60 days · [[jordan-reyes]] · due Feb 3, 2027",
        ],
        "Long term / Mine": ["[ ] Due in 61 days · [[jordan-reyes]] · due Feb 4, 2027"],
        "Unsure / Mine": ["[ ] Undated · [[jordan-reyes]]"],
    }


def test_changed_thresholds_move_the_boundaries():
    loops = loops_on(
        "people/jordan-reyes.md",
        owed("due in 3 days", due_in=3),
        owed("due in 4 days", due_in=4),
        owed("due in 10 days", due_in=10),
        owed("due in 11 days", due_in=11),
    )

    page = action_items_page(loops, day=DAY, thresholds=Thresholds(near_days=3, mid_days=10))

    assert listed(page.text) == {
        "Near term / Mine": ["[ ] Due in 3 days · [[jordan-reyes]] · due Dec 8"],
        "Mid term / Mine": [
            "[ ] Due in 4 days · [[jordan-reyes]] · due Dec 9",
            "[ ] Due in 10 days · [[jordan-reyes]] · due Dec 15",
        ],
        "Long term / Mine": ["[ ] Due in 11 days · [[jordan-reyes]] · due Dec 16"],
    }


def test_items_are_in_order_of_their_dates_and_an_overdue_one_is_first_and_marked():
    loops = loops_on(
        "people/jordan-reyes.md",
        owed("return the ladder", due_in=4),
        owed("send the gate code", due_in=0),
        owed("pay the deposit", due_in=-2),
        owed("book the inspection", due_in=1),
        owed("pay the surveyor", due_in=-399),
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": [
            "[ ] **Overdue** · Pay the surveyor · [[jordan-reyes]] · due Nov 1, 2025",
            "[ ] **Overdue** · Pay the deposit · [[jordan-reyes]] · due Dec 3",
            "[ ] Send the gate code · [[jordan-reyes]] · due Dec 5",
            "[ ] Book the inspection · [[jordan-reyes]] · due Dec 6",
            "[ ] Return the ladder · [[jordan-reyes]] · due Dec 9",
        ]
    }


def test_undated_items_are_in_the_order_they_were_opened():
    loops = loops_on(
        "people/jordan-reyes.md",
        "- [ ] me → [[jordan-reyes]]: return the ladder · promised 2026-11-20 [ep:gmail_0001]",
        "- [ ] me → [[jordan-reyes]]: lend the tile saw · promised 2026-10-02 [ep:gmail_0002]",
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Unsure / Mine": [
            "[ ] Lend the tile saw · [[jordan-reyes]]",
            "[ ] Return the ladder · [[jordan-reyes]]",
        ]
    }


def test_each_group_lists_what_the_owner_owes_under_mine_before_what_they_wait_on():
    loops = loops_on(
        "orgs/pinecrest-dental.md",
        "- [ ] [[pinecrest-dental]] → me: X-rays by email · promised 2026-12-01 · due 2026-12-08 "
        "[ep:gmail_0001]",
        "- [ ] me → [[pinecrest-dental]]: send the insurance card · asked 2026-12-01 · "
        "due 2026-12-10 [ep:gmail_0002]",
        "- [ ] [[pinecrest-dental]] → me: a refund for the crown · promised 2026-12-01 "
        "[ep:gmail_0003]",
        "- [ ] me → [[pinecrest-dental]]: book a cleaning · promised 2026-12-01 [ep:gmail_0004]",
    )

    page = action_items_page(loops, day=DAY)

    assert reading_view(page.text) == OPENING + (
        "\n"
        "## Near term\n"
        "\n"
        "### Mine\n"
        "\n"
        "- [ ] Send the insurance card · [[pinecrest-dental]] · due Dec 10\n"
        "\n"
        "### Waiting on\n"
        "\n"
        "- [ ] [[pinecrest-dental]]: X-rays by email · due Dec 8\n"
        "\n"
        "## Unsure\n"
        "\n"
        "### Mine\n"
        "\n"
        "- [ ] Book a cleaning · [[pinecrest-dental]]\n"
        "\n"
        "### Waiting on\n"
        "\n"
        "- [ ] [[pinecrest-dental]]: A refund for the crown\n"
    )


def test_a_loop_between_two_others_is_waited_on_and_names_both():
    loops = loops_on(
        "people/jordan-reyes.md",
        "- [ ] [[jordan-reyes]] → [[summit-roofing]]: the signed estimate · promised 2026-12-01 "
        "· due 2026-12-03 [ep:gmail_0001]",
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Waiting on": [
            "[ ] **Overdue** · [[jordan-reyes]] → [[summit-roofing]]: The signed estimate "
            "· due Dec 3"
        ]
    }


def test_a_loop_on_a_topics_page_also_links_the_topic_and_no_line_shows_a_citation():
    loops = loops_on(
        "topics/pergola-build.md",
        "- [ ] me → [[jordan-reyes]]: send the gate code · promised 2026-12-01 · due 2026-12-09 "
        "[ep:gmail_0001] [ep:obsidian_0002]",
        "- [ ] [[summit-roofing]] → me: the flashing quote · asked 2026-12-01 · due 2026-12-09 "
        "[ep:gmail_0003]",
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": [
            "[ ] Send the gate code · [[jordan-reyes]] · [[pergola-build]] · due Dec 9"
        ],
        "Near term / Waiting on": [
            "[ ] [[summit-roofing]]: The flashing quote · [[pergola-build]] · due Dec 9"
        ],
    }
    assert "ep:" not in page.text
    assert "gmail_0001" not in page.text


def test_a_loop_the_owner_owes_themselves_is_under_mine_with_no_party_to_link():
    loops = loops_on(
        "topics/pergola-build.md",
        "- [ ] me → me: stain the posts · promised 2026-12-01 · due 2026-12-09 [ep:obsidian_0001]",
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": ["[ ] Stain the posts · [[pergola-build]] · due Dec 9"]
    }


def closed(what: str, *, days_ago: int) -> str:
    """A loop line the owner owed, closed `days_ago` days before the publish."""
    return (
        f"- [x] me → [[jordan-reyes]]: {what} · promised 2026-11-01 · due 2026-11-10 "
        f"[ep:gmail_0001] · closed {due(-days_ago)} [ep:gmail_0009]"
    )


def test_the_closed_section_holds_what_closed_inside_the_window_latest_first():
    loops = loops_on(
        "topics/car.md",
        closed("renew the car registration", days_ago=7),
        closed("return the loaner", days_ago=0),
        closed("pay the body shop", days_ago=8),
        "- [x] [[ridgeline-auto]] → me: the title by mail · promised 2026-11-01 "
        "[ep:gmail_0002] · closed 2026-12-04 [ep:gmail_0008]",
    )

    page = action_items_page(loops, day=DAY)

    assert reading_view(page.text) == OPENING + (
        "\n"
        "## Closed in the last 7 days\n"
        "\n"
        "- [x] Return the loaner · [[jordan-reyes]] · [[car]] · closed Dec 5\n"
        "- [x] [[ridgeline-auto]]: The title by mail · [[car]] · closed Dec 4\n"
        "- [x] Renew the car registration · [[jordan-reyes]] · [[car]] · closed Nov 28\n"
    )


def test_the_closed_sections_length_is_a_threshold():
    loops = loops_on(
        "topics/car.md",
        closed("return the loaner", days_ago=2),
        closed("renew the car registration", days_ago=3),
    )

    page = action_items_page(loops, day=DAY, thresholds=Thresholds(closed_days=2))

    assert listed(page.text) == {
        "Closed in the last 2 days": [
            "[x] Return the loaner · [[jordan-reyes]] · [[car]] · closed Dec 3"
        ]
    }


def test_an_empty_wiki_gives_a_page_with_its_opening_and_no_items():
    page = action_items_page([], day=DAY)

    assert page.text == OPENING
    assert page.published == PublishedItems()
    assert page.counts == ActionItemCounts()


def test_the_counts_are_of_open_items_by_group_and_of_the_overdue_ones():
    loops = loops_on(
        "people/jordan-reyes.md",
        owed("pay the deposit", due_in=-2),
        owed("pay the surveyor", due_in=-9),
        owed("send the gate code", due_in=3),
        owed("return the ladder", due_in=30),
        owed("lend the tile saw", due_in=200),
        owed("ask about the fence"),
        "- [ ] [[jordan-reyes]] → me: the spare key · promised 2026-11-20 [ep:gmail_0002]",
        closed("return the loaner", days_ago=1),
    )

    page = action_items_page(loops, day=DAY)

    assert page.counts == ActionItemCounts(
        near_term=3, mid_term=1, long_term=1, unsure=2, overdue=2, given=5
    )


# Estimated due dates


def estimated(what: str, *, due_in: int, to: str = "[[jordan-reyes]]") -> str:
    """A loop line the owner owes `to`, with an estimate `due_in` days after the publish."""
    return f"- [ ] me → {to}: {what} · promised 2026-11-20 · due ~{due(due_in)} [ep:gmail_0001]"


def test_an_estimated_item_reads_about_its_day_in_the_group_its_estimate_falls_in():
    loops = loops_on(
        "people/jordan-reyes.md",
        estimated("clean the gutters", due_in=7),
        estimated("book the chimney sweep", due_in=8),
        estimated("stain the deck", due_in=60),
        estimated("renew the passport", due_in=61),
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": ["[ ] Clean the gutters · [[jordan-reyes]] · about Dec 12"],
        "Mid term / Mine": [
            "[ ] Book the chimney sweep · [[jordan-reyes]] · about Dec 13",
            "[ ] Stain the deck · [[jordan-reyes]] · about Feb 3, 2027",
        ],
        "Long term / Mine": ["[ ] Renew the passport · [[jordan-reyes]] · about Feb 4, 2027"],
    }


def test_an_own_task_with_an_estimate_reads_about_its_day_under_mine():
    loops = loops_on(
        "own-tasks.md",
        "- [ ] me → me: clean the gutters · promised 2026-12-05 · due ~2026-12-12 "
        "[ep:obsidian_0001]",
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {"Near term / Mine": ["[ ] Clean the gutters · about Dec 12"]}


def test_an_item_whose_estimate_has_passed_is_at_the_top_of_near_term_and_not_called_overdue():
    loops = loops_on(
        "people/jordan-reyes.md",
        owed("send the gate code", due_in=0),
        estimated("book the chimney sweep", due_in=1),
        estimated("clean the gutters", due_in=-3),
        estimated("stain the deck", due_in=-40),
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": [
            "[ ] Stain the deck · [[jordan-reyes]] · about Oct 26",
            "[ ] Clean the gutters · [[jordan-reyes]] · about Dec 2",
            "[ ] Send the gate code · [[jordan-reyes]] · due Dec 5",
            "[ ] Book the chimney sweep · [[jordan-reyes]] · about Dec 6",
        ]
    }
    assert "Overdue" not in page.text


def test_an_overdue_item_comes_before_one_whose_estimate_has_passed():
    loops = loops_on(
        "people/jordan-reyes.md",
        estimated("clean the gutters", due_in=-9),
        owed("pay the deposit", due_in=-2),
        estimated("stain the deck", due_in=-1),
        owed("pay the surveyor", due_in=-5),
        owed("send the gate code", due_in=0),
    )

    page = action_items_page(loops, day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": [
            "[ ] **Overdue** · Pay the surveyor · [[jordan-reyes]] · due Nov 30",
            "[ ] **Overdue** · Pay the deposit · [[jordan-reyes]] · due Dec 3",
            "[ ] Clean the gutters · [[jordan-reyes]] · about Nov 26",
            "[ ] Stain the deck · [[jordan-reyes]] · about Dec 4",
            "[ ] Send the gate code · [[jordan-reyes]] · due Dec 5",
        ]
    }


def test_the_counts_tell_given_dates_from_estimates_and_count_overdue_by_given_dates_alone():
    loops = loops_on(
        "people/jordan-reyes.md",
        owed("pay the deposit", due_in=-2),
        owed("send the gate code", due_in=3),
        owed("lend the tile saw", due_in=200),
        estimated("clean the gutters", due_in=-3),
        estimated("stain the deck", due_in=30),
        owed("ask about the fence"),
        "- [ ] [[jordan-reyes]] → me: the spare key · promised 2026-11-20 [ep:gmail_0002]",
        # Closed loops are in no count, whatever date they had.
        closed("return the loaner", days_ago=1),
        "- [x] me → [[jordan-reyes]]: rake the leaves · promised 2026-11-01 · due ~2026-11-10 "
        "[ep:gmail_0003] · closed 2026-12-04 [ep:gmail_0009]",
    )

    page = action_items_page(loops, day=DAY)

    assert page.counts == ActionItemCounts(
        near_term=3, mid_term=1, long_term=1, unsure=2, overdue=1, given=3, estimated=2
    )


# Ids, references and the published-items record


def task_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("- [")]


def test_every_item_ends_with_its_id_as_a_block_id_and_is_in_the_published_items_record():
    loops = [
        *loops_on(
            "topics/pergola-build.md",
            "- [ ] me → [[jordan-reyes]]: send the gate code · promised 2026-12-01 · "
            "due 2026-12-09 [ep:gmail_0001] [ep:obsidian_0002]",
            closed("return the loaner", days_ago=1),
        ),
        *loops_on(
            "orgs/pinecrest-dental.md",
            "- [ ] [[pinecrest-dental]] → me: X-rays by email · asked 2026-12-01 [ep:gmail_0003]",
        ),
    ]

    page = action_items_page(loops, day=DAY)

    gate_code, x_rays, loaner = task_lines(page.text)
    ids = [line.rpartition(" ^")[2] for line in (gate_code, x_rays, loaner)]
    assert all(re.fullmatch(r"[0-9a-f]{12}", item) for item in ids)
    assert len(set(ids)) == 3
    assert [find_item_id(line) for line in (gate_code, x_rays, loaner)] == ids
    # An open item's reference names its loop: where it is, whose it is, and what opened it.
    assert set(page.published.open) == set(ids[:2])
    sent = page.published.open[ids[0]]
    assert (sent.page, sent.owed_by, sent.owed_to, sent.episodes) == (
        "topics/pergola-build.md",
        "me",
        "jordan-reyes",
        ("gmail_0001", "obsidian_0002"),
    )
    assert sent.id == ids[0]
    awaited = page.published.open[ids[1]]
    assert (awaited.page, awaited.owed_by, awaited.owed_to, awaited.episodes) == (
        "orgs/pinecrest-dental.md",
        "pinecrest-dental",
        "me",
        ("gmail_0003",),
    )
    # A closed loop's line is the host's too, and takes no tick.
    assert set(page.published.closed) == {ids[2]}
    assert page.published.closed[ids[2]].owed_to == "jordan-reyes"


def test_the_record_holds_a_digest_of_an_items_text_and_never_the_text():
    loops = loops_on("people/jordan-reyes.md", owed("send the gate code", due_in=4))

    page = action_items_page(loops, day=DAY)

    record = json.dumps(page.published.to_json())
    assert "gate" not in record
    assert PublishedItems.from_json(json.loads(record)) == page.published
    [reference] = page.published.open.values()
    assert LoopReference.from_json(reference.to_json()) == reference


def test_the_same_inputs_on_the_same_day_give_the_same_page_and_the_same_ids():
    def loops() -> list[WikiLoop]:
        return [
            *loops_on("people/jordan-reyes.md", owed("send the gate code", due_in=4)),
            *loops_on("topics/car.md", closed("return the loaner", days_ago=1)),
        ]

    first, second = action_items_page(loops(), day=DAY), action_items_page(loops(), day=DAY)

    assert first == second
    assert first.text == second.text


def the_id(page: ActionItems) -> str:
    """The id of the one open item `page` has."""
    [item] = page.published.open
    return item


def test_a_loops_id_doesnt_change_when_another_loop_is_added_or_its_date_moves():
    line = owed("send the gate code", due_in=4)
    alone = action_items_page(loops_on("people/jordan-reyes.md", line), day=DAY)

    among = action_items_page(
        loops_on(
            "people/jordan-reyes.md",
            owed("book the inspection", due_in=1),
            line,
            owed("return the ladder", due_in=4),
        ),
        day=DAY,
    )
    moved = action_items_page(
        loops_on("people/jordan-reyes.md", owed("send the gate code", due_in=40)), day=DAY
    )
    later = action_items_page(loops_on("people/jordan-reyes.md", line), day=DAY + timedelta(3))

    assert the_id(alone) in among.published.open
    assert len(among.published.open) == 3
    assert the_id(moved) == the_id(alone)
    assert the_id(later) == the_id(alone)


def test_a_loops_id_doesnt_change_when_it_gains_an_estimate_or_a_date_replaces_it():
    undated = action_items_page(
        loops_on("people/jordan-reyes.md", owed("clean the gutters")), day=DAY
    )
    placed = action_items_page(
        loops_on("people/jordan-reyes.md", estimated("clean the gutters", due_in=7)), day=DAY
    )
    given = action_items_page(
        loops_on("people/jordan-reyes.md", owed("clean the gutters", due_in=5)), day=DAY
    )

    assert the_id(placed) == the_id(undated) == the_id(given)


@pytest.mark.parametrize(
    ("page", "line"),
    [
        ("people/jordan-reyes.md", owed("send the gate key", due_in=4)),
        ("topics/pergola-build.md", owed("send the gate code", due_in=4)),
        ("people/jordan-reyes.md", owed("send the gate code", due_in=4, to="[[dana-reyes]]")),
        (
            "people/jordan-reyes.md",
            "- [ ] [[jordan-reyes]] → me: send the gate code · promised 2026-11-20 · "
            f"due {due(4)} [ep:gmail_0001]",
        ),
        (
            "people/jordan-reyes.md",
            owed("send the gate code", due_in=4).replace("gmail_0001", "gmail_0002"),
        ),
    ],
    ids=["text", "page", "owed to", "owed by", "episodes"],
)
def test_a_loop_that_differs_in_any_part_of_its_reference_is_another_item(page: str, line: str):
    one = action_items_page(
        loops_on("people/jordan-reyes.md", owed("send the gate code", due_in=4)), day=DAY
    )

    other = action_items_page(loops_on(page, line), day=DAY)

    assert the_id(other) != the_id(one)


def cites_too(line: str, *episodes: str) -> str:
    """The loop `line` holds, with `episodes` joined to its citations."""
    return line + "".join(f" [ep:{episode}]" for episode in episodes)


def test_an_item_keeps_its_id_through_the_citations_its_loop_gains_from_publish_to_publish():
    line = owed("send the gate code", due_in=4)
    first = action_items_page(loops_on("people/jordan-reyes.md", line), day=DAY)
    # The record as the code before this rule wrote it, read back from its JSON.
    stored = PublishedItems.from_json(json.loads(json.dumps(first.published.to_json())))

    grown = action_items_page(
        loops_on("people/jordan-reyes.md", cites_too(line, "chat_0001")), day=DAY, before=stored
    )
    again = action_items_page(
        loops_on("people/jordan-reyes.md", cites_too(line, "chat_0001", "gmail_0002")),
        day=DAY,
        before=grown.published,
    )

    assert the_id(grown) == the_id(again) == the_id(first)
    # A check-off names the loop as the owner's device showed it, and is on the same item.
    assert again.published.id_of(stored.open[the_id(first)]) == the_id(first)


def test_a_published_items_record_as_written_so_far_is_read_with_its_ids_unchanged():
    written = {
        "version": 1,
        "open": {
            "618c2f35bfa1": {
                "page": "people/jordan-reyes.md",
                "owed_by": "me",
                "owed_to": "jordan-reyes",
                "episodes": ["gmail_0001"],
                "text": "5d0c1f6f3a2b4c7e",
            }
        },
        "closed": {},
        "spent": {},
    }

    record = PublishedItems.from_json(written)

    [(item, reference)] = record.open.items()
    assert reference.what_digest == "5d0c1f6f3a2b4c7e"
    assert reference.id == item == "618c2f35bfa1"
    assert record.to_json() == written


def test_a_loop_grown_into_two_lines_or_beside_its_own_line_is_never_given_the_items_id():
    line = owed("send the gate code", due_in=4)
    first = action_items_page(loops_on("people/jordan-reyes.md", line), day=DAY)
    item = the_id(first)

    split = action_items_page(
        loops_on(
            "people/jordan-reyes.md",
            cites_too(line, "chat_0001"),
            cites_too(line, "gmail_0002"),
        ),
        day=DAY,
        before=first.published,
    )
    beside = action_items_page(
        loops_on("people/jordan-reyes.md", line, cites_too(line, "chat_0001")),
        day=DAY,
        before=first.published,
    )
    other = action_items_page(
        loops_on("people/jordan-reyes.md", cites_too(line.replace("code", "key"), "chat_0001")),
        day=DAY,
        before=first.published,
    )

    # Two loops it could be: each is an item of its own, and a check-off on it is on neither.
    assert item not in split.published.open and len(split.published.open) == 2
    assert split.published.id_of(first.published.open[item]) not in split.published.open
    # Its own line is still there: that line is the item, and the other is another.
    assert beside.published.open[item] == first.published.open[item]
    assert len(beside.published.open) == 2
    # A loop worded otherwise never takes it.
    assert item not in other.published.open


def test_a_loop_line_written_twice_is_one_item():
    line = owed("send the gate code", due_in=4)

    page = action_items_page(loops_on("people/jordan-reyes.md", line, line), day=DAY)

    assert listed(page.text) == {
        "Near term / Mine": ["[ ] Send the gate code · [[jordan-reyes]] · due Dec 9"]
    }
    assert page.counts.near_term == len(page.published.open) == 1


def test_a_loop_the_wiki_holds_both_closed_and_open_is_listed_open():
    still_open = "- [ ] me → [[jordan-reyes]]: return the loaner · promised 2026-11-01 "
    still_open += "· due 2026-11-10 [ep:gmail_0001]"

    page = action_items_page(
        loops_on("topics/car.md", closed("return the loaner", days_ago=1), still_open), day=DAY
    )

    assert listed(page.text) == {
        "Near term / Mine": [
            "[ ] **Overdue** · Return the loaner · [[jordan-reyes]] · [[car]] · due Nov 10"
        ]
    }
    assert not page.published.closed


def test_an_items_id_is_found_wherever_a_device_left_it_on_the_line():
    page = action_items_page(
        loops_on("people/jordan-reyes.md", owed("send the gate code", due_in=4)), day=DAY
    )
    [line] = task_lines(page.text)
    item = the_id(page)
    start, _, _ = line.rpartition(" ^")

    assert find_item_id(line) == item
    assert find_item_id(line.replace("- [ ]", "- [x]") + " ✅ 2026-12-06") == item
    assert find_item_id(f"- [x] ^{item} {start.removeprefix('- [ ] ')}") == item
    assert find_item_id(start) is None
    assert find_item_id("- [ ] Something typed on the page") is None


def test_text_that_reads_as_an_id_is_never_taken_for_the_items_own():
    other = the_id(
        action_items_page(
            loops_on("people/jordan-reyes.md", owed("return the ladder", due_in=4)), day=DAY
        )
    )
    loops = loops_on("people/jordan-reyes.md", owed(f"send the gate code ^{other} today", due_in=4))

    page = action_items_page(loops, day=DAY)

    [line] = task_lines(page.text)
    assert find_item_id(line) == the_id(page) != other
    # It still reads as it was written: Markdown shows an escaped caret as a caret.
    assert f"Send the gate code \\^{other} today" in line


# The owner's marks (#199)


def test_an_item_the_owner_ticked_is_checked_in_place_with_their_note_under_it():
    loops = loops_on(
        "people/jordan-reyes.md",
        owed("send the gate code", due_in=4),
        owed("return the ladder", due_in=5),
    )
    unmarked = action_items_page(loops, day=DAY)
    gate_code, _ = unmarked.published.open.values()
    mark = CheckOff(gate_code, Mark(ticked=True, note="sent by text\nJordan has it"))

    page = action_items_page(loops, [mark], day=DAY)

    assert reading_view(page.text) == OPENING + (
        "\n## Near term\n\n### Mine\n\n"
        "- [x] Send the gate code · [[jordan-reyes]] · due Dec 9\n"
        "    - sent by text\n"
        "    - Jordan has it\n"
        "- [ ] Return the ladder · [[jordan-reyes]] · due Dec 10\n"
    )
    # A ticked item is still open: it keeps its id, its place in the record and its count.
    assert (page.published, page.counts) == (unmarked.published, unmarked.counts)


def test_a_note_is_written_a_line_at_a_time_without_the_markers_a_device_starts_a_line_with():
    loops = loops_on("people/jordan-reyes.md", owed("send the gate code", due_in=4))
    [gate_code] = action_items_page(loops, day=DAY).published.open.values()
    note = "- [ ] sent by text\n\n\t* Jordan has it  \n- \n[x] - done"

    page = action_items_page(loops, [CheckOff(gate_code, Mark(ticked=False, note=note))], day=DAY)

    assert reading_view(page.text).endswith(
        "- [ ] Send the gate code · [[jordan-reyes]] · due Dec 9\n"
        "    - sent by text\n"
        "    - Jordan has it\n"
        "    - done\n"
    )


def marked_page() -> tuple[ActionItems, str, str, str]:
    """A page with an item in every group and a closed one, the gate code ticked with a note
    and the closed loaner noted, and the ids of the gate code, the ladder and the loaner."""
    loops = [
        *loops_on(
            "people/jordan-reyes.md",
            owed("send the gate code", due_in=4),
            owed("return the ladder", due_in=30),
            owed("plan the reunion", due_in=90),
            owed("find the photo"),
            "- [ ] [[jordan-reyes]] → me: the spare key · promised 2026-11-20 [ep:gmail_0001]",
        ),
        *loops_on("topics/car.md", closed("return the loaner", days_ago=1)),
    ]
    unmarked = action_items_page(loops, day=DAY)
    gate_code, ladder = list(unmarked.published.open)[:2]
    [loaner] = unmarked.published.closed
    marks = [
        CheckOff(
            unmarked.published.open[gate_code],
            Mark(ticked=True, note="sent by text\nJordan has it"),
        ),
        CheckOff(
            unmarked.published.closed[loaner], Mark(ticked=True, note="dropped at the dealer")
        ),
    ]
    return action_items_page(loops, marks, day=DAY), gate_code, ladder, loaner


def test_a_page_reads_back_the_marks_it_was_written_with_and_holds_nothing_to_ignore():
    page, gate_code, ladder, _ = marked_page()

    found = read_marks(page.text, page.published)

    # Every open item is read, marked or not. The closed one is the host's, note and all.
    assert reading_view(page.text).endswith(
        "- [x] Return the loaner · [[jordan-reyes]] · [[car]] · closed Dec 4\n"
        "    - dropped at the dealer\n"
    )
    assert len(found.marks) == len(page.published.open) == 5
    assert found.marks[gate_code] == Mark(ticked=True, note="sent by text\nJordan has it")
    assert found.marks[ladder] == Mark()
    assert [mark for mark in found.marks.values() if mark != Mark()] == [found.marks[gate_code]]
    assert found.ignored == 0


def test_a_line_that_holds_an_id_is_never_a_note_however_a_device_indented_it():
    page, gate_code, ladder, _ = marked_page()
    # The ladder's line, indented under the gate code's as a slip of the thumb does it, and a
    # line with an id nobody published: an item's text, which may derive from mail.
    slipped = page.text.replace("- [ ] Return the ladder", "\t- [x] Return the ladder")
    slipped = slipped.replace(
        "    - Jordan has it\n", "    - Jordan has it\n    - Wire the money ^0123456789ab\n"
    )

    found = read_marks(slipped, page.published)

    assert found.marks[gate_code] == Mark(ticked=True, note="sent by text\nJordan has it")
    assert found.marks[ladder] == Mark(ticked=True)
    assert found.ignored == 1
    assert not any("ladder" in mark.note or "Wire" in mark.note for mark in found.marks.values())


def test_an_item_a_merge_left_twice_is_ticked_if_either_line_is_and_keeps_both_notes():
    page, gate_code, _, _ = marked_page()
    [line] = [line for line in page.text.splitlines() if find_item_id(line) == gate_code]
    again = f"{line.replace('- [x]', '- [ ]')}\n    - sent by text\n    - and by email\n"

    found = read_marks(page.text + again, page.published)

    assert found.marks[gate_code] == Mark(
        ticked=True, note="sent by text\nJordan has it\nand by email"
    )
    assert found.ignored == 0


def test_an_items_line_left_with_no_box_gives_no_mark_and_is_counted():
    page, gate_code, _, _ = marked_page()

    found = read_marks(
        page.text.replace("- [x] Send the gate code", "Send the gate code"), page.published
    )

    assert gate_code not in found.marks
    # Its line, and the two lines of its note, which are now under no item.
    assert found.ignored == 3
