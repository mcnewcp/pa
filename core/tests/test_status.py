"""The status file: written whole, read back as written."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pa_core.envelope import Source
from pa_core.status import (
    AssistantLogin,
    DreamingRun,
    Failure,
    NightlyStatus,
    ResearchRun,
    ResearchStatus,
    SourceStatus,
    Status,
    WikiStatus,
    read_status,
    write_status,
)

AT = datetime(2026, 10, 20, 13, 15, tzinfo=UTC)


def test_sources_are_keyed_by_source_and_saved_by_name(tmp_path: Path):
    path = tmp_path / "status.json"
    gmail = SourceStatus(watermark=AT, cadence=timedelta(minutes=15))

    write_status(path, Status(sources={Source.GMAIL: gmail}), at=AT)

    assert list(json.loads(path.read_text())["sources"]) == ["gmail"]
    [key] = read_status(path).sources
    assert key is Source.GMAIL


def test_a_dreaming_record_written_before_left_over_was_kept_still_loads(tmp_path: Path):
    path = tmp_path / "status.json"
    recorded = {
        "at": "2026-10-20T13:15:00Z",
        "succeeded": True,
        "reason": None,
        "cost_usd": 2.5,
        "candidates": 3,
        "outcomes": {"applied": 1, "proposed": 1, "dismissed": 1},
        "held_back": 2,
    }
    path.write_text(json.dumps({"version": 1, "wiki": {"last_dreaming": recorded}}))

    run = read_status(path).wiki.last_dreaming

    assert run is not None
    assert (run.candidates, run.held_back, run.left_over) == (3, 2, None)


def test_the_last_dreaming_run_is_saved_under_the_names_the_assistant_reads(tmp_path: Path):
    path = tmp_path / "status.json"
    run = DreamingRun(
        at=AT,
        succeeded=True,
        cost_usd=2.5,
        candidates=3,
        outcomes={"applied": 1, "proposed": 1, "dismissed": 1},
        held_back=2,
        left_over=4,
    )

    write_status(path, Status(wiki=WikiStatus(last_dreaming=run, open_proposals=4)), at=AT)

    wiki = json.loads(path.read_text())["wiki"]
    assert wiki["open_proposals"] == 4
    assert wiki["last_dreaming"] == {
        "at": "2026-10-20T13:15:00Z",
        "succeeded": True,
        "reason": None,
        "cost_usd": 2.5,
        "candidates": 3,
        "outcomes": {"applied": 1, "proposed": 1, "dismissed": 1},
        "held_back": 2,
        "left_over": 4,
    }
    assert read_status(path).wiki.last_dreaming == run


def test_a_status_written_before_the_research_step_was_recorded_still_loads(tmp_path: Path):
    """As the nightly job and the publish wrote it before lookups existed (#222)."""
    path = tmp_path / "status.json"
    dreamed = {"at": "2026-10-20T08:30:00Z", "succeeded": True, "candidates": 0, "outcomes": {}}
    wiki = {
        "current_through": "2026-10-20T08:00:00Z",
        "last_run": {"at": "2026-10-20T08:00:00Z", "succeeded": True, "cost_usd": 0.88},
        "last_dreaming": dreamed,
        "open_proposals": 2,
    }
    written = {
        "version": 1,
        "updated_at": "2026-10-20T09:00:00Z",
        "wiki": wiki,
        "view": {"last_published": "2026-10-20T08:45:00Z"},
        "backup": {"last_success": "2026-10-20T09:00:00Z"},
        "nightly": {"running_since": None},
    }
    path.write_text(json.dumps(written))

    status = read_status(path)

    assert status.wiki.open_proposals == 2
    assert status.wiki.questions_waiting is None
    assert status.research == ResearchStatus()
    assert status.research.last_run is None and status.research.last_failure is None


def test_the_last_research_step_is_saved_under_the_names_the_assistant_reads(tmp_path: Path):
    path = tmp_path / "status.json"
    run = ResearchRun(
        at=AT,
        succeeded=True,
        questions_per_night=5,
        sent=3,
        sessions=4,
        answered=1,
        no_answer=1,
        failed=1,
        waiting=2,
        refused=0,
        from_log=1,
        facts=2,
        cost_usd=0.0504,
    )
    failure = Failure(at=AT - timedelta(days=1), reason="the research worker's sandbox failed")
    status = Status(
        wiki=WikiStatus(questions_waiting=3),
        research=ResearchStatus(last_run=run, last_failure=failure),
    )

    write_status(path, status, at=AT)

    written = json.loads(path.read_text())
    assert written["wiki"]["questions_waiting"] == 3
    assert written["research"] == {
        "last_run": {
            "at": "2026-10-20T13:15:00Z",
            "succeeded": True,
            "reason": None,
            "questions_per_night": 5,
            "sent": 3,
            "sessions": 4,
            "answered": 1,
            "no_answer": 1,
            "failed": 1,
            "waiting": 2,
            "refused": 0,
            "from_log": 1,
            "facts": 2,
            "cost_usd": 0.0504,
        },
        "last_failure": {
            "at": "2026-10-19T13:15:00Z",
            "reason": "the research worker's sandbox failed",
        },
    }
    assert read_status(path).research == status.research


def test_a_status_written_before_dreaming_was_recorded_still_loads(tmp_path: Path):
    path = tmp_path / "status.json"
    last_run = {"at": "2026-10-20T08:00:00Z", "succeeded": True, "cost_usd": 0.88, "warnings": 8}
    wiki = {"current_through": "2026-10-20T08:00:00Z", "last_run": last_run}
    path.write_text(json.dumps({"version": 1, "wiki": wiki}))

    status = read_status(path)

    assert status.wiki.last_run is not None and status.wiki.last_run.warnings == 8
    assert status.wiki.last_dreaming is None and status.wiki.open_proposals is None


NOW = datetime(2026, 10, 20, 13, 15, tzinfo=UTC)
CADENCE = timedelta(minutes=15)


def a_status(behind: timedelta | None, *, nightly_since: datetime | None = None) -> Status:
    """Gmail's watermark `behind` now (None: never collected), and the nightly job, if it's
    running, started at `nightly_since`."""
    watermark = None if behind is None else NOW - behind
    gmail = SourceStatus(watermark=watermark, cadence=CADENCE)
    return Status(sources={Source.GMAIL: gmail}, nightly=NightlyStatus(running_since=nightly_since))


def test_a_source_is_stale_once_its_watermark_is_more_than_two_cadences_behind():
    assert not a_status(timedelta(minutes=29)).stale(Source.GMAIL, now=NOW)
    assert not a_status(timedelta(minutes=30)).stale(Source.GMAIL, now=NOW)
    assert a_status(timedelta(minutes=31)).stale(Source.GMAIL, now=NOW)


def test_a_source_never_collected_is_stale():
    assert a_status(None).stale(Source.GMAIL, now=NOW)


def test_no_source_is_stale_while_the_nightly_job_runs():
    running = a_status(timedelta(hours=2), nightly_since=NOW - timedelta(hours=1))

    assert not running.stale(Source.GMAIL, now=NOW)


def test_a_night_whose_three_sessions_each_run_to_their_hours_timeout_holds_staleness_off():
    # The librarian run's two sessions and the dreaming run's one, then the backup.
    long_night = a_status(timedelta(hours=4), nightly_since=NOW - timedelta(hours=3, minutes=30))

    assert not long_night.stale(Source.GMAIL, now=NOW)


def test_a_night_whose_research_step_runs_every_session_to_its_timeout_holds_staleness_off():
    """At the defaults the step sends 5 questions, each asked at most twice, in sessions of at
    most 5 minutes (#222): 50 minutes, after three sessions that each ran their hour."""
    research = 2 * 5 * timedelta(minutes=5)
    since = NOW - (3 * timedelta(hours=1) + research + timedelta(minutes=30))
    long_night = a_status(timedelta(hours=5), nightly_since=since)

    assert not long_night.stale(Source.GMAIL, now=NOW)


def test_a_nightly_job_running_longer_than_five_hours_no_longer_holds_staleness_off():
    stuck = a_status(timedelta(hours=6), nightly_since=NOW - timedelta(hours=5, minutes=1))

    assert stuck.stale(Source.GMAIL, now=NOW)


def a_login(ends_in: timedelta | None) -> Status:
    """The assistant's login checked now, ending `ends_in` from now (None: logged out)."""
    ends = None if ends_in is None else NOW + ends_in
    return Status(assistant_login=AssistantLogin(checked_at=NOW, expires_at=ends))


def test_the_assistants_login_is_ending_within_a_week_of_its_end():
    assert not a_login(timedelta(days=7, minutes=1)).login_ending(now=NOW)
    assert a_login(timedelta(days=7)).login_ending(now=NOW)
    assert a_login(timedelta(days=-1)).login_ending(now=NOW)


def test_a_logged_out_assistant_is_ending_and_one_never_checked_isnt():
    assert a_login(None).login_ending(now=NOW)
    assert not Status().login_ending(now=NOW)


def free_text(node: dict[str, Any], definitions: dict[str, Any], path: str = "") -> list[str]:
    """Where a status file can hold text that is no time and no duration, by the file's
    schema: the path of each string value, and of each object whose names the schema doesn't
    fix (`<path>.*`)."""
    if "$ref" in node:
        node = definitions[node["$ref"].rpartition("/")[2]]
    found = [
        place for option in node.get("anyOf", []) for place in free_text(option, definitions, path)
    ]
    timed = node.get("format") in ("date-time", "duration")
    if node.get("type") == "string" and "enum" not in node and not timed:
        found.append(path)
    for name, value in node.get("properties", {}).items():
        found += free_text(value, definitions, f"{path}.{name}" if path else name)
    values = node.get("additionalProperties")
    if isinstance(values, dict):
        names = node.get("propertyNames")
        if names is None or free_text(names, definitions):
            found.append(f"{path}.*")
        found += free_text(values, definitions, f"{path}.*")
    return found


def test_the_status_holds_counts_and_times_and_no_text_but_why_something_failed():
    """A development session and the assistant both read the status, so it never holds
    content (#183, story 100): a value is a count, a cost, a flag, a time or a duration. Its
    one kind of text is a failure's reason, written without content, and the one name it
    doesn't fix is a dreaming outcome's."""
    schema = Status.model_json_schema()

    text = free_text(schema, schema["$defs"])

    assert {place for place in text if not place.endswith(".reason")} == {
        "wiki.last_dreaming.outcomes.*"
    }
    # What the action items add (the view, the page's counts, the check-offs) is no exception.
    assert [place for place in text if place.startswith(("view.", "check_offs."))] == [
        "view.last_failure.reason"
    ]
