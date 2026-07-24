"""Package command — unit tests (port of the TS ``packages.test.ts``, all 7
cases).

Everything runs against a ``PreferenceStore`` pinned to a temp directory
through ``PreferenceStore.at_paths``; the real home is never read or written.
The io seam is an in-memory capture, so there is no real terminal. The tests
pin the public behaviour of ``run_package_command``:

1. A non-package leading token falls through (``handled=False``).
2. ``install`` persists a source, is idempotent under equivalent spellings,
   and ``list`` reads it back; ``remove`` clears it again.
3. A missing source argument is a non-zero, non-raising failure.
4. ``config`` prints the resolved settings paths and contents.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from induscode.launch import PackageResult, run_package_command
from induscode.settings import PreferenceStore

# ---------------------------------------------------------------------------
# Temp-dir + io harness
# ---------------------------------------------------------------------------


@pytest.fixture
def global_path(tmp_path: Path) -> Path:
    return tmp_path / "global" / "settings.json"


@pytest.fixture
def project_path(tmp_path: Path) -> Path:
    return tmp_path / "project" / ".pindusagi" / "settings.json"


class CaptureIo:
    """An in-memory ``PackageIo`` capturing both streams."""

    def __init__(self) -> None:
        self.out: list[str] = []
        self.err: list[str] = []

    def print(self, line: str) -> None:
        self.out.append(line)

    def print_error(self, line: str) -> None:
        self.err.append(line)


@pytest.fixture
def store(global_path: Path, project_path: Path):
    """A factory for stores pinned to the temp-dir tiers (a fresh store per
    call re-reads the persisted files, as the TS suite did)."""

    def make() -> PreferenceStore:
        return PreferenceStore.at_paths(global_path, project_path)

    return make


# ---------------------------------------------------------------------------
# 1. Fall-through
# ---------------------------------------------------------------------------


async def test_falls_through_for_a_non_package_leading_token(store) -> None:
    io = CaptureIo()
    result = await run_package_command(["chat"], store=store(), io=io)
    assert result.handled is False


# ---------------------------------------------------------------------------
# 2. install / list / remove round-trip
# ---------------------------------------------------------------------------


async def test_installs_a_source_reads_it_back_and_removes_it(store) -> None:
    cap = CaptureIo()
    installed = await run_package_command(
        ["install", "npm:cool-addon"], store=store(), io=cap
    )
    assert installed == PackageResult(handled=True, command="install", code=0)

    # A fresh store over the same paths sees the persisted source.
    listing = CaptureIo()
    listed = await run_package_command(["list"], store=store(), io=listing)
    assert listed.code == 0
    assert "npm:cool-addon" in "\n".join(listing.out)

    removing = CaptureIo()
    removed = await run_package_command(
        ["remove", "npm:cool-addon"], store=store(), io=removing
    )
    assert removed.code == 0

    empty = CaptureIo()
    await run_package_command(["list"], store=store(), io=empty)
    assert "No packages installed." in "\n".join(empty.out)


async def test_treats_a_versioned_npm_spec_as_the_same_package(store) -> None:
    await run_package_command(
        ["install", "npm:cool-addon@1.0.0"], store=store(), io=CaptureIo()
    )
    again = CaptureIo()
    result = await run_package_command(
        ["install", "npm:cool-addon@2.0.0"], store=store(), io=again
    )
    assert result.code == 0
    assert "Already installed" in "\n".join(again.out)

    # Only one entry survives.
    listing = CaptureIo()
    await run_package_command(["list"], store=store(), io=listing)
    installed_lines = [line for line in listing.out if "cool-addon" in line]
    assert len(installed_lines) == 1


# ---------------------------------------------------------------------------
# 3. Missing-argument failures
# ---------------------------------------------------------------------------


async def test_fails_non_zero_without_raising_when_install_has_no_source(store) -> None:
    cap = CaptureIo()
    result = await run_package_command(["install"], store=store(), io=cap)
    assert result == PackageResult(handled=True, command="install", code=1)
    assert "source is required" in "\n".join(cap.err)


async def test_fails_non_zero_when_removing_a_source_not_installed(store) -> None:
    cap = CaptureIo()
    result = await run_package_command(["remove", "npm:absent"], store=store(), io=cap)
    assert result.code == 1
    assert "not installed" in "\n".join(cap.err)


# ---------------------------------------------------------------------------
# 4. update + config
# ---------------------------------------------------------------------------


async def test_update_re_reads_the_configured_sources(store) -> None:
    await run_package_command(
        ["install", "git:example.com/repo"], store=store(), io=CaptureIo()
    )
    cap = CaptureIo()
    result = await run_package_command(["update"], store=store(), io=cap)
    assert result.code == 0
    assert "git:example.com/repo" in "\n".join(cap.out)


async def test_config_prints_the_resolved_settings_paths_and_contents(
    store, global_path: Path, project_path: Path
) -> None:
    cap = CaptureIo()
    result = await run_package_command(["config"], store=store(), io=cap)
    assert result.code == 0
    text = "\n".join(cap.out)
    assert str(global_path) in text
    assert str(project_path) in text
    assert "extensionPackages" in text
