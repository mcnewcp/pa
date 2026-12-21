"""The Lookups module: lookups that don't go cleanly (#221).

What to send, given the wiki's question lines, the research log's records, and the time: a
question marked `no answer` isn't sent as it stands, the log's outcome is used within the
reuse window, and a lookup that failed on three nights is settled as no answer. And recording,
given the wiki and what was settled: an answer replaces its question's lines and the older
fact lines of the same question, and no answer marks the line. Through `questions_to_send`,
`settled`, `asks_again`, and `recording`. Everything here is fictional.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pa_core.librarian.lookups import (
    REUSE_DAYS,
    AskedQuestion,
    NoAnswer,
    asked_questions,
    asks_again,
    recording,
    settled,
    waiting_count,
    waiting_questions,
)
from pa_core.librarian.lookups import (
    questions_to_send as to_send,
)
from pa_core.librarian.research_log import Lookup, Outcome, Source
from pa_core.librarian.wiki import Question
from pa_core.librarian.worker import WorkerFailure, WorkerReply, WorkerSearch

CHICAGO = ZoneInfo("America/Chicago")
ASKED = date(2027, 3, 1)
RACE = "What time does the Harvest 10K in Asheville start on 2027-04-17?"
POOL = "Is the Elm Street pool open in winter?"
RACE_PAGE = "topics/harvest-10k.md"
POOL_PAGE = "topics/elm-street-pool.md"
LINK = Source(title="Harvest 10K", url="https://race.example.org/")


def night(day: date) -> datetime:
    """The research step's time on `day`: 2 a.m. in the owner's time zone."""
    return datetime.combine(day, time(2), CHICAGO)


def asked(question: str = RACE, path: str = RACE_PAGE, *, no_answer: date | None = None):
    return AskedQuestion(path, 20, Question(question, ASKED, ("e1",), no_answer))


def asked_on(day: date, question: str = RACE, path: str = RACE_PAGE) -> AskedQuestion:
    return AskedQuestion(path, 20, Question(question, day, ("e1",)))


def record(number: int, day: date, outcome: Outcome, question: str = RACE, **more) -> Lookup:
    answered = outcome is Outcome.ANSWERED
    return Lookup(
        id=f"W{number}",
        question=question,
        sent_at=night(day),
        outcome=outcome,
        answer=more.pop("answer", "The Harvest 10K starts at 8 a.m.") if answered else None,
        retrieved=day if answered else None,
        sources=(LINK,) if answered else (),
        failure="the worker's session could not run or failed"
        if outcome is Outcome.FAILED
        else None,
        **more,
    )


def test_a_question_marked_no_answer_isnt_sent_as_it_stands():
    marked = asked(no_answer=ASKED + timedelta(days=1))

    sending = to_send([marked, asked(POOL, POOL_PAGE)], 5, now=night(ASKED + timedelta(days=2)))

    assert sending.send == (POOL,)
    assert sending.waiting == ()


def test_a_question_marked_no_answer_waits_neither_in_the_status_nor_for_the_cap():
    """The status's count of questions waiting (#222) and the cap's (#225) leave out the same
    lines, so the room a prompt states agrees with what `pa status` reports."""
    marked = asked(no_answer=ASKED + timedelta(days=1))
    lines = [marked, asked(POOL, POOL_PAGE)]

    assert waiting_questions(lines) == [asked(POOL, POOL_PAGE)]
    assert waiting_count(lines) == len(waiting_questions(lines)) == 1


def test_an_answer_the_log_retrieved_within_the_window_is_used_without_sending():
    answer = record(1, ASKED, Outcome.ANSWERED)
    last_day = ASKED + timedelta(days=REUSE_DAYS - 1)

    within = to_send([asked()], 5, records=[answer], now=night(last_day))
    after = to_send([asked()], 5, records=[answer], now=night(last_day + timedelta(days=1)))

    assert (within.send, within.settled) == ((), (answer,))
    assert (after.send, after.settled) == ((RACE,), ())


def test_the_reuse_window_is_the_callers_to_set():
    answer = record(1, ASKED, Outcome.ANSWERED)

    sending = to_send(
        [asked()], 5, records=[answer], now=night(ASKED + timedelta(days=2)), reuse_days=2
    )

    assert sending.send == (RACE,)


def test_a_logged_no_answer_within_the_window_is_settled_without_sending():
    """A night whose recording was discarded, or a second page asking a question that just
    found nothing."""
    nothing = record(1, ASKED, Outcome.NO_ANSWER)

    sending = to_send([asked()], 5, records=[nothing], now=night(ASKED + timedelta(days=1)))

    assert sending.send == ()
    assert sending.settled == (NoAnswer(RACE, ASKED),)


def test_a_lookup_is_settled_as_no_answer_on_its_third_failed_night_and_not_before():
    first, second, third = (ASKED + timedelta(days=n) for n in (1, 2, 3))
    failed = [
        record(1, first, Outcome.FAILED),
        # Asked again in the same night, out of form twice: still one night.
        record(2, second, Outcome.FAILED),
        record(3, second, Outcome.FAILED),
    ]

    assert settled([asked()], failed, night(second)) == {}
    assert settled([asked()], [*failed, record(4, third, Outcome.FAILED)], night(third)) == {
        RACE: NoAnswer(RACE, third)
    }


def test_a_lookup_that_succeeds_on_its_second_night_is_settled_by_its_answer():
    answer = record(2, ASKED + timedelta(days=2), Outcome.ANSWERED)
    log = [record(1, ASKED + timedelta(days=1), Outcome.FAILED), answer]

    assert settled([asked()], log, night(ASKED + timedelta(days=2))) == {RACE: answer}


def test_failures_before_the_question_was_asked_or_answered_dont_count():
    """A question asked again, under its fact or by a page that asks it anew, starts its
    count again."""
    old = [record(n, ASKED - timedelta(days=n), Outcome.FAILED) for n in (1, 2)]
    answered_long_ago = record(3, ASKED - timedelta(days=30), Outcome.ANSWERED)
    tonight = record(4, ASKED + timedelta(days=1), Outcome.FAILED)

    assert settled([asked()], [*old, tonight], night(ASKED + timedelta(days=1))) == {}
    late = [record(n + 10, ASKED + timedelta(days=n), Outcome.FAILED) for n in (1, 2)]
    assert (
        settled(
            [asked()],
            [record(5, ASKED - timedelta(days=60), Outcome.FAILED), answered_long_ago, *late],
            night(ASKED + timedelta(days=2)),
        )
        == {}
    )


def test_a_question_whose_asked_date_is_later_than_tonight_still_settles_on_its_third_night():
    """A line dated in the future, by a wrong year or an event's date copied: a failure
    tonight counts tonight, whatever day the line says it was asked."""
    later = asked_on(ASKED + timedelta(days=365))
    first, second, third = (ASKED + timedelta(days=n) for n in (1, 2, 3))
    failed = [record(n, day, Outcome.FAILED) for n, day in enumerate((first, second), start=1)]

    assert settled([later], failed, night(second)) == {}
    assert settled([later], [*failed, record(3, third, Outcome.FAILED)], night(third)) == {
        RACE: NoAnswer(RACE, third)
    }


def stopped(number: int, day: date) -> Lookup:
    """A record left as sent: the step stopped mid-session on `day`."""
    return Lookup(id=f"W{number}", question=RACE, sent_at=night(day), outcome=Outcome.SENT)


def test_a_lookup_still_sent_is_sent_again_the_next_night():
    """A record that stands as sent is a step that stopped mid-session: the next night sends
    the question again, under a new id."""
    sending = to_send([asked()], 5, records=[stopped(1, ASKED)], now=night(ASKED + timedelta(1)))

    assert sending.send == (RACE,)


def test_a_step_that_stops_mid_session_on_three_nights_settles_its_question_as_no_answer():
    """A crash that repeats is a failure like any other: each night a record was left as
    sent counts as a failed night, so the question isn't sent for ever."""
    first, second, third = (ASKED + timedelta(days=n) for n in (1, 2, 3))
    log = [stopped(1, first), record(2, second, Outcome.FAILED), stopped(3, second)]

    assert settled([asked()], log, night(third)) == {}
    assert settled([asked()], [*log, stopped(4, third)], night(third + timedelta(1))) == {
        RACE: NoAnswer(RACE, third)
    }


def reply(reported: object) -> WorkerReply:
    search = WorkerSearch(query="Harvest 10K start", links=(LINK.url,))
    return WorkerReply(reported=reported, searches=(search,), web_search_requests=1)


def test_only_an_answer_out_of_form_is_asked_for_again():
    found = {"found": True, "answer": "It starts at 8 a.m.", "sources": [LINK.model_dump()]}
    assert asks_again(reply({**found, "answer": "It starts at 8 a.m. [web:W1]"}))
    assert asks_again(reply({"answer": "It starts at 8 a.m."}))
    assert asks_again(reply(None))
    assert not asks_again(reply(found))
    assert not asks_again(reply({"found": False, "answer": "", "sources": []}))
    # A failure, or an answer in form that no search backs, is the night's failure.
    assert not asks_again(WorkerFailure("the worker's session ran out of time (300 seconds)"))
    assert not asks_again(WorkerReply(reported=found))


PAGE = """\
---
type: topic
aliases: []
status: active
summary: The Harvest 10K in April.
updated: 2027-03-01
---
# Harvest 10K

## Current state
The owner signed up [ep:e1].

## External facts
{lines}"""


def wiki(tmp_path: Path, pages: dict[str, list[str]]) -> Path:
    tree = tmp_path / "wiki"
    for path, lines in pages.items():
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text(PAGE.format(lines="".join(f"{line}\n" for line in lines)))
    return tree


def question_line(question: str = RACE, *, no_answer: date | None = None) -> str:
    return Question(question, ASKED, ("e1",), no_answer).line


def fact_line(lookup: Lookup) -> str:
    assert lookup.fact is not None
    return lookup.fact.line


def section(text: str) -> list[str]:
    return text.split("## External facts\n", 1)[1].splitlines()


def test_no_answer_marks_the_question_line_with_the_day(tmp_path: Path):
    day = ASKED + timedelta(days=3)
    tree = wiki(tmp_path, {RACE_PAGE: [question_line(), question_line(POOL)]})

    recorded = recording(tree, [NoAnswer(RACE, day)], [])

    assert section(recorded.pages[RACE_PAGE]) == [
        question_line(no_answer=day),
        question_line(POOL),
    ]
    assert (recorded.facts, recorded.no_answers, recorded.dropped) == (0, 1, 0)


def test_a_question_on_two_pages_is_recorded_on_both(tmp_path: Path):
    answer = record(1, ASKED, Outcome.ANSWERED)
    tree = wiki(tmp_path, {RACE_PAGE: [question_line()], POOL_PAGE: [question_line()]})

    recorded = recording(tree, [answer], [answer])

    assert {path: section(text) for path, text in recorded.pages.items()} == {
        RACE_PAGE: [fact_line(answer)],
        POOL_PAGE: [fact_line(answer)],
    }
    assert recorded.facts == 2


def test_a_newer_answer_replaces_the_older_fact_line_of_the_same_question(tmp_path: Path):
    older = record(1, ASKED, Outcome.ANSWERED, answer="The Harvest 10K starts at 7 a.m.")
    other = record(2, ASKED, Outcome.ANSWERED, question=POOL, answer="The pool is closed.")
    newer = record(3, ASKED + timedelta(days=40), Outcome.ANSWERED)
    tree = wiki(tmp_path, {RACE_PAGE: [fact_line(older), fact_line(other), question_line()]})

    recorded = recording(tree, [newer], [older, other, newer])

    assert section(recorded.pages[RACE_PAGE]) == [fact_line(other), fact_line(newer)]
    assert (recorded.facts, recorded.dropped) == (1, 1)
    # Nothing else on the page changes.
    head = PAGE.split("{lines}")[0]
    assert recorded.pages[RACE_PAGE].startswith(head)


def test_no_answer_to_a_question_asked_again_leaves_the_older_fact_line(tmp_path: Path):
    older = record(1, ASKED, Outcome.ANSWERED)
    day = ASKED + timedelta(days=40)
    tree = wiki(tmp_path, {RACE_PAGE: [fact_line(older), question_line()]})

    recorded = recording(tree, [NoAnswer(RACE, day)], [older])

    assert section(recorded.pages[RACE_PAGE]) == [fact_line(older), question_line(no_answer=day)]


def test_a_question_no_longer_on_any_page_is_recorded_nowhere(tmp_path: Path):
    answer = record(1, ASKED, Outcome.ANSWERED)
    tree = wiki(tmp_path, {RACE_PAGE: [question_line(POOL)]})

    recorded = recording(tree, [answer, NoAnswer(RACE, ASKED)], [answer])

    assert recorded.pages == {}


def test_a_line_already_marked_no_answer_is_left_as_it_is(tmp_path: Path):
    marked = question_line(no_answer=ASKED)
    tree = wiki(tmp_path, {RACE_PAGE: [marked]})
    answer = record(1, ASKED + timedelta(days=1), Outcome.ANSWERED)

    assert recording(tree, [answer], [answer]).pages == {}
    assert [a.question.no_answer for a in asked_questions(tree)] == [ASKED]


# A fact asked again (#225): dreaming adds its question's line under it, and only a newer
# lookup answers it, whatever the reuse window.


def test_a_fact_asked_again_is_sent_whatever_the_reuse_window(tmp_path: Path):
    answer = record(1, ASKED, Outcome.ANSWERED)
    tree = wiki(tmp_path, {RACE_PAGE: [fact_line(answer), question_line()]})
    # A window longer than the week after which dreaming asks again.
    tonight = night(ASKED + timedelta(days=7))

    sending = to_send(asked_questions(tree), 5, records=[answer], now=tonight, reuse_days=30)

    assert (sending.send, sending.settled) == ((RACE,), ())


def test_a_fact_asked_again_takes_a_newer_lookups_answer_or_no_answer(tmp_path: Path):
    answer = record(1, ASKED, Outcome.ANSWERED)
    tree = wiki(tmp_path, {RACE_PAGE: [fact_line(answer), question_line()]})
    day = ASKED + timedelta(days=7)
    newer = record(2, day, Outcome.ANSWERED, answer="The Harvest 10K starts at 9 a.m.")
    nothing = record(2, day, Outcome.NO_ANSWER)
    failed = record(2, day, Outcome.FAILED)
    asked_again = asked_questions(tree)

    def settles(*records: Lookup) -> dict:
        return settled(asked_again, records, night(day), reuse_days=30)

    assert settles(answer, newer) == {RACE: newer}
    assert settles(answer, nothing) == {RACE: NoAnswer(RACE, day)}
    # A failed night leaves it waiting, for the next night, and the fact as it was.
    assert settles(answer, failed) == {}


def test_a_question_whose_page_holds_no_fact_of_it_is_answered_from_the_log_within_the_window(
    tmp_path: Path,
):
    """The same question on a second page, asked after the first page's answer came back."""
    answer = record(1, ASKED, Outcome.ANSWERED)
    tree = wiki(tmp_path, {RACE_PAGE: [fact_line(answer)], POOL_PAGE: [question_line()]})

    sending = to_send(
        asked_questions(tree), 5, records=[answer], now=night(ASKED + timedelta(days=3))
    )

    assert (sending.send, sending.settled) == ((), (answer,))
