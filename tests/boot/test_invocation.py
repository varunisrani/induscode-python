"""Launch→boot invocation projection — unit tests (port of the TS
``invocation.test.ts``, all 9 cases).

The boot ``Invocation`` is what every runner consumes, so these assert that
each CLI flag survives the parse + projection and lands on the typed field
the runners read — the exact step where the full flag surface used to be
dropped in the TS lineage.
"""

from __future__ import annotations

from induscode.boot import tokenize_invocation


class TestTokenizeInvocationFlagProjection:
    def test_carries_the_model_selector_onto_model_id(self) -> None:
        assert (
            tokenize_invocation(["--model", "anthropic/claude-sonnet-4-5"]).model_id
            == "anthropic/claude-sonnet-4-5"
        )
        assert tokenize_invocation(["-m", "openai/gpt-5.1"]).model_id == "openai/gpt-5.1"

    def test_carries_account_thinking_cwd(self) -> None:
        inv = tokenize_invocation(
            ["--account", "work", "--thinking", "high", "--cwd", "/repo"]
        )
        assert inv.account == "work"
        assert inv.thinking == "high"
        assert inv.cwd == "/repo"

    def test_carries_system_and_append_system(self) -> None:
        inv = tokenize_invocation(
            ["--system", "You are terse.", "--append-system", "Use bullets."]
        )
        assert inv.system == "You are terse."
        assert inv.append_system == "Use bullets."

    def test_carries_tools_allow_list_and_no_tools(self) -> None:
        assert tokenize_invocation(["--tools", "read,bash"]).tools == ("read", "bash")
        assert tokenize_invocation(["--no-tools"]).no_tools is True

    def test_carries_repeated_mcp_endpoints(self) -> None:
        assert tokenize_invocation(["--mcp", "/srv/a", "--mcp", "/srv/b"]).mcp == (
            "/srv/a",
            "/srv/b",
        )

    def test_carries_resume_and_continue(self) -> None:
        assert tokenize_invocation(["--resume"]).resume is True
        assert tokenize_invocation(["-r"]).resume is True
        assert tokenize_invocation(["--continue"]).continue_latest is True
        assert tokenize_invocation(["-c"]).continue_latest is True

    def test_flags_list_models_with_and_without_a_substring_filter(self) -> None:
        filtered = tokenize_invocation(["--list-models", "claude"])
        assert filtered.list_models is True
        assert filtered.list_models_filter == "claude"

        bare = tokenize_invocation(["--list-models"])
        assert bare.list_models is True
        assert bare.list_models_filter is None

    def test_routes_a_positional_prompt_to_repl_and_print_to_oneshot(self) -> None:
        interactive = tokenize_invocation(["hi there"])
        assert interactive.mode == "repl"
        assert interactive.prompt == "hi there"

        print_mode = tokenize_invocation(["--print", "hi"])
        assert print_mode.mode == "oneshot"

    def test_leaves_unset_flags_none_no_spurious_fields(self) -> None:
        inv = tokenize_invocation(["hello"])
        assert inv.account is None
        assert inv.thinking is None
        assert inv.system is None
        assert inv.tools is None
        assert inv.resume is None
        assert inv.continue_latest is None
        assert inv.list_models is None
