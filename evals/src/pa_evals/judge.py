"""The judge interface: how the harness scores one answer.

The judge decides correctness against the expected answer and which cited episodes are relevant
to the answer. Evidence recall and whether a cited episode exists are worked out by the harness,
not the judge. Anything a judge raises is recorded as a failed result for that question.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pydantic import BaseModel, Field

from pa_core.envelope import Envelope
from pa_core.errors import PaError
from pa_core.model_client import ModelClient
from pa_evals.script import Script


class JudgeError(PaError):
    """The judge could not score an answer."""


class Verdict(BaseModel):
    """The judge's decision on one answer.

    The fields are in the order the judge fills them in: a model writes a structured answer in
    its schema's order, so `reasoning` comes ahead of the `correct` it leads to (#155).
    """

    reasoning: str = Field(
        description="The answer compared with the expected answer fact by fact, ending with "
        "what that comparison concludes."
    )
    correct: bool = Field(
        description="Whether the answer is correct against the expected answer, as the "
        "reasoning concludes."
    )
    relevant_citations: list[str] = Field(
        description="The ids of the cited episodes that support the claims they are cited for."
    )


@dataclass(frozen=True)
class JudgeRequest:
    question_id: str
    question: str
    expected_answer: str
    as_of: datetime
    answer: str
    cited_episodes: tuple[Envelope, ...]
    """The cited episodes that exist in L0, in citation order. Unknown ids are left out."""


class Judge(Protocol):
    def judge(self, request: JudgeRequest) -> Verdict: ...


class ModelJudge:
    """A judge that asks a model, through the model client, to score the answer with a rubric."""

    def __init__(self, client: ModelClient) -> None:
        self._client = client

    def judge(self, request: JudgeRequest) -> Verdict:
        return self._client.generate(judge_prompt(request), Verdict)


_RUBRIC = """\
You are grading an answer from a personal assistant. Its owner asked the question below at the
as-of time, which the assistant treats as "now". Grade it against the expected answer.

Write `reasoning` first. In it, compare the answer with the expected answer fact by fact: for
each fact of the expected answer, say whether the answer states it, misses it, or gets it wrong.
End it with what that comparison concludes. Keep it brief: a clause per fact is enough.

Then set `correct` to what your reasoning concludes. Rubric for `correct`:
- true when the answer states the facts of the expected answer, in any wording. Extra detail is
  fine unless it contradicts the expected answer.
- false when it misses a key fact of the expected answer, gets one wrong, or answers a different
  question.
- When the question asks for a set of things (what someone needs from the owner, what is owed,
  what is still open), each item the expected answer lists is one of them, unless the expected
  answer says of that item that it is not: that it is optional, say, or only offered. An answer
  that gives such an item and says it is not one gets that item wrong, however fully it
  describes it: under a heading or in a remark that the item is optional, is not really a
  request, is not owed, or is only worth knowing. Putting the items in another order or in
  groups, or saying which are the most pressing, takes nothing from them.
- An answer that says there is nothing of the kind (nothing needed, nothing owed, nothing
  outstanding) where the expected answer lists items is false, even when it goes on to give
  every one of them and what to do about each: its own answer to the question is wrong.
- When the expected answer says the information is not known, the answer is correct only if it
  says it does not know (or cannot find it) instead of inventing an answer.

For `relevant_citations`, check each citation separately from `correct`. The answer cites an
episode as [ep:<id>] next to the claim it backs. List the id when the episode's content supports
the claim it is cited for, even when that claim goes beyond the expected answer or the question:
extra detail that is accurately cited is still a relevant citation. Leave the id out when the
episode does not support the claim it is cited for, or has nothing to do with the answer."""


RUBRIC_SETTING = "judge rubric"
"""The setting of a run's setup that holds the version of the rubric that judged it. A run
judged before versions were recorded, or by a scripted judge, has none."""


def rubric_version() -> str:
    """Which rubric `ModelJudge` grades by: a hash of the rubric and of the verdict it asks
    for, whose descriptions and order steer the judge too. Nobody has to remember to bump it,
    and scores judged under two versions differ on the answers a changed rule covers."""
    asked = _RUBRIC + json.dumps(Verdict.model_json_schema())
    return hashlib.sha256(asked.encode()).hexdigest()[:12]


def judge_prompt(request: JudgeRequest) -> str:
    """The prompt `ModelJudge` sends for `request`."""
    if request.cited_episodes:
        episodes = "\n\n".join(_render_episode(e) for e in request.cited_episodes)
    else:
        episodes = "(The answer cites no episodes that exist.)"
    return (
        f"{_RUBRIC}\n\n"
        f"As-of time: {request.as_of.isoformat()}\n\n"
        f"Question:\n{request.question}\n\n"
        f"Expected answer:\n{request.expected_answer}\n\n"
        f"Answer to grade:\n{request.answer}\n\n"
        f"Cited episodes:\n\n{episodes}"
    )


def _render_episode(envelope: Envelope) -> str:
    when = envelope.occurred_at.start.isoformat()
    if envelope.occurred_at.end is not None:
        when += f" to {envelope.occurred_at.end.isoformat()}"
    lines = [
        f"--- Episode {envelope.episode_id} ({envelope.source}, {envelope.kind})",
        f"When: {when}",
    ]
    if envelope.calendar_name:
        lines.append(f"Calendar: {envelope.calendar_name}")
    for participant in envelope.participants:
        name = f"{participant.name} " if participant.name else ""
        lines.append(f"{participant.role.capitalize()}: {name}<{participant.identifier}>")
    if envelope.subject:
        lines.append(f"Subject: {envelope.subject}")
    lines += ["", envelope.body]
    return "\n".join(lines)


class ScriptedJudge:
    """A fake judge that returns a scripted verdict per question id.

    A question id may have a list of verdicts instead, one per run, played in order.

    Every request it receives is recorded in `requests`.
    """

    def __init__(self, verdicts: Mapping[str, Verdict | list[Verdict]]) -> None:
        self._verdicts = Script(verdicts)
        self.requests: list[JudgeRequest] = []

    def judge(self, request: JudgeRequest) -> Verdict:
        self.requests.append(request)
        verdict = self._verdicts.next(request.question_id)
        if verdict is None:
            raise JudgeError(f"no scripted verdict for question {request.question_id}")
        return verdict
