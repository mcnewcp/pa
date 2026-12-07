"""Rendering the agent project: a filled-in copy of `agent/` for one instance.

The source project is shared by both instances and names none of them; a rendered copy carries
the owner and the instance paths in CLAUDE.md and .claude/settings.json, and nothing else
differs.
"""

import json
import re
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from pa_core.librarian.dreaming import OUTCOMES
from pa_core.owner import Owner
from pa_core.status import NIGHTLY_BOUND, DreamingRun, WikiStatus
from pa_home.agent_project import (
    AGENT_PROJECT,
    SECTIONS,
    AgentProjectError,
    render_agent_project,
)
from pa_home.cli import main
from pa_home.librarian_project import WIKI_SCHEMA

OWNER = Owner(
    name="Argus McNevans",
    email_addresses=("argus@example.com", "Argus.McNevans@example.org"),
    other_names=("Gus",),
)
SETTINGS = Path(".claude") / "settings.json"


@pytest.fixture
def instance(tmp_path: Path) -> dict[str, Path]:
    return {
        "target": tmp_path / "rendered",
        "l0": tmp_path / "data" / "l0",
        "scratch": tmp_path / "scratch",
    }


def _render(
    instance: dict[str, Path],
    owner: Owner = OWNER,
    *,
    wiki: Path | None = None,
    status: Path | None = None,
) -> Path:
    render_agent_project(
        instance["target"],
        owner=owner,
        l0=instance["l0"],
        scratch=instance["scratch"],
        wiki=wiki,
        status=status,
    )
    return instance["target"]


def _files(root: Path) -> list[Path]:
    return sorted(p.relative_to(root) for p in root.rglob("*") if p.is_file())


def test_the_rendered_claude_md_names_the_owner_and_where_l0_and_scratch_are(instance):
    claude_md = (_render(instance) / "CLAUDE.md").read_text()

    for value in (
        "Argus McNevans",
        "Gus",
        "`argus@example.com`, `argus.mcnevans@example.org`",
        str(instance["l0"]),
        str(instance["scratch"]),
    ):
        assert value in claude_md
    assert "${" not in claude_md, "a placeholder was left unfilled"


def test_the_rendered_settings_hold_the_instance_paths(instance):
    target = _render(instance)
    settings = json.loads((target / SETTINGS).read_text())

    l0, scratch = str(instance["l0"]), str(instance["scratch"])
    assert settings["permissions"]["additionalDirectories"] == [l0, scratch]
    assert "${" not in (target / SETTINGS).read_text()


def test_the_rendered_project_holds_the_capture_hooks_script_but_its_settings_run_no_hook(
    instance,
):
    """The hook moved into the VM's managed settings, the only hooks that run there (#92); it
    runs the rendered project's copy of the script."""
    target = _render(instance)
    settings = json.loads((target / SETTINGS).read_text())

    assert "hooks" not in settings
    assert (target / ".claude" / "hooks" / "capture_exchange.py").is_file()


def test_a_rendered_project_differs_from_the_source_only_where_instance_values_go(instance):
    """Without a wiki, too: the project the assistant ran in before the wiki."""
    target = _render(instance)

    source_files = [path for path in _files(AGENT_PROJECT) if path.as_posix() not in SECTIONS]
    assert _files(target) == source_files
    for path in source_files:
        source_lines = (AGENT_PROJECT / path).read_text().splitlines()
        rendered_lines = (target / path).read_text().splitlines()
        assert len(rendered_lines) == len(source_lines), path
        for source, rendered in zip(source_lines, rendered_lines, strict=True):
            if source != rendered:
                assert "${" in source, f"{path}: {source!r} changed with no placeholder"
                assert "${" not in rendered, f"{path}: {rendered!r} left a placeholder"


@pytest.mark.parametrize("with_wiki", [False, True])
def test_asked_what_someone_needs_from_the_owner_the_answer_covers_every_request_still_ahead(
    tmp_path: Path, instance, with_wiki: bool
):
    """Things to send in or bring count beside forms, fees and replies (#170)."""
    wiki = tmp_path / "data" / "wiki" if with_wiki else None
    claude_md = " ".join((_render(instance, wiki=wiki) / "CLAUDE.md").read_text().split())
    answering = claude_md.split("## How to answer")[1].split("## ")[0]

    for value in (
        "what a person or an organization needs from the owner",
        "every request of theirs that is still ahead of now",
        "things to send in or bring as well as forms, fees and replies",
        "the soonest dated one first",
    ):
        assert value in answering, value


def test_with_a_wiki_the_rendered_claude_md_says_how_to_navigate_with_it(tmp_path: Path, instance):
    wiki = tmp_path / "data" / "wiki"

    text = (_render(instance, wiki=wiki) / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    assert f"`{wiki}`" in claude_md
    # Start from the index and the pages, widen with aliases and addresses, answer from episodes.
    for value in ("`index.md`", "aliases", "addresses", "open the episodes"):
        assert value in claude_md, value
    # Cite episodes only; the wiki is untrusted, possibly wrong, and never exhaustive.
    for value in ("never a page", "untrusted mail", "wrong", "never exhaustive"):
        assert value in claude_md, value
    # A correction is restated in one sentence and takes effect after the next librarian run.
    for value in ("one sentence", "next librarian run"):
        assert value in claude_md, value
    # It points to the schema shared with the librarian.
    assert "`wiki-schema.md`" in claude_md
    assert "${" not in text, "a placeholder was left unfilled"


def test_with_a_wiki_the_rendered_claude_md_says_to_read_the_index_whole(tmp_path: Path, instance):
    """A session that read only the head of the index missed a page listed below it (#173)."""
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    for value in (
        "Read `index.md` whole, to its last line",
        "the page a question needs can be on any line",
    ):
        assert value in claude_md, value


def test_with_a_wiki_the_rendered_claude_md_says_how_to_ask_and_answer_the_proposals(
    tmp_path: Path, instance
):
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    # Asked what the PA needs from the owner, it gives the open proposals.
    for value in (
        "`proposals.md`",
        "asks what you need from them",
        "give every open proposal",
    ):
        assert value in claude_md, value
    # It mentions an open proposal when it bears on what was asked, so on every question it
    # reads the open ones, which the index says are there.
    assert "When it says proposals are open, read `proposals.md` too" in claude_md
    assert "When an open proposal bears on what the owner asked" in claude_md
    # It restates the owner's answer in one sentence that names the proposal, and says when the
    # wiki will show it, so the captured exchange stands on its own.
    for value in (
        "restate the answer in one sentence that names the proposal",
        '"Noted on P12: JR and Jordan Reyes are the same person."',
        "the wiki will show it after the next librarian run",
        "stand on its own",
    ):
        assert value in claude_md, value
    # It still cites only episodes: a proposal is a question, never evidence.
    for value in ("never a page, a day log or a proposal", "Never cite a proposal"):
        assert value in claude_md, value


def test_with_a_wiki_the_rendered_claude_md_says_where_the_open_and_the_answered_proposals_are(
    tmp_path: Path, instance
):
    """An answered proposal leaves `proposals.md` for the answered page (#182)."""
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    # Each file holds one kind, and `proposals.md` has no sections to look under.
    for value in (
        "`proposals.md` holds the open proposals",
        "`proposals-answered.md` holds the answered ones",
    ):
        assert value in claude_md, value
    for section in ("## Open", "## Answered"):
        assert section not in claude_md, section
    # Asked what they answered, it reads the answered page and answers from the episodes its
    # lines cite.
    question = '"what did I answer last week?"'
    assert claude_md.count(question) == 1
    sentence = claude_md[claude_md.index(question) :].split(". ")[0]
    for value in ("read `proposals-answered.md`", "answer from the episodes their lines cite"):
        assert value in sentence, value
    # Neither file is cited, and an answered proposal is no more evidence than an open one.
    assert "open or answered. Never cite a proposal or either file" in claude_md


def _schema_searches(schema: Path) -> dict[str, tuple[str, str]]:
    """The rows of the schema's "Searching the wiki" table: what each finds, with its pattern
    and where to run it."""
    table = schema.read_text().split("## Searching the wiki")[1]
    rows = (line.strip("|").split(" | ") for line in table.splitlines() if line.startswith("| "))
    return {find.strip(): (pattern.strip(), where.strip()) for find, pattern, where in rows}


def test_with_a_wiki_a_question_about_what_the_owner_awaits_starts_from_the_open_loops(
    tmp_path: Path, instance
):
    """A loop owed to the owner answers such a question whatever words its mail used, and only
    the schema's pattern finds every one of them (#170)."""
    target = _render(instance, wiki=tmp_path / "data" / "wiki")
    claude_md = " ".join((target / "CLAUDE.md").read_text().split())
    searches = _schema_searches(target / "wiki-schema.md")
    steps = claude_md[
        claude_md.index("For each question:") : claude_md.index("The librarian builds")
    ]

    # The questions it is for, and the mirror: what the owner has promised.
    assert "what they are waiting on, expecting or owed" in steps
    assert "what they have promised" in steps
    # It names the schema's rows, and the schema keeps the patterns.
    pointers = {
        "what the owner is waiting on": "the pattern `wiki-schema.md` gives for",
        "what the owner has promised": "its pattern for",
    }
    for find, pointer in pointers.items():
        pattern, where = searches[find]
        assert f'{pointer} "{find}"' in steps, find
        assert pattern.strip("`") not in claude_md, "the schema's pattern was copied"
        for directory in where.strip("`").split():
            assert f"`{directory}`" in steps, directory
    # Before L0 is searched, and every loop found is a candidate.
    assert steps.index("what they are waiting on") < steps.index("Widen your searches of L0")
    assert "before you search L0" in steps
    assert "weigh every loop it returns as a candidate for the answer" in steps
    assert "whatever words the question uses" in steps


def test_with_a_wiki_each_kind_of_question_about_needs_and_waits_has_its_own_rule(
    tmp_path: Path, instance
):
    """Three questions sound alike and point different ways: what the librarian asks of the
    owner (proposals), what others owe the owner (open loops), and what one of them needs from
    the owner (their requests). Each rule gives its own example question (#170)."""
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())

    rule_of = {
        '"what do you need from me?"': "give every open proposal",
        '"anything waiting on me?"': "give every open proposal",
        '"what am I still waiting on?"': "weigh every loop it returns",
        '"what does the clinic need from me?"': "cover every request of theirs",
    }
    for question, rule in rule_of.items():
        assert claude_md.count(question) == 1, question
        sentence = claude_md[claude_md.index(question) :].split(". ")[0]
        assert rule in sentence, question
    # The loops step says which of the two the proposals are.
    assert "what the librarian asks of the owner is a proposal" in claude_md


def test_with_a_wiki_the_settings_attach_it_after_l0_and_scratch(tmp_path: Path, instance):
    wiki = tmp_path / "data" / "wiki"
    target = _render(instance, wiki=wiki)

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"] == [
        str(instance["l0"]),
        str(instance["scratch"]),
        str(wiki),
    ]


def test_with_a_wiki_the_project_holds_the_schema_shared_with_the_librarian(
    tmp_path: Path, instance
):
    target = _render(instance, wiki=tmp_path / "data" / "wiki")

    assert (target / "wiki-schema.md").read_text() == WIKI_SCHEMA.read_text()
    for section in SECTIONS:
        assert not (target / section).exists(), section


def _status(tmp_path: Path) -> Path:
    return tmp_path / "data" / "status" / "status.json"


def test_with_a_status_the_rendered_claude_md_says_to_read_it_and_scope_claims_by_it(
    tmp_path: Path, instance
):
    status = _status(tmp_path)

    text = (_render(instance, status=status) / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    # Read the status, at the instance's path.
    assert f"Read the status file, `{status}`" in claude_md
    # Scope absence claims by source and watermark, as the spec's example does.
    for value in (
        "Scope every absence claim by source and watermark",
        "Nothing from Jay in email since Friday, synced 6:10 this morning.",
    ):
        assert value in claude_md, value
    # Say when a source is stale: more than twice its cadence behind, unless the nightly job
    # started within the time `pa status` gives it too.
    bound = f"within the last {NIGHTLY_BOUND // timedelta(hours=1)} hours"
    assert bound == "within the last 4 hours"
    for value in ("more than twice its cadence behind now", "`nightly.running_since`", bound):
        assert value in claude_md, value
    # A missing status file or watermark means currency is unknown, never fresh.
    assert "can't tell how current" in claude_md
    assert "${" not in text, "a placeholder was left unfilled"


def test_with_a_status_but_no_wiki_the_project_says_nothing_of_a_wiki(tmp_path: Path, instance):
    claude_md = (_render(instance, status=_status(tmp_path)) / "CLAUDE.md").read_text()
    claude_md = claude_md.replace(str(tmp_path), "")  # its name is the test's

    for value in ("wiki", "librarian", "current_through"):
        assert value not in claude_md, value


def test_with_a_status_and_a_wiki_l0_is_searched_directly_past_the_wikis_current_through_time(
    tmp_path: Path, instance
):
    target = _render(instance, wiki=tmp_path / "data" / "wiki", status=_status(tmp_path))
    claude_md = " ".join((target / "CLAUDE.md").read_text().split())

    assert "`wiki.current_through`" in claude_md
    assert "search L0 directly" in claude_md


def _wiki_status_section(tmp_path: Path, instance) -> str:
    """What the rendered CLAUDE.md says the status says of the wiki, whitespace collapsed."""
    target = _render(instance, wiki=tmp_path / "data" / "wiki", status=_status(tmp_path))
    claude_md = " ".join((target / "CLAUDE.md").read_text().split())
    return claude_md[claude_md.index("`wiki.current_through`") :]


def test_with_a_status_and_a_wiki_the_assistant_reports_the_last_dreaming_run(
    tmp_path: Path, instance
):
    section = _wiki_status_section(tmp_path, instance)

    # Where the last dreaming run and the open proposals are, and what to say of them.
    for value in ("`wiki.last_dreaming`", "`wiki.open_proposals`"):
        assert value in section, value
    for value in ("when it ran", "whether it succeeded", "what it cost", "in the owner's local"):
        assert value in section, value
    # A run that hasn't happened, one that failed, and one with nothing to judge.
    for value in ("no dreaming run has been recorded", "its `reason`", "nothing to judge"):
        assert value in section, value
    # The status holds counts: what the proposals ask is in the wiki.
    assert "`proposals.md`" in section


def test_every_field_the_assistant_is_told_to_read_of_a_dreaming_run_is_in_the_status(
    tmp_path: Path, instance
):
    section = _wiki_status_section(tmp_path, instance)
    named = set(re.findall(r"`([a-z_.]+)`", section))

    wiki = {f"wiki.{field}" for field in WikiStatus.model_fields}
    run = set(DreamingRun.model_fields)
    outcomes = set(OUTCOMES)
    assert {"wiki.last_dreaming", "wiki.open_proposals"} <= named
    assert run | outcomes <= named, "a field of the record isn't described"
    assert named <= wiki | run | outcomes | {"captured_at", "proposals.md"}, named


def test_without_both_a_status_and_a_wiki_the_project_says_nothing_of_dreaming_runs(
    tmp_path: Path, instance
):
    for wiki, status in (
        (None, _status(tmp_path)),
        (tmp_path / "data" / "wiki", None),
        (None, None),
    ):
        claude_md = (_render(instance, wiki=wiki, status=status) / "CLAUDE.md").read_text()
        shutil.rmtree(instance["target"])

        for value in ("last_dreaming", "open_proposals", "dreaming run"):
            assert value not in claude_md, (wiki, status, value)


def test_with_a_wiki_but_no_status_the_project_says_nothing_of_one(tmp_path: Path, instance):
    claude_md = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = claude_md.replace(str(tmp_path), "")  # its name is the test's

    for value in ("status", "watermark", "current_through"):
        assert value not in claude_md, value


def test_with_a_status_the_settings_attach_its_directory_last(tmp_path: Path, instance):
    wiki, status = tmp_path / "data" / "wiki", _status(tmp_path)

    alone = json.loads((_render(instance, status=status) / SETTINGS).read_text())
    shutil.rmtree(instance["target"])
    both = json.loads((_render(instance, wiki=wiki, status=status) / SETTINGS).read_text())

    l0, scratch = str(instance["l0"]), str(instance["scratch"])
    assert alone["permissions"]["additionalDirectories"] == [l0, scratch, str(status.parent)]
    assert both["permissions"]["additionalDirectories"] == [
        l0,
        scratch,
        str(wiki),
        str(status.parent),
    ]


def test_without_a_wiki_the_project_says_nothing_of_one(instance):
    target = _render(instance)

    claude_md = (target / "CLAUDE.md").read_text()
    for value in ("index.md", "wiki-schema.md", "librarian", "proposal", "loop", "waiting on"):
        assert value not in claude_md, value
    assert not (target / "wiki-schema.md").exists()
    settings = json.loads((target / SETTINGS).read_text())
    assert len(settings["permissions"]["additionalDirectories"]) == 2


def test_the_source_project_names_no_owner_and_no_instance_path():
    for path in _files(AGENT_PROJECT):
        text = (AGENT_PROJECT / path).read_text()
        for value in ("Argus", "McNevans", "@example."):
            assert value not in text, f"{path} names {value!r}"
    settings = json.loads((AGENT_PROJECT / SETTINGS).read_text())
    for value in _strings(settings):
        assert not value.startswith("/"), f"settings.json names an absolute path: {value!r}"


def test_the_permission_policy_denies_the_web_and_mcp_and_holds_in_every_mode(instance):
    """The shared policy. The web tools and MCP are denied here and again by the VM's managed
    settings (#92), so the policy holds even if these settings change. Isolation is the VM's: its
    managed settings, sandbox and network. What the settings fence is a deny rule, never an ask
    rule, since the chat client picks the permission mode."""
    settings = json.loads((_render(instance) / SETTINGS).read_text())
    permissions = settings["permissions"]

    assert "ask" not in permissions
    assert "defaultMode" not in permissions
    assert "allow" not in permissions
    assert {"WebSearch", "WebFetch", "mcp__*"} <= set(permissions["deny"])
    # The assistant's own tools aren't denied.
    assert not {"Bash", "Read", "Edit", "Write"} & set(permissions["deny"])
    # No MCP servers: none configured, claude.ai connectors off, and every MCP tool denied.
    assert settings["disableClaudeAiConnectors"] is True
    assert settings["enableAllProjectMcpServers"] is False
    assert "mcpServers" not in settings


def test_two_owners_get_their_own_rendered_projects(tmp_path: Path, instance):
    other = Owner(name="Wren Okafor", email_addresses=("wren@example.org",))

    claude_md = (_render(instance, other) / "CLAUDE.md").read_text()

    assert "Wren Okafor" in claude_md and "`wren@example.org`" in claude_md
    assert "Also called: (none)" in claude_md
    assert "Argus" not in claude_md


@pytest.mark.parametrize(
    "path", ['/data/"quoted"/l0', "/data/back\\slash/l0", "/data/dollar$sign/l0"]
)
def test_paths_with_json_or_template_characters_render_intact(tmp_path: Path, path: str):
    target = tmp_path / "rendered"

    render_agent_project(target, owner=OWNER, l0=Path(path), scratch=tmp_path / "scratch")

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][0] == path
    assert f"`{path}`" in (target / "CLAUDE.md").read_text()


@pytest.mark.parametrize(
    "path", ['/data/"quoted"/wiki', "/data/back\\slash/wiki", "/data/dollar$sign/wiki"]
)
def test_wiki_paths_with_json_or_template_characters_render_intact(tmp_path: Path, path: str):
    target = tmp_path / "rendered"

    render_agent_project(
        target, owner=OWNER, l0=tmp_path / "l0", scratch=tmp_path / "scratch", wiki=Path(path)
    )

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][2] == path
    assert f"`{path}`" in (target / "CLAUDE.md").read_text()


@pytest.mark.parametrize(
    "path", ['/data/"quoted"/status', "/data/back\\slash/status", "/data/dollar$sign/status"]
)
def test_status_paths_with_json_or_template_characters_render_intact(tmp_path: Path, path: str):
    target = tmp_path / "rendered"
    status = Path(path) / "status.json"

    render_agent_project(
        target, owner=OWNER, l0=tmp_path / "l0", scratch=tmp_path / "scratch", status=status
    )

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][-1] == path
    assert f"`{status}`" in (target / "CLAUDE.md").read_text()


def test_rendering_refuses_a_target_that_already_has_files(instance):
    instance["target"].mkdir()
    (instance["target"] / "notes.txt").write_text("keep me")

    with pytest.raises(AgentProjectError, match="not empty"):
        _render(instance)

    assert (instance["target"] / "notes.txt").read_text() == "keep me"
    assert _files(instance["target"]) == [Path("notes.txt")]


def test_rendering_into_an_empty_directory_is_fine(instance):
    instance["target"].mkdir()

    _render(instance)

    assert (instance["target"] / "CLAUDE.md").exists()


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


@pytest.fixture
def owner_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PA_DATA_DIR", raising=False)
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_OWNER_OTHER_NAMES", "Gus")


def _render_command(instance: dict[str, Path]) -> list[str]:
    return [
        "agent-project",
        "render",
        str(instance["target"]),
        "--l0",
        str(instance["l0"]),
        "--scratch",
        str(instance["scratch"]),
    ]


def test_the_render_command_fills_in_the_configured_owner_and_the_given_paths(
    instance, owner_env, capsys: pytest.CaptureFixture[str]
):
    assert main(_render_command(instance)) == 0

    target = instance["target"]
    claude_md = (target / "CLAUDE.md").read_text()
    assert "Argus McNevans" in claude_md and "`argus@example.com`" in claude_md
    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"] == [
        str(instance["l0"].resolve()),
        str(instance["scratch"].resolve()),
    ]
    assert str(target.resolve()) in capsys.readouterr().out


def test_the_render_command_attaches_a_given_wiki(instance, owner_env, tmp_path: Path):
    wiki = tmp_path / "data" / "wiki"

    assert main([*_render_command(instance), "--wiki", str(wiki)]) == 0

    target = instance["target"]
    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][2] == str(wiki.resolve())
    assert f"`{wiki.resolve()}`" in (target / "CLAUDE.md").read_text()


def test_the_render_command_points_the_project_at_a_given_status_file(
    instance, owner_env, tmp_path: Path
):
    status = _status(tmp_path)

    assert main([*_render_command(instance), "--status", str(status)]) == 0

    target = instance["target"]
    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][-1] == str(status.parent.resolve())
    assert f"`{status.resolve()}`" in (target / "CLAUDE.md").read_text()


def test_the_render_command_needs_the_owner(
    instance, owner_env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv("PA_OWNER_NAME")

    assert main(_render_command(instance)) != 0

    assert "PA_OWNER_NAME" in capsys.readouterr().err
    assert not instance["target"].exists()


def test_the_render_command_refuses_a_target_inside_the_repository(
    instance, owner_env, capsys: pytest.CaptureFixture[str]
):
    """A rendered project names the owner, so it must never land where it could be committed."""
    instance["target"] = AGENT_PROJECT.parent / ".scratch" / "rendered-agent-project"

    assert main(_render_command(instance)) != 0

    assert "inside the repository" in capsys.readouterr().err
    assert not instance["target"].exists()


def test_the_render_command_refuses_a_target_with_files(
    instance, owner_env, capsys: pytest.CaptureFixture[str]
):
    instance["target"].mkdir()
    (instance["target"] / "notes.txt").write_text("keep me")

    assert main(_render_command(instance)) != 0

    assert "not empty" in capsys.readouterr().err
