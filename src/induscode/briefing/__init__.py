"""Briefing subsystem — public barrel.

Re-exports the FROZEN prompt contract: the declarative system-prompt pipeline
(:class:`BriefingSection` over a :class:`BriefingContext`, composed by
:func:`compose_briefing`), the single-pass ``$arg`` macro model
(:class:`Macro`, :class:`MacroScope`, :data:`MacroToken`), and the
Agent-Skills capability cards (:class:`SkillCard` parsed from a ``SKILL.md``).

Port note: the TS barrel additionally re-exported the table-driven SGR
machine, the HTML-transcript color layer (``ExportTheme`` / ``ThemeBridge`` /
``LuminanceLut``), and the publish surface from ``briefing/contract``. In the
Python build those types belong to ``induscode.transcript_export`` (ported
separately); this barrel carries only the briefing-owned vocabulary plus the
shared :class:`BriefingFault`. Consumers import the briefing surface from
``induscode.briefing`` rather than reaching into individual modules.
"""

from .compose import BRIEFING_SECTIONS, compose_briefing
from .contract import (
    SKILL_DESCRIPTION_LIMIT,
    SKILL_NAME_LIMIT,
    AgentState,
    AgentTool,
    AllToken,
    Briefing,
    BriefingContext,
    BriefingFault,
    BriefingFaultKind,
    BriefingInputs,
    BriefingSection,
    ContextDoc,
    ImageContent,
    LiteralToken,
    Macro,
    MacroOrigin,
    MacroScope,
    MacroToken,
    MacroTokenKind,
    PositionalToken,
    SkillCard,
    SkillDiagnostic,
    SkillFrontmatter,
    SkillLoad,
    SkillOutcomeKind,
    SliceToken,
    SubagentBrief,
    TextContent,
    briefing_fault,
)
from .macros import (
    FrontmatterSplit,
    apply_macros,
    build_macro_scope,
    expand_invocation,
    load_macros,
    read_macro_file,
    resolve_tokens,
    scan_macro_body,
    set_legacy_macro_reporter,
    split_frontmatter,
)
from .skills import (
    SkillRoot,
    gather_skill_cards,
    load_skill_cards,
    model_invocable_cards,
)

__all__ = [
    "AgentState",
    "AgentTool",
    "AllToken",
    "BRIEFING_SECTIONS",
    "Briefing",
    "BriefingContext",
    "BriefingFault",
    "BriefingFaultKind",
    "BriefingInputs",
    "BriefingSection",
    "ContextDoc",
    "FrontmatterSplit",
    "ImageContent",
    "LiteralToken",
    "Macro",
    "MacroOrigin",
    "MacroScope",
    "MacroToken",
    "MacroTokenKind",
    "PositionalToken",
    "SKILL_DESCRIPTION_LIMIT",
    "SKILL_NAME_LIMIT",
    "SkillCard",
    "SkillDiagnostic",
    "SkillFrontmatter",
    "SkillLoad",
    "SkillOutcomeKind",
    "SkillRoot",
    "SliceToken",
    "SubagentBrief",
    "TextContent",
    "apply_macros",
    "briefing_fault",
    "build_macro_scope",
    "compose_briefing",
    "expand_invocation",
    "gather_skill_cards",
    "load_macros",
    "load_skill_cards",
    "model_invocable_cards",
    "read_macro_file",
    "resolve_tokens",
    "scan_macro_body",
    "set_legacy_macro_reporter",
    "split_frontmatter",
]
