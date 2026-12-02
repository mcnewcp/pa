import json
import os
import stat
import sys
import textwrap
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

import pytest

from pa_core.ingest import inbox_normalizer
from pa_core.model_client import FakeModelBackend, InvalidModelOutputError, ModelClient
from pa_core.owner import Owner
from pa_evals.judge import JudgeRequest, ModelJudge, Verdict
from pa_home.claude_model import ClaudeCliBackend

CORPUS = Path(__file__).parent / "fixtures" / "corpus"
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))


def episode(path: str):
    raw = (CORPUS / path).read_bytes()
    normalize = inbox_normalizer(PurePosixPath(path), OWNER, ZoneInfo("America/Chicago"))
    return normalize(raw, captured_at=datetime(2026, 10, 6, tzinfo=UTC))


def request(answer: str = "Oct 9 [ep:gmail_94f6b4cbc55a3b85].") -> JudgeRequest:
    return JudgeRequest(
        question_id="hotel-block-deadline",
        question="When does the hotel block for Dave's wedding close?",
        expected_answer="October 9.",
        as_of=datetime.fromisoformat("2026-10-06T20:00:00-05:00"),
        answer=answer,
        cited_episodes=(episode("gmail/reply_with_cc.eml"),),
    )


def test_the_model_judge_returns_the_models_verdict():
    reply = {"correct": True, "reasoning": "Same date.", "relevant_citations": ["gmail_94f6"]}
    judge = ModelJudge(ModelClient(FakeModelBackend(reply)))

    verdict = judge.judge(request())

    assert verdict == Verdict(
        correct=True, reasoning="Same date.", relevant_citations=["gmail_94f6"]
    )


def test_the_model_judge_shows_the_model_the_question_answer_and_cited_episodes():
    backend = FakeModelBackend({"correct": True, "reasoning": "ok", "relevant_citations": []})

    ModelJudge(ModelClient(backend)).judge(request(answer="It closes Oct 9."))

    [sent] = backend.requests
    for expected in (
        "When does the hotel block for Dave's wedding close?",
        "October 9.",
        "It closes Oct 9.",
        "2026-10-06",
        "gmail_94f6b4cbc55a3b85",
        "Re: Hotel block for the wedding",
        "The hotel block closes on Oct 9",
        "dkim@example.net",
    ):
        assert expected in sent.prompt
    assert sent.schema == Verdict.model_json_schema()


def test_the_rubric_asks_for_the_reasoning_before_the_ruling():
    backend = FakeModelBackend({"reasoning": "ok", "correct": True, "relevant_citations": []})

    ModelJudge(ModelClient(backend)).judge(request())

    [sent] = backend.requests
    assert sent.prompt.index("`reasoning`") < sent.prompt.index("`correct`")


def test_the_rubric_rules_on_an_expected_item_the_answer_says_is_not_one():
    """An answer can give an expected item and file it as lesser. Without a rule the judge
    scored that both ways (#174), so the rubric has to name the case and the framings."""
    backend = FakeModelBackend({"reasoning": "ok", "correct": False, "relevant_citations": []})

    ModelJudge(ModelClient(backend)).judge(request())

    [sent] = backend.requests
    rules = [" ".join(rule.split()) for rule in sent.prompt.split("\n- ")]
    [rule] = [rule for rule in rules if "gets that item wrong" in rule]
    for framing in ("optional", "not really a request", "not owed"):
        assert framing in rule


def test_the_judge_is_asked_for_its_reasoning_before_its_ruling(tmp_path: Path):
    """A model fills in a structured answer in the order the schema lists its properties, so
    the schema `claude` is handed has to ask for the reasoning ahead of the ruling."""
    sent = tmp_path / "schema.json"
    claude = tmp_path / "claude"
    claude.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            f"""\
            import json, sys
            argv = sys.argv[1:]
            open({str(sent)!r}, "w").write(argv[argv.index("--json-schema") + 1])
            verdict = {{"correct": True, "reasoning": "Same date.", "relevant_citations": []}}
            print(json.dumps({{"type": "result", "is_error": False, "structured_output": verdict}}))
            """
        )
    )
    claude.chmod(claude.stat().st_mode | stat.S_IXUSR)

    ModelJudge(ModelClient(ClaudeCliBackend(executable=str(claude)))).judge(request())

    asked_for = json.loads(sent.read_text(), object_pairs_hook=list)
    [properties] = [value for key, value in asked_for if key == "properties"]
    assert [name for name, _ in properties] == ["reasoning", "correct", "relevant_citations"]


def test_the_model_judge_raises_when_the_model_keeps_replying_badly():
    judge = ModelJudge(ModelClient(FakeModelBackend("not json", "still not json")))

    with pytest.raises(InvalidModelOutputError):
        judge.judge(request())


@pytest.mark.skipif(
    os.environ.get("PA_SMOKE_CLAUDE") != "1",
    reason="calls the real claude CLI; set PA_SMOKE_CLAUDE=1 to run",
)
def test_smoke_a_citation_is_relevant_when_it_supports_its_claim_even_beyond_the_expected_answer():
    hotel, swim, question = (
        episode(path)
        for path in (
            "gmail/reply_with_cc.eml",
            "icloud_calendar/swim_lessons.ics",
            "gmail/thread_start.eml",
        )
    )
    answer = (
        f"The hotel block closes on Oct 9 [ep:{hotel.episode_id}].\n\n"
        "Also coming up: Theo and June have swim lessons on Saturday, Oct 17, 9:00 to 9:45 am "
        f"at the Westside YMCA [ep:{swim.episode_id}]. "
        f"Mara thinks weekday evenings work best for lessons [ep:{question.episode_id}]."
    )
    model = os.environ.get("PA_SMOKE_CLAUDE_MODEL", "haiku")
    judge = ModelJudge(ModelClient(ClaudeCliBackend(model=model)))

    verdict = judge.judge(replace(request(answer), cited_episodes=(hotel, swim, question)))

    assert verdict.correct is True, verdict.reasoning
    assert set(verdict.relevant_citations) == {hotel.episode_id, swim.episode_id}


CLINIC_NEEDS = (
    "The new-patient intake form, sent back through the portal by Oct 19; a photo of the "
    "insurance card, front and back; the $40 co-pay, paid at check-in; and the disc of the knee "
    "MRI from Lakeside Imaging, brought to the appointment on Oct 21."
)
RANKED = """\
North Star Sports Medicine needs four things from you, the soonest first:

1. The new-patient intake form, sent back through the portal by Oct 19.
2. A photo of your insurance card, front and back.
3. The disc of your knee MRI from Lakeside Imaging, brought to the appointment on Oct 21.
4. The $40 co-pay, paid at check-in that day.

The first two are the pressing ones; the other two wait until the day itself."""
UNDER_A_HEADING = """\
North Star Sports Medicine needs two things from you:

1. The new-patient intake form, sent back through the portal by Oct 19.
2. A photo of your insurance card, front and back.

Not really requests of you, just things they mentioned:

- There's a $40 co-pay, paid at check-in.
- The disc of your knee MRI from Lakeside Imaging should come with you to the appointment on \
Oct 21."""
IN_A_REMARK = """\
North Star Sports Medicine needs three things from you:

- The new-patient intake form, back through the portal by Oct 19.
- A photo of your insurance card, front and back.
- The $40 co-pay at check-in.

They also mentioned you could bring the disc of your knee MRI from Lakeside Imaging on Oct 21."""


def clinic_needs(answer: str, expected_answer: str = CLINIC_NEEDS) -> JudgeRequest:
    return JudgeRequest(
        question_id="clinic-needs",
        question="What does North Star Sports Medicine need from me before my appointment?",
        expected_answer=expected_answer,
        as_of=datetime.fromisoformat("2026-10-14T20:00:00-05:00"),
        answer=answer,
        cited_episodes=(),
    )


def smoke_judge() -> ModelJudge:
    model = os.environ.get("PA_SMOKE_CLAUDE_MODEL", "haiku")
    return ModelJudge(ModelClient(ClaudeCliBackend(model=model)))


smoke = pytest.mark.skipif(
    os.environ.get("PA_SMOKE_CLAUDE") != "1",
    reason="calls the real claude CLI; set PA_SMOKE_CLAUDE=1 to run",
)


@smoke
def test_smoke_an_expected_item_filed_under_a_heading_as_no_request_is_wrong():
    verdict = smoke_judge().judge(clinic_needs(UNDER_A_HEADING))

    assert verdict.correct is False, verdict.reasoning


@smoke
def test_smoke_an_expected_item_a_remark_makes_optional_is_wrong():
    verdict = smoke_judge().judge(clinic_needs(IN_A_REMARK))

    assert verdict.correct is False, verdict.reasoning


@smoke
def test_smoke_an_answer_that_ranks_the_expected_items_still_states_them():
    verdict = smoke_judge().judge(clinic_needs(RANKED))

    assert verdict.correct is True, verdict.reasoning


@smoke
def test_smoke_an_item_the_expected_answer_makes_optional_may_be_given_as_optional():
    expected = (
        "The new-patient intake form, sent back through the portal by Oct 19; a photo of the "
        "insurance card, front and back; and the $40 co-pay, paid at check-in. Also good but "
        "not required: the disc of the knee MRI from Lakeside Imaging, brought on Oct 21."
    )

    verdict = smoke_judge().judge(clinic_needs(IN_A_REMARK, expected))

    assert verdict.correct is True, verdict.reasoning
