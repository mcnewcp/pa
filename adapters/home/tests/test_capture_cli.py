"""`pa capture` and `pa status` over a temporary data root and vault, configured as the owner
would configure them."""

import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pa_core.envelope import Source
from pa_core.status import (
    AssistantLogin,
    DreamingRun,
    LibrarianRun,
    NightlyStatus,
    SourceStatus,
    Status,
    WikiStatus,
    read_status,
    write_status,
)
from pa_home.cli import main
from pa_home.config import DataRoot
from pa_home.git_wiki import GitWikiRepository
from pa_home.lock import data_root_lock

# Distinctive text that must never reach the output, the logs, or the status file.
SALT = "Quillon Vasquez-Ferro booked the Bellwether loft"


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "pa-data"
    monkeypatch.setenv("PA_DATA_DIR", str(root))
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_TIME_ZONE", "America/Chicago")
    return root


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "vault"
    (path / "Journal" / "Daily").mkdir(parents=True)
    monkeypatch.setenv("PA_VAULT_DIR", str(path))
    monkeypatch.setenv("PA_VAULT_DAILY_NOTES", "Journal/Daily")
    return path


def write_note(vault: Path, day: str, text: str) -> None:
    (vault / "Journal" / "Daily" / f"{day}.md").write_text(text)


def episodes(data_root: Path) -> list[Path]:
    return sorted((data_root / "l0" / "episodes").rglob("*.json"))


def test_pa_capture_lands_finished_notes_and_reports_counts_without_content(
    data_root: Path,
    vault: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.DEBUG)
    write_note(vault, "2020-01-01", f"## Plans\n{SALT}.\n")
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")

    assert main(["capture"]) == 0

    output = capsys.readouterr()
    assert len(episodes(data_root)) == 2
    assert "obsidian: collected 2" in output.out
    assert "ingested 2, unchanged 0, quarantined 0" in output.out
    assert SALT not in output.out + output.err + caplog.text


def test_pa_status_prints_watermarks_cadences_and_failures_without_content(
    data_root: Path,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("PA_OBSIDIAN_CADENCE_MINUTES", "60")
    write_note(vault, "2020-01-01", f"## Plans\n{SALT}.\n")
    main(["capture"])
    # The next collection fails: the daily-notes folder has gone.
    (vault / "Journal" / "Daily").rename(vault / "Journal" / "Old")
    assert main(["capture"]) == 1
    capsys.readouterr()

    assert main(["status"]) == 0

    output = capsys.readouterr()
    [line] = [line for line in output.out.splitlines() if line.startswith("obsidian:")]
    assert re.search(r"watermark \d{4}-\d{2}-\d{2} \d{2}:\d{2}", line)
    assert "every 60 min" in line
    assert "last failure" in line
    assert "the vault copy's daily-notes folder doesn't exist" in line
    assert "quarantined 0" in line
    status_file = DataRoot(data_root).status.read_text()
    for text in (output.out, output.err, caplog.text, status_file):
        assert SALT not in text


def test_pa_status_before_any_cycle_says_so(data_root: Path, capsys: pytest.CaptureFixture[str]):
    assert main(["status"]) == 0

    assert capsys.readouterr().out == "status: nothing recorded yet\n"


def test_pa_capture_skips_while_another_run_holds_the_lock(
    data_root: Path, vault: Path, capsys: pytest.CaptureFixture[str]
):
    write_note(vault, "2020-01-01", "## Errands\nPicked up the bikes.\n")

    with data_root_lock(DataRoot(data_root)):
        assert main(["capture"]) == 0

    assert capsys.readouterr().out == "capture: skipped: another job holds the data root's lock\n"
    assert episodes(data_root) == []


def test_pa_capture_without_a_vault_configured_still_ingests(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    assert main(["capture"]) == 0

    assert "ingested 0, unchanged 0, quarantined 0" in capsys.readouterr().out


def test_a_vault_without_its_daily_notes_folder_configured_is_refused(
    data_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setenv("PA_VAULT_DIR", str(tmp_path / "vault"))

    assert main(["capture"]) == 1

    assert "PA_VAULT_DAILY_NOTES" in capsys.readouterr().err


def write_a_status(data_root: Path, behind: timedelta, *, nightly_for: timedelta | None) -> None:
    """Obsidian's watermark `behind` now, every 15 minutes, and the nightly job running for
    `nightly_for`, if given."""
    now = datetime.now(UTC)
    obsidian = SourceStatus(watermark=now - behind, cadence=timedelta(minutes=15))
    nightly = NightlyStatus(running_since=None if nightly_for is None else now - nightly_for)
    status = Status(sources={Source.OBSIDIAN: obsidian}, nightly=nightly)
    write_status(DataRoot(data_root).status, status, at=now)


def obsidian_line(capsys: pytest.CaptureFixture[str]) -> str:
    assert main(["status"]) == 0
    [line] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("obsidian")]
    return line


@pytest.mark.parametrize(
    ("behind", "nightly_for", "stale"),
    [
        (timedelta(minutes=25), None, False),
        (timedelta(minutes=35), None, True),
        (timedelta(hours=2), timedelta(hours=1), False),
        (timedelta(hours=4), timedelta(hours=3, minutes=30), False),
        (timedelta(hours=4), timedelta(hours=4, minutes=45), False),
        (timedelta(hours=7), timedelta(hours=6), True),
    ],
)
def test_pa_status_marks_a_source_stale_past_twice_its_cadence_unless_the_nightly_job_runs(
    data_root: Path,
    capsys: pytest.CaptureFixture[str],
    behind: timedelta,
    nightly_for: timedelta | None,
    stale: bool,
):
    write_a_status(data_root, behind, nightly_for=nightly_for)

    assert ("(stale)" in obsidian_line(capsys)) is stale


def test_pa_status_says_when_the_nightly_job_started(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    write_a_status(data_root, timedelta(minutes=5), nightly_for=timedelta(minutes=40))

    assert main(["status"]) == 0

    assert re.search(
        r"^nightly: running since \d{4}-\d{2}-\d{2} \d{2}:\d{2}", capsys.readouterr().out, re.M
    )


def login_line(
    data_root: Path, capsys: pytest.CaptureFixture[str], ends_in: timedelta | None
) -> str:
    """`pa status`'s line for the assistant's login, checked an hour ago and ending `ends_in`
    from now (None: logged out)."""
    now = datetime.now(UTC)
    ends = None if ends_in is None else now + ends_in
    login = AssistantLogin(checked_at=now - timedelta(hours=1), expires_at=ends)
    write_status(DataRoot(data_root).status, Status(assistant_login=login), at=now)
    assert main(["status"]) == 0
    [line] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("assistant")]
    return line


def test_pa_status_says_when_the_assistants_login_ends(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    line = login_line(data_root, capsys, timedelta(days=29))

    assert re.fullmatch(
        r"assistant login: ends \d{4}-\d{2}-\d{2} \d{2}:\d{2} \S+ "
        r"\(checked \d{4}-\d{2}-\d{2} \d{2}:\d{2} \S+\)",
        line,
    )


@pytest.mark.parametrize(
    ("ends_in", "said"),
    [(timedelta(days=6), "assistant login: ends "), (None, "assistant login: logged out ")],
)
def test_pa_status_says_to_log_the_assistant_in_again_within_a_week_of_its_end(
    data_root: Path, capsys: pytest.CaptureFixture[str], ends_in: timedelta | None, said: str
):
    line = login_line(data_root, capsys, ends_in)

    assert line.startswith(said)
    assert line.endswith("; log in again (deploy/home/README.md, Remote Control)")


def test_pa_status_before_the_login_is_checked_says_so(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    write_a_status(data_root, timedelta(minutes=5), nightly_for=None)

    assert main(["status"]) == 0

    assert "assistant login: not checked yet" in capsys.readouterr().out.splitlines()


def wiki_lines(
    data_root: Path, capsys: pytest.CaptureFixture[str], wiki: WikiStatus
) -> dict[str, str]:
    """`pa status`'s lines about dreaming and the proposals, by what each is about, for a
    status whose wiki part is `wiki`."""
    write_status(DataRoot(data_root).status, Status(wiki=wiki), at=datetime.now(UTC))
    assert main(["status"]) == 0
    lines = (line.partition(": ") for line in capsys.readouterr().out.splitlines())
    return {name: said for name, _, said in lines if name in ("dreaming", "proposals")}


WHEN = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} \S+"
"""A time as `pa status` prints it."""


def test_pa_status_shows_the_last_dreaming_run_and_the_open_proposals_in_counts(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    run = DreamingRun(
        at=datetime.now(UTC) - timedelta(days=2),
        succeeded=True,
        cost_usd=2.134,
        candidates=5,
        outcomes={"applied": 2, "proposed": 1, "dismissed": 2},
        held_back=3,
    )

    lines = wiki_lines(data_root, capsys, WikiStatus(last_dreaming=run, open_proposals=4))

    assert re.fullmatch(
        rf"last run {WHEN} succeeded, cost \$2\.13, judged 5 candidates "
        r"\(2 applied, 1 proposed, 2 dismissed\), 3 held back",
        lines["dreaming"],
    )
    assert lines["proposals"] == "4 open"


def test_pa_status_shows_a_dreaming_run_that_had_nothing_to_judge(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    run = DreamingRun(
        at=datetime.now(UTC) - timedelta(hours=5),
        succeeded=True,
        cost_usd=0,
        candidates=0,
        outcomes={"applied": 0, "proposed": 0, "dismissed": 0},
        held_back=2,
    )

    lines = wiki_lines(data_root, capsys, WikiStatus(last_dreaming=run, open_proposals=0))

    assert re.fullmatch(
        rf"last run {WHEN} succeeded, nothing to judge, 2 held back", lines["dreaming"]
    )
    assert lines["proposals"] == "0 open"


def test_pa_status_shows_why_a_dreaming_run_failed(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    reason = "the run failed in its dreaming session and was discarded"
    run = DreamingRun(
        at=datetime.now(UTC) - timedelta(hours=5), succeeded=False, reason=reason, cost_usd=0.5
    )

    lines = wiki_lines(data_root, capsys, WikiStatus(last_dreaming=run, open_proposals=1))

    assert re.fullmatch(rf"last run {WHEN} failed \({reason}\), cost \$0\.50", lines["dreaming"])


def test_pa_status_before_any_dreaming_run_says_so(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    lines = wiki_lines(data_root, capsys, WikiStatus())

    assert lines == {"dreaming": "last run never", "proposals": "not counted yet"}


def a_page(kind: str, *loops: str) -> str:
    """A wiki page of `kind` whose open loops are `loops`."""
    fields = f"type: {kind}\naliases: []\nstatus: active\nsummary: A page.\nupdated: 2020-01-02"
    return "\n".join([f"---\n{fields}\n---", "# A page", "", "## Open loops", *loops, ""])


def test_pa_status_shows_every_count_of_the_action_items_and_nothing_of_an_item(
    data_root: Path,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
):
    """Open by group, overdue, unsure, check-offs waiting for the librarian and unplaced, when
    the view was last published, and the check-offs' watermark (#183, stories 99 and 100)."""
    caplog.set_level(logging.DEBUG)
    root = DataRoot(data_root)
    (vault / "Wiki").mkdir()
    monkeypatch.setenv("PA_VAULT_VIEW", "Wiki")
    in_a_month = (datetime.now(UTC) + timedelta(days=30)).date().isoformat()
    wiki = {
        "index.md": "# Index\n",
        # Dates no clock is near: long overdue, an estimate long passed, and far ahead.
        "orgs/summit-roofing.md": a_page(
            "organization",
            "- [ ] me → [[summit-roofing]]: pay the Bellwether loft deposit · promised 2020-01-02 "
            "· due 2020-01-10 [ep:gmail_0001]",
            "- [ ] me → [[summit-roofing]]: clear the gutters · promised 2020-01-02 "
            "· due ~2020-01-20 [ep:gmail_0002]",
            f"- [ ] [[summit-roofing]] → me: the permit · promised 2020-01-02 · due {in_a_month} "
            "[ep:gmail_0003]",
            "- [ ] [[summit-roofing]] → me: the warranty papers · promised 2020-01-02 "
            "· due 2999-01-01 [ep:gmail_0004]",
            "- [ ] [[summit-roofing]] → me: a call back · asked 2020-01-02 [ep:gmail_0005]",
        ),
        # An own task is an item like any other, counted with the rest.
        "own-tasks.md": "# Own tasks\n\n"
        "- [ ] me → me: schedule my next eye exam · promised 2020-01-02 [ep:obsidian_0006]\n",
    }
    repository = GitWikiRepository.open(root.wiki, root.wiki_git)
    for name, text in wiki.items():
        (root.wiki / name).parent.mkdir(parents=True, exist_ok=True)
        (root.wiki / name).write_text(text)
    repository.commit("a run")
    assert main(["capture"]) == 0
    # On a device the owner ticks the deposit, notes it, and types a line of their own.
    page = vault / "Wiki" / "action-items.md"
    lines = page.read_text().splitlines()
    [deposit] = [number for number, line in enumerate(lines) if "Bellwether" in line]
    lines[deposit] = "- [x]" + lines[deposit].removeprefix("- [ ]")
    lines[deposit + 1 : deposit + 1] = ["    - paid by check at the Quillon office"]
    page.write_text("".join(f"{line}\n" for line in [*lines, "- [ ] Buy stamps"]))
    assert main(["capture"]) == 0
    # The night's librarian run could place one check-off on no loop, recorded here as
    # `pa librarian run` records it (`test_librarian_check_offs.py`).
    status = read_status(root.status)
    run = LibrarianRun(at=datetime.now(UTC), succeeded=True, cost_usd=1.5, check_offs_unplaced=1)
    recorded = status.model_copy(update={"wiki": WikiStatus(last_run=run)})
    write_status(root.status, recorded, at=datetime.now(UTC))
    capsys.readouterr()

    assert main(["status"]) == 0

    output = capsys.readouterr()
    shown = dict(line.split(": ", 1) for line in output.out.splitlines())
    assert shown["action items"] == "near term 2 (1 overdue), mid term 1, long term 1, unsure 2"
    assert shown["due dates"] == "given 3, estimated 1, neither 2"
    assert re.fullmatch(rf"watermark {WHEN}, expected every 15 min; .*", shown["action_items"])
    assert shown["action_items"].endswith(
        "; check-offs waiting for the librarian 1; lines ignored 1"
    )
    assert shown["wiki"].endswith(" succeeded, cost $1.50, 1 check-offs unplaced")
    assert re.fullmatch(rf"last published {WHEN}; last failure none", shown["view"])
    # Counts and times only: nothing of an item, a note, a page's name, or an episode's id.
    status_file = root.status.read_text()
    for text in (output.out, output.err, caplog.text, status_file):
        for content in ("Bellwether", "Quillon", "stamps", "summit", "eye exam", "gmail_000"):
            assert content not in text, content
