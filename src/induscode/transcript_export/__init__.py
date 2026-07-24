"""Transcript-export subsystem — public barrel.

The HTML transcript publisher and its supporting machinery: the table-driven
SGR painter (:func:`paint_sgr`) that turns terminal-styled output into safe
HTML spans, the :class:`ThemeBridge` that computes export colors from an
:class:`ExportTheme` via a WCAG luminance LUT, the regenerated page-shell
:data:`PAGE_SHELL` template with its ``{{TOKEN}}`` slots and :func:`fill`
helper, and :func:`publish_transcript` which renders a session transcript to
a standalone HTML document using markdown-it-py, Pygments, and the painter.

Port note: the TS build rendered with ``marked`` + ``highlight.js`` and kept
this subsystem's shared types on the briefing contract; the Python build
renders with **markdown-it-py** + **Pygments** (license notices in the
emitted page swapped accordingly) and owns its types locally in
``transcript_export/contract.py`` (only :class:`BriefingFault` stays
briefing-owned).

Consumers import the publish surface from ``induscode.transcript_export``
rather than reaching into individual modules.
"""

from .contract import (
    FALLBACK_EXPORT_THEME,
    SGR_INITIAL_STATE,
    SHELL_SLOTS,
    BriefingFault,
    BriefingFaultKind,
    ExportTheme,
    ImageContent,
    LuminanceLut,
    MessagePart,
    PublishEntry,
    PublishMessage,
    PublishOptions,
    PublishRole,
    Rgb,
    SgrCommandToken,
    SgrMutation,
    SgrState,
    SgrTextToken,
    SgrToken,
    ShellSlot,
    TextContent,
    ThemeBridge,
    ThemeMode,
    ThinkingPart,
    ToolCallPart,
    TranscriptPart,
    WidgetRender,
    briefing_fault,
)
from .publish import HIGHLIGHT_LICENSE, MARKDOWN_LICENSE, publish_transcript
from .sgr import SGR_CODE_TABLE, fold_sgr, paint_sgr, tokenize_sgr
from .template import CLIENT_SCRIPT, PAGE_SHELL, PAGE_STYLES, SlotValues, fill
from .theme_bridge import (
    DefaultThemeBridge,
    build_luminance_lut,
    create_theme_bridge,
    format_color,
    parse_color,
)

__all__ = [
    "BriefingFault",
    "BriefingFaultKind",
    "CLIENT_SCRIPT",
    "DefaultThemeBridge",
    "ExportTheme",
    "FALLBACK_EXPORT_THEME",
    "HIGHLIGHT_LICENSE",
    "ImageContent",
    "LuminanceLut",
    "MARKDOWN_LICENSE",
    "MessagePart",
    "PAGE_SHELL",
    "PAGE_STYLES",
    "PublishEntry",
    "PublishMessage",
    "PublishOptions",
    "PublishRole",
    "Rgb",
    "SGR_CODE_TABLE",
    "SGR_INITIAL_STATE",
    "SHELL_SLOTS",
    "SgrCommandToken",
    "SgrMutation",
    "SgrState",
    "SgrTextToken",
    "SgrToken",
    "ShellSlot",
    "SlotValues",
    "TextContent",
    "ThemeBridge",
    "ThemeMode",
    "ThinkingPart",
    "ToolCallPart",
    "TranscriptPart",
    "WidgetRender",
    "briefing_fault",
    "build_luminance_lut",
    "create_theme_bridge",
    "fill",
    "fold_sgr",
    "format_color",
    "paint_sgr",
    "parse_color",
    "publish_transcript",
    "tokenize_sgr",
]
