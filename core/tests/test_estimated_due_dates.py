"""A loop line's due date, as the wiki model reads it: given, estimated, or neither (#201).

`due YYYY-MM-DD` is a date someone gave, and `due ~YYYY-MM-DD` the librarian's estimate. A
line has at most one of them.
"""

from __future__ import annotations

from datetime import date

import pytest

from pa_core.librarian.wiki import parse_loop

OPENED = "- [ ] me → [[jordan-reyes]]: clean the gutters · promised 2026-12-05"


def test_a_loop_line_with_due_and_a_tilde_is_read_as_an_estimate():
    loop = parse_loop(f"{OPENED} · due ~2026-12-12 [ep:obsidian_0001]")

    assert loop is not None
    assert loop.estimate == date(2026, 12, 12)
    assert loop.due is None
    assert (loop.what, loop.opened, loop.citations) == (
        "clean the gutters",
        date(2026, 12, 5),
        ("obsidian_0001",),
    )


def test_a_loop_line_with_a_plain_due_is_read_as_a_given_date():
    loop = parse_loop(f"{OPENED} · due 2026-12-12 [ep:obsidian_0001]")

    assert loop is not None
    assert (loop.due, loop.estimate) == (date(2026, 12, 12), None)


def test_a_loop_line_with_no_due_has_neither():
    loop = parse_loop(f"{OPENED} [ep:obsidian_0001]")

    assert loop is not None
    assert (loop.due, loop.estimate) == (None, None)


def test_a_closed_loop_line_keeps_its_estimate():
    loop = parse_loop(
        "- [x] me → [[jordan-reyes]]: clean the gutters · promised 2026-12-05 · due ~2026-12-12 "
        "[ep:obsidian_0001] · closed 2026-12-10 [ep:obsidian_0002]"
    )

    assert loop is not None and loop.closed is not None
    assert (loop.due, loop.estimate) == (None, date(2026, 12, 12))
    assert (loop.closed.day, loop.closed.citations) == (date(2026, 12, 10), ("obsidian_0002",))


@pytest.mark.parametrize(
    "due",
    [
        " · due 2026-12-12 · due ~2026-12-14",
        " · due ~2026-12-14 · due 2026-12-12",
        " · due ~2026-12-12 · due ~2026-12-14",
    ],
    ids=["a given date, then an estimate", "an estimate, then a given date", "two estimates"],
)
def test_a_loop_line_with_more_than_one_due_date_is_no_loop(due: str):
    assert parse_loop(f"{OPENED}{due} [ep:obsidian_0001]") is None


@pytest.mark.parametrize(
    "line",
    [
        f"{OPENED} · due ~Dec 12 [ep:obsidian_0001]",
        f"{OPENED} · due ~2026-12 [ep:obsidian_0001]",
        f"{OPENED} · due ~2026-02-30 [ep:obsidian_0001]",
        f"{OPENED} · due ~ 2026-12-12 [ep:obsidian_0001]",
        f"{OPENED} · due~2026-12-12 [ep:obsidian_0001]",
        f"{OPENED} · due about 2026-12-12 [ep:obsidian_0001]",
        f"{OPENED} · ~2026-12-12 [ep:obsidian_0001]",
        f"{OPENED} · due ~2026-12-12? [ep:obsidian_0001]",
        # Before the day it opened, where no date goes: it would read as part of what is owed.
        "- [ ] me → [[jordan-reyes]]: clean the gutters · due ~2026-12-12 · promised 2026-12-05 "
        "[ep:obsidian_0001]",
    ],
    ids=[
        "a day in words",
        "a month",
        "a day no month has",
        "a space after the tilde",
        "no space before the tilde",
        "a word for the tilde",
        "no due",
        "a question mark",
        "before the day it opened",
    ],
)
def test_a_loop_line_with_a_malformed_estimate_is_no_loop(line: str):
    assert parse_loop(line) is None
