"""The Lookups module: the question's form, and the question line lint holds to it (#217).

A question is what the librarian asks the web, so its form is what the host lets leave the
devbox. Through its entry point, `question_problems`: a question in, what's wrong with it out.
Everything here is fictional.
"""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import pytest

from pa_core.librarian.lint import LintReport, Thresholds, lint
from pa_core.librarian.lookups import (
    QUESTION_LIMIT,
    AskedQuestion,
    QuestionCaps,
    cap_problems,
    new_questions,
    question_problems,
    questions_to_send,
    waiting_count,
    waiting_lines,
)
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.wiki import NO_ANSWER_FORMAT, Question, parse_question
from pa_core.owner import Owner

PASSING = {
    "a name": "What kind of business is Summit Roofing in Franklin, Tennessee?",
    "a date": "What time does the Harvest 10K in Asheville start on 2027-04-17?",
    "a year": "When is the 2027 registration deadline for the Asheville youth soccer league?",
    "two dates, each set aside": "Is the Elm Street library open from 2027-01-02 to 2027-01-09?",
    "a time and a short number": "Does the 5K start at 7:30 or 8:00, and is bib pickup at gate 12?",
    "a figure and an abbreviation": "Is the 2.5 mile loop at Cedar Hill Park open before 8 a.m.?",
    "round brackets": "What is the address of Pinecrest Dental (the Franklin office)?",
    "letters past ASCII": "Is Café Zoë on Rue Saint-Étienne in Montréal open on 2027-01-02?",
    "abbreviations by a letter past ASCII": "Does the café on St. Paul's Ave. open at 8 a.m.?",
    "200 characters": "What " + "x" * (QUESTION_LIMIT - 6) + "?",
}


@pytest.mark.parametrize("question", PASSING.values(), ids=list(PASSING))
def test_a_question_in_public_form_passes(question: str):
    assert question_problems(question) == []


REFUSED = {
    "a second line": (
        "What time does the Harvest 10K start?\nAnd where is parking?",
        "it is more than one line",
    ),
    "201 characters": (
        "What " + "x" * (QUESTION_LIMIT - 5) + "?",
        "it is 201 characters, more than the 200 a question may have",
    ),
    "an email address": (
        "Who answers the race inbox at info@harvest10k.example.org?",
        "it holds a web or email address (info@harvest10k.example.org)",
    ),
    "a URL": (
        "What does https://harvest10k.example.org/start say about the start?",
        "it holds a web or email address (https://harvest10k.example.org/start)",
    ),
    "a hostname": (
        "What time does the race on harvest10k.example.org start?",
        "it holds a web or email address (harvest10k.example.org)",
    ),
    # An app's linkifier may count only ASCII as a word's characters, or any letter.
    "an address against letters past ASCII": (
        "What is éwww.evil.comé about?",
        "it holds a web or email address (éwww.evil.comé)",
    ),
    "an address after an underscore": (
        "What is _www.evil.comé about?",
        "it holds a web or email address (_www.evil.comé)",
    ),
    "a hostname against digits": (
        "What does 1evil.example2 say about the start?",
        "it holds a web or email address (1evil.example",
    ),
    "a hostname past ASCII": (
        "What does évil.example say about the start?",
        "it holds a web or email address (évil.example)",
    ),
    "a hostname in another script": (
        "What does пример.рф say about the start?",
        "it holds a web or email address (пример.рф)",
    ),
    "an email address with a domain past ASCII": (
        "Who answers the race inbox at info@évil.example?",
        "it holds a web or email address (info@évil.example)",
    ),
    "7 digits spread through spaces and punctuation": (
        "Whose number is 615 55-5.0 on the race flyer?",
        "it holds 7 digits in a row (615 55-5.0)",
    ),
    "a phone number": (
        "Who has the number (615) 555-0134?",
        "it holds 10 digits in a row (615) 555-0134)",
    ),
    "a wiki link": (
        "What kind of business is [[summit-roofing]]?",
        "it holds a wiki link ([[summit-roofing]])",
    ),
    "a citation": (
        "What time does the race start [ep:obsidian_1111111111111111]?",
        "it holds a citation ([ep:obsidian_1111111111111111])",
    ),
    "a bracket": (
        "What time does the race [the Harvest 10K] start?",
        "it holds a bracket ([)",
    ),
    "the separator": (
        "What time does the Harvest 10K start · and where?",
        "it holds ` · `",
    ),
    "nothing": ("  ", "it is empty"),
    "a tab": ("What time does\tthe Harvest 10K start?", "it holds a control or format character"),
    "a bidi override": (
        "What time does the \u202eK01 tsevraH start?",
        "it holds a control or format character (U+202E)",
    ),
    "a separator spaced with no-break spaces": (
        "What time does the Harvest 10K start\u00a0·\u00a0asked 2027-03-01?",
        "it holds a space other than a plain space (U+00A0)",
    ),
    "a lone surrogate": (
        "What time does the Harvest 10K start?\udfff",
        "it holds a surrogate, private-use, or unassigned character (U+DFFF)",
    ),
    "a private-use character": (
        "What time does the \uf8ff Harvest 10K start?",
        "it holds a surrogate, private-use, or unassigned character (U+F8FF)",
    ),
}


@pytest.mark.parametrize("flaw", REFUSED, ids=list(REFUSED))
def test_a_question_out_of_form_is_refused_with_what_is_wrong(flaw: str):
    question, expected = REFUSED[flaw]

    problems = question_problems(question)

    assert any(problem.startswith(expected) for problem in problems), problems


def test_a_date_sets_aside_only_its_own_digits():
    # An ISO date is set aside, so the digits around it don't run through it: neither side
    # reaches 7 on its own.
    assert question_problems("Is lot 123 open on 2027-04-17 from 9 to 5?") == []
    # A string shaped like a date that names no real day is digits like any other.
    assert question_problems("What is order 2027-19-45 about?") != []


LONG = "a." * 50_000
"""100,000 characters that an address pattern run over the whole text takes minutes on: a
model that read the web can write it, so the length is checked before any address."""
QUICKLY = 5.0
"""Seconds a check of `LONG` may take: generous, since it takes milliseconds checked by its
length first, and over a minute otherwise."""


def test_a_question_far_over_its_length_is_refused_for_length_at_once():
    started = time.monotonic()

    problems = question_problems(LONG)

    assert time.monotonic() - started < QUICKLY
    assert any(problem.startswith("it is 100000 characters") for problem in problems), problems


# The question line and its section, through lint

DAY = date(2027, 3, 30)
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
L0 = L0Metadata(
    episode_ids=frozenset({"obsidian_1111111111111111", "gmail_2222222222222222"}),
    addresses=frozenset({"office@summitroofing.example.com"}),
)
"""The episodes the lines below cite, and the identifiers the pages list."""
INDEX = "# Index\n"

RACE = (
    "- [needs lookup: What time does the Harvest 10K in Asheville start on 2027-04-17?] · "
    "asked 2027-03-30 [ep:obsidian_1111111111111111]"
)
"""A question line, as consolidation writes one."""
ROOFER = (
    "- [needs lookup: What kind of business is Summit Roofing in Franklin, Tennessee?] · "
    "asked 2027-03-28 [ep:gmail_2222222222222222] [ep:obsidian_1111111111111111]"
)
"""A question line citing two episodes."""

PERSON_PAGE = """\
---
type: person
aliases: []
status: active
summary: A friend running the Harvest 10K.
updated: 2027-03-30
emails: []
---
# Dana Whitfield

## Current state
Dana is running the Harvest 10K with the owner [ep:obsidian_1111111111111111].

## Open loops

## Notes
"""
ORGANIZATION_PAGE = """\
---
type: organization
aliases: []
status: active
summary: The roofer the owner wrote to.
updated: 2027-03-28
domains: [summitroofing.example.com]
---
# Summit Roofing

## Current state
The owner asked for a quote [ep:gmail_2222222222222222].

## Open loops

## Notes
"""
TOPIC_PAGE = """\
---
type: topic
aliases: []
status: active
summary: The Harvest 10K in April.
updated: 2027-03-30
---
# Harvest 10K

## Current state
The owner signed up for the race on 2027-04-17 [ep:obsidian_1111111111111111].

## Decisions

## Open loops

## Notes
"""
PAGES = {
    "people/dana-whitfield.md": PERSON_PAGE,
    "orgs/summit-roofing.md": ORGANIZATION_PAGE,
    "topics/harvest-10k.md": TOPIC_PAGE,
}
DAY_LOG = "- [[harvest-10k]]: the owner signed up [ep:obsidian_1111111111111111]\n"


def asking(page: str, *lines: str) -> str:
    """`page` with an External facts section holding `lines`, last."""
    return page + "\n## External facts\n" + "".join(f"{line}\n" for line in lines)


def wiki(tmp_path: Path, files: dict[str, str]) -> Path:
    tree = tmp_path / "wiki"
    for name, text in {"index.md": INDEX, **files}.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    return tree


def linted(tmp_path: Path, files: dict[str, str]) -> LintReport:
    thresholds = Thresholds(today=DAY, page_threshold=3, loop_age_days=30)
    return lint(wiki(tmp_path, files), l0=L0, owner=OWNER, thresholds=thresholds)


def errors(report: LintReport) -> list[str]:
    return [str(finding) for finding in report.errors]


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("asks", [False, True], ids=["without the section", "with it"])
def test_a_page_of_each_type_passes_with_the_section_and_without_it(
    tmp_path: Path, path: str, asks: bool
):
    page = asking(PAGES[path], RACE, ROOFER) if asks else PAGES[path]

    report = linted(tmp_path, {path: page, "days/2027-03-30.md": DAY_LOG})

    assert errors(report) == []


def test_a_waiting_question_raises_no_warning(tmp_path: Path):
    report = linted(
        tmp_path,
        {"topics/harvest-10k.md": asking(TOPIC_PAGE, RACE), "days/2027-03-30.md": DAY_LOG},
    )

    assert report.warnings == ()


def test_a_question_marked_no_answer_is_a_question_line_that_lint_passes(tmp_path: Path):
    """The host marks a question that got no answer (#221); its line keeps its question, its
    asked date, and its citations."""
    marked = RACE.replace(
        "· asked 2027-03-30 [ep:", "· asked 2027-03-30 · no answer 2027-04-02 [ep:"
    )
    page = asking(TOPIC_PAGE, marked)

    report = linted(tmp_path, {"topics/harvest-10k.md": page, "days/2027-03-30.md": DAY_LOG})

    assert errors(report) == []
    question = parse_question(marked)
    assert question is not None
    assert (question.asked, question.no_answer) == (date(2027, 3, 30), date(2027, 4, 2))
    assert question.line == marked
    assert parse_question(RACE).no_answer is None  # type: ignore[union-attr]


def test_the_schema_gives_the_marked_line_as_the_host_writes_it():
    schema = (Path(__file__).parents[2] / "librarian" / "wiki-schema.md").read_text()
    assert f"\n{NO_ANSWER_FORMAT}\n" in schema


TOPIC = "topics/harvest-10k.md"
LINT_ERRORS = {
    "a malformed question line": (
        {TOPIC: asking(TOPIC_PAGE, RACE.replace(" · asked", " asked"))},
        f"{TOPIC}:20: malformed question line: expected "
        "`- [needs lookup: <question>] · asked YYYY-MM-DD [ep:<id>]`, got ",
    ),
    "a line in the section that is neither a question line nor a fact line": (
        {TOPIC: asking(TOPIC_PAGE, "The race starts at 8 [ep:obsidian_1111111111111111].")},
        f"{TOPIC}:20: neither a question line nor a fact line: expected ",
    ),
    "a question out of form": (
        {TOPIC: asking(TOPIC_PAGE, RACE.replace("Asheville", "harvest10k.example.org"))},
        f"{TOPIC}:20: a question out of form: it holds a web or email address "
        "(harvest10k.example.org): ",
    ),
    "a question asked on a day after today": (
        {TOPIC: asking(TOPIC_PAGE, RACE.replace("asked 2027-03-30", "asked 2028-03-30"))},
        f"{TOPIC}:20: a question line asked 2028-03-30, a day after today (2027-03-30): ",
    ),
    "a question line citing no episode": (
        {TOPIC: asking(TOPIC_PAGE, RACE.removesuffix(" [ep:obsidian_1111111111111111]"))},
        f"{TOPIC}:20: a question line citing no episode: ",
    ),
    "an inline marker outside a question line": (
        {
            TOPIC: TOPIC_PAGE.replace(
                "on 2027-04-17 [ep:",
                "on 2027-04-17, starting at [needs lookup: the race's start time] [ep:",
            )
        },
        f"{TOPIC}:11: a `[needs lookup: …]` outside a question line: ",
    ),
    "a question line in another section": (
        {TOPIC: TOPIC_PAGE.replace("## Notes\n", f"## Notes\n{RACE}\n")},
        f"{TOPIC}:18: a `[needs lookup: …]` outside a question line: ",
    ),
    "an empty section": (
        {TOPIC: asking(TOPIC_PAGE)},
        f"{TOPIC}:19: an empty `## External facts` section: ",
    ),
    "a section that isn't last": (
        {TOPIC: TOPIC_PAGE.replace("## Notes\n", f"## External facts\n{RACE}\n\n## Notes\n")},
        f"{TOPIC}:17: `## External facts` isn't last: ",
    ),
    "a question in a day log": (
        {TOPIC: TOPIC_PAGE, "days/2027-03-30.md": f"{DAY_LOG}{RACE}\n"},
        "days/2027-03-30.md:2: a question in a day log: ",
    ),
    "a marker in an observation": (
        {
            TOPIC: TOPIC_PAGE,
            "days/2027-03-30.md": DAY_LOG.replace(
                "signed up", "signed up, start [needs lookup: start time]"
            ),
        },
        "days/2027-03-30.md:1: a question in a day log: ",
    ),
}


@pytest.mark.parametrize("flaw", LINT_ERRORS, ids=list(LINT_ERRORS))
def test_lint_reports_each_flaw_in_a_question_or_its_section_as_one_error(
    tmp_path: Path, flaw: str
):
    files, expected = LINT_ERRORS[flaw]

    [error] = errors(linted(tmp_path, files))

    assert error.startswith(expected), error


def test_lint_refuses_a_long_question_line_and_a_long_proposal_for_length_at_once(
    tmp_path: Path,
):
    asked = f"- [needs lookup: {LONG}] · asked 2027-03-30 [ep:obsidian_1111111111111111]"
    proposals = (
        "# Proposals\n\n"
        f"- [ ] P1 · question · {LONG} · proposed 2027-03-30 [ep:obsidian_1111111111111111]\n"
    )
    files = {
        "topics/harvest-10k.md": asking(TOPIC_PAGE, asked),
        "days/2027-03-30.md": DAY_LOG,
        "proposals.md": proposals,
    }
    started = time.monotonic()

    found = errors(linted(tmp_path, files))

    assert time.monotonic() - started < 2 * QUICKLY
    assert any("it is 100000 characters" in error for error in found), found
    assert any("P1's text is" in error for error in found), found


def test_a_question_asked_on_two_pages_is_sent_once_as_asked_by_its_earliest_line():
    """What to send (#220): each question once, by its exact text, oldest first, the cap's
    worth; the rest in form wait, and those out of form never leave."""

    def asked(path: str, line: int, question: str, day: int) -> AskedQuestion:
        return AskedQuestion(path, line, Question(question, date(2027, 3, day), ("e1",)))

    lodge = "Does North Shore Lodge in Duluth have guest parking?"
    race = "What time does the Harvest 10K in Asheville start on 2027-04-17?"
    pool = "Is the Elm Street pool open in winter?"
    outside = "What does harvest10k.example.org say about parking?"
    sending = questions_to_send(
        [
            asked("topics/kim-wedding.md", 20, lodge, 9),
            asked("topics/harvest-10k.md", 18, race, 5),
            asked("orgs/north-shore-lodge.md", 15, lodge, 3),
            asked("topics/harvest-10k.md", 19, outside, 1),
            asked("topics/elm-street-pool.md", 12, pool, 7),
        ],
        2,
    )

    assert sending.send == (lodge, race)
    assert sending.waiting == (pool,)
    assert sending.refused == (outside,)
    assert questions_to_send([asked("topics/a.md", 1, pool, 1)], 0).waiting == (pool,)


# What a session asked, and the room it had (#218): through `new_questions` and `cap_problems`,
# from the wiki's question lines as a session found them to those it left.

LODGE = "Does North Shore Lodge in Duluth have guest parking?"
POOL = "Is the Elm Street pool open in winter?"


def line(
    path: str, number: int, question: str, day: int, *, no_answer: int | None = None
) -> AskedQuestion:
    marked = None if no_answer is None else date(2027, 3, no_answer)
    return AskedQuestion(path, number, Question(question, date(2027, 3, day), ("e1",), marked))


def asked(found: list[AskedQuestion], left: list[AskedQuestion]) -> list[tuple[str, str]]:
    """The new questions, by page and question."""
    return [(new.path, new.question.question) for new in new_questions(found, left)]


def test_a_question_reworded_where_it_stands_keeping_its_date_is_the_same_question():
    found = [line("topics/kim-wedding.md", 20, LODGE, 9)]
    left = [line("topics/kim-wedding.md", 20, "Is there guest parking at North Shore Lodge?", 9)]

    assert asked(found, left) == []


def test_a_question_line_carried_unchanged_to_another_page_is_the_same_question():
    found = [line("people/dana.md", 14, LODGE, 9)]
    left = [line("people/dana-whitfield.md", 22, LODGE, 9)]

    assert asked(found, left) == []


@pytest.mark.parametrize(
    "left",
    [
        line("topics/kim-wedding.md", 20, LODGE, 12),
        line("orgs/north-shore-lodge.md", 15, "Is there parking at North Shore Lodge?", 9),
        line("topics/kim-wedding.md", 21, POOL, 12),
    ],
    ids=["given another asked date", "reworded on another page", "another question"],
)
def test_any_other_question_line_is_a_new_question(left: AskedQuestion):
    found = [line("topics/kim-wedding.md", 20, LODGE, 9)]

    assert asked(found, [left]) == [(left.path, left.question.question)]


def test_a_question_marked_no_answer_asked_again_in_other_words_is_new_and_takes_the_room():
    found = [line("topics/kim-wedding.md", 20, LODGE, 9, no_answer=12)]
    left = [line("topics/kim-wedding.md", 20, "Is there parking at North Shore Lodge?", 9)]

    [(where, problem)] = cap_problems(found, left, QuestionCaps(new=0, waiting=15))

    assert (where.path, where.line) == ("topics/kim-wedding.md", 20)
    assert problem.startswith("this run asks 1 new questions, more than the 0 a run may ask")


def test_asking_within_the_room_passes_and_past_it_names_the_cap_and_every_new_question():
    found = [line("topics/a.md", n, f"Is pool {n} open in winter?", 1) for n in range(1, 4)]
    two = [line("topics/b.md", n, f"Is lake {n} open in winter?", 9) for n in (1, 2)]
    caps = QuestionCaps(new=5, waiting=5)

    assert cap_problems(found, [*found, *two], caps) == []
    [(where, problem)] = cap_problems(found, [*found, *two, line("topics/b.md", 3, POOL, 9)], caps)
    # Reported at the first new question past the room.
    assert (where.path, where.line) == ("topics/b.md", 3)
    assert problem.startswith("6 questions would be waiting, more than the 5 that may wait")
    assert "topics/b.md:1, topics/b.md:2, topics/b.md:3" in problem


def test_removing_a_question_makes_no_room_in_the_same_run():
    found = [line("topics/a.md", n, f"Is pool {n} open in winter?", 1) for n in range(1, 6)]
    left = [*found[1:], line("topics/b.md", 1, POOL, 9)]

    [(where, problem)] = cap_problems(found, left, QuestionCaps(new=5, waiting=5))

    assert where.path == "topics/b.md"
    assert "a question removed makes no room until the next run" in problem


def test_a_run_that_asks_nothing_new_passes_whatever_is_waiting():
    found = [line("topics/a.md", n, f"Is pool {n} open in winter?", 1) for n in range(1, 6)]

    assert cap_problems(found, found[1:], QuestionCaps(new=5, waiting=3)) == []


def test_a_question_asked_on_two_pages_takes_two_of_the_room_and_waits_as_one_question():
    """The caps count lines (`QuestionCaps`); the status counts questions (`waiting_count`)."""
    both = [line("topics/kim-wedding.md", 20, LODGE, 9), line("orgs/lodge.md", 15, LODGE, 9)]

    [(where, problem)] = cap_problems([], both, QuestionCaps(new=1, waiting=15))

    assert where.path == "orgs/lodge.md"
    assert problem.startswith("this run asks 2 new questions, more than the 1 a run may ask")
    assert len(waiting_lines(both)) == 2 and waiting_count(both) == 1
