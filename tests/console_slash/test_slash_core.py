"""Slash framework — pure-module tests (M1 subset of TS ``slash.test.ts``).

Exercises the framework pieces end-to-end without a TUI, a real conductor, or
I/O:

1. Line parsing — ``parse_slash`` / ``looks_like_slash`` distinguish commands
   from bare slashes, paths, and plain prompts, and split off the argument
   tail.
2. Registry assembly — ``build_registry`` indexes names + aliases, rejects
   duplicate tokens, and the derived lookups (``match_prefix``, family
   grouping) project the catalog correctly.
3. Resolution — ``resolve_slash`` reports not-slash / match / miss.
4. Framework mechanics — the outcome dataclasses, the recorder-style
   ``SlashContext``, ``split_verb``, and the ``family_runner`` closure
   (usage on bare invocation, warn + usage on an unknown verb, dispatch with
   the argument tail).

The TS suite's section 4 ran *representative real commands* (``/help``,
``/model``, ``/clear``, ``/compact``, ``/resume``, ``/composio``,
``/memory``, ``/models-for``) through a recorder fake; those handler cases
need the M5 catalog and are deferred to M5 — here the registry/resolution
cases run against a stand-in catalog that mirrors the builtin rows' tokens,
and the family mechanics are pinned against a synthetic sub-command table.
"""

from __future__ import annotations

import dataclasses

import pytest

from indusagi.react_ink import StatusMessage, UiDisplayBlock
from induscode.console_slash import (
    FAMILY,
    HANDLED,
    Handled,
    Match,
    Miss,
    NotSlash,
    Prompt,
    SlashCommand,
    SlashContext,
    SlashLine,
    SlashOutcome,
    SubCommand,
    Unknown,
    build_registry,
    commands_in_family,
    family_runner,
    find_command,
    list_families,
    looks_like_slash,
    match_prefix,
    parse_slash,
    resolve_slash,
    split_verb,
    tokens_of,
)

# ---------------------------------------------------------------------------
# Scripted fakes
# ---------------------------------------------------------------------------


class Recorder:
    """A ``SlashContext`` built from plain recording lambdas — the Python
    twin of the TS recorder fake."""

    def __init__(self, args: str) -> None:
        self.dispatched: list[object] = []
        self.modals: list[tuple[str, object | None]] = []
        self.statuses: list[StatusMessage] = []
        self.buffers: list[str] = []
        self.blocks: list[UiDisplayBlock] = []
        self.closes = 0
        self.exits = 0

        def close_modal() -> None:
            self.closes += 1

        def request_exit() -> None:
            self.exits += 1

        self.ctx = SlashContext(
            args=args,
            conductor=object(),  # inert until the M2 conductor protocol lands
            dispatch=self.dispatched.append,
            open_modal=lambda kind, payload=None: self.modals.append((kind, payload)),
            close_modal=close_modal,
            request_exit=request_exit,
            set_status=self.statuses.append,
            set_buffer=self.buffers.append,
            append_block=self.blocks.append,
        )


async def _noop(ctx: SlashContext) -> SlashOutcome:
    return HANDLED


def _row(
    name: str,
    *,
    aliases: tuple[str, ...] = (),
    family: str | None = None,
    takes_args: bool = False,
) -> SlashCommand:
    return SlashCommand(
        name=name,
        summary=f"the /{name} command",
        run=_noop,
        aliases=aliases,
        family=family,
        takes_args=takes_args,
    )


#: A stand-in catalog mirroring the builtin rows' tokens/families that the TS
#: suite resolved against (the real catalog arrives with M5's build_catalog).
CATALOG: tuple[SlashCommand, ...] = (
    _row("clear", aliases=("reset",)),
    _row("resume", aliases=("sessions",)),
    _row("model", aliases=("models",)),
    _row(
        "models-for",
        aliases=("scoped-models",),
        family=FAMILY.scoped_models,
        takes_args=True,
    ),
    _row("help", aliases=("?",)),
    _row("memory", family=FAMILY.memory, takes_args=True),
    _row("composio", family=FAMILY.composio, takes_args=True),
)

REGISTRY = build_registry(CATALOG)


def command(name: str) -> SlashCommand:
    """Resolve a command row by canonical name, asserting it exists."""
    found = find_command(REGISTRY, name)
    assert found is not None, f"expected a command named /{name}"
    return found


# ---------------------------------------------------------------------------
# 1. Line parsing
# ---------------------------------------------------------------------------


class TestParseSlash:
    def test_recognises_a_bare_command(self) -> None:
        assert looks_like_slash("/help") is True
        assert parse_slash("/help") == SlashLine(name="help", args="")

    def test_splits_the_argument_tail_and_lower_cases_the_token(self) -> None:
        assert parse_slash("/Theme  daylight ") == SlashLine(
            name="theme", args="daylight"
        )

    def test_preserves_interior_spacing_in_the_argument_tail(self) -> None:
        assert parse_slash("/memory note buy   milk") == SlashLine(
            name="memory", args="note buy   milk"
        )

    def test_tolerates_leading_whitespace_before_the_slash(self) -> None:
        assert parse_slash("   /model") == SlashLine(name="model", args="")

    def test_rejects_a_bare_slash_a_path_and_a_plain_prompt(self) -> None:
        assert looks_like_slash("/") is False
        assert looks_like_slash("/usr/local/bin") is False
        assert looks_like_slash("hello there") is False
        assert parse_slash("/") is None
        assert parse_slash("explain this code") is None


# ---------------------------------------------------------------------------
# 2. Registry assembly
# ---------------------------------------------------------------------------


class TestBuildRegistry:
    def test_indexes_every_canonical_name_and_alias(self) -> None:
        assert REGISTRY.index.get("model") is REGISTRY.index.get("models")
        assert REGISTRY.index.get("resume") is REGISTRY.index.get("sessions")
        assert REGISTRY.index.get("?") is REGISTRY.index.get("help")

    def test_preserves_the_catalog_listing_order(self) -> None:
        assert REGISTRY.commands is CATALOG
        assert REGISTRY.commands[0].name == "clear"

    def test_throws_when_two_rows_claim_the_same_token(self) -> None:
        dup = (
            _row("a"),
            _row("b", aliases=("a",)),
        )
        with pytest.raises(ValueError, match='token "a" is claimed'):
            build_registry(dup)
        # The full message names both claimants, exactly as the TS throw did.
        with pytest.raises(
            ValueError,
            match='slash registry: token "a" is claimed by both "a" and "b"',
        ):
            build_registry(dup)

    def test_tolerates_the_same_row_re_claiming_its_own_token(self) -> None:
        # `existing is not command` — a row whose alias repeats its own name
        # is not a conflict (TS guarded `existing !== command`).
        only = _row("a", aliases=("a",))
        registry = build_registry((only,))
        assert registry.index.get("a") is only

    def test_enumerates_the_tokens_of_a_command(self) -> None:
        assert tokens_of(command("model")) == ["model", "models"]

    def test_index_is_read_only(self) -> None:
        with pytest.raises(TypeError):
            REGISTRY.index["new"] = command("model")  # type: ignore[index]


class TestMatchPrefix:
    def test_matches_names_and_aliases_deduplicating_per_command(self) -> None:
        hits = match_prefix(REGISTRY, "mo")
        names = [c.name for c in hits]
        assert "model" in names
        # a command must not appear twice even when several tokens match
        assert len(set(names)) == len(hits)

    def test_match_is_case_insensitive(self) -> None:
        assert [c.name for c in match_prefix(REGISTRY, "MO")] == [
            c.name for c in match_prefix(REGISTRY, "mo")
        ]

    def test_returns_the_whole_list_for_an_empty_partial(self) -> None:
        assert len(match_prefix(REGISTRY, "")) == len(CATALOG)

    def test_returns_nothing_for_an_unmatched_prefix(self) -> None:
        assert match_prefix(REGISTRY, "zzz") == []


class TestFamilyGrouping:
    def test_lists_the_app_families_in_catalog_order(self) -> None:
        families = list_families(REGISTRY)
        for family in ("composio", "memory", "models-for"):
            assert family in families
        # first-seen order over this catalog
        assert families == ["models-for", "memory", "composio"]

    def test_selects_the_commands_of_one_family(self) -> None:
        assert [c.name for c in commands_in_family(REGISTRY, "composio")] == [
            "composio"
        ]


# ---------------------------------------------------------------------------
# 3. Resolution
# ---------------------------------------------------------------------------


class TestResolveSlash:
    def test_reports_a_plain_prompt_as_not_slash(self) -> None:
        res = resolve_slash("just a question", REGISTRY)
        assert res == NotSlash()
        assert res.kind == "not-slash"

    def test_matches_a_command_and_carries_the_raw_args(self) -> None:
        res = resolve_slash("/memory note hello", REGISTRY)
        assert isinstance(res, Match)
        assert res.kind == "match"
        assert res.command.name == "memory"
        assert res.args == "note hello"

    def test_resolves_through_an_alias(self) -> None:
        res = resolve_slash("/models", REGISTRY)
        assert isinstance(res, Match)
        assert res.command.name == "model"

    def test_resolution_is_case_insensitive_on_the_token(self) -> None:
        res = resolve_slash("/MODELS", REGISTRY)
        assert isinstance(res, Match)
        assert res.command.name == "model"

    def test_reports_an_unknown_command_shaped_line_as_a_miss(self) -> None:
        res = resolve_slash("/nope", REGISTRY)
        assert res == Miss(name="nope")
        assert res.kind == "miss"

    def test_a_path_resolves_to_not_slash_not_a_miss(self) -> None:
        # the /usr/local/bin non-hijack case routed through the resolver
        assert resolve_slash("/usr/local/bin", REGISTRY) == NotSlash()

    def test_scoped_models_alias_resolves_to_models_for(self) -> None:
        assert command("scoped-models").name == "models-for"


# ---------------------------------------------------------------------------
# 4. Framework mechanics (outcomes, context, split_verb, family_runner)
# ---------------------------------------------------------------------------


class TestOutcomes:
    def test_kind_tags(self) -> None:
        assert Handled().kind == "handled"
        assert Prompt(text="run this").kind == "prompt"
        assert Prompt(text="run this").text == "run this"
        assert Unknown().kind == "unknown"

    def test_handled_singleton_and_value_equality(self) -> None:
        assert isinstance(HANDLED, Handled)
        assert HANDLED == Handled()

    def test_outcomes_are_frozen(self) -> None:
        with pytest.raises(dataclasses.FrozenInstanceError):
            Prompt(text="x").text = "y"  # type: ignore[misc]


class TestSplitVerb:
    def test_empty_args_yield_an_empty_verb(self) -> None:
        assert split_verb("") == ("", "")
        assert split_verb("   ") == ("", "")

    def test_single_verb_lower_cased(self) -> None:
        assert split_verb("Status") == ("status", "")

    def test_verb_and_rest_with_interior_spacing_preserved(self) -> None:
        assert split_verb("  Note buy   milk ") == ("note", "buy   milk")


class TestFamilyRunner:
    @staticmethod
    def _family(calls: list[tuple[str, str]]):
        async def note(ctx: SlashContext, rest: str) -> SlashOutcome:
            calls.append(("note", rest))
            return HANDLED

        async def show(ctx: SlashContext, rest: str) -> SlashOutcome:
            calls.append(("show", rest))
            return Prompt(text=f"show {rest}")

        return family_runner(
            "demo",
            (
                SubCommand(verb="note", describe="record a note", run=note),
                SubCommand(verb="show", describe="show notes", run=show),
            ),
        )

    async def test_a_bare_family_command_shows_its_usage(self) -> None:
        calls: list[tuple[str, str]] = []
        rec = Recorder("")
        out = await self._family(calls)(rec.ctx)
        assert out == HANDLED
        assert calls == []
        assert [s.kind for s in rec.statuses] == ["warning"]
        assert rec.statuses[0].text == (
            "/demo expects: note (record a note), show (show notes)"
        )
        assert rec.modals == []

    async def test_an_unknown_sub_command_warns_and_shows_usage(self) -> None:
        calls: list[tuple[str, str]] = []
        rec = Recorder("frobnicate")
        out = await self._family(calls)(rec.ctx)
        assert out == HANDLED
        assert calls == []
        warnings = [s for s in rec.statuses if s.kind == "warning"]
        assert len(warnings) == 2
        assert warnings[0].text == '/demo: unrecognised action "frobnicate".'
        assert "expects:" in warnings[1].text

    async def test_a_known_verb_dispatches_with_the_argument_tail(self) -> None:
        calls: list[tuple[str, str]] = []
        rec = Recorder("Note buy   milk")
        out = await self._family(calls)(rec.ctx)
        assert out == HANDLED
        assert calls == [("note", "buy   milk")]
        assert rec.statuses == []

    async def test_the_sub_command_outcome_propagates(self) -> None:
        calls: list[tuple[str, str]] = []
        rec = Recorder("show all")
        out = await self._family(calls)(rec.ctx)
        assert out == Prompt(text="show all")


class TestSlashContextRecorder:
    async def test_every_injected_action_is_observable(self) -> None:
        rec = Recorder("some args")

        async def busybody(ctx: SlashContext) -> SlashOutcome:
            ctx.dispatch({"type": "rows:set", "rows": []})
            ctx.open_modal("models")
            ctx.open_modal("plugin", {"surface": "memory"})
            ctx.close_modal()
            ctx.set_status(StatusMessage(kind="info", text="done"))
            ctx.set_buffer("prefilled")
            ctx.append_block(
                UiDisplayBlock(id="b1", title="T", markdown="**hi**", timestamp=0)
            )
            ctx.request_exit()
            return HANDLED

        out = await busybody(rec.ctx)
        assert out == HANDLED
        assert rec.ctx.args == "some args"
        assert rec.dispatched == [{"type": "rows:set", "rows": []}]
        assert rec.modals == [("models", None), ("plugin", {"surface": "memory"})]
        assert rec.closes == 1
        assert rec.statuses == [StatusMessage(kind="info", text="done")]
        assert rec.buffers == ["prefilled"]
        assert [b.title for b in rec.blocks] == ["T"]
        assert rec.exits == 1

    def test_context_is_frozen(self) -> None:
        rec = Recorder("")
        with pytest.raises(dataclasses.FrozenInstanceError):
            rec.ctx.args = "other"  # type: ignore[misc]
