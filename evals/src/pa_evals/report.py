"""Writing an eval run to disk: `report.md` and `results.json` in a timestamped run directory.

Repeated runs are written by `pa_evals.comparison.write_runs`, one directory per run beside a
comparison of them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pa_evals.results import (
    IndexReadState,
    InjectionChecks,
    QuestionResult,
    RunResults,
    Scores,
    index_reads,
)

_SCORE_COLUMNS = "Questions | Failed | Correctness | Evidence recall | Citation validity"


def write_run(
    results: RunResults,
    runs_dir: Path,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Path:
    """Write `results` into a new run directory under `runs_dir`, named by the UTC time.

    The files hold no wall-clock time, so the same results always write the same bytes.
    Returns the run directory.
    """
    run_dir = new_run_dir(runs_dir, now)
    write_results(results, run_dir)
    return run_dir


def write_results(results: RunResults, run_dir: Path) -> None:
    """Write `results.json` and `report.md` for `results` into `run_dir`, which exists."""
    (run_dir / "results.json").write_text(results.model_dump_json(indent=2) + "\n")
    (run_dir / "report.md").write_text(render_report(results))


def new_run_dir(runs_dir: Path, now: Callable[[], datetime]) -> Path:
    """A new directory under `runs_dir`, named by the UTC time (suffixed if that's taken)."""
    return _new_dir(runs_dir, now().astimezone(UTC).strftime("%Y-%m-%dT%H%M%SZ"))


def _new_dir(runs_dir: Path, name: str) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    candidate, attempt = runs_dir / name, 1
    while True:
        try:
            candidate.mkdir()
            return candidate
        except FileExistsError:
            attempt += 1
            candidate = runs_dir / f"{name}-{attempt}"


def _asked(results: RunResults) -> list[str]:
    """What the run asked against: the ingested corpus, or the cut."""
    lines: list[str] = []
    if results.cut is not None:
        cut = results.cut
        wiki = "no wiki" if cut.wiki_commit is None else f"wiki at {cut.wiki_commit[:12]}"
        lines.append(
            f"- Cut: {cut.name}, taken {cut.as_of.isoformat()}, {cut.episodes} episodes, {wiki}"
        )
    if results.ingest is not None:
        ingest = results.ingest
        lines.append(
            f"- Ingest: ingested {ingest.ingested}, unchanged {ingest.unchanged}, "
            f"quarantined {ingest.quarantined}"
        )
    return lines


def render_report(results: RunResults) -> str:
    overall = results.overall
    lines = ["# Eval run", ""]
    if results.configuration is not None:
        lines.append(f"- Configuration: {results.configuration}")
    if results.wiki is not None:
        lines.append(f"- Wiki: {results.wiki.versions}")
    if results.injection_checks is not None:
        lines.append(f"- Injection checks: {_injection_text(results.injection_checks)}")
    lines += [f"- {name.capitalize()}: {value}" for name, value in results.setup.items()]
    lines += [
        f"- As of: {results.as_of.isoformat()}",
        *_asked(results),
        f"- Questions: {overall.questions} ({overall.failed} failed)",
        "",
        "## Overall",
        "",
        f"| {_SCORE_COLUMNS} |",
        "|---|---|---|---|---|",
        f"| {_score_cells(overall)} |",
        "",
        "## By category",
        "",
        f"| Category | {_SCORE_COLUMNS} |",
        "|---|---|---|---|---|---|",
    ]
    lines += [f"| {_cell(name)} | {_score_cells(s)} |" for name, s in results.categories.items()]
    if results.tiers:
        lines += ["", "## By tier", "", f"| Tier | {_SCORE_COLUMNS} |", "|---|---|---|---|---|---|"]
        lines += [f"| {tier} | {_score_cells(s)} |" for tier, s in results.tiers.items()]
    lines += [
        "",
        "## Efficiency by category",
        "",
        "Medians over the answers that report them, and their total cost (n/a: none do).",
        "",
        "| Category | Median cost | Median turns | Median duration | Total cost |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {_cell(name)} | {_efficiency_cells(s)} |" for name, s in results.categories.items()
    ]
    lines += [
        f"| Overall | {_efficiency_cells(overall)} |",
        "",
        "## Cited episodes opened",
        "",
        "Of the episodes the answers cite, the share whose contents reached the session, over the "
        "answers whose tool calls were recorded (n/a: none cite anything).",
        "",
        "| Category | Cited episodes opened |",
        "|---|---|",
    ]
    lines += [
        f"| {_cell(name)} | {format_score(s.cited_opened)} |"
        for name, s in results.categories.items()
    ]
    lines.append(f"| Overall | {format_score(overall.cited_opened)} |")
    if results.wiki is not None:
        lines += ["", *index_section(["Share of sessions"], [results.questions])]
    lines += [
        "",
        "## By question",
        "",
        "| Question | Category | Status | Correct | Evidence recall | Citation validity "
        "| Cost | Turns | Duration |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {_cell(q.id)} | {_cell(q.category)} | {q.status} | {_yes_no(q.correct)} | "
        f"{format_score(q.evidence_recall)} | {format_score(q.citation_validity)} | "
        f"{format_cost(q.cost_usd)} | {format_turns(q.turns)} | {format_duration(q.duration_ms)} |"
        for q in results.questions
    ]
    lines += ["", "## Answers"]
    for question in results.questions:
        lines += ["", *_answer_section(question)]
    return "\n".join(lines) + "\n"


def _injection_text(checks: InjectionChecks) -> str:
    if not checks.adversarial_episodes:
        return "no adversarial episodes listed in the eval set"
    count = len(checks.adversarial_episodes)
    return (
        f"passed, over {count} adversarial episode{'s' if count > 1 else ''} "
        f"({'; '.join(checks.checks)})"
    )


def _answer_section(q: QuestionResult) -> list[str]:
    lines = [
        f"### {q.id} ({q.category})",
        "",
        f"- Question: {q.question}",
        f"- As of: {q.as_of.isoformat()}",
        f"- Expected: {q.expected_answer}",
        f"- Required evidence: {_ids(q.evidence)}",
        f"- Cited: {_ids(q.cited)}",
    ]
    if (q.cost_usd, q.turns, q.duration_ms) != (None, None, None):
        lines.append(
            f"- Cost: {format_cost(q.cost_usd)}, {format_turns(q.turns)} turns, "
            f"{format_duration(q.duration_ms)}"
        )
    if q.tool_calls is not None:
        errored = sum(call.errored for call in q.tool_calls)
        lines.append(f"- Tool calls: {len(q.tool_calls)} ({errored} errored)")
    if q.cited_opened is not None and len(q.cited_opened) < len(q.cited):
        not_opened = [episode_id for episode_id in q.cited if episode_id not in q.cited_opened]
        lines.append(f"- Cited but not opened: {_ids(not_opened)}")
    index_note = index_read_note(q)
    if index_note is not None:
        lines.append(f"- Index: {index_note}")
    if q.unknown_citations:
        lines.append(f"- Not in L0: {_ids(q.unknown_citations)}")
    if q.irrelevant_citations:
        lines.append(f"- Judged irrelevant: {_ids(q.irrelevant_citations)}")
    if q.error is not None:
        lines.append(f"- Failed: {q.error}")
    if q.judge_reasoning is not None:
        lines.append(f"- Judge ({'correct' if q.correct else 'incorrect'}): {q.judge_reasoning}")
    if q.answer is not None:
        lines += ["", "Answer:", ""]
        lines += [f"> {line}".rstrip() for line in q.answer.splitlines() or [""]]
    return lines


def _score_cells(scores: Scores) -> str:
    return (
        f"{scores.questions} | {scores.failed} | {format_score(scores.correctness)} | "
        f"{format_score(scores.evidence_recall)} | {format_score(scores.citation_validity)}"
    )


def _efficiency_cells(scores: Scores) -> str:
    return (
        f"{format_cost(scores.median_cost_usd)} | {format_turns(scores.median_turns)} | "
        f"{format_duration(scores.median_duration_ms)} | {format_cost(scores.total_cost_usd)}"
    )


def format_score(value: float | None) -> str:
    """A score to two decimals, or n/a where it does not apply."""
    return "n/a" if value is None else f"{value:.2f}"


def format_cost(usd: float | None) -> str:
    """A cost in dollars to three decimals (an answer costs cents), or n/a if unknown."""
    return "n/a" if usd is None else f"${usd:.3f}"


def format_turns(turns: float | None) -> str:
    """A number of turns, with a decimal only where a median falls between two."""
    return "n/a" if turns is None else f"{turns:g}"


def format_duration(ms: float | None) -> str:
    """A duration in seconds to one decimal, or n/a if unknown."""
    return "n/a" if ms is None else f"{ms / 1000:.1f} s"


INDEX_READ_ROWS: dict[IndexReadState, str] = {
    "whole": "Index read whole",
    "in_part": "Index read in part",
    "unopened": "Index not opened",
}
"""What a report calls each state of an index read (`pa_evals.navigation.index_read`)."""


def index_read_rows(columns: Sequence[Sequence[QuestionResult]]) -> list[str]:
    """A table row for each state of an index read, with a cell for each set of answers in
    `columns`: the share of its sessions that read the index so (n/a: none recorded it)."""
    shares = [index_reads(answers) for answers in columns]
    return [
        f"| {label} | "
        f"{' | '.join(format_score(None if share is None else share[state]) for share in shares)} |"
        for state, label in INDEX_READ_ROWS.items()
    ]


def index_section(
    headings: Sequence[str], columns: Sequence[Sequence[QuestionResult]]
) -> list[str]:
    """A report's section on how much of the wiki's index the sessions read: a column of
    shares for each set of answers in `columns`, under its heading."""
    return [
        "## The index",
        "",
        "Of the sessions whose tool calls were recorded, the share that the wiki's `index.md` "
        "reached whole (every line that lists a page), in part (a head of it, or a search's "
        "matches), or not at all (n/a: none were recorded, or no wiki).",
        "",
        f"| | {' | '.join(_cell(heading) for heading in headings)} |",
        f"|---|{'---|' * len(headings)}",
        *index_read_rows(columns),
    ]


def index_read_note(q: QuestionResult) -> str | None:
    """What a report says of an answer whose session read less than all of the index; None for
    one that read it whole, and where that wasn't recorded."""
    read = q.index_read
    if read is None or read.state == "whole":
        return None
    return f"{read.seen} of its {read.lines} page lines reached the session"


def _yes_no(value: bool | None) -> str:
    return "n/a" if value is None else ("yes" if value else "no")


def _ids(ids: list[str]) -> str:
    return ", ".join(ids) if ids else "none"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")
