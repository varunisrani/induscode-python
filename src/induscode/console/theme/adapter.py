"""Theme adapter binding — the single boundary where the console's semantic
tokens become concrete terminal colours.

Port of TS ``src/console/theme/adapter.ts``. The framework renders colour
through a :class:`~indusagi.react_ink.ThemeAdapter` (TS-name alias
``InkThemeAdapter``): a flat ``colors`` mapping plus Rich-backed
``color(key, text)`` / ``background(key, …)`` / ``dim`` / ``muted`` painters,
all produced by ``create_theme_adapter(name, colors)``. The framework
components look colours up by *their* key vocabulary (``accent``, ``error``,
``success``, ``warning``, ``borderMuted``, ``bashBorder``, ``userMessage``,
``customMessage``, ``text``, ``dim``, ``muted``). This module is the one
place those framework keys are populated — each from a console
:class:`~induscode.console.contract.ThemeTokens` role — so the rest of the
console never speaks the framework's key names and the framework never sees a
console role name. The key strings are kept VERBATIM from TS (camelCase):
they are the framework's wire vocabulary, not Python identifiers.

Port delta (locked; analysis 02 §5): the Python boundary call is
``create_theme_bundle``, which yields the adapter **plus** a
``textual.theme.Theme`` (every key/role as a CSS variable like
``$user-message`` / ``$diff-added-bg``) and a Pygments style — so registering
the four schemes as Textual Themes gives live preview-before-commit for free.
:func:`theme_adapter` is kept for parity (the TS boundary) and for tests that
only need the painter surface.
"""

from __future__ import annotations

from indusagi.react_ink import (
    InkThemeAdapter,
    ThemeBundle,
    create_theme_adapter,
    create_theme_bundle,
)

from ..contract import ThemeTokens

__all__ = [
    "framework_colors",
    "theme_adapter",
    "theme_bundle",
]


# ---------------------------------------------------------------------------
# Framework colour-key projection
# ---------------------------------------------------------------------------


def framework_colors(tokens: ThemeTokens) -> dict[str, str]:
    """Project the console's semantic tokens onto the framework's colour-key
    mapping.

    The keys here are the framework's own (the names its react-ink components
    pass to ``theme.color(...)`` / ``theme.background(...)``), each filled
    from a console role. The framework's ``create_theme_adapter`` falls back
    gracefully for any key it asks for that is absent, but we populate every
    key the shipped components are known to request so nothing degrades to a
    default grey.

    .. code-block:: text

        framework key   ← console role
        --------------    ------------------------------------------------
        text            ← body_text      (default foreground / fallback)
        dim             ← muted_text     (the adapter's dim() source)
        muted           ← muted_text     (the adapter's muted() source)
        accent          ← signal         (primary accent highlight)
        borderMuted     ← quiet_frame    (de-emphasised borders/separators)
        bashBorder      ← frame          (the bash-block border tone)
        userMessage     ← prompt_surface (user-turn background tint)
        customMessage   ← card_accent    (custom/plugin message tint)
        success         ← affirm
        warning         ← caution
        error           ← alarm
        info            ← notice         (informational status tone)
        highlight       ← ink_text       (high-contrast on-accent text)

    Plus the markdown / diff / syntax-highlight role keys the framework's
    rich render path (``theme.role(...)`` / ``theme.role_background(...)``)
    resolves. These key names match the framework adapter's default
    role → key map exactly (``DEFAULT_ROLE_KEYS``), so the styled transcript,
    colored diffs, and fenced-code highlighting resolve their colours
    straight from the console's derived tokens:

    .. code-block:: text

        codeInline      ← code_inline       (inline code foreground)
        heading         ← heading           (markdown heading foreground)
        blockquoteBar   ← blockquote_bar    (dim quote bar)
        diffAddedBg     ← diff_added_bg     (added-line background tint)
        diffRemovedBg   ← diff_removed_bg   (removed-line background tint)
        diffAddedText   ← diff_added_text   (added foreground / ``+``)
        diffRemovedText ← diff_removed_text (removed foreground / ``-``)
        synKeyword      ← syn_keyword       (syntax: keywords)
        synString       ← syn_string        (syntax: strings)
        synNumber       ← syn_number        (syntax: numbers)
        synComment      ← syn_comment       (syntax: comments)
        synType         ← syn_type          (syntax: types / classes)

    :param tokens: the derived semantic token map for a scheme
    :returns: a flat colour mapping keyed by the framework's vocabulary
    """
    return {
        "text": tokens.body_text,
        "dim": tokens.muted_text,
        "muted": tokens.muted_text,
        "accent": tokens.signal,
        "borderMuted": tokens.quiet_frame,
        "bashBorder": tokens.frame,
        "userMessage": tokens.prompt_surface,
        "customMessage": tokens.card_accent,
        "success": tokens.affirm,
        "warning": tokens.caution,
        "error": tokens.alarm,
        "info": tokens.notice,
        "highlight": tokens.ink_text,
        # Rich-render role keys (match the framework adapter's default role
        # map).
        "codeInline": tokens.code_inline,
        "heading": tokens.heading,
        "blockquoteBar": tokens.blockquote_bar,
        "diffAddedBg": tokens.diff_added_bg,
        "diffRemovedBg": tokens.diff_removed_bg,
        "diffAddedText": tokens.diff_added_text,
        "diffRemovedText": tokens.diff_removed_text,
        "synKeyword": tokens.syn_keyword,
        "synString": tokens.syn_string,
        "synNumber": tokens.syn_number,
        "synComment": tokens.syn_comment,
        "synType": tokens.syn_type,
    }


def theme_adapter(scheme_name: str, tokens: ThemeTokens) -> InkThemeAdapter:
    """Build the framework :class:`~indusagi.react_ink.InkThemeAdapter` for a
    scheme from its tokens.

    The TS boundary call: derive the framework colour mapping from the
    console's semantic tokens, then hand it to ``create_theme_adapter`` under
    the scheme's name. The full Python boundary is :func:`theme_bundle`,
    which wraps this same projection.

    :param scheme_name: the scheme identity, used as the adapter's ``name``
    :param tokens: the derived semantic token map for that scheme
    :returns: the Rich-backed framework adapter
    """
    return create_theme_adapter(scheme_name, framework_colors(tokens))


def theme_bundle(scheme_name: str, tokens: ThemeTokens, *, dark: bool = True) -> ThemeBundle:
    """Build the full framework :class:`~indusagi.react_ink.ThemeBundle` for a
    scheme from its tokens.

    The Python boundary call (port delta; module docstring): one projection
    of the tokens through :func:`framework_colors`, handed to
    ``create_theme_bundle`` — yielding the painter adapter, the registrable
    ``textual.theme.Theme`` (CSS variables per key/role), and the Pygments
    style for fenced-code highlighting. This is the *only* place
    ``create_theme_bundle`` is invoked for a console theme.

    :param scheme_name: the scheme identity, used as the bundle's ``name``
    :param tokens: the derived semantic token map for that scheme
    :param dark: whether the scheme targets a dark terminal (Textual's
        light/dark axis)
    :returns: adapter + Textual Theme + Pygments style for the scheme
    """
    return create_theme_bundle(scheme_name, framework_colors(tokens), dark=dark)
