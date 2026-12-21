"""The research log's store: one record per lookup under the data root, written whole, and
never changed once it has its outcome (#219).

Through the store's entry points alone: what is written reads back. Everything here is
fictional.
"""

from __future__ import annotations

import stat
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from pa_core.librarian.research_log import Lookup, Outcome, ResearchLogError, Search, Source
from pa_home.config import DataRoot
from pa_home.research_log import FilesystemResearchLog

SENT_AT = datetime(2027, 3, 28, 8, 5, tzinfo=UTC)
QUESTION = "What kind of business is Summit Roofing in Franklin, Tennessee?"


def answered(log: FilesystemResearchLog, question: str = QUESTION) -> Lookup:
    """An answered lookup of `question`, with the log's next id."""
    return Lookup(
        id=log.next_id(),
        question=question,
        sent_at=SENT_AT,
        outcome=Outcome.ANSWERED,
        answer="Summit Roofing is a residential roofing contractor based in Franklin, Tennessee.",
        retrieved=date(2027, 3, 28),
        sources=(Source(title="Summit Roofing | About", url="https://summit.example.com/about"),),
        searches=(
            Search(query="Summit Roofing Franklin Tennessee"),
            Search(query="Summit Roofing about", allowed_domains=("summit.example.com",)),
        ),
        web_search_requests=2,
        cost_usd=0.0172,
        cost_basis="list",
    )


@pytest.fixture
def log(tmp_path: Path) -> FilesystemResearchLog:
    return FilesystemResearchLog(DataRoot(tmp_path / "pa-data").research_log)


def test_a_record_written_to_the_log_reads_back_whole(log: FilesystemResearchLog):
    record = answered(log)

    log.write(record)

    assert log.records() == (record,)
    assert FilesystemResearchLog(log.root).records() == (record,)


def test_an_empty_log_has_no_records_and_starts_at_w1(log: FilesystemResearchLog):
    assert log.records() == ()
    assert log.next_id() == "W1"


def test_a_second_answer_gets_the_next_id(log: FilesystemResearchLog):
    first = answered(log)
    log.write(first)
    second = answered(log, "When does the Harvest 10K in Asheville start on 2027-04-17?")

    log.write(second)

    assert (first.id, second.id) == ("W1", "W2")
    assert log.records() == (first, second)


def test_ids_count_past_nine_in_order(log: FilesystemResearchLog):
    for _ in range(11):
        log.write(answered(log))

    assert [record.id for record in log.records()] == [f"W{n}" for n in range(1, 12)]


def test_an_answered_record_cant_be_changed(log: FilesystemResearchLog):
    record = answered(log)
    log.write(record)
    reworded = record.model_copy(update={"answer": "Summit Roofing is a bakery."})

    with pytest.raises(ResearchLogError, match="W1 has its outcome"):
        log.write(reworded)

    assert log.records() == (record,)


def test_a_sent_record_gets_its_outcome_once(log: FilesystemResearchLog):
    sent = Lookup(id=log.next_id(), question=QUESTION, sent_at=SENT_AT, outcome=Outcome.SENT)
    log.write(sent)
    no_answer = sent.model_copy(update={"outcome": Outcome.NO_ANSWER})

    log.write(no_answer)

    assert log.records() == (no_answer,)
    with pytest.raises(ResearchLogError):
        log.write(no_answer.model_copy(update={"outcome": Outcome.FAILED}))


def test_a_sent_record_keeps_the_question_it_was_sent_with(log: FilesystemResearchLog):
    sent = Lookup(id=log.next_id(), question=QUESTION, sent_at=SENT_AT, outcome=Outcome.SENT)
    log.write(sent)

    with pytest.raises(ResearchLogError, match="question"):
        log.write(answered(log).model_copy(update={"id": "W1", "question": "Another question?"}))


def test_a_new_record_takes_the_next_id_and_no_other(log: FilesystemResearchLog):
    log.write(answered(log))

    with pytest.raises(ResearchLogError, match="W2"):
        log.write(answered(log).model_copy(update={"id": "W5"}))

    assert [record.id for record in log.records()] == ["W1"]


def test_an_id_is_never_given_again_once_its_record_is_gone(log: FilesystemResearchLog):
    # A fact line may still cite W2: given again, it would name another retrieval.
    log.write(answered(log))
    log.write(answered(log))
    (log.root / "W2.json").unlink()

    assert log.next_id() == "W3"
    with pytest.raises(ResearchLogError, match="W3"):
        log.write(answered(log).model_copy(update={"id": "W2"}))
    log.write(answered(log))
    assert [record.id for record in log.records()] == ["W1", "W3"]


@pytest.mark.parametrize(
    "fields",
    [
        {"outcome": Outcome.ANSWERED},
        {"outcome": Outcome.ANSWERED, "answer": "Summit Roofing is a roofer."},
        {"outcome": Outcome.NO_ANSWER, "answer": "Summit Roofing is a roofer."},
        {"outcome": Outcome.SENT, "retrieved": date(2027, 3, 28)},
    ],
    ids=["answered with no answer", "answered with no day", "an answer that isn't one", "a day"],
)
def test_a_record_holds_an_answer_and_its_day_exactly_when_it_is_answered(fields: dict):
    with pytest.raises(ValueError):
        Lookup(id="W1", question=QUESTION, sent_at=SENT_AT, **fields)


def test_a_record_is_kept_as_a_file_of_its_own(log: FilesystemResearchLog):
    log.write(answered(log))
    log.write(answered(log))

    assert sorted(path.name for path in log.root.iterdir()) == ["W1.json", "W2.json", "last-id"]


def test_the_log_is_the_owners_alone(log: FilesystemResearchLog):
    # It is real content, as the data root's other private directories are.
    log.write(answered(log))

    assert stat.S_IMODE(log.root.stat().st_mode) == 0o700
    assert stat.S_IMODE((log.root / "W1.json").stat().st_mode) == 0o600
    assert stat.S_IMODE((log.root / "last-id").stat().st_mode) == 0o600


def test_a_damaged_record_fails_the_read(log: FilesystemResearchLog):
    log.write(answered(log))
    (log.root / "W1.json").write_text("{")

    with pytest.raises(ResearchLogError, match=r"W1\.json"):
        log.records()


def test_a_damaged_last_id_fails_the_next_id(log: FilesystemResearchLog):
    log.write(answered(log))
    (log.root / "last-id").write_text("seven\n")

    with pytest.raises(ResearchLogError, match="last-id"):
        log.next_id()
