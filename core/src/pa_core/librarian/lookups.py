"""Lookups: the public questions the librarian asks the web, and what may leave with one (spec
#184, ADR-0012).

A lookup starts as a question line in a page's `## External facts` section (`wiki.py`). The
question is the one thing that leaves the devbox for the web, so its form is checked by this
module alone: lint holds every question line to it when the line is written, and the research
step holds a question to it again before sending it, by the same function, so a question
written before a rule existed still can't leave.

The form is mechanical. A question is one line of plain words, 200 characters at most, with no
web or email address, no run of 7 or more digits, and nothing of the wiki's structure: no link,
no citation, no bracket, no ` · `. Names of people, organizations, and places are allowed.
What a question means can't be checked mechanically; the fence on meaning is that it reaches
only the model endpoint and the search behind it, the caps, and the owner's review.

Asking is bounded by two caps (`QuestionCaps`): the questions a run may ask, and the questions
that may wait in the wiki at once. A run is told its room, and the questions it adds past it
are errors its session puts right in the same run (`cap_problems`). A question it rewords in
its place, or moves unchanged, is the same question, and spends none of the room
(`new_questions`).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pa_core.librarian.wiki import (
    CITATION,
    EXTERNAL_FACTS,
    LINK,
    WEB_ADDRESS,
    Question,
    pages,
    parse_question,
)

QUESTION_LIMIT = 200
"""The most characters a question may have: a question can't carry a paragraph out."""
DIGIT_LIMIT = 7
"""The fewest digits in a row a question is refused for, counted through spaces and
punctuation: a phone, account, or card number, however it is spaced."""

_DIGITS = re.compile(r"\d(?:[\W_]*\d)*")
"""A run of digits, through anything that is neither a letter nor a digit: `615) 555-0134` is
one run of 10. A letter ends a run."""
_ISO_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
_BRACKETS = re.compile(r"[\[\]{}<>`]")
"""What the wiki and Markdown give meaning to, and plain words don't need: square, curly, and
angle brackets, and the backtick. Round brackets are plain words."""
_SEPARATOR = " · "


def question_problems(question: str) -> list[str]:
    """What keeps `question`, a lookup's bare question, from leaving the devbox: each problem
    in words a session can act on, and none when it is in form.

    `question` is the question alone, as a question line holds it inside its
    `[needs lookup: …]`, never the line.

    Dates are set aside before digits are counted: a real calendar day written `YYYY-MM-DD`
    is a date, and counts as a word, so the digits on either side of it are two runs. Write
    dates that way in a question; a date written another way is digits like any other.
    """
    if not question.strip():
        return ["it is empty: write the question, or remove its line"]
    problems: list[str] = []
    if "".join(question.splitlines()) != question:
        problems.append("it is more than one line: a question is one line of plain words")
    if len(question) > QUESTION_LIMIT:
        problems.append(
            f"it is {len(question)} characters, more than the {QUESTION_LIMIT} a question may "
            "have: ask it in fewer words"
        )
    for address in WEB_ADDRESS.finditer(question):
        problems.append(
            f"it holds a web or email address ({address[0]}): a question never holds an "
            "address; ask by the name of what it is about"
        )
    plain = question
    for link in LINK.finditer(question):
        problems.append(
            f"it holds a wiki link ({link[0]}): a question names what it is about in plain "
            "words, as a stranger would"
        )
    plain = LINK.sub(" ", plain)
    for cited in CITATION.finditer(question):
        problems.append(
            f"it holds a citation ({cited[0]}): its line cites the episodes, after the question"
        )
    plain = CITATION.sub(" ", plain)
    if bracket := _BRACKETS.search(plain):
        problems.append(
            f"it holds a bracket ({bracket[0]}): a question is plain words; write it without "
            "square, curly, or angle brackets or backticks"
        )
    if _SEPARATOR in question:
        problems.append("it holds ` · `, which separates a question line's parts: reword it")
    for run in _DIGITS.finditer(_ISO_DATE.sub(_as_word, question)):
        digits = sum(character.isdigit() for character in run[0])
        if digits >= DIGIT_LIMIT:
            problems.append(
                f"it holds {digits} digits in a row ({run[0]}): a question never holds a "
                "phone, account, or card number; write a date as YYYY-MM-DD, and put words "
                f"between other numbers, so that no {DIGIT_LIMIT} digits run together"
            )
    return problems


def _as_word(match: re.Match[str]) -> str:
    """A real day's ISO date as a word, which ends a run of digits; anything else as it is."""
    try:
        date.fromisoformat(match[0])
    except ValueError:
        return match[0]
    return "date"


@dataclass(frozen=True)
class QuestionCaps:
    """How much the librarian may ask the web, so that a first night doesn't put a question on
    every page and the wiki never holds more waiting questions than the owner can review."""

    new: int = 5
    """The most questions one run may ask."""
    waiting: int = 15
    """The most questions that may wait in the wiki at once: a run asks none past it."""

    def room(self, waiting_now: int) -> int:
        """How many questions a run may ask when `waiting_now` are waiting already."""
        return max(0, min(self.new, self.waiting - waiting_now))


QUESTION_CAPS = QuestionCaps()
"""The caps on asking, unless configured otherwise: 5 new in a run, and 15 waiting."""


@dataclass(frozen=True)
class AskedQuestion:
    """A question line where it stands in the wiki."""

    path: str
    """The page's path, relative to the wiki."""
    line: int
    """Its line on the page, counting from 1."""
    question: Question


def asked_questions(tree: Path) -> list[AskedQuestion]:
    """Every well-formed question line in the wiki at `tree`, each a question waiting to be
    sent, by page and then by line. A malformed one is lint's error, and counts once it is
    put right."""
    asked: list[AskedQuestion] = []
    for page in pages(tree):
        section = page.section(EXTERNAL_FACTS)
        for number, line in section.lines if section else ():
            if (question := parse_question(line)) is not None:
                asked.append(AskedQuestion(page.path, number, question))
    return asked


def new_questions(
    as_found: Sequence[AskedQuestion], left: Sequence[AskedQuestion]
) -> list[AskedQuestion]:
    """The questions in `left`, the wiki's as a session left them, that it asked: those that
    weren't among `as_found`, the wiki's as the session found it.

    A question is the same one when its line keeps its question and its asked date, on its
    page or moved to another (a merge carries a page's lines to the page it keeps). It is the
    same one, reworded, when it keeps its place and its asked date: it stands on its page where
    a question asked the same day stood, which is gone from there. Any other question line is
    new, a reworded one given another asked date or moved to another page included.
    """

    remaining = list(as_found)

    def unpaired(
        left: Sequence[AskedQuestion], same: Callable[[AskedQuestion, AskedQuestion], bool]
    ) -> list[AskedQuestion]:
        """The questions of `left` that no question still left of `as_found` is the `same`
        as; each one that is pairs with it, and with nothing else."""
        rest: list[AskedQuestion] = []
        for asked in left:
            was = next((was for was in remaining if same(was, asked)), None)
            if was is None:
                rest.append(asked)
            else:
                remaining.remove(was)
        return rest

    # The same line on its page, then moved, then a question reworded in its place.
    left = unpaired(left, lambda was, now: _line(was) == _line(now) and was.path == now.path)
    left = unpaired(left, lambda was, now: _line(was) == _line(now))
    return unpaired(
        left, lambda was, now: was.path == now.path and was.question.asked == now.question.asked
    )


def _line(asked: AskedQuestion) -> tuple[str, date]:
    """What a question line is the same one by, wherever it stands: its question and its asked
    date."""
    return asked.question.question, asked.question.asked


def cap_problems(
    as_found: Sequence[AskedQuestion], left: Sequence[AskedQuestion], caps: QuestionCaps
) -> list[tuple[AskedQuestion, str]]:
    """What a session asked past its room, from the wiki's questions as it found them
    (`as_found`) to those it left (`left`): the cap that sets the room, with the first new
    question past it, where the problem is reported; none within the room.

    The room is `caps.room` of the questions waiting as the session found them, as its prompt
    said. Removing a question makes no room in the same run. A session that asks nothing new
    passes whatever is waiting: rewording and removing are always allowed, so a cap lowered
    below what is waiting fails no run that adds nothing.
    """
    asked = new_questions(as_found, left)
    room = caps.room(len(as_found))
    if len(asked) <= room:
        return []
    where = ", ".join(f"{a.path}:{a.line}" for a in asked)
    keep = (
        f"keep the {room} the pages need most and remove the others' lines"
        if room
        else "remove their lines"
    )
    if room == caps.new:
        problem = (
            f"this run asks {len(asked)} new questions, more than the {caps.new} a run may ask "
            f"(the cap on new questions): {keep}; the new ones are at {where}"
        )
    else:
        problem = (
            f"{len(as_found) + len(asked)} questions would be waiting, more than the "
            f"{caps.waiting} that may wait at once (the cap on waiting questions): "
            f"{len(as_found)} were waiting already, so ask at most {room} new ones, and a "
            f"question removed makes no room until the next run: {keep}; the new ones are at "
            f"{where}"
        )
    return [(asked[room], problem)]
