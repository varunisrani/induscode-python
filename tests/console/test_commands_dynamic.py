"""Dynamic command group — focused tests.

Port of TS ``src/console/slash/commands/dynamic.test.ts``. The builder turns
discovered capability cards and prompt-template macros into ``SlashCommand``
rows. Each row's ``run`` is driven against a scripted ``SlashContext`` so
its produced outcome (a ``prompt`` carrying the skill invocation block or
the expanded template) is asserted directly.

Port adaptations: every ``run`` is awaited (the locked uniform-async
convention); the TS optional source bag is the frozen
``DynamicCommandSources`` dataclass; the context fake carries only the
``args`` field the rows read (the TS cast-to-``SlashContext`` trick, done
honestly with a real frozen context over no-op callables).
"""

from __future__ import annotations

from induscode.briefing import Macro, SkillCard, SkillFrontmatter
from induscode.console.slash_commands.dynamic import (
    DynamicCommandSources,
    build_dynamic_commands,
)
from induscode.console_slash import Prompt, SlashContext

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def skill(name: str, description: str = "a test skill") -> SkillCard:
    return SkillCard(
        name=name,
        description=description,
        body="# instructions",
        location=f"/abs/{name}/SKILL.md",
        origin="project",
        frontmatter=SkillFrontmatter(name=name, description=description),
    )


def macro(name: str, body: str) -> Macro:
    return Macro(
        name=name,
        description=f"the {name} template (project)",
        body=body,
        origin="project",
        source=f"/abs/{name}.md",
    )


def ctx(args: str) -> SlashContext:
    """A ``SlashContext`` carrying only the argument string the rows read."""
    return SlashContext(
        args=args,
        conductor=object(),
        dispatch=lambda event: None,
        open_modal=lambda kind, payload=None: None,
        close_modal=lambda: None,
        request_exit=lambda: None,
        set_status=lambda status: None,
        set_buffer=lambda text: None,
        append_block=lambda block: None,
    )


# ---------------------------------------------------------------------------
# Empty / absent sources
# ---------------------------------------------------------------------------


class TestBuildDynamicCommands:
    def test_returns_nothing_when_nothing_is_discoverable(self) -> None:
        assert build_dynamic_commands() == []
        assert build_dynamic_commands(DynamicCommandSources()) == []
        assert (
            build_dynamic_commands(DynamicCommandSources(skills=(), templates=()))
            == []
        )

    def test_lists_skills_first_then_templates(self) -> None:
        rows = build_dynamic_commands(
            DynamicCommandSources(
                skills=(skill("alpha"),),
                templates=(macro("beta", "hi"),),
            )
        )
        assert [r.name for r in rows] == ["skill:alpha", "beta"]
        assert rows[0].family == "skill"
        assert rows[1].family == "template"

    def test_suppresses_self_colliding_names_first_wins(self) -> None:
        rows = build_dynamic_commands(
            DynamicCommandSources(
                skills=(skill("dup"), skill("dup")),
                templates=(macro("t", "x"), macro("t", "y")),
            )
        )
        assert [r.name for r in rows] == ["skill:dup", "t"]


# ---------------------------------------------------------------------------
# Skill rows
# ---------------------------------------------------------------------------


class TestSkillRows:
    async def test_submits_an_invocation_block_with_name_location_and_body(
        self,
    ) -> None:
        (row,) = build_dynamic_commands(
            DynamicCommandSources(skills=(skill("commit-helper"),))
        )
        out = await row.run(ctx("tidy the staged diff"))
        assert isinstance(out, Prompt)
        assert out.kind == "prompt"
        assert '<skill name="commit-helper"' in out.text
        assert 'location="/abs/commit-helper/SKILL.md"' in out.text
        assert "tidy the staged diff" in out.text
        assert "</skill>" in out.text

    async def test_escapes_attribute_significant_characters(self) -> None:
        (row,) = build_dynamic_commands(DynamicCommandSources(skills=(skill("a&b"),)))
        out = await row.run(ctx(""))
        assert isinstance(out, Prompt)
        assert 'name="a&amp;b"' in out.text


# ---------------------------------------------------------------------------
# Template rows
# ---------------------------------------------------------------------------


class TestTemplateRows:
    async def test_expands_positional_placeholders_against_the_tail(self) -> None:
        (row,) = build_dynamic_commands(
            DynamicCommandSources(templates=(macro("review", "Review $1 for $2 issues."),))
        )
        out = await row.run(ctx("auth.ts security"))
        assert out == Prompt(text="Review auth.ts for security issues.")

    async def test_expands_arguments_to_the_whole_tail(self) -> None:
        (row,) = build_dynamic_commands(
            DynamicCommandSources(templates=(macro("echo", "You said: $ARGUMENTS"),))
        )
        out = await row.run(ctx("one two three"))
        assert out == Prompt(text="You said: one two three")
