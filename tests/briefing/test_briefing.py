"""Briefing subsystem — behavioral tests (port of ``briefing.test.ts``, all
10 cases).

Three concerns, exercised purely (the only I/O is one temp ``SKILL.md``):

1. ``compose_briefing`` — the declarative section pipeline emits the ordered
   sections rendered in this rebuild's OWN voice (we assert on our section
   headings and re-authored guidance, never on any carried-over upstream
   sentence).
2. ``scan_macro_body`` / ``apply_macros`` — the single-pass ``$arg`` scanner
   substitutes ``$name`` and ``${name}`` forms in one left-to-right scan and
   leaves unknown tokens as literal text.
3. ``load_skill_cards`` — a sample ``SKILL.md`` under a tmpdir parses into a
   validated CapabilityCard.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, cast

import pytest

from induscode.briefing import (
    BRIEFING_SECTIONS,
    AgentTool,
    BriefingContext,
    ContextDoc,
    MacroToken,
    SkillCard,
    SkillFrontmatter,
    SubagentBrief,
    apply_macros,
    build_macro_scope,
    compose_briefing,
    load_skill_cards,
    resolve_tokens,
    scan_macro_body,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _SlimTool:
    """Minimal tool descriptor for the briefing context. The pipeline only
    reads ``name`` and ``description``; the rest of the ``AgentTool`` surface
    (schema, ``execute``) is irrelevant here, so we duck-type a slim record
    (the Python analogue of the TS slim-literal cast)."""

    name: str
    description: str = ""
    label: str = ""
    parameters: Mapping[str, Any] = field(default_factory=dict)


def tool(name: str, description: str = "") -> AgentTool:
    return cast(AgentTool, _SlimTool(name=name, description=description))


# ---------------------------------------------------------------------------
# 1. compose_briefing — ordered sections in our own voice
# ---------------------------------------------------------------------------


class TestComposeBriefing:
    def test_emits_the_ordered_sections_with_reauthored_guidance(self) -> None:
        ctx = BriefingContext(
            cwd="/work/project",
            now=datetime(2026, 6, 4, 12, 0, 0, tzinfo=timezone.utc),
            tools=[
                tool("read"),
                tool("edit"),
                tool("write"),
                tool("bash"),
                tool("grep"),
                tool("todowrite"),
            ],
            subagents=[
                SubagentBrief(
                    name="reviewer", purpose="review a focused diff", when="a change is ready"
                )
            ],
            context_docs=[ContextDoc(path="AGENTS.md", body="Use two-space indent.")],
            skills=[
                SkillCard(
                    name="pdf-fill",
                    description="Fill a PDF form from a data map.",
                    body="# steps",
                    location="/work/project/.skills/pdf-fill/SKILL.md",
                    origin="project",
                    frontmatter=SkillFrontmatter(
                        name="pdf-fill", description="Fill a PDF form from a data map."
                    ),
                )
            ],
        )

        out = compose_briefing(ctx)

        # Our own section headings, in render order.
        headings = [
            "# Tools",
            "# Working guidance",
            "# Task tracking",
            "# Delegates",
            "# Project context",
            "# Skills",
        ]
        cursor = -1
        for heading in headings:
            at = out.find(heading)
            assert at > -1, f"heading {heading} present"
            assert at > cursor, f"heading {heading} after the previous one"
            cursor = at

        # Re-authored guidance — our sentences, not the upstream phrasing.
        assert "Always inspect a file with the reader before you change it" in out
        # The forbidden upstream sentence must NOT appear.
        assert "Use read to examine files before editing" not in out

        # Context inputs surface.
        assert "AGENTS.md" in out
        assert "<available_skills>" in out
        assert "pdf-fill" in out
        assert "Working directory: /work/project" in out
        assert "Current time: 2026-06-04T12:00:00.000Z" in out

    def test_gates_tool_specific_guidance_on_the_advertised_tools(self) -> None:
        # No edit tool advertised → no edit guidance, no Tools heading content
        # for it.
        out = compose_briefing(BriefingContext(tools=[tool("read")]))
        assert "Always inspect a file with the reader" in out
        assert "prefer the editor" not in out
        # A bare context with no skills/docs omits those sections entirely.
        assert "# Skills" not in out
        assert "# Project context" not in out

    def test_exposes_the_default_recipe_as_an_ordered_self_describing_array(self) -> None:
        assert len(BRIEFING_SECTIONS) > 0
        ids = [s.id for s in BRIEFING_SECTIONS]
        assert "role" in ids
        assert "guidelines" in ids
        assert "skills" in ids
        assert "footer" in ids
        # role is first, footer is last.
        assert ids[0] == "role"
        assert ids[-1] == "footer"


# ---------------------------------------------------------------------------
# 2. single-pass $arg scanner
# ---------------------------------------------------------------------------


class TestArgScannerSinglePass:
    def test_substitutes_dollar_and_brace_forms_in_one_pass_and_leaves_unknown(
        self,
    ) -> None:
        # `$1` and the brace slice `${@:2}` resolve; `$foo` is unknown and
        # survives.
        body = "deploy $1 to ${@:2} now $foo done"
        out = apply_macros(body, "web staging east")
        # $1 → web ; ${@:2} → staging east (1-based, from arg 2) ; $foo
        # untouched.
        assert out == "deploy web to staging east now $foo done"

    def test_scans_positional_all_slice_and_literal_tokens_in_a_single_stream(
        self,
    ) -> None:
        tokens: list[MacroToken] = scan_macro_body("a $1 b $@ c ${@:2:1} d $unknown")
        kinds = [t.kind for t in tokens]
        # Exactly one scan: literal runs interleaved with the recognised
        # references, and the unknown `$unknown` collapses back into a
        # trailing literal.
        assert kinds == ["literal", "positional", "literal", "all", "literal", "slice", "literal"]

        scope = build_macro_scope("one two three")
        assert resolve_tokens(tokens, scope) == "a one b one two three c two d $unknown"

    def test_treats_all_forms_as_the_joined_arguments(self) -> None:
        assert apply_macros("[$@]", "x y z") == "[x y z]"
        assert apply_macros("[$ARGUMENTS]", "x y z") == "[x y z]"
        assert apply_macros("[${@}]", "x y z") == "[x y z]"

    def test_does_not_rescan_expanded_argument_text(self) -> None:
        # The first positional argument is itself the text `$2`; a single scan
        # must substitute it verbatim and NOT re-interpret the inserted `$2`
        # as a token.
        out = apply_macros("got [$1]", "$2 literal")
        assert out == "got [$2]"

    def test_escapes_double_dollar_and_leaves_a_lone_trailing_dollar(self) -> None:
        assert apply_macros("cost $$5 for $1", "apples") == "cost $5 for apples"
        assert apply_macros("trailing $", "") == "trailing $"


# ---------------------------------------------------------------------------
# 3. load_skill_cards — parse a sample SKILL.md into a CapabilityCard
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def skills_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("briefing-skills")
    # A packaged skill: <root>/pdf-fill/SKILL.md, name matching the directory.
    skill_dir = root / "pdf-fill"
    skill_dir.mkdir(parents=True)
    md = "\n".join(
        [
            "---",
            "name: pdf-fill",
            "description: Fill a PDF form from a JSON data map and flatten the result.",
            "license: MIT",
            "allowed-tools: read, bash",
            "---",
            "",
            "# PDF fill",
            "",
            "Map fields onto the template, then flatten.",
            "",
        ]
    )
    (skill_dir / "SKILL.md").write_text(md, encoding="utf-8")
    return root


class TestLoadSkillCards:
    def test_parses_a_packaged_skill_md_into_a_validated_capability_card(
        self, skills_root: Path
    ) -> None:
        load = load_skill_cards(skills_root, "project")

        assert len(load.cards) == 1
        card = load.cards[0]
        assert card.name == "pdf-fill"
        assert "Fill a PDF form" in card.description
        assert card.origin == "project"
        assert card.location.endswith("SKILL.md")
        assert "# PDF fill" in card.body
        assert "flatten" in card.body
        # Frontmatter projected: kebab `allowed-tools` → snake_case list.
        assert card.frontmatter.license == "MIT"
        assert card.frontmatter.allowed_tools == ("read", "bash")

        # Exactly one diagnostic, and it reports the load.
        loaded = [d for d in load.diagnostics if d.kind == "loaded"]
        assert len(loaded) == 1
        assert loaded[0].location.endswith("SKILL.md")

    def test_reports_an_invalid_skill_rather_than_raising(self, skills_root: Path) -> None:
        bad = skills_root / "broken"
        bad.mkdir(parents=True, exist_ok=True)
        # Missing description → invalid, not a crash.
        (bad / "SKILL.md").write_text(
            "\n".join(["---", "name: broken", "---", "", "body"]), encoding="utf-8"
        )

        load = load_skill_cards(skills_root, "project")
        invalid = [d for d in load.diagnostics if d.kind == "invalid"]
        assert len(invalid) >= 1
        # The good card still loads.
        assert any(c.name == "pdf-fill" for c in load.cards)
