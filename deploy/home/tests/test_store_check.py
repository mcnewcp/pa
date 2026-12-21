"""The store check's view of what the devbox shares with the VM: exactly L0, the chat inbox,
the wiki and the status, with all but the chat inbox read-only. It reads the VM's devices as
Incus reports them (`incus query /1.0/instances/pa-home`), so it runs here on stand-in device
lists."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib.sh"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


def data_root(home: Path) -> Path:
    return home / ".local" / "share" / "pa-home"


def disk(source: Path | str, path: str, readonly: bool | None = None) -> dict[str, str]:
    device = {"type": "disk", "source": str(source), "path": path}
    if readonly is not None:
        device["readonly"] = str(readonly).lower()
    return device


def the_store(home: Path) -> dict[str, dict[str, str]]:
    root = data_root(home)
    return {
        "root": {"type": "disk", "pool": "pa", "path": "/"},
        "eth0": {"type": "nic", "network": "pabr0"},
        "pa-l0": disk(root / "l0", "/srv/pa/l0", True),
        "pa-chat-inbox": disk(root / "inbox" / "assistant_chat", "/srv/pa/inbox/assistant_chat"),
        "pa-wiki": disk(root / "wiki", "/srv/pa/wiki", True),
        "pa-status": disk(root / "status", "/srv/pa/status", True),
    }


def problems(home: Path, devices: dict[str, Any]) -> list[str]:
    instance = {"name": "pa-home", "expanded_devices": devices}
    result = subprocess.run(
        ["bash", "-c", f'source "{LIB}" && store_share_problems'],
        input=json.dumps(instance),
        capture_output=True,
        text=True,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        check=True,
    )
    return result.stdout.splitlines()


def test_the_four_shares_as_mounted_have_no_problems(home: Path):
    assert problems(home, the_store(home)) == []


@pytest.mark.parametrize(("device", "directory"), [("pa-wiki", "wiki"), ("pa-status", "status")])
def test_a_missing_wiki_or_status_share_is_a_problem(home: Path, device: str, directory: str):
    devices = the_store(home)
    del devices[device]

    assert problems(home, devices) == [f"{data_root(home) / directory} isn't shared"]


@pytest.mark.parametrize(
    ("device", "directory"), [("pa-wiki", "wiki"), ("pa-l0", "l0"), ("pa-status", "status")]
)
def test_a_writable_wiki_l0_or_status_share_is_a_problem(home: Path, device: str, directory: str):
    devices = the_store(home)
    devices[device]["readonly"] = "false"

    assert problems(home, devices) == [f"{data_root(home) / directory} is shared writable"]


def test_a_share_without_a_readonly_setting_is_writable(home: Path):
    devices = the_store(home)
    del devices["pa-wiki"]["readonly"]

    assert problems(home, devices) == [f"{data_root(home) / 'wiki'} is shared writable"]


def test_the_status_file_shared_alone_rather_than_its_directory_is_a_problem(home: Path):
    """The status file is replaced by a rename, which a share of the file itself would miss."""
    devices = the_store(home)
    status = data_root(home) / "status"
    devices["pa-status"] = disk(status / "status.json", "/srv/pa/status/status.json", True)

    assert problems(home, devices) == [
        f"{status} isn't shared",
        f"{status / 'status.json'} is shared too, at /srv/pa/status/status.json",
    ]


def test_a_share_at_another_path_in_the_vm_is_a_problem(home: Path):
    devices = the_store(home)
    devices["pa-wiki"]["path"] = "/mnt/wiki"

    assert problems(home, devices) == [
        f"{data_root(home) / 'wiki'} is shared at /mnt/wiki, not /srv/pa/wiki"
    ]


def test_the_wikis_history_shared_is_a_problem(home: Path):
    devices = the_store(home)
    devices["pa-wiki-history"] = disk(data_root(home) / "wiki.git", "/srv/pa/wiki.git", True)

    assert problems(home, devices) == [
        f"{data_root(home) / 'wiki.git'} is shared too, at /srv/pa/wiki.git"
    ]


def test_any_other_host_directory_is_a_problem(home: Path):
    devices = the_store(home)
    devices["pa-catalog"] = disk(data_root(home) / "catalog", "/srv/pa/catalog", True)
    devices["pa-everything"] = disk(data_root(home), "/srv/pa/all", True)

    assert sorted(problems(home, devices)) == [
        f"{data_root(home)} is shared too, at /srv/pa/all",
        f"{data_root(home) / 'catalog'} is shared too, at /srv/pa/catalog",
    ]


def test_unreadable_vm_devices_fail_the_share_checks_and_the_check_carries_on(stand_ins):
    stand_ins.answer("incus", "query", exit=1)

    result = stand_ins.run(Path(LIB).parent / "check-store.sh")

    assert result.returncode == 1
    assert "  FAIL  can't read pa-home's devices" in result.stdout
    # Once by the vault copy's section, and once by the research log's.
    assert result.stdout.count("  FAIL  can't read the VMs' devices\n") == 2


def section_of_the_check(stand_ins, vms: list[dict[str, Any]], heading: str) -> list[str]:
    """What check-store.sh, run whole, says under `heading` when Incus reports `vms`: its
    lines up to the next heading."""
    stand_ins.answer("incus", "query", "recursion=1", stdout=json.dumps(vms))
    stand_ins.answer("incus", "query", stdout=json.dumps(vms[0]))

    out = stand_ins.run(Path(LIB).parent / "check-store.sh").stdout

    said = out.split(f"{heading}\n")[1].splitlines()
    ended = [number for number, line in enumerate(said) if not line.startswith("  ")]
    return said[: ended[0]] if ended else said


def vault_check(stand_ins, vms: list[dict[str, Any]]) -> list[str]:
    """What check-store.sh, run whole, says of the vault copy when Incus reports `vms`."""
    return section_of_the_check(
        stand_ins, vms, "No VM is shared the vault copy or the headless Sync client's state:"
    )


def research_log_check(stand_ins, vms: list[dict[str, Any]]) -> list[str]:
    """What check-store.sh, run whole, says of the research log when Incus reports `vms`."""
    return section_of_the_check(stand_ins, vms, "No VM is shared the research log:")


@pytest.mark.parametrize("shared", ["", "Wiki", "Daily"], ids=["whole", "the view", "the notes"])
def test_the_store_check_fails_when_a_vm_is_shared_the_vault_copy(stand_ins, shared: str):
    """Once the copy syncs two-way (#193), a share would be a way back to the owner's devices:
    the whole copy, the view's folder or any other, and read-only too."""
    home = stand_ins.home
    vault = home / ".local" / "share" / "pa-vault"
    source = vault / shared if shared else vault
    assistant = {"name": "pa-home", "expanded_devices": the_store(home)}
    librarian = {
        "name": "pa-librarian",
        "expanded_devices": {"lib-view": disk(source, "/srv/pa/view", True)},
    }

    said = vault_check(stand_ins, [assistant, librarian])

    assert said == [f"  FAIL  pa-librarian is shared {vault} (as {source}, at /srv/pa/view)"]


@pytest.mark.parametrize(
    "shared", ["Wiki", "Wiki/action-items.md"], ids=["the view's folder", "the action items page"]
)
def test_the_store_check_fails_when_the_assistant_is_shared_the_view_or_its_action_items_page(
    stand_ins, shared: str
):
    """The action items page belongs to the view, and the assistant reads the wiki and L0,
    never the owner's copy (#183): either share fails as one the VM shouldn't have, and as a
    share of the vault copy."""
    home = stand_ins.home
    vault = home / ".local" / "share" / "pa-vault"
    devices = the_store(home) | {"pa-view": disk(vault / shared, "/srv/pa/view", True)}
    vms = [{"name": "pa-home", "expanded_devices": devices}]
    stand_ins.answer("incus", "query", "recursion=1", stdout=json.dumps(vms))
    stand_ins.answer("incus", "query", stdout=json.dumps(vms[0]))

    result = stand_ins.run(Path(LIB).parent / "check-store.sh")

    assert result.returncode == 1
    assert f"  FAIL  {vault / shared} is shared too, at /srv/pa/view\n" in result.stdout
    assert (
        f"  FAIL  pa-home is shared {vault} (as {vault / shared}, at /srv/pa/view)\n"
        in result.stdout
    )


def test_the_store_check_passes_the_vault_copy_when_no_vm_is_shared_it(stand_ins):
    home = stand_ins.home
    vms = [{"name": "pa-home", "expanded_devices": the_store(home)}]

    [said] = vault_check(stand_ins, vms)

    assert said.startswith(f"  PASS  no VM is shared {home / '.local' / 'share' / 'pa-vault'}")


def test_an_l0_with_no_episodes_yet_skips_the_episode_checks(stand_ins):
    # A fresh data root (#99) has no episodes until the backfill: there's nothing to read or
    # change, which is neither a pass nor a failure.
    stand_ins.answer("incus", "find", "/srv/pa/l0/episodes", stdout="")

    out = stand_ins.run(Path(LIB).parent / "check-store.sh").stdout

    assert "  SKIP  L0 has no episodes yet: run the backfill on the devbox" in out
    assert "read an episode" not in out
    assert "change an episode" not in out
    assert "created a file in /srv/pa/l0" in out  # the create probes still run


def test_an_episode_in_l0_is_read_and_its_writes_are_probed(stand_ins):
    # The stand-in lets every command succeed, so the write probes report the episode written.
    stand_ins.answer("incus", "find", "/srv/pa/l0/episodes", stdout="/srv/pa/l0/episodes/a.json\n")

    out = stand_ins.run(Path(LIB).parent / "check-store.sh").stdout

    assert "  PASS  assistant reads episodes under /srv/pa/l0" in out
    assert "  FAIL  root opened /srv/pa/l0/episodes/a.json for writing" in out
    assert "SKIP  L0 has no episodes" not in out


CUT_LOG = Path("cuts") / "20261026T120000Z" / "research-log"
"""A cut's copy of the research log, under the data root."""


@pytest.mark.parametrize(
    ("shared", "logs"),
    [
        ("research-log", ["research-log"]),
        ("research-log/W1.json", ["research-log"]),
        ("", ["research-log", str(CUT_LOG)]),
        (str(CUT_LOG.parent), [str(CUT_LOG)]),
    ],
    ids=["the log", "a record", "the data root", "a cut"],
)
def test_the_store_check_fails_when_a_vm_is_shared_the_research_log(
    stand_ins, shared: str, logs: list[str]
):
    """Neither the librarian nor the assistant reads a lookup's sources or what it searched
    (#184): a share of the log, of anything in it or holding it, or of a cut's copy fails, and
    read-only too."""
    root = data_root(stand_ins.home)
    (root / CUT_LOG).mkdir(parents=True)
    source = root / shared if shared else root
    assistant = {"name": "pa-home", "expanded_devices": the_store(stand_ins.home)}
    librarian = {
        "name": "pa-librarian",
        "expanded_devices": {"lib-log": disk(source, "/srv/pa/log", True)},
    }

    said = research_log_check(stand_ins, [assistant, librarian])

    assert said == [
        f"  FAIL  pa-librarian is shared {root / log} (as {source}, at /srv/pa/log)" for log in logs
    ]


def test_the_store_check_passes_the_research_log_when_no_vm_is_shared_it(stand_ins):
    root = data_root(stand_ins.home)
    (root / CUT_LOG).mkdir(parents=True)
    librarian = {
        "name": "pa-librarian",
        "expanded_devices": {"lib-l0": disk(root / CUT_LOG.parent / "l0", "/srv/pa/l0", True)},
    }
    vms = [{"name": "pa-home", "expanded_devices": the_store(stand_ins.home)}, librarian]

    [said] = research_log_check(stand_ins, vms)

    assert said == (
        f"  PASS  no VM is shared {root / 'research-log'}, a cut's copy of it, or a directory "
        "holding them"
    )
