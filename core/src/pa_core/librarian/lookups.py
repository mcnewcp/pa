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
"""

from __future__ import annotations

import re
from datetime import date

from pa_core.librarian.wiki import CITATION, LINK, WEB_ADDRESS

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
