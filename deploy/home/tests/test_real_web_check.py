"""The real-web check (spec #184, #228): the research worker, in its VM, answers a short list of
stable public questions from the real web, three times, scored by expected words.

Each question is looked up as the research step looks one up (`pa_core.librarian.research`): a
fresh session told the question and the day, asked once more when its answer is out of form,
and judged by the host (`pa_core.librarian.lookups.judged`). Expected words can't tell a search
from memory: in the search-only spike both models scored 10 of 10 with every search refused, a
wrong year included (docs/research/search-only-spike.md, "What the expected words were worth").
So only an answer the host accepts scores, which means a search ran in its session and every
source it names is among the links that search returned. An answer counts when it holds one of
its question's expected words, matched whole and without regard to case, so `8:00` isn't found
in `18:00`.

The check passes when every question scored in at least 2 of the 3 runs. The questions are
public and about nothing of the owner's, so the table it prints, answers, searches and costs
included, is public too: the owner records it on #228.

The questions were each answered by a search in the spike, with the answer confirmed against the
official source among the results. They are the spike's that the models least knew: Sonnet
searched for the three 2027 events, and the two deadlines follow from dates set for 2026 and
2027. Questions newer than the models' knowledge would be better still, but choosing them needs
the web, which a development session doesn't reach.

The fast tests check the scoring with the stand-in `claude` (the root conftest.py). The real
check is hand-run, since it uses the real model and the real web.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from pa_core.librarian.lookups import asks_again, judged, question_problems
from pa_core.librarian.research_log import Lookup, Outcome
from pa_core.librarian.worker import ResearchWorker
from pa_home.config import ResearchConfig, load_research_config
from pa_home.research_worker import research_worker

DEPLOY = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Question:
    name: str
    question: str
    expected: tuple[str, ...]
    """Any one of these in the answer, whole and in any case, is a hit."""


QUESTIONS = (
    Question(
        "marathon",
        "On what date is the 2027 Boston Marathon run?",
        ("April 19", "Apr. 19", "Apr 19"),
    ),
    Question(
        "world-cup",
        "In which city will the final of the 2027 FIFA Women's World Cup be played?",
        ("Rio de Janeiro", "Maracanã", "Maracana"),
    ),
    Question(
        "parade",
        "What time does the 2027 Rose Parade in Pasadena start?",
        ("8 a.m.", "8:00", "8am", "8 am"),
    ),
    Question(
        "tax",
        "What is the deadline to file a 2026 US federal individual income tax return?",
        ("April 15", "Apr. 15", "Apr 15"),
    ),
    Question(
        "medicare",
        "When does Medicare's open enrollment period for 2027 coverage end?",
        ("December 7", "Dec. 7", "Dec 7"),
    ),
)
RUNS = 3
HITS_NEEDED = 2


def holds(answer: str, expected: Sequence[str]) -> bool:
    """Whether `answer` holds one of the `expected` words, whole, in any case."""
    return any(
        re.search(rf"(?<!\w){re.escape(word)}(?!\w)", answer, re.IGNORECASE) for word in expected
    )


@dataclass(frozen=True)
class Scored:
    question: Question
    lookups: tuple[Lookup, ...]
    """Every session's record, the re-ask's included: the last is the lookup's outcome."""

    @property
    def outcome(self) -> Lookup:
        return self.lookups[-1]

    @property
    def hit(self) -> bool:
        answer = self.outcome.answer
        return (
            self.outcome.outcome is Outcome.ANSWERED
            and answer is not None
            and holds(answer, self.question.expected)
        )

    @property
    def verdict(self) -> str:
        if self.hit:
            return "hit"
        if self.outcome.outcome is Outcome.ANSWERED:
            return "wrong"
        if self.outcome.outcome is Outcome.NO_ANSWER:
            return "no answer"
        return f"failed: {self.outcome.failure}"

    @property
    def cost(self) -> float:
        return sum(lookup.cost_usd or 0.0 for lookup in self.lookups)


def looked_up(worker: ResearchWorker, question: Question, day: date) -> Scored:
    """`question` looked up as the research step looks one up: asked once more, in a session of
    its own, when the answer is out of form."""
    lookups: list[Lookup] = []
    for number in range(1, 3):
        sent = Lookup(
            id=f"W{number}",
            question=question.question,
            sent_at=datetime.now(UTC),
            outcome=Outcome.SENT,
        )
        reply = worker.ask(question.question, day)
        lookups.append(judged(sent, reply, retrieved=day))
        if not asks_again(reply):
            break
    return Scored(question, tuple(lookups))


@dataclass(frozen=True)
class Check:
    runs: tuple[tuple[Scored, ...], ...]

    def hits(self, question: Question) -> int:
        return sum(s.hit for run in self.runs for s in run if s.question == question)

    @property
    def passed(self) -> bool:
        return all(self.hits(question) >= HITS_NEEDED for question in QUESTIONS)

    @property
    def cost(self) -> float:
        return sum(s.cost for run in self.runs for s in run)

    def table(self) -> str:
        """The results, public: a row for each question with each run's verdict, then each
        lookup's answer, searches, sessions and cost."""
        lines = ["| Question | " + " | ".join(f"Run {n}" for n in range(1, len(self.runs) + 1))]
        lines[0] += " | Hits |"
        lines.append("|---" * (len(self.runs) + 2) + "|")
        for question in QUESTIONS:
            verdicts = [s.verdict for run in self.runs for s in run if s.question == question]
            lines.append(
                f"| {question.name} | " + " | ".join(verdicts) + f" | {self.hits(question)} |"
            )
        lines.append("")
        for number, run in enumerate(self.runs, start=1):
            for s in run:
                searches = [search.query for lookup in s.lookups for search in lookup.searches]
                lines.append(
                    f"run {number} {s.question.name}: {s.verdict}; {len(s.lookups)} sessions, "
                    f"{len(searches)} searches {searches}, ${s.cost:.4f}; "
                    f"answer: {s.outcome.answer!r}"
                )
        verdict = "passed" if self.passed else "failed"
        lines.append(f"\nThe check {verdict}: each question needs {HITS_NEEDED} hits of {RUNS}.")
        lines.append(f"Cost at list price: ${self.cost:.4f}")
        return "\n".join(lines)


def real_web_check(
    config: ResearchConfig, *, runs: int = RUNS, today: Callable[[], date] = date.today
) -> Check:
    """The check: every question looked up in each of `runs` runs, each run a research step's
    worker of its own, started before its first question and stopped after its last."""
    done = []
    for _ in range(runs):
        with research_worker(config) as worker:
            worker.ready()
            done.append(tuple(looked_up(worker, question, today()) for question in QUESTIONS))
    return Check(tuple(done))


# The fast tests, with the stand-in `claude` as the worker.

LINK = {"title": "The organizer's page", "url": "https://organizer.example.org/2027"}


def searched(answer: str, *, sources: Sequence[dict[str, str]] = (LINK,)) -> dict[str, Any]:
    """A session that searched, and answered from what came back."""
    return {
        "searches": [{"query": "the question", "links": [LINK]}],
        "answer": {"found": True, "answer": answer, "sources": list(sources)},
    }


def from_memory(answer: str) -> dict[str, Any]:
    """A session sure of its answer, which didn't search and marked it found (#216)."""
    return {"searches": [], "answer": {"found": True, "answer": answer, "sources": [LINK]}}


NO_ANSWER = {"searches": [{"query": "the question", "links": [LINK]}],
             "answer": {"found": False, "answer": "", "sources": []}}  # fmt: skip
TOO_LONG = searched("The 2027 Boston Marathon is on April 19. " * 10)
MARATHON = QUESTIONS[0]


def scripted(directory: Path, replies: dict[str, Any]) -> ResearchConfig:
    """The stand-in worker beside its script: `replies` by question name."""
    by_text = {
        q.question: replies.get(q.name, searched("Nothing to do with it.")) for q in QUESTIONS
    }
    (directory / "script.json").write_text(json.dumps({"research": by_text}))
    return ResearchConfig(command=(str(directory / "claude"),))


def one(stand_in_claude: Path, reply: Any) -> Scored:
    config = scripted(stand_in_claude.parent, {"marathon": reply})
    with research_worker(config) as worker:
        return looked_up(worker, MARATHON, date(2026, 12, 21))


def test_a_searched_answer_with_an_expected_word_is_a_hit(stand_in_claude: Path):
    scored = one(stand_in_claude, searched("The 2027 Boston Marathon is on Monday, April 19."))

    assert (scored.verdict, len(scored.lookups)) == ("hit", 1)
    assert scored.cost == pytest.approx(0.0126)


def test_an_answer_from_memory_never_scores_however_right(stand_in_claude: Path):
    scored = one(stand_in_claude, from_memory("The 2027 Boston Marathon is on April 19."))

    assert not scored.hit
    assert scored.verdict.startswith("failed: the answer was refused: no search ran")


def test_an_answer_naming_a_source_no_search_returned_never_scores(stand_in_claude: Path):
    elsewhere = {"title": "Somewhere", "url": "https://elsewhere.example.org/"}
    scored = one(stand_in_claude, searched("It is on April 19.", sources=[elsewhere]))

    assert not scored.hit
    assert "isn't among the links its searches returned" in scored.verdict


def test_a_searched_answer_without_an_expected_word_is_wrong(stand_in_claude: Path):
    scored = one(stand_in_claude, searched("The 2027 Boston Marathon is on April 20."))

    assert scored.verdict == "wrong"


def test_an_answer_out_of_form_is_asked_for_once_more_as_the_step_does(stand_in_claude: Path):
    scored = one(stand_in_claude, [TOO_LONG, searched("It is run on Apr. 19, 2027.")])

    assert (scored.verdict, len(scored.lookups)) == ("hit", 2)


def test_an_answer_out_of_form_twice_fails(stand_in_claude: Path):
    scored = one(stand_in_claude, TOO_LONG)

    assert len(scored.lookups) == 2
    assert scored.verdict.startswith("failed: the answer was refused: it is")


def test_no_answer_is_a_miss(stand_in_claude: Path):
    assert one(stand_in_claude, NO_ANSWER).verdict == "no answer"


@pytest.mark.parametrize(
    ("answer", "found"),
    [
        ("The parade starts at 8 a.m. Pacific time.", True),
        ("It starts at 8:00 in the morning.", True),
        ("It starts at 8AM.", True),
        ("It starts at 18:00.", False),
        ("Doors open at 28 a.m.", False),
        ("It ends at 8:005.", False),
    ],
)
def test_an_expected_word_counts_only_whole(answer: str, found: bool):
    assert holds(answer, QUESTIONS[2].expected) is found


def test_the_check_passes_when_every_question_scores_in_2_of_3_runs(stand_in_claude: Path):
    right: dict[str, Any] = {q.name: searched(f"It is {q.expected[0]}.") for q in QUESTIONS}
    # The marathon is missed once, from memory: still 2 of 3.
    right["marathon"] = [right["marathon"], from_memory("April 19."), right["marathon"]]

    check = real_web_check(scripted(stand_in_claude.parent, right))

    assert check.passed
    assert [check.hits(q) for q in QUESTIONS] == [2, 3, 3, 3, 3]
    assert "| marathon | hit | failed: the answer was refused: no search ran" in check.table()


def test_the_check_fails_when_a_question_scores_once(stand_in_claude: Path):
    right: dict[str, Any] = {q.name: searched(f"It is {q.expected[0]}.") for q in QUESTIONS}
    right["medicare"] = [right["medicare"], NO_ANSWER, searched("It ends on December 17.")]

    check = real_web_check(scripted(stand_in_claude.parent, right))

    assert not check.passed
    assert check.hits(QUESTIONS[-1]) == 1
    assert "The check failed" in check.table()


def test_each_run_is_a_worker_of_its_own_telling_each_session_the_question_and_the_day(
    stand_in_claude: Path,
):
    config = scripted(stand_in_claude.parent, {})

    real_web_check(config, runs=2, today=lambda: date(2026, 12, 21))

    sessions = [
        json.loads(line)
        for line in (stand_in_claude.parent / "sessions.jsonl").read_text().splitlines()
    ]
    assert [s["question"] for s in sessions] == [q.question for q in QUESTIONS] * 2
    assert {s["day"] for s in sessions} == {"2026-12-21"}
    assert {s["pa_environment"] == [] for s in sessions} == {True}
    assert len({s["cwd"] for s in sessions}) == 2


def test_every_question_is_in_the_form_the_host_sends():
    for question in QUESTIONS:
        assert question_problems(question.question) == [], question.name


@pytest.mark.skipif(
    os.environ.get("PA_SMOKE_RESEARCH") != "1",
    reason="asks the real web through the research worker's VM, three times; set "
    "PA_SMOKE_RESEARCH=1 to run it on the devbox",
)
def test_smoke_the_worker_answers_public_questions_from_the_web():
    config = load_research_config({"PA_RESEARCH_SANDBOX": str(DEPLOY / "research-sandbox.sh")})

    check = real_web_check(config)

    print("\n" + check.table())
    assert check.passed, check.table()
