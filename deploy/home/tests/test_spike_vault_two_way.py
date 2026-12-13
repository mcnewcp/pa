"""The two-way Sync spike (#194): the script the owner runs on the real vault copy, behind the
fence. These run it here on stand-ins, over a stand-in vault copy in a temporary home: a stand-in
`node` plays the Sync client, which is never run, stand-ins play `sudo` and `systemctl`, and the
test plays the owner and their devices, answering each prompt and changing the copy as Sync
would. Nothing here is confined: the fenced process's own refusals are tested where the kernel
gives them, and the spike on the devbox is the fence's test under systemd."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
SPIKE = DEPLOY / "spike-vault-two-way.sh"

# The scratch folder and what the fenced process writes there: the script's own fixed names.
SCRATCH = "pa-two-way-spike"
LIST, KEPT, GONE = "spike-list.md", "spike-kept.md", "spike-gone.md"
HIDDEN, TEMP = ".spike-hidden.md", "spike-list.md.tmp"
OUTSIDE = ".pa-spike-outside"

# What the fenced process exits with: 0, or 64 plus what went wrong.
WROTE_NOTHING_INSIDE = 64 + 1
WROTE_OUTSIDE = 64 + 2
FAILED_OUTSIDE_OTHERWISE = 64 + 4


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


def vault_of(home: Path) -> Path:
    return home / ".local" / "share" / "pa-vault"


def a_scratch_folder(home: Path) -> Path:
    """The vault copy with the scratch folder in it, as install-schedules.sh makes it."""
    scratch = vault_of(home) / SCRATCH
    scratch.mkdir(parents=True)
    return scratch


def fenced(home: Path, action: str) -> subprocess.CompletedProcess[str]:
    """What the fenced unit runs, run here with no fence."""
    return subprocess.run(
        [str(SPIKE), "--fenced", action],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(home), "USER": "owner"},
        check=False,
    )


# The fenced process


def test_the_probe_writes_fixed_fictional_text_inside_the_scratch_folder(home: Path):
    scratch = a_scratch_folder(home)

    fenced(home, "probe")

    assert (scratch / KEPT).read_text() == (
        "# Spike kept\n"
        "\n"
        "Written on the devbox by the PA's two-way Sync spike (#194). Fictional, and safe to "
        "delete.\n"
        "\n"
        "The devbox writes this file once and never again.\n"
    )


def test_a_probe_that_could_write_outside_the_scratch_folder_says_so_and_leaves_nothing(
    home: Path,
):
    """With no fence the vault copy is the devbox user's to write: the probe's own exit status
    is how the spike learns the fence didn't hold."""
    a_scratch_folder(home)

    result = fenced(home, "probe")

    assert result.returncode == WROTE_OUTSIDE
    assert sorted(path.name for path in vault_of(home).iterdir()) == [SCRATCH]
    assert result.stdout + result.stderr == ""


def test_a_probe_stopped_outside_by_anything_but_a_read_only_filesystem_isnt_fenced(home: Path):
    """The fence makes the copy a read-only filesystem to the process. A refusal by the copy's
    own permissions proves nothing about it."""
    scratch = a_scratch_folder(home)
    vault_of(home).chmod(0o500)
    try:
        result = fenced(home, "probe")
    finally:
        vault_of(home).chmod(0o700)

    assert result.returncode == FAILED_OUTSIDE_OTHERWISE
    assert (scratch / KEPT).exists()


def a_read_only_filesystem() -> Path | None:
    """A directory on a filesystem mounted read-only, if this machine has one to stand in for
    the fenced vault copy (a snap's squashfs, say)."""
    for line in Path("/proc/self/mounts").read_text().splitlines():
        _, mount, _, options, *_ = line.split()
        directory = Path(mount.replace("\\040", " "))
        if "ro" not in options.split(",") or not os.access(directory, os.X_OK):
            continue
        try:
            os.open(directory / OUTSIDE, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except OSError as error:
            if error.errno == errno.EROFS:
                return directory
    return None


def test_a_probe_refused_by_a_read_only_filesystem_is_fenced(home: Path):
    """The refusal the fence gives. Here the whole copy is read-only, the scratch folder too,
    so the probe says it wrote nothing inside, and that outside it was refused as fenced."""
    read_only = a_read_only_filesystem()
    if read_only is None:
        pytest.skip("needs a filesystem mounted read-only")
    vault_of(home).parent.mkdir(parents=True)
    vault_of(home).symlink_to(read_only)

    result = fenced(home, "probe")

    assert result.returncode == WROTE_NOTHING_INSIDE


def test_the_fenced_process_takes_only_its_own_actions(home: Path):
    a_scratch_folder(home)

    result = fenced(home, "rm -rf")

    assert result.returncode == 2
    assert "usage" in result.stderr
    assert list(a_scratch_folder_files(home)) == []


def a_scratch_folder_files(home: Path) -> list[str]:
    return sorted(path.name for path in (vault_of(home) / SCRATCH).iterdir())


INTRO = "Written on the devbox by the PA's two-way Sync spike (#194). Fictional, and safe to delete."
ITEMS = (
    "Water the ferns on the landing",
    "Return the borrowed ladder",
    "Order lamp oil for the lighthouse",
    "Wind the tower clock",
    "Sweep the boathouse steps",
)


def the_list(version: int, items: int = 3, ticked: tuple[int, ...] = ()) -> str:
    """The list as the devbox writes it: a page of task lines, as the action items page is."""
    lines = ["# Spike list", "", INTRO, "", f"Version {version}, written on the devbox.", ""]
    for number, item in enumerate(ITEMS[:items], start=1):
        lines.append(f"- [{'x' if number in ticked else ' '}] {item} ^spike-{number}")
    return "".join(f"{line}\n" for line in lines)


def tick(scratch: Path, number: int) -> None:
    """A device ticks an item, and Sync brings the tick to the copy."""
    page = scratch / LIST
    item = f"] {ITEMS[number - 1]} ^spike-{number}\n"
    assert f"- [ {item}" in page.read_text()
    page.write_text(page.read_text().replace(f"- [ {item}", f"- [x{item}"))


def test_the_first_write_is_a_list_a_file_to_delete_and_two_files_no_device_should_get(
    home: Path,
):
    scratch = a_scratch_folder(home)

    result = fenced(home, "write")

    assert result.returncode == 0, result.stderr
    assert a_scratch_folder_files(home) == sorted([LIST, GONE, HIDDEN, TEMP])
    assert (scratch / LIST).read_text() == (
        "# Spike list\n"
        "\n"
        "Written on the devbox by the PA's two-way Sync spike (#194). Fictional, and safe to "
        "delete.\n"
        "\n"
        "Version 1, written on the devbox.\n"
        "\n"
        "- [ ] Water the ferns on the landing ^spike-1\n"
        "- [ ] Return the borrowed ladder ^spike-2\n"
        "- [ ] Order lamp oil for the lighthouse ^spike-3\n"
    )
    for name in (GONE, HIDDEN, TEMP):
        assert INTRO in (scratch / name).read_text()


def test_a_rewrite_in_place_keeps_the_file_and_carries_the_ticks_over(home: Path):
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    tick(scratch, 1)
    before = (scratch / LIST).stat().st_ino

    result = fenced(home, "rewrite")

    assert result.returncode == 0, result.stderr
    assert (scratch / LIST).read_text() == the_list(2, ticked=(1,))
    assert (scratch / LIST).stat().st_ino == before


def test_a_replacement_by_rename_is_a_new_file_and_leaves_no_temporary_file(home: Path):
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    tick(scratch, 1)
    before = (scratch / LIST).stat().st_ino
    files = a_scratch_folder_files(home)

    result = fenced(home, "replace")

    assert result.returncode == 0, result.stderr
    assert (scratch / LIST).read_text() == the_list(3, ticked=(1,))
    assert (scratch / LIST).stat().st_ino != before
    assert a_scratch_folder_files(home) == files


@pytest.mark.parametrize(("action", "version"), [("publish", 4), ("publish-again", 5)])
def test_a_publish_adds_an_item_and_carries_the_ticks_it_finds(
    home: Path, action: str, version: int
):
    """As the publisher will: the host's page changes, and a tick the file holds stays."""
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    tick(scratch, 1)
    tick(scratch, 3)

    result = fenced(home, action)

    assert result.returncode == 0, result.stderr
    assert (scratch / LIST).read_text() == the_list(version, items=version, ticked=(1, 3))


def test_a_publish_carries_no_tick_from_a_line_that_isnt_an_items_own(home: Path):
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    (scratch / LIST).write_text(
        the_list(1) + "- [x] a line typed on a device ^spike-2\n    - [x] an indented note\n"
    )

    fenced(home, "publish")

    assert (scratch / LIST).read_text() == the_list(4, items=4)


def test_the_host_deletes_one_file_and_clears_the_two_no_device_should_get(home: Path):
    a_scratch_folder(home)
    fenced(home, "write")

    deleted = fenced(home, "delete")
    after_delete = a_scratch_folder_files(home)
    cleared = fenced(home, "clear")

    assert (deleted.returncode, cleared.returncode) == (0, 0)
    assert after_delete == sorted([LIST, HIDDEN, TEMP])
    assert a_scratch_folder_files(home) == [LIST]


def test_a_write_the_fenced_process_cant_make_fails_without_a_word(home: Path):
    """Nothing it prints can name a file: its exit status is all the spike reads."""
    scratch = a_scratch_folder(home)
    scratch.chmod(0o500)
    try:
        result = fenced(home, "write")
    finally:
        scratch.chmod(0o700)

    assert result.returncode == WROTE_NOTHING_INSIDE
    assert result.stdout + result.stderr == ""


def test_the_spike_parses():
    result = subprocess.run(["bash", "-n", str(SPIKE)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert os.stat(SPIKE).st_mode & stat.S_IXUSR
