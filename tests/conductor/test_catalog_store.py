"""Conductor catalog + transcript-store tests (M2 wave 1).

Port of the catalog/matcher/store/serialize-relevant coverage from the TS
suites (``conductor.test.ts`` / ``submit.test.ts`` exercised these through the
conductor; the scoring fixtures here are written directly from the TS
``matcher.ts`` scoring rules). Everything is hermetic: catalogs are built from
injected :class:`CatalogSource` stubs, stores run over :func:`memory_backend`
(plus one ``tmp_path`` pass over :func:`fs_backend`), and no network or real
home directory is ever touched.

Pinned behaviour:

- **Catalog tolerant gate** — malformed provider records are DROPPED, never
  raised on (# parity: the TS zod gate drops invalid cards); a provider whose
  enumeration throws is simply absent; the live catalog excludes ``mock``.
- **Matcher scoring** — pin 1000 / exact-canonical 900 / exact-id 800 /
  provider 600 / glob 400 / substring 200, tie bonus
  ``max(0, 40 - min(slack, 40)) (+3 reasoning)``, deterministic lexical
  tie-break.
- **Transcript tree** — append/branch/fork/reset/replay, head-line precedence
  on load, deepest-leaf recovery when the head line is missing.
- **NDJSON round-trip** — every message shape (the three LLM roles, the four
  agent custom kinds, and a dict-shaped note) survives encode → parse intact
  through the one message⇄dict codec in ``serialize.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from indusagi.agent import (
    BashExecutionMessage,
    BranchSummaryMessage,
    CompactionSummaryMessage,
    CustomMessage,
)
from indusagi.ai import (
    AssistantMessage,
    ImageContent,
    TextContent,
    ThinkingContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    create_zero_usage,
)

from induscode.conductor.catalog import (
    CatalogCard,
    CatalogSource,
    ModelCatalog,
    canonical_id,
    to_card_ref,
)
from induscode.conductor.contract import MatchQuery, SessionHead, TranscriptEntry
from induscode.conductor.matcher import ModelMatcher
from induscode.conductor.serialize import (
    branch_to_llm_messages,
    encode_entry,
    encode_head,
    import_legacy_text,
    message_from_dict,
    message_to_dict,
    parse_session_text,
    resolve_legacy_messages,
    role_for_message,
)
from induscode.conductor.transcript_store import (
    TranscriptClock,
    TranscriptStore,
    fs_backend,
    memory_backend,
    replay,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def raw_model(
    model_id: str,
    provider: str = "mock",
    *,
    name: str | None = None,
    reasoning: bool = False,
    input: list[str] | None = None,
    context_window: int | None = 200_000,
    **extra: Any,
) -> dict[str, Any]:
    """A throwaway raw model record in the shape the catalog gate reads.

    Only the fields the gate + normalizer touch need to be present; unknown
    extras are tolerated by design.
    """
    record: dict[str, Any] = {
        "id": model_id,
        "name": name if name is not None else model_id,
        "provider": provider,
        "reasoning": reasoning,
        "input": input if input is not None else ["text"],
        **extra,
    }
    if context_window is not None:
        record["contextWindow"] = context_window
    return record


def source_of(models_by_provider: dict[str, list[Any]]) -> CatalogSource:
    """A stub CatalogSource over a provider → raw-records table."""
    return CatalogSource(
        providers=lambda: list(models_by_provider.keys()),
        models=lambda provider: models_by_provider.get(provider, []),
    )


def fixture_matcher() -> ModelMatcher:
    """The scoring-fixture catalog, written from the TS matcher rules."""
    table = {
        "anthropic": [
            raw_model(
                "claude-sonnet-4",
                "anthropic",
                name="Claude Sonnet 4",
                reasoning=True,
                input=["text", "image"],
            ),
            raw_model("claude-haiku-3", "anthropic", name="Claude Haiku 3"),
        ],
        "openai": [
            raw_model("gpt-5", "openai", name="GPT-5", reasoning=True),
            raw_model("gpt-5-giant-preview", "openai", name="GPT-5 Giant Preview", reasoning=True),
            raw_model("sonnet", "openai", name="Sonnet"),
        ],
        "prov": [
            raw_model("aaa", "prov"),
            raw_model("aab", "prov"),
        ],
        "mock": [
            raw_model("r-model-x", "mock", reasoning=True),
            raw_model("n-model-x", "mock"),
        ],
    }
    return ModelMatcher(ModelCatalog(source_of(table)))


def seq_clock() -> TranscriptClock:
    """Deterministic id/timestamp source: n-0001, n-0002, … (sortable)."""
    counter = {"n": 0}

    def next_id() -> str:
        counter["n"] += 1
        return f"n-{counter['n']:04d}"

    return TranscriptClock(id=next_id, now=lambda: "2026-06-11T00:00:00.000Z")


def user_msg(text: str, ts: int = 1) -> UserMessage:
    return UserMessage(content=(TextContent(text=text),), timestamp=ts)


def assistant_msg(text: str, ts: int = 2) -> AssistantMessage:
    return AssistantMessage(
        content=(
            ThinkingContent(thinking="hmm"),
            TextContent(text=text),
            ToolCall(id="call-1", name="read", arguments={"path": "/tmp/x"}),
        ),
        api="anthropic-messages",
        provider="anthropic",
        model="claude-sonnet-4",
        usage=create_zero_usage(),
        stopReason="toolUse",
        timestamp=ts,
    )


def tool_result_msg(ts: int = 3) -> ToolResultMessage:
    return ToolResultMessage(
        toolCallId="call-1",
        toolName="read",
        content=(TextContent(text="file body"), ImageContent(data="aGk=", mimeType="image/png")),
        isError=False,
        timestamp=ts,
    )


# ---------------------------------------------------------------------------
# Catalog — tolerant gate + lookup pipeline
# ---------------------------------------------------------------------------


class TestCatalogGate:
    def test_valid_records_normalize(self) -> None:
        catalog = ModelCatalog(
            source_of(
                {
                    "anthropic": [
                        raw_model(
                            "claude-sonnet-4",
                            "anthropic",
                            name="Claude Sonnet 4",
                            reasoning=True,
                            input=["text", "image"],
                            context_window=200_000,
                        )
                    ]
                }
            )
        )
        assert catalog.size == 1
        card = catalog.get("anthropic/claude-sonnet-4")
        assert card is not None
        assert card.id == canonical_id("anthropic", "claude-sonnet-4")
        assert card.provider == "anthropic"
        assert card.modelId == "claude-sonnet-4"
        assert card.name == "Claude Sonnet 4"
        assert card.reasoning is True
        assert card.acceptsImages is True
        assert card.contextTokens == 200_000

    def test_malformed_records_dropped_never_raise(self) -> None:
        # parity: the TS zod gate DROPS invalid cards; it never throws.
        bad: list[Any] = [
            {"name": "no id", "provider": "p"},  # missing id
            {"id": "", "name": "empty id", "provider": "p"},  # empty id
            {"id": "x1", "name": "", "provider": "p"},  # empty name
            {"id": "x2", "name": "n", "provider": ""},  # empty provider
            {"id": "x3", "name": "n"},  # missing provider
            {"id": "x4", "name": "n", "provider": "p", "reasoning": "yes"},  # non-bool
            {"id": "x5", "name": "n", "provider": "p", "reasoning": None},  # null fails optional
            {"id": "x6", "name": "n", "provider": "p", "input": "text"},  # not an array
            {"id": "x7", "name": "n", "provider": "p", "input": [1, 2]},  # non-string items
            {"id": "x8", "name": "n", "provider": "p", "contextWindow": "big"},  # non-number
            {"id": 42, "name": "n", "provider": "p"},  # non-string id
            None,  # not a record at all
            "garbage",
        ]
        catalog = ModelCatalog(source_of({"p": [*bad, raw_model("good", "p")]}))
        assert catalog.size == 1
        assert catalog.has("p/good")

    def test_optional_fields_absent_default(self) -> None:
        catalog = ModelCatalog(
            source_of({"p": [{"id": "bare", "name": "Bare", "provider": "p"}]})
        )
        card = catalog.get("p/bare")
        assert card is not None
        assert card.reasoning is False
        assert card.acceptsImages is False
        assert card.contextTokens == 0

    def test_throwing_provider_is_simply_absent(self) -> None:
        def models(provider: str) -> list[Any]:
            if provider == "broken":
                raise RuntimeError("cannot enumerate")
            return [raw_model("ok", "fine")]

        catalog = ModelCatalog(
            CatalogSource(providers=lambda: ["broken", "fine"], models=models)
        )
        assert catalog.providers() == ["fine"]
        assert catalog.size == 1

    def test_dedupe_by_canonical_id_first_wins(self) -> None:
        first = raw_model("m", "p", name="First")
        second = raw_model("m", "p", name="Second")
        catalog = ModelCatalog(source_of({"p": [first, second]}))
        assert catalog.size == 1
        card = catalog.get("p/m")
        assert card is not None and card.name == "First"
        assert card.model is first  # raw record retained verbatim

    def test_framework_model_dataclass_passes_gate(self) -> None:
        from indusagi.ai import Model, ModelCost

        model = Model(
            id="m-real",
            name="Real",
            api="anthropic-messages",
            provider="anthropic",
            baseUrl="https://example.invalid",
            reasoning=True,
            input=("text", "image"),
            cost=ModelCost(input=0, output=0, cacheRead=0, cacheWrite=0),
            contextWindow=100_000,
            maxTokens=8192,
        )
        catalog = ModelCatalog(source_of({"anthropic": [model]}))
        card = catalog.get("anthropic/m-real")
        assert card is not None
        assert card.acceptsImages is True
        assert card.contextTokens == 100_000
        assert card.model is model


class TestCatalogLookup:
    def test_get_bare_model_id_when_unambiguous(self) -> None:
        catalog = ModelCatalog(
            source_of({"a": [raw_model("only-here", "a")], "b": [raw_model("other", "b")]})
        )
        card = catalog.get("only-here")
        assert card is not None and card.provider == "a"

    def test_get_bare_model_id_ambiguous_is_none(self) -> None:
        catalog = ModelCatalog(
            source_of({"a": [raw_model("shared", "a")], "b": [raw_model("shared", "b")]})
        )
        assert catalog.get("shared") is None
        assert catalog.has("shared") is False
        assert catalog.has("a/shared") is True

    def test_by_provider_and_providers_in_scan_order(self) -> None:
        catalog = ModelCatalog(
            source_of(
                {
                    "z-first": [raw_model("m1", "z-first"), raw_model("m2", "z-first")],
                    "a-second": [raw_model("m3", "a-second")],
                }
            )
        )
        assert catalog.providers() == ["z-first", "a-second"]
        assert [c.modelId for c in catalog.by_provider("z-first")] == ["m1", "m2"]
        assert catalog.by_provider("missing") == []
        assert len(catalog.all()) == 3

    def test_to_card_ref_projection(self) -> None:
        catalog = ModelCatalog(source_of({"p": [raw_model("m", "p", reasoning=True)]}))
        card = catalog.get("p/m")
        assert card is not None
        ref = to_card_ref(card)
        assert (ref.id, ref.provider, ref.modelId, ref.name, ref.reasoning) == (
            "p/m",
            "p",
            "m",
            "m",
            True,
        )

    def test_refreshed_returns_fresh_catalog(self) -> None:
        table: dict[str, list[Any]] = {"p": [raw_model("m1", "p")]}
        catalog = ModelCatalog(source_of(table))
        table["p"].append(raw_model("m2", "p"))
        rebuilt = catalog.refreshed(source_of(table))
        assert catalog.size == 1
        assert rebuilt.size == 2
        assert rebuilt is not catalog

    def test_live_catalog_excludes_mock_provider(self) -> None:
        # parity: the framework's mock echo provider must never surface live.
        live = ModelCatalog()
        assert "mock" not in live.providers()
        assert live.get("mock/mock-default") is None


# ---------------------------------------------------------------------------
# Matcher — scoring fixtures from the TS rules
# ---------------------------------------------------------------------------


class TestMatcherScoring:
    def test_exact_canonical_beats_everything_else(self) -> None:
        ref = fixture_matcher().resolve("anthropic/claude-sonnet-4")
        assert ref is not None and ref.id == "anthropic/claude-sonnet-4"

    def test_exact_model_id(self) -> None:
        ref = fixture_matcher().resolve("claude-haiku-3")
        assert ref is not None and ref.id == "anthropic/claude-haiku-3"

    def test_exact_model_id_beats_alias_substring(self) -> None:
        # "sonnet" is an exact modelId on openai/sonnet (800) and a substring
        # of anthropic/claude-sonnet-4 (200): the exact id must win.
        ref = fixture_matcher().resolve("sonnet")
        assert ref is not None and ref.id == "openai/sonnet"

    def test_provider_scoped_prefix_and_bare_slug(self) -> None:
        matcher = fixture_matcher()
        by_prefix = matcher.resolve("anthropic/")
        by_slug = matcher.resolve("ANTHROPIC")  # case-folded
        assert by_prefix is not None and by_prefix.provider == "anthropic"
        assert by_slug is not None and by_slug.provider == "anthropic"
        # Within the tier the reasoning +3 nudge prefers sonnet over haiku
        # (equal-length ids leave slack identical).
        assert by_prefix.id == "anthropic/claude-sonnet-4"

    def test_glob_pattern_scopes_to_provider(self) -> None:
        ref = fixture_matcher().resolve("anthropic/claude-*")
        assert ref is not None and ref.provider == "anthropic"

    def test_glob_star_does_not_cross_slash(self) -> None:
        # `*` compiles to [^/]*: a bare "claude-*" matches the modelId probe,
        # but a slash-less "anthropic*" cannot swallow "/claude-sonnet-4" to
        # match the canonical id — and no weaker probe fires for it either.
        matcher = fixture_matcher()
        ref = matcher.resolve("claude-*")
        assert ref is not None and ref.provider == "anthropic"
        assert matcher.resolve("anthropic*") is None  # `*` never bridges "/"

    def test_glob_question_mark_and_char_class(self) -> None:
        matcher = fixture_matcher()
        ref = matcher.resolve("claude-?aiku-3")
        assert ref is not None and ref.id == "anthropic/claude-haiku-3"
        ref = matcher.resolve("claude-[h]aiku-3")
        assert ref is not None and ref.id == "anthropic/claude-haiku-3"

    def test_alias_substring_case_folded(self) -> None:
        ref = fixture_matcher().resolve("GIANT")
        assert ref is not None and ref.id == "openai/gpt-5-giant-preview"

    def test_no_match_returns_none(self) -> None:
        assert fixture_matcher().resolve("zzz-not-a-model") is None

    def test_pin_resolves_directly(self) -> None:
        ref = fixture_matcher().resolve(
            MatchQuery(provider="anthropic", modelId="claude-haiku-3")
        )
        assert ref is not None and ref.id == "anthropic/claude-haiku-3"

    def test_pin_failing_constraint_yields_none(self) -> None:
        # The pinned card exists but fails the reasoning gate; the residual
        # field is emptied by the same gate, so resolution fails outright.
        ref = fixture_matcher().resolve(
            MatchQuery(provider="anthropic", modelId="claude-haiku-3", reasoning=True)
        )
        assert ref is None

    def test_capability_gates_filter_the_field(self) -> None:
        matcher = fixture_matcher()
        ref = matcher.resolve(MatchQuery(pattern="claude", reasoning=True))
        assert ref is not None and ref.id == "anthropic/claude-sonnet-4"
        ref = matcher.resolve(MatchQuery(pattern="claude", supportsImageInput=True))
        assert ref is not None and ref.id == "anthropic/claude-sonnet-4"

    def test_empty_pattern_default_prefers_reasoning(self) -> None:
        matcher = fixture_matcher()
        ref = matcher.resolve(MatchQuery(provider="anthropic"))
        assert ref is not None and ref.id == "anthropic/claude-sonnet-4"
        # A field with no reasoning card falls back to the leading survivor.
        ref = matcher.resolve(MatchQuery(provider="prov"))
        assert ref is not None and ref.id == "prov/aaa"

    def test_tie_bonus_tighter_id_wins(self) -> None:
        # Both gpt cards substring-match "gpt"; the shorter id has less slack.
        ref = fixture_matcher().resolve("gpt")
        assert ref is not None and ref.id == "openai/gpt-5"

    def test_tie_bonus_reasoning_nudge_beats_lexical(self) -> None:
        # Equal tier and slack: mock/r-model-x (reasoning, +3) must beat
        # mock/n-model-x even though "n…" sorts lexically first.
        ref = fixture_matcher().resolve("model-x")
        assert ref is not None and ref.id == "mock/r-model-x"

    def test_deterministic_lexical_tie_break(self) -> None:
        # prov/aaa and prov/aab: same tier, same slack, same reasoning —
        # canonical id lexical order decides.
        ref = fixture_matcher().resolve("prov/aa")
        assert ref is not None and ref.id == "prov/aaa"

    def test_resolve_all_ranked_best_first(self) -> None:
        refs = fixture_matcher().resolve_all("gpt")
        assert [r.id for r in refs] == ["openai/gpt-5", "openai/gpt-5-giant-preview"]
        # No pattern: every constraint survivor, unscored.
        everyone = fixture_matcher().resolve_all(MatchQuery(provider="openai"))
        assert [r.id for r in everyone] == [
            "openai/gpt-5",
            "openai/gpt-5-giant-preview",
            "openai/sonnet",
        ]

    def test_string_input_lifts_to_query(self) -> None:
        matcher = fixture_matcher()
        assert matcher.resolve("gpt-5") == matcher.resolve(MatchQuery(pattern="gpt-5"))

    def test_resolve_card_returns_full_card(self) -> None:
        card = fixture_matcher().resolve_card("anthropic/claude-sonnet-4")
        assert isinstance(card, CatalogCard)
        assert card.acceptsImages is True
        assert card.contextTokens == 200_000


# ---------------------------------------------------------------------------
# Serialize — role derivation + the message ⇄ dict codec
# ---------------------------------------------------------------------------


class TestRoleForMessage:
    @pytest.mark.parametrize(
        ("message", "expected"),
        [
            (user_msg("hi"), "user"),
            (assistant_msg("yo"), "assistant"),
            (tool_result_msg(), "tool"),
            (CompactionSummaryMessage(summary="s", tokensBefore=10, timestamp=1), "condense"),
            (BranchSummaryMessage(summary="s", fromId="n-1", timestamp=1), "condense"),
            # Custom / bash / dict-shaped messages all file as notes.
            (CustomMessage(customType="memo", content="x", display=False, timestamp=1), "note"),
            (
                BashExecutionMessage(
                    command="ls", output="", exitCode=0, cancelled=False, truncated=False, timestamp=1
                ),
                "note",
            ),
            ({"role": "appNote", "body": "dict-shaped"}, "note"),
            ({"no": "role"}, "note"),
        ],
    )
    def test_role_mapping(self, message: Any, expected: str) -> None:
        assert role_for_message(message) == expected


class TestMessageCodec:
    def test_to_dict_writes_role_tag_and_drops_none(self) -> None:
        encoded = message_to_dict(user_msg("hello"))
        assert encoded["role"] == "user"
        assert encoded["content"] == [{"type": "text", "text": "hello"}]
        assert "textSignature" not in encoded["content"][0]  # None dropped
        asst = message_to_dict(assistant_msg("yo"))
        assert "errorMessage" not in asst  # None dropped, like JSON.stringify
        assert asst["content"][2] == {
            "type": "toolCall",
            "id": "call-1",
            "name": "read",
            "arguments": {"path": "/tmp/x"},
        }

    @pytest.mark.parametrize(
        "message",
        [
            user_msg("plain parts"),
            UserMessage(content="bare string form", timestamp=7),
            assistant_msg("full assistant"),
            tool_result_msg(),
            BashExecutionMessage(
                command="echo hi",
                output="hi",
                exitCode=0,
                cancelled=False,
                truncated=True,
                timestamp=4,
                fullOutputPath="/tmp/full.log",
            ),
            CustomMessage(customType="memo", content="remember", display=True, timestamp=5),
            BranchSummaryMessage(summary="took a detour", fromId="n-2", timestamp=6),
            CompactionSummaryMessage(summary="squashed", tokensBefore=1234, timestamp=7),
        ],
    )
    def test_round_trip_every_known_shape(self, message: Any) -> None:
        rebuilt = message_from_dict(json.loads(json.dumps(message_to_dict(message))))
        assert rebuilt == message
        assert type(rebuilt) is type(message)

    def test_unknown_role_dict_passes_through(self) -> None:
        note = {"role": "appNote", "body": "keep me", "nested": {"k": [1, 2]}}
        rebuilt = message_from_dict(json.loads(json.dumps(message_to_dict(note))))
        assert rebuilt == note
        assert isinstance(rebuilt, dict)


class TestEnvelope:
    def test_encode_entry_envelope_fields(self) -> None:
        entry = TranscriptEntry(
            id="n-1",
            parent=None,
            role="user",
            content=user_msg("hi"),
            createdAt="2026-06-11T00:00:00.000Z",
            meta={"label": "first"},
        )
        line = json.loads(encode_entry(entry))
        assert line["schema"] == "indus/transcript@1"
        assert line["kind"] == "entry"
        assert line["id"] == "n-1"
        assert line["prev"] is None  # conductor vocabulary, not parentId
        assert line["at"] == "2026-06-11T00:00:00.000Z"
        assert line["meta"] == {"label": "first"}
        assert line["message"]["role"] == "user"

    def test_encode_head_line(self) -> None:
        line = json.loads(encode_head(SessionHead(sessionId="s-1", leaf="n-9")))
        assert line == {
            "schema": "indus/transcript@1",
            "kind": "head",
            "sessionId": "s-1",
            "leaf": "n-9",
        }

    def test_parse_is_tolerant_and_last_head_wins(self) -> None:
        head_a = encode_head(SessionHead(sessionId="s", leaf="n-1"))
        head_b = encode_head(SessionHead(sessionId="s", leaf="n-2"))
        entry = encode_entry(
            TranscriptEntry(id="n-1", parent=None, role="user", content=user_msg("hi"), createdAt="t")
        )
        text = "\n".join(
            [
                head_a,
                "",  # blank line skipped
                "not json at all {",  # malformed dropped
                json.dumps({"schema": "other/schema@9", "kind": "entry", "id": "x"}),  # ignored
                json.dumps({"schema": "indus/transcript@1", "kind": "entry"}),  # missing fields
                entry,
                head_b,  # last head wins
            ]
        )
        parsed = parse_session_text("s", text)
        assert parsed.head == SessionHead(sessionId="s", leaf="n-2")
        assert [e.id for e in parsed.entries] == ["n-1"]
        assert parsed.entries[0].content == user_msg("hi")

    def test_parse_without_head_yields_none_head(self) -> None:
        entry = encode_entry(
            TranscriptEntry(id="n-1", parent=None, role="user", content=user_msg("hi"), createdAt="t")
        )
        parsed = parse_session_text("s", entry)
        assert parsed.head is None

    def test_parse_explicit_null_leaf_head(self) -> None:
        parsed = parse_session_text("s", encode_head(SessionHead(sessionId="s", leaf=None)))
        assert parsed.head == SessionHead(sessionId="s", leaf=None)


class TestFrameworkDelegation:
    def legacy_text(self) -> str:
        lines = [
            {"type": "session", "version": 3, "id": "legacy-1", "timestamp": "2026-01-01T00:00:00.000Z", "cwd": "/tmp"},
            {
                "type": "message",
                "id": "aaaa1111",
                "parentId": None,
                "timestamp": "2026-01-01T00:00:01.000Z",
                "message": {"role": "user", "content": "hello", "timestamp": 1},
            },
            {
                "type": "model_change",
                "id": "bbbb2222",
                "parentId": "aaaa1111",
                "timestamp": "2026-01-01T00:00:02.000Z",
                "provider": "anthropic",
                "modelId": "claude-sonnet-4",
            },
            {
                "type": "message",
                "id": "cccc3333",
                "parentId": "bbbb2222",
                "timestamp": "2026-01-01T00:00:03.000Z",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "hi there"}],
                    "api": "anthropic-messages",
                    "provider": "anthropic",
                    "model": "claude-sonnet-4",
                    "usage": message_to_dict(create_zero_usage()),
                    "stopReason": "stop",
                    "timestamp": 2,
                },
            },
        ]
        return "\n".join(json.dumps(line) for line in lines)

    def test_import_legacy_text_maps_message_entries_only(self) -> None:
        entries = import_legacy_text(self.legacy_text())
        assert [e.id for e in entries] == ["aaaa1111", "cccc3333"]
        # Tree links preserved verbatim (the model_change node keeps its slot
        # in the parent chain — the import does not re-link around it).
        assert entries[0].parent is None
        assert entries[1].parent == "bbbb2222"
        assert [e.role for e in entries] == ["user", "assistant"]
        assert all(e.meta == {"importedFrom": "message"} for e in entries)
        # The carried message stays in the framework loader's representation.
        assert entries[0].content["content"] == "hello"

    def test_resolve_legacy_messages_delegates_to_framework(self, tmp_path: Path) -> None:
        file = tmp_path / "legacy.jsonl"
        file.write_text(self.legacy_text() + "\n", encoding="utf-8")
        messages = resolve_legacy_messages(str(file))
        assert len(messages) == 2
        assert messages[0]["role"] == "user"
        assert messages[1]["role"] == "assistant"

    def test_branch_to_llm_messages_folds_custom_kinds(self) -> None:
        entries = [
            TranscriptEntry(id="n-1", parent=None, role="user", content=user_msg("hi"), createdAt="t"),
            TranscriptEntry(
                id="n-2",
                parent="n-1",
                role="note",
                content=CustomMessage(customType="memo", content="remember", display=False, timestamp=9),
                createdAt="t",
            ),
            TranscriptEntry(
                id="n-3",
                parent="n-2",
                role="note",
                content=BashExecutionMessage(
                    command="ls",
                    output="x",
                    exitCode=0,
                    cancelled=False,
                    truncated=False,
                    timestamp=9,
                    excludeFromContext=True,  # `!!` form: dropped from context
                ),
                createdAt="t",
            ),
        ]
        llm = branch_to_llm_messages(entries)
        assert len(llm) == 2  # excluded bash entry vanished
        assert llm[0] == user_msg("hi")
        assert isinstance(llm[1], UserMessage)  # custom folded to user text


# ---------------------------------------------------------------------------
# TranscriptStore — tree mechanics
# ---------------------------------------------------------------------------


class TestStoreTree:
    async def test_append_advances_head_and_links_parents(self) -> None:
        store = TranscriptStore("sess-1", clock=seq_clock())
        first = await store.append(user_msg("one"))
        second = await store.append(assistant_msg("two"))
        assert first.parent is None
        assert second.parent == first.id
        assert store.head == SessionHead(sessionId="sess-1", leaf=second.id)
        assert store.size == 2
        assert [e.role for e in store.path_to()] == ["user", "assistant"]
        assert store.messages() == [user_msg("one"), assistant_msg("two")]
        assert store.get(first.id) is first

    async def test_role_override_and_meta(self) -> None:
        store = TranscriptStore("sess-roles")
        note = await store.append({"role": "appNote", "body": "x"}, "note", {"origin": "test"})
        assert note.role == "note"
        assert note.meta == {"origin": "test"}

    async def test_branch_at_forks_without_rewriting_history(self) -> None:
        store = TranscriptStore("fork-sess", clock=seq_clock())
        a = await store.append(user_msg("a"))
        b = await store.append(assistant_msg("b"))
        await store.branch_at(a.id)
        assert store.head.leaf == a.id
        c = await store.append(user_msg("c (fork)"))
        assert c.parent == a.id  # sibling of b — both children of a
        assert [e.id for e in store.path_to()] == [a.id, c.id]
        # The abandoned branch is still intact and addressable.
        assert [e.id for e in store.path_to(b.id)] == [a.id, b.id]
        assert store.size == 3

    async def test_branch_at_unknown_node_raises(self) -> None:
        store = TranscriptStore("sess-x")
        with pytest.raises(ValueError, match='unknown node "nope"'):
            await store.branch_at("nope")

    async def test_reset_starts_a_new_root(self) -> None:
        store = TranscriptStore("sess-reset", clock=seq_clock())
        a = await store.append(user_msg("a"))
        await store.reset()
        assert store.head.leaf is None
        assert store.path_to() == []
        b = await store.append(user_msg("b"))
        assert b.parent is None  # a brand-new root
        assert store.get(a.id) is not None  # old nodes kept

    async def test_start_new_session_drops_nodes_keeps_old_file(self) -> None:
        backend = memory_backend()
        store = TranscriptStore("old-sess", backend=backend, clock=seq_clock())
        await store.append(user_msg("kept on disk"))
        store.start_new_session("new-sess")
        assert store.session_id == "new-sess"
        assert store.size == 0 and store.messages() == []
        nxt = await store.append(user_msg("fresh root"))
        assert nxt.parent is None
        # The old session's backing data is left intact.
        old = TranscriptStore("old-sess", backend=backend)
        assert await old.load() is True
        assert old.messages() == [user_msg("kept on disk")]

    async def test_state_is_swapped_not_mutated(self) -> None:
        store = TranscriptStore("sess-imm")
        before = store.state()
        await store.append(user_msg("x"))
        after = store.state()
        assert after is not before  # new value, not in-place mutation
        assert len(before.nodes) == 0 and len(after.nodes) == 1

    def test_replay_reducer_is_pure(self) -> None:
        entries = [
            TranscriptEntry(id="n-1", parent=None, role="user", content=user_msg("a"), createdAt="t"),
            TranscriptEntry(id="n-2", parent="n-1", role="assistant", content=assistant_msg("b"), createdAt="t"),
        ]
        one = replay("s", entries, "n-2")
        two = replay("s", entries, "n-2")
        assert one == two
        assert one.head == SessionHead(sessionId="s", leaf="n-2")
        assert list(one.nodes) == ["n-1", "n-2"]
        # Idempotent under duplicate ids: later entries overwrite earlier.
        dup = replay("s", [*entries, entries[0]], "n-2")
        assert len(dup.nodes) == 2

    def test_path_to_breaks_on_corrupt_parent_loop(self) -> None:
        store = TranscriptStore("loop-sess")
        looped = [
            TranscriptEntry(id="n-1", parent="n-2", role="user", content=user_msg("a"), createdAt="t"),
            TranscriptEntry(id="n-2", parent="n-1", role="user", content=user_msg("b"), createdAt="t"),
        ]
        store._state = replay("loop-sess", looped, "n-2")  # noqa: SLF001 — corrupt-state probe
        chain = store.path_to()
        assert [e.id for e in chain] == ["n-1", "n-2"]  # terminated, not infinite


# ---------------------------------------------------------------------------
# TranscriptStore — persistence round-trips
# ---------------------------------------------------------------------------


class TestStorePersistence:
    async def test_ndjson_round_trip_all_message_shapes(self) -> None:
        backend = memory_backend()
        store = TranscriptStore("rt-sess", backend=backend, clock=seq_clock())
        appended = [
            await store.append(user_msg("hello")),
            await store.append(assistant_msg("doing things")),
            await store.append(tool_result_msg()),
            await store.append(
                BashExecutionMessage(
                    command="ls", output="files", exitCode=0, cancelled=False, truncated=False, timestamp=5
                )
            ),
            await store.append(
                CustomMessage(customType="memo", content="remember", display=True, timestamp=6)
            ),
            # A dict-shaped note payload survives as a dict.
            await store.append({"role": "appNote", "body": "dict note"}, "note", {"pin": True}),
        ]
        reopened = TranscriptStore("rt-sess", backend=backend)
        assert await reopened.load() is True
        assert reopened.size == len(appended)
        assert reopened.path_to() == appended  # full entry equality incl. content
        assert reopened.head.leaf == appended[-1].id
        assert [e.role for e in reopened.path_to()] == [
            "user",
            "assistant",
            "tool",
            "note",
            "note",
            "note",
        ]
        # Round-tripped contents are real dataclasses again (except the note).
        assert isinstance(reopened.path_to()[1].content, AssistantMessage)
        assert isinstance(reopened.path_to()[5].content, dict)

    async def test_branch_head_line_survives_reload(self) -> None:
        backend = memory_backend()
        store = TranscriptStore("head-sess", backend=backend, clock=seq_clock())
        a = await store.append(user_msg("a"))
        await store.append(assistant_msg("b"))
        await store.branch_at(a.id)  # rewrites the file with a head line
        reopened = TranscriptStore("head-sess", backend=backend)
        assert await reopened.load() is True
        # The head line wins over deepest-leaf recovery: leaf is a, not b.
        assert reopened.head.leaf == a.id
        assert reopened.size == 2

    async def test_deepest_leaf_recovery_without_head_line(self) -> None:
        backend = memory_backend()
        # A file with entry lines only (hand-edited / legacy-imported): chain
        # n1 → n2 → n3 plus a shallower sibling n4 under n1.
        mk = lambda id, parent: encode_entry(  # noqa: E731
            TranscriptEntry(id=id, parent=parent, role="user", content=user_msg(id), createdAt="t")
        )
        for line in (mk("n1", None), mk("n2", "n1"), mk("n3", "n2"), mk("n4", "n1")):
            await backend.append("rec-sess", line)
        store = TranscriptStore("rec-sess", backend=backend)
        assert await store.load() is True
        assert store.head.leaf == "n3"  # the deepest chain wins
        assert [e.id for e in store.path_to()] == ["n1", "n2", "n3"]

    async def test_deepest_leaf_tie_breaks_by_latest_id(self) -> None:
        backend = memory_backend()
        mk = lambda id, parent: encode_entry(  # noqa: E731
            TranscriptEntry(id=id, parent=parent, role="user", content=user_msg(id), createdAt="t")
        )
        # Two depth-2 leaves under the same root: b2 > a2 lexically.
        for line in (mk("root", None), mk("a2", "root"), mk("b2", "root")):
            await backend.append("tie-sess", line)
        store = TranscriptStore("tie-sess", backend=backend)
        assert await store.load() is True
        assert store.head.leaf == "b2"

    async def test_load_missing_session_returns_false(self) -> None:
        store = TranscriptStore("ghost", backend=memory_backend())
        assert await store.load() is False

    async def test_open_classmethod(self) -> None:
        backend = memory_backend()
        seeded = TranscriptStore("opened", backend=backend, clock=seq_clock())
        await seeded.append(user_msg("hi"))
        found = await TranscriptStore.open("opened", backend=backend)
        assert found is not None and found.size == 1
        assert await TranscriptStore.open("nothing-here", backend=backend) is None

    async def test_fs_backend_round_trip(self, tmp_path: Path) -> None:
        backend = fs_backend(str(tmp_path))
        store = TranscriptStore("disk-sess", backend=backend, clock=seq_clock())
        a = await store.append(user_msg("on disk"))
        await store.append(assistant_msg("reply"))
        path = Path(store.locate())
        assert path == tmp_path / "disk-sess.ndjson"
        assert path.exists()
        assert len(path.read_text(encoding="utf-8").strip().split("\n")) == 2

        await store.branch_at(a.id)  # rewrite path: head line + entries
        text = path.read_text(encoding="utf-8")
        assert json.loads(text.split("\n")[0])["kind"] == "head"

        reopened = await TranscriptStore.open("disk-sess", backend=fs_backend(str(tmp_path)))
        assert reopened is not None
        assert reopened.head.leaf == a.id
        assert reopened.size == 2
        # A session id with no file behind it reads as absent.
        assert await TranscriptStore.open("absent", backend=backend) is None

    async def test_clock_injection_is_deterministic(self) -> None:
        store = TranscriptStore("clock-sess", clock=seq_clock())
        first = await store.append(user_msg("a"))
        second = await store.append(user_msg("b"))
        assert (first.id, second.id) == ("n-0001", "n-0002")
        assert first.createdAt == "2026-06-11T00:00:00.000Z"
