"""Boot layer — unit tests (port of the TS ``boot.test.ts``, all 16 cases).

No network, no real home directory: every test that touches disk runs under a
fresh sandbox home (``tmp_path``), and the ``boot`` orchestrator runs with
the agent profile-dir env override pinned into the sandbox so the live
``~/.pindusagi`` is never touched. The tests pin the public seams of the boot
layer:

- ``tokenize_invocation`` maps flags to the right mode / prompt / model.
- ``--help`` / ``--version`` are recognised and short-circuit ``boot``.
- ``create_workspace`` resolves all paths beneath an overridden home.
- ``apply_upgrades`` is idempotent (a second pass applies nothing).
- ``run_stages`` produces a fully-resolved ``BootContext``.
- ``select_runner`` picks the right runner for each mode.

Port notes
----------
- The TS workspace root was ``<home>/.indusagi/agent``; the Python build owns
  the flat ``<home>/.pindusagi`` root (no ``agent/`` nesting), so the path
  expectations pin *that* layout via the brand record rather than literals.
- The four registered upgrades are documented no-ops on the fresh root; the
  idempotence pin is unchanged (first pass applies all ids cleanly, second
  pass applies nothing).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from induscode.boot import (
    BRAND,
    BootContext,
    WorkspaceOverrides,
    apply_upgrades,
    boot,
    create_workspace,
    ensure_dirs,
    run_stages,
    select_runner,
    tokenize_invocation,
)


@pytest.fixture()
def sandbox_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh sandbox home; the agent profile-dir override is pinned beneath
    it so ``boot`` (which resolves the workspace from the live env) stays
    hermetic."""
    monkeypatch.setenv(BRAND.env_profile_dir, str(tmp_path / BRAND.profile_dir_name))
    monkeypatch.delenv("INDUSAGI_HOME", raising=False)
    return tmp_path


# ---------------------------------------------------------------------------
# tokenize_invocation
# ---------------------------------------------------------------------------


class TestTokenizeInvocation:
    def test_maps_p_hi_m_x_to_oneshot_with_prompt_and_model(self) -> None:
        inv = tokenize_invocation(["-p", "hi", "-m", "x"])
        assert inv.mode == "oneshot"
        assert inv.prompt == "hi"
        assert inv.model_id == "x"

    def test_maps_print_to_oneshot(self) -> None:
        assert tokenize_invocation(["--print", "hello"]).mode == "oneshot"

    def test_maps_json_to_link(self) -> None:
        assert tokenize_invocation(["--json"]).mode == "link"

    def test_maps_rpc_to_link(self) -> None:
        assert tokenize_invocation(["--rpc"]).mode == "link"

    def test_defaults_to_repl_with_no_recognised_mode_flag(self) -> None:
        inv = tokenize_invocation(["just", "a", "prompt"])
        assert inv.mode == "repl"
        assert inv.prompt == "just"
        assert inv.rest == ("a", "prompt")

    def test_supports_model_inline_form_and_cwd(self) -> None:
        inv = tokenize_invocation(["--model=claude", "--cwd", "/tmp/work", "hi"])
        assert inv.model_id == "claude"
        assert inv.cwd == "/tmp/work"
        assert inv.prompt == "hi"

    def test_records_help_as_a_handled_flag(self) -> None:
        assert tokenize_invocation(["--help"]).flags.get("help") is True


# ---------------------------------------------------------------------------
# boot — meta requests
# ---------------------------------------------------------------------------


class TestBootMetaRequests:
    async def test_handles_help_without_running_a_runner_and_exits_0(
        self, sandbox_home: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = await boot(["--help"])
        assert code == 0
        # The usage is generated from the one declarative flag table.
        assert "--print" in capsys.readouterr().out

    async def test_handles_version_and_exits_0(
        self, sandbox_home: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = await boot(["--version"])
        assert code == 0
        assert capsys.readouterr().out.startswith(f"{BRAND.name} ")


# ---------------------------------------------------------------------------
# create_workspace
# ---------------------------------------------------------------------------


class TestCreateWorkspace:
    def test_resolves_profile_dir_and_sessions_dir_beneath_the_sandbox_home(
        self, tmp_path: Path
    ) -> None:
        ws = create_workspace(WorkspaceOverrides(home=tmp_path, env={}))
        expected_root = tmp_path / BRAND.profile_dir_name
        assert ws.profile_dir == expected_root
        assert ws.sessions_dir == expected_root / "sessions"
        assert str(ws.sessions_dir).startswith(str(tmp_path))
        assert ws.bin_dir == ws.tools_dir

    def test_ensure_dirs_materialises_the_directory_subset(
        self, tmp_path: Path
    ) -> None:
        ws = ensure_dirs(create_workspace(WorkspaceOverrides(home=tmp_path, env={})))
        assert str(ws.profile_dir).startswith(str(tmp_path))
        assert ws.profile_dir.is_dir()
        assert ws.sessions_dir.is_dir()


# ---------------------------------------------------------------------------
# apply_upgrades — idempotence
# ---------------------------------------------------------------------------


class TestApplyUpgrades:
    async def test_is_idempotent_a_second_run_applies_nothing(
        self, tmp_path: Path
    ) -> None:
        ws = ensure_dirs(create_workspace(WorkspaceOverrides(home=tmp_path, env={})))

        first = await apply_upgrades(ws)
        assert first.warnings == []

        second = await apply_upgrades(ws)
        assert second.applied == []
        assert second.warnings == []


# ---------------------------------------------------------------------------
# run_stages
# ---------------------------------------------------------------------------


class TestRunStages:
    async def test_produces_a_boot_context_whose_invocation_selects_a_runner(
        self, tmp_path: Path
    ) -> None:
        ws = create_workspace(WorkspaceOverrides(home=tmp_path, env={}))
        seed = BootContext(
            argv=("--print", "hi"),
            workspace=ws,
            brand=BRAND,
            invocation=tokenize_invocation([]),
            closables=[],
        )

        ctx = await run_stages(seed)
        assert ctx.invocation.mode == "oneshot"
        assert ctx.invocation.prompt == "hi"
        assert ctx.resources is not None
        assert ctx.resources.settings is not None
        assert ctx.resources.models is not None

        runner = select_runner(ctx.invocation)
        assert runner.id == "oneshot"


# ---------------------------------------------------------------------------
# select_runner
# ---------------------------------------------------------------------------


class TestSelectRunner:
    def test_picks_repl_for_the_bare_command_line(self) -> None:
        assert select_runner(tokenize_invocation([])).id == "repl"

    def test_picks_oneshot_for_print(self) -> None:
        assert select_runner(tokenize_invocation(["--print"])).id == "oneshot"

    def test_picks_link_for_json(self) -> None:
        assert select_runner(tokenize_invocation(["--json"])).id == "link"
