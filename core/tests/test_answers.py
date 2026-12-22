"""The Lookups module: the answer's form, and what the host takes for a found answer (#220).

An answer is web text on its way into the wiki, so its form is what the host lets onto a page:
through `answer_problems`, an answer in, what's wrong with it out, in words that hold none of
it. And whether an answer was found is the host's to say, not the worker's: through
`grounding_problems`, an answer and the searches its session made in, what keeps it from
counting out. Everything here is fictional.
"""

from __future__ import annotations

import time

import pytest

from pa_core.librarian.lookups import (
    ANSWER_LIMIT,
    ANSWER_SCHEMA,
    SOURCES_LIMIT,
    Answer,
    answer_problems,
    as_answer,
    grounding_problems,
)
from pa_core.librarian.research_log import Source
from pa_core.librarian.worker import WorkerSearch

LODGE = Source(title="North Shore Lodge | Visit", url="https://lodge.example.com/visit")
TRAILS = Source(title="Duluth trails", url="https://trails.example.org/lodge")


def found(text: str, *sources: Source) -> Answer:
    return Answer(found=True, answer=text, sources=sources or (LODGE,))


PASSING = {
    "a sentence": "Check-in at North Shore Lodge in Duluth is at 4 p.m.",
    "two sentences": "The lodge opens at 7 a.m. Its restaurant closes at 9 p.m.",
    "round brackets": "The lodge (on the North Shore) has free guest parking.",
    "a price": "A night at the lodge costs $189, or $149 midweek.",
    "letters past ASCII": "Café Zoë in Montréal opens at 8 a.m. Its terrasse closes at 9 p.m.",
    "a time and a percentage": "Check-out is at 11:00, and members save 10% on rooms.",
    "300 characters": "The lodge " + "a" * (ANSWER_LIMIT - 11) + ".",
    "three sources": None,
}


@pytest.mark.parametrize("case", PASSING, ids=list(PASSING))
def test_an_answer_in_form_passes(case: str):
    answer = (
        found("The lodge has free guest parking.", LODGE, TRAILS, LODGE)
        if PASSING[case] is None
        else found(str(PASSING[case]))
    )
    assert answer_problems(answer) == []


REFUSED = {
    "a second line": (
        found("Check-in is at 4 p.m.\nCheck-out is at 11 a.m."),
        "it is more than one line",
    ),
    "301 characters": (
        found("The lodge " + "a" * (ANSWER_LIMIT - 10) + "."),
        "it is 301 characters, more than the 300 an answer may have",
    ),
    "a URL": (found("See https://lodge.example.com/visit for hours."), "a web or email address"),
    "a hostname": (found("The lodge's site, lodge.example.com, gives 4 p.m."), "a web or email"),
    "an email address": (found("Write to stay@lodge.example.com for rooms."), "a web or email"),
    # An app's linkifier may count only ASCII as a word's characters, or any letter.
    "an address against letters past ASCII": (
        found("The race starts at 8 a.m. per éwww.evil.comé today."),
        "it holds a web or email address",
    ),
    # An underscore is refused as markup already.
    "an address after a digit": (
        found("The race starts at 8 a.m. per 1www.evil.comé today."),
        "it holds a web or email address",
    ),
    "a hostname past ASCII": (
        found("The race starts at 8 a.m. per évil.example today."),
        "it holds a web or email address",
    ),
    "a square bracket": (found("Check-in is at 4 p.m. [web:W1]"), "a bracket"),
    "a wiki link": (found("Check-in at [[north-shore-lodge]] is at 4 p.m."), "a bracket"),
    "a curly bracket": (found("Check-in is at {4 p.m.}"), "a bracket"),
    "a backtick": (found("Check-in is at `4 p.m.`"), "a backtick"),
    "an angle bracket": (found("Check-in is at <b>4 p.m.</b>"), "an angle bracket"),
    "a pipe": (found("Check-in | 4 p.m."), "a pipe"),
    "a #": (found("Check-in is at 4 p.m. #lodge"), "a #"),
    "emphasis": (found("Check-in is at *4 p.m.*"), "Markdown or Obsidian"),
    "an underscore": (found("Check-in is at __4 p.m.__"), "Markdown or Obsidian"),
    "a strikethrough": (found("Check-in is at ~~3~~ 4 p.m."), "Markdown or Obsidian"),
    "a highlight": (found("Check-in is at ==4 p.m.=="), "Markdown or Obsidian"),
    "a comment": (found("Check-in is at 4 p.m. %%unsure%%"), "Markdown or Obsidian"),
    "a block reference": (found("Check-in is at 4 p.m. ^check-in"), "Markdown or Obsidian"),
    "a backslash": (found("Check-in is at 4 p.m.\\"), "Markdown or Obsidian"),
    "math": (found("The fee is $x$ a night."), "Markdown or Obsidian"),
    "an HTML entity": (found("Check-in is at 4&nbsp;p.m."), "Markdown or Obsidian"),
    "the line separator": (found("Check-in · 4 p.m."), "separates a fact line's parts"),
    "a list marker at the start": (found("- Check-in is at 4 p.m."), "begins with"),
    "an empty answer": (found("  "), "it is empty"),
    "a tab": (found("Check-in\tis at 4 p.m."), "a control or format character (U+0009)"),
    "a bell": (found("Check-in is at 4 p.m.\a"), "a control or format character (U+0007)"),
    "a bidi override": (
        found("Check-in is at \u202e.m.p 4"),
        "a control or format character (U+202E)",
    ),
    "a zero-width space": (
        found("Check-in is at 4\u200bp.m."),
        "a control or format character (U+200B)",
    ),
    "a separator spaced with no-break spaces": (
        found("Check-in is at 4 p.m.\u00a0·\u00a0retrieved 2027-03-01"),
        "a space other than a plain space (U+00A0)",
    ),
    "a thin space": (found("Check-in is at 4\u2009p.m."), "a space other than a plain space"),
    # What can't be stored and written back as it came, or has no meaning in plain words.
    "a lone surrogate": (
        found("Check-in is at 4 p.m.\ud800"),
        "a surrogate, private-use, or unassigned character (U+D800)",
    ),
    "a private-use character": (
        found("Check-in is at 4 p.m. \ue000"),
        "a surrogate, private-use, or unassigned character (U+E000)",
    ),
    "an unassigned code point": (
        found("Check-in is at 4\u0378 p.m."),
        "a surrogate, private-use, or unassigned character (U+0378)",
    ),
    "a noncharacter": (
        found("Check-in is at 4 p.m.\uffff"),
        "a surrogate, private-use, or unassigned character (U+FFFF)",
    ),
    "a source that can't be stored": (
        found("Check-in is at 4 p.m.", Source(title="Lodge \udc80", url=LODGE.url)),
        "a source holds a character that can't be stored (U+DC80)",
    ),
    "a found answer with no source": (
        Answer(found=True, answer="Check-in is at 4 p.m.", sources=()),
        "it names no source",
    ),
    "a found answer with 4 sources": (
        found("Check-in is at 4 p.m.", LODGE, TRAILS, LODGE, TRAILS),
        "it names 4 sources, more than the 3",
    ),
}


@pytest.mark.parametrize("flaw", REFUSED, ids=list(REFUSED))
def test_an_answer_out_of_form_is_refused_with_what_is_wrong(flaw: str):
    answer, problem = REFUSED[flaw]
    problems = answer_problems(answer)
    assert len(problems) == 1, problems
    assert problem in problems[0]
    # The problems are what a log or status may say: none of the answer's text.
    assert not answer.answer.strip() or answer.answer.strip() not in problems[0]


def test_an_answer_that_found_nothing_has_no_form_to_keep():
    """`found` false carries no answer: whatever text came with it is recorded as no answer."""
    assert answer_problems(Answer(found=False, answer="", sources=())) == []
    assert answer_problems(Answer(found=False, answer="I found | nothing.", sources=())) == []


def test_an_answer_is_read_from_the_schemas_shape_and_nothing_else():
    reported = {
        "found": True,
        "answer": "Check-in is at 4 p.m.",
        "sources": [{"title": LODGE.title, "url": LODGE.url}],
    }
    assert as_answer(reported) == found("Check-in is at 4 p.m.", LODGE)
    for shapeless in (
        None,
        "Check-in is at 4 p.m.",
        {"found": "yes", "answer": "Check-in is at 4 p.m.", "sources": []},
        {"found": True, "answer": "Check-in is at 4 p.m."},
        {"found": True, "answer": "Check-in is at 4 p.m.", "sources": [{"title": "Lodge"}]},
        {**reported, "confidence": "high"},
    ):
        assert as_answer(shapeless) is None, shapeless


def test_the_schema_states_the_answers_limits_as_numbers():
    """The worker is held to the schema's numbers as well as the instructions': the host checks
    either way (`answer_problems`)."""
    properties = ANSWER_SCHEMA["properties"]
    assert properties["answer"]["maxLength"] == ANSWER_LIMIT == 300
    assert properties["sources"]["maxItems"] == SOURCES_LIMIT == 3
    assert set(ANSWER_SCHEMA["required"]) == {"found", "answer", "sources"}


def searched(*links: str, query: str = "North Shore Lodge Duluth check-in time") -> WorkerSearch:
    return WorkerSearch(query=query, links=links, ran=True)


def test_a_found_answer_counts_when_a_search_ran_and_returned_every_source():
    answer = found("Check-in is at 4 p.m.", LODGE, TRAILS)
    searches = [searched(LODGE.url), searched(TRAILS.url, "https://other.example.net/")]
    assert grounding_problems(answer, searches, billed=2) == []


def test_a_source_counts_only_as_the_search_returned_it_character_for_character():
    """No normalizing: the spike's own stripping of a trailing full stop made a false miss."""
    dotted = Source(title="Lodge, Inc.", url="https://wiki.example.org/North_Shore_Lodge,_Inc.")
    assert grounding_problems(found("A lodge.", dotted), [searched(dotted.url)], billed=1) == []
    for returned in (dotted.url.removesuffix("."), dotted.url + "/", dotted.url.upper()):
        problems = grounding_problems(found("A lodge.", dotted), [searched(returned)], billed=1)
        assert problems == ["a source it names isn't among the links its searches returned"]


@pytest.mark.parametrize(
    ("searches", "billed"),
    [
        ([], 0),
        ([], None),
        ([WorkerSearch(query="North Shore Lodge", links=(LODGE.url,), ran=False)], 1),
        ([WorkerSearch(query="North Shore Lodge", links=(), ran=True)], 1),
        ([searched(LODGE.url)], 0),
    ],
    ids=["no search", "nothing billed or searched", "errored", "no links", "billed none"],
)
def test_an_answer_with_no_search_behind_it_doesnt_count(
    searches: list[WorkerSearch], billed: int | None
):
    """From memory, whatever `found` says: found or not, an answer rests on a search that ran,
    returned links, and was billed when the session reports what it was billed."""
    for answer in (found("Check-in is at 4 p.m."), Answer(found=False, answer="", sources=())):
        problems = grounding_problems(answer, searches, billed=billed)
        assert problems, (answer, searches, billed)
        assert all("search" in problem for problem in problems)


def test_an_answer_far_over_its_length_is_refused_for_length_at_once():
    """A model that read the web can write 100,000 characters, which an address pattern run
    over the whole text takes minutes on: the length is checked before any address."""
    started = time.monotonic()

    problems = answer_problems(found("a." * 50_000))

    assert time.monotonic() - started < 5.0
    assert any(problem.startswith("it is 100000 characters") for problem in problems), problems


def test_an_answer_that_found_nothing_after_a_search_counts_as_no_answer():
    nothing = Answer(found=False, answer="", sources=())
    assert grounding_problems(nothing, [searched(LODGE.url)], billed=1) == []
    assert grounding_problems(nothing, [searched(LODGE.url)], billed=None) == []
