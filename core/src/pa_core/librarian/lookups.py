"""Lookups: the public questions the librarian asks the web, and what may leave with one (spec
#184, ADR-0012).

A lookup starts as a question line in a page's `## External facts` section (`wiki.py`). The
question is the one thing that leaves the devbox for the web, so its form is checked by this
module alone: lint holds every question line to it when the line is written, and the research
step holds a question to it again before sending it, by the same function, so a question
written before a rule existed still can't leave.

The form is mechanical. A question is one line of plain words, 200 characters at most, with no
control or format character and no space but the plain one, no web or email address, no run of
7 or more digits, and nothing of the wiki's structure: no link, no citation, no bracket, no
` · `. Names of people, organizations, and places are allowed. What a question means can't be
checked mechanically; the fence on meaning is that it reaches only the model endpoint and the
search behind it, the caps, and the owner's review.

Asking is bounded by two caps (`QuestionCaps`): the questions a run may ask, and the questions
that may wait in the wiki at once. A run is told its room, and the questions it adds past it
are errors its session puts right in the same run (`cap_problems`). A question it rewords in
its place, or moves unchanged, is the same question, and spends none of the room
(`new_questions`).

The research step (`pa_core.librarian.research`) asks the rest of this module:

- **What to send** (`questions_to_send`): each question once, by its exact text, held to the
  form again, asked earliest first, up to the night's cap.
- **The answer's form** (`answer_problems`), what comes back on its way onto a page: one line
  of plain words, 300 characters at most, with no control or format character, no space but
  the plain one, no web or email address, and nothing Markdown or Obsidian gives meaning to,
  and 1 to 3 sources when found. Round brackets are plain words, as in a question; square,
  curly, and angle brackets and the backtick aren't. The worker is held to the same numbers by
  the answer's schema (`ANSWER_SCHEMA`), and the host checks anyway.
- **Whether it was found** (`grounding_problems`), which is the host's to say, never the
  worker's: an answer counts only when a search ran in its session and returned links, and
  every source it names is one of those links, exactly (#216).
- **The lookup's outcome** (`judged`), and **recording** (`recorded_pages`): an answered
  question's lines become its fact line, written from the research log's record alone.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from pa_core.librarian.research_log import Lookup, Outcome, Search, Source
from pa_core.librarian.wiki import (
    CITATION,
    EXTERNAL_FACTS,
    LINK,
    WEB_ADDRESS,
    Question,
    pages,
    parse_question,
)
from pa_core.librarian.worker import WorkerFailure, WorkerReply, WorkerSearch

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

_LINE_BREAKS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")
"""What `str.splitlines` breaks a line at: a text with one is more than one line, which is
said as that."""


def _character_problems(text: str) -> list[str]:
    """What in `text` isn't a plain character, by its code point alone, so that what is said
    holds none of the text: a control or format character other than a line break (a tab, a
    bell, a bidi override, a zero-width space), and any space but the plain one (a no-break
    space would let ` · ` be forged unseen). One problem of each kind, at its first character.
    """
    problems: list[str] = []
    control = next(
        (
            character
            for character in text
            if unicodedata.category(character) in ("Cc", "Cf") and character not in _LINE_BREAKS
        ),
        None,
    )
    if control is not None:
        problems.append(
            f"it holds a control or format character (U+{ord(control):04X}): write plain "
            "words, with plain spaces"
        )
    space = next(
        (
            character
            for character in text
            if character != " "
            and character not in _LINE_BREAKS
            and (character.isspace() or unicodedata.category(character) == "Zs")
            and unicodedata.category(character) not in ("Cc", "Cf")
        ),
        None,
    )
    if space is not None:
        problems.append(
            f"it holds a space other than a plain space (U+{ord(space):04X}): space words "
            "with plain spaces"
        )
    return problems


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
    problems += _character_problems(question)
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


ANSWER_LIMIT = 300
"""The most characters an answer may have: it reads as one line on a page."""
SOURCES_LIMIT = 3
"""The most sources a found answer may name."""

ANSWER_SCHEMA: Mapping[str, Any] = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "answer": {"type": "string", "maxLength": ANSWER_LIMIT},
        "sources": {
            "type": "array",
            "maxItems": SOURCES_LIMIT,
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
                "required": ["title", "url"],
            },
        },
    },
    "required": ["found", "answer", "sources"],
}
"""The answer's shape, as the worker's session is held to it (`--json-schema`), with the
answer's limits as numbers. The session may not keep to them, so the host checks the answer
whatever the session did (`answer_problems`)."""


@dataclass(frozen=True)
class Answer:
    """What the worker said it found, in the answer's shape: whether it found anything, the
    answer, and the sources it rests on."""

    found: bool
    answer: str
    sources: tuple[Source, ...]


def as_answer(reported: object) -> Answer | None:
    """`reported`, what a session gave as its answer, read as an answer; None when it isn't in
    the schema's shape (`ANSWER_SCHEMA`), whose limits `answer_problems` checks."""
    if not isinstance(reported, Mapping) or set(reported) != {"found", "answer", "sources"}:
        return None
    found, answer, sources = reported["found"], reported["answer"], reported["sources"]
    if not isinstance(found, bool) or not isinstance(answer, str) or not isinstance(sources, list):
        return None
    read: list[Source] = []
    for source in sources:
        if not isinstance(source, Mapping) or set(source) != {"title", "url"}:
            return None
        title, url = source["title"], source["url"]
        if not isinstance(title, str) or not isinstance(url, str):
            return None
        read.append(Source(title=title, url=url))
    return Answer(found=found, answer=answer, sources=tuple(read))


_MARKUP = (
    (re.compile(r"[\[\]{}]"), "a bracket: square or curly"),
    (re.compile(r"`"), "a backtick"),
    (re.compile(r"[<>]"), "an angle bracket"),
    (re.compile(r"\|"), "a pipe"),
    (re.compile(r"#"), "a #"),
    (
        re.compile(r"[*_^\\]|~~|==|%%|\$(?!\d)|&(?:#\d+|#x[0-9a-f]+|[a-z]+);", re.IGNORECASE),
        "a character Markdown or Obsidian gives meaning to (an asterisk, underscore, caret, "
        "backslash, doubled tilde, equals sign, or percent sign, an HTML entity, or a dollar "
        "sign before anything but a digit)",
    ),
)
"""What Markdown or Obsidian gives meaning to, which plain words don't need, so that web text
can't forge a citation, a link, a tag, a marker, or markup on a page: each kind with what an
answer is told it holds. Round brackets are plain words, as in a question. A dollar sign before
a digit is a price: no math opens or closes there."""


def answer_problems(answer: Answer) -> list[str]:
    """What keeps `answer` from becoming a fact line, each problem in words that hold none of
    its text, so that the research log and the status may say them; none when it is in form.

    An answer that found nothing carries no answer, and has no form to keep. A found one is
    one line of plain words, `ANSWER_LIMIT` characters at most, beginning with a letter or a
    digit, with no control or format character and no space but the plain one (a no-break
    space around `·` would forge a fact line's tail unseen), no web or email address, and
    nothing Markdown or Obsidian gives meaning to, and names 1 to `SOURCES_LIMIT` sources.
    """
    if not answer.found:
        return []
    text = answer.answer
    problems: list[str] = []
    if not text.strip():
        problems.append("it is empty: a found answer says what was found")
    else:
        if "".join(text.splitlines()) != text:
            problems.append("it is more than one line: an answer is one line of plain words")
        problems += _character_problems(text)
        if len(text) > ANSWER_LIMIT:
            problems.append(
                f"it is {len(text)} characters, more than the {ANSWER_LIMIT} an answer may have"
            )
        if not text[0].isalnum():
            problems.append("it begins with something other than a letter or a digit")
        if WEB_ADDRESS.search(text):
            problems.append("it holds a web or email address: an answer names no website")
        problems += [f"it holds {what}" for pattern, what in _MARKUP if pattern.search(text)]
        if _SEPARATOR in text:
            problems.append("it holds ` · `, which separates a fact line's parts")
    if not answer.sources:
        problems.append("it names no source: a found answer names what it rests on")
    elif len(answer.sources) > SOURCES_LIMIT:
        problems.append(
            f"it names {len(answer.sources)} sources, more than the {SOURCES_LIMIT} an answer "
            "may name"
        )
    return problems


def grounding_problems(
    answer: Answer, searches: Sequence[WorkerSearch], *, billed: int | None
) -> list[str]:
    """What keeps `answer` from counting as what the web said, given the `searches` its
    session made and the searches it was `billed` for (None when it doesn't say); none when
    it counts.

    `found` is the session's word, and a session sure of an answer gives it from memory and
    marks it found (#216). So an answer, found or not, counts only when a search ran in its
    session and returned links, and, when the session reports what it was billed, it was
    billed for one. A found answer's every source is, character for character, one of the
    links those searches returned. Anything else is a failed lookup, never a no answer.
    """
    returned = {link for search in searches if search.ran for link in search.links}
    if not returned:
        return ["no search ran and returned links in its session: an answer rests on a search"]
    if billed is not None and billed < 1:
        return ["its session was billed for no search: an answer rests on a search"]
    if answer.found and any(source.url not in returned for source in answer.sources):
        return ["a source it names isn't among the links its searches returned"]
    return []


QUESTIONS_PER_NIGHT = 5
"""The most questions the research step sends in a night, unless configured otherwise; 0 sends
none, and the deployment sets it."""


@dataclass(frozen=True)
class Sending:
    """Which of the wiki's waiting questions leave tonight, each question once however many
    pages ask it."""

    send: tuple[str, ...]
    """The questions to send, in form, asked earliest first, up to the night's cap."""
    waiting: tuple[str, ...]
    """The questions in form past the cap, which wait for a later night."""
    refused: tuple[str, ...]
    """The questions out of form (`question_problems`), which never leave as they stand."""


def questions_to_send(asked: Sequence[AskedQuestion], cap: int) -> Sending:
    """Which of the `asked` questions (`asked_questions`) leave tonight, at most `cap` of them.

    A question is its exact text: one asked on two pages, or twice on one, is one question,
    asked when its earliest line was. Each is held to the question's form again, by the
    function lint holds the lines to, so a question written before a rule existed still can't
    leave. The questions in form are sent asked earliest first, then by where they stand in
    the wiki (by page, then by line), and those past the cap wait.
    """
    earliest: dict[str, tuple[date, str, int]] = {}
    for line in asked:
        place = (line.question.asked, line.path, line.line)
        text = line.question.question
        earliest[text] = min(earliest.get(text, place), place)
    ordered = sorted(earliest, key=earliest.__getitem__)
    refused = tuple(question for question in ordered if question_problems(question))
    in_form = [question for question in ordered if question not in refused]
    return Sending(
        send=tuple(in_form[: max(cap, 0)]), waiting=tuple(in_form[max(cap, 0) :]), refused=refused
    )


def judged(sent: Lookup, reply: WorkerReply | WorkerFailure, *, retrieved: date) -> Lookup:
    """The record of `sent`, a lookup as it left, given what came back: answered, on
    `retrieved`, when the answer is in form and rests on its session's searches; no answer
    when the worker found nothing after searching; failed otherwise, with why, in words that
    hold none of what came back.

    The worker's `found` is never taken on its word (`grounding_problems`). Every search the
    session made that reached the search provider is kept, with what it was billed and cost.
    """
    if isinstance(reply, WorkerFailure):
        return sent.model_copy(
            update={
                "outcome": Outcome.FAILED,
                "failure": reply.reason,
                "cost_usd": reply.cost_usd,
                "cost_basis": reply.cost_basis,
            }
        )
    record: dict[str, object] = {
        "searches": tuple(
            Search(query=search.query, allowed_domains=search.allowed_domains)
            for search in reply.searches
        ),
        "web_search_requests": reply.web_search_requests,
        "cost_usd": reply.cost_usd,
        "cost_basis": reply.cost_basis,
    }
    answer = as_answer(reply.reported)
    problems = (
        ["it isn't in the answer's shape"]
        if answer is None
        else answer_problems(answer)
        + grounding_problems(answer, reply.searches, billed=reply.web_search_requests)
    )
    if answer is None or problems:
        failure = "the answer was refused: " + "; ".join(problems)
        return sent.model_copy(update={**record, "outcome": Outcome.FAILED, "failure": failure})
    if not answer.found:
        return sent.model_copy(update={**record, "outcome": Outcome.NO_ANSWER})
    return sent.model_copy(
        update={
            **record,
            "outcome": Outcome.ANSWERED,
            "answer": answer.answer,
            "retrieved": retrieved,
            "sources": answer.sources,
        }
    )


def recorded_pages(tree: Path, answered: Sequence[Lookup]) -> dict[str, str]:
    """The pages of the wiki at `tree` the `answered` lookups change, by path, each with its
    new text: every question line whose question a lookup answered is its fact line, written
    from the lookup alone (`Lookup.fact`). Nothing else on a page changes, its `updated` date
    included: that says when the librarian last brought the page in line with its episodes.
    """
    facts = {lookup.question: fact for lookup in answered if (fact := lookup.fact) is not None}
    lines_of: dict[str, dict[int, str]] = {}
    for asked in asked_questions(tree):
        fact = facts.get(asked.question.question)
        if fact is not None:
            lines_of.setdefault(asked.path, {})[asked.line] = fact.line
    edited: dict[str, str] = {}
    for path, replaced in lines_of.items():
        lines = (tree / path).read_text(encoding="utf-8").splitlines(keepends=True)
        for number, line in replaced.items():
            ending = lines[number - 1][len(lines[number - 1].rstrip("\r\n")) :]
            lines[number - 1] = line + ending
        edited[path] = "".join(lines)
    return edited
