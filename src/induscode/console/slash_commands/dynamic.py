"""Dynamic slash commands — capability cards and prompt templates as registry
rows.

Port of TS ``src/console/slash/commands/dynamic.ts``. The static catalog
(``.builtins``) is hand-maintained, but two command families are *discovered*
rather than written by hand: the Agent-Skills capability cards
(:class:`~induscode.briefing.SkillCard` rows loaded from ``SKILL.md`` files)
and the user/project prompt templates (:class:`~induscode.briefing.Macro`
rows loaded from ``*.md`` macro files). This module turns whatever was
discovered into ordinary :class:`~induscode.console_slash.SlashCommand` rows
so they sit in the same registry as the built-ins, complete the same way,
and resolve through the same dispatcher.

Two row shapes are produced:

- ``/skill:<name>`` — invoking it submits an Agent-Skills *invocation block*
  (``<skill name="…" location="…">body</skill>``) as a normal turn, which is
  exactly what the agent loop recognises to load and run that skill. The
  trailing argument string becomes the skill body, so ``/skill:commit tidy
  the diff`` runs the ``commit`` card against "tidy the diff".
- ``/<template-name>`` — invoking it expands the macro body against the
  trailing arguments (the single-pass ``$arg`` model from the briefing
  layer) and submits the result as a normal turn.

Both return a :class:`~induscode.console_slash.Prompt` outcome so the
dispatcher hands the produced text to the conductor as a turn; neither
reaches into a backend the console does not own. When nothing was
discovered, :func:`build_dynamic_commands` returns an empty list, so
splicing it into the catalog is always safe.

Port delta (locked): per the uniform calling convention every generated
``run`` is ``async def``; the TS optional-fields source bag becomes the
frozen :class:`DynamicCommandSources` dataclass with empty-tuple defaults.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from induscode.briefing import Macro, SkillCard, apply_macros
from induscode.console_slash import Prompt, SlashCommand, SlashContext, SlashOutcome

__all__ = [
    "DynamicCommandSources",
    "build_dynamic_commands",
    "clamp_summary",
    "skill_invocation_block",
]


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DynamicCommandSources:
    """The discovered material a dynamic catalog is built from.

    Both fields default to empty: a caller that only loaded skills passes
    ``DynamicCommandSources(skills=…)``, one that only loaded templates
    passes ``DynamicCommandSources(templates=…)``, and a caller with neither
    passes nothing and gets back ``[]``.
    """

    # Capability cards discovered from `SKILL.md` files.
    skills: tuple[SkillCard, ...] = ()
    # Prompt templates discovered from `*.md` macro files.
    templates: tuple[Macro, ...] = ()


#: The namespace prefix every skill command answers to.
SKILL_PREFIX: Final = "skill:"

#: Trim a one-line summary down to a length the completion window can show.
SUMMARY_BUDGET: Final = 88

#: Whitespace-run collapser for the one-line summary.
_WHITESPACE_RUNS: Final = re.compile(r"\s+")


def clamp_summary(text: str) -> str:
    """Cap a description to :data:`SUMMARY_BUDGET`, suffixing an ellipsis
    when cut."""
    one_line = _WHITESPACE_RUNS.sub(" ", text).strip()
    if len(one_line) <= SUMMARY_BUDGET:
        return one_line
    return one_line[: SUMMARY_BUDGET - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Skill-invocation block
# ---------------------------------------------------------------------------


def _escape_attr(value: str) -> str:
    """Escape the XML attribute-significant characters for the opener tag."""
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def skill_invocation_block(card: SkillCard, body: str) -> str:
    """Render the Agent-Skills invocation block for a card and an optional
    body.

    The opener carries the card ``name`` and its on-disk ``location`` so the
    agent loop can locate and read the full instructions; the body (the
    user's trailing argument) sits between the opener and ``</skill>``. A
    bare invocation produces a block with an empty body — the skill still
    runs, just without a task message.

    :param card: the capability card to invoke
    :param body: the trailing user message the skill should act on (may be
        empty)
    """
    opener = (
        f'<skill name="{_escape_attr(card.name)}" '
        f'location="{_escape_attr(card.location)}">'
    )
    return f"{opener}\n{body}\n</skill>"


def _skill_command(card: SkillCard) -> SlashCommand:
    """Build the ``/skill:<name>`` row for one capability card.

    Its ``run`` mints the invocation block against the trailing argument
    string and returns it as a ``prompt`` outcome, so the dispatcher submits
    it as a turn.

    :param card: the capability card to expose
    """

    async def run(ctx: SlashContext) -> SlashOutcome:
        body = ctx.args.strip()
        return Prompt(text=skill_invocation_block(card, body))

    return SlashCommand(
        name=f"{SKILL_PREFIX}{card.name}",
        summary=clamp_summary(card.description),
        run=run,
        family="skill",
        takes_args=True,
    )


# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------


def _template_command(macro: Macro) -> SlashCommand:
    """Build the ``/<template-name>`` row for one prompt-template macro.

    Its ``run`` expands the macro body against the trailing argument string
    via the single-pass ``$arg`` resolver and returns the expansion as a
    ``prompt`` outcome.

    :param macro: the prompt template to expose
    """

    async def run(ctx: SlashContext) -> SlashOutcome:
        return Prompt(text=apply_macros(macro.body, ctx.args))

    return SlashCommand(
        name=macro.name,
        summary=clamp_summary(macro.description),
        run=run,
        family="template",
        takes_args=True,
    )


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def build_dynamic_commands(
    sources: DynamicCommandSources | None = None,
) -> list[SlashCommand]:
    """Project discovered skills and templates into command rows.

    Skill rows are listed first (namespaced under ``skill:``), then the
    template rows. A name claimed by an earlier row — including any of the
    static built-ins a caller will concatenate these ahead of — is the
    registry's problem to reject at assembly time; this function only
    suppresses *self*-collisions so a template whose name duplicates another
    template (first wins) cannot crash the build. When no sources are
    supplied the result is an empty list, never an error.

    :param sources: the discovered skills and templates
    :returns: the dynamic command rows, skills first then templates
    """
    resolved = sources if sources is not None else DynamicCommandSources()
    rows: list[SlashCommand] = []
    claimed: set[str] = set()

    for card in resolved.skills:
        command = _skill_command(card)
        if command.name in claimed:
            continue
        claimed.add(command.name)
        rows.append(command)

    for macro in resolved.templates:
        if macro.name in claimed:
            continue
        claimed.add(macro.name)
        rows.append(_template_command(macro))

    return rows
