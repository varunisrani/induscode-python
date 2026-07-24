"""Settings contract — the typed surface of the user-tunable preferences an
interactive coding-agent session reads at startup and while it runs.

This module declares *only* shapes and frozen defaults — no I/O, no store, no
filesystem. It is the single place every preference key is named, typed, and
given a fallback. The two-tier store (:mod:`.manager`) is written against the
:class:`Preferences` record declared here, and any console surface that
toggles a preference reads its value through the same record.

Design stance
-------------
- Every field is optional (``None`` plays the TS ``undefined`` "key not
  present" role — no preference legally holds null as a real value) so a
  partially-written file is a legal :class:`Preferences` value; the store
  fills the gaps from :data:`DEFAULT_PREFERENCES` when a reader asks for a
  concrete value.
- Reasoning-effort vocabulary is borrowed from the framework
  (``indusagi.agent.ThinkingLevel``) rather than re-declared, so the agent
  and the UI speak the same words.
- The other small string unions (the colour scheme is a free string, while
  :data:`EscapeAction` / :data:`DeliveryMode` are pinned) name the surfaces a
  console reads.

Port notes (TS ``src/settings/contract.ts``)
--------------------------------------------
- The TS ``Preferences`` interface (23 optional camelCase keys) becomes a
  frozen dataclass with snake_case fields. The on-disk JSON keeps the TS
  camelCase spelling verbatim — a settings file written by the TS agent reads
  back unchanged — and the explicit :data:`FIELD_TO_JSON_KEY` /
  :data:`JSON_TO_FIELD_KEY` maps are the single place the two spellings are
  tied together (no mechanical case converter to silently drift).
- List-typed values are tuples so :data:`DEFAULT_PREFERENCES` is deeply
  immutable and safe to share without a defensive copy (the TS record relied
  on ``Object.freeze`` plus discipline).
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from types import MappingProxyType
from typing import Any, Final, Literal, TypeAlias, TypeGuard, get_args

from indusagi.agent import ThinkingLevel

__all__ = [
    "DEFAULT_PREFERENCES",
    "DELIVERY_MODES",
    "DeliveryMode",
    "ESCAPE_ACTIONS",
    "EscapeAction",
    "FIELD_TO_JSON_KEY",
    "JSON_TO_FIELD_KEY",
    "Preferences",
    "SETTING_KEYS",
    "SettingKey",
    "ThinkingLevel",
    "canonical_key",
    "is_delivery_mode",
    "is_escape_action",
]


# ---------------------------------------------------------------------------
# Narrow vocabularies
# ---------------------------------------------------------------------------

#: What a double-tap of the escape key does in the interactive console.
#:
#: - ``tree``  — open the turn history as a navigable tree of branches.
#: - ``fork``  — open the prior-turn picker to branch off an earlier turn.
#: - ``clear`` — wipe the composer buffer.
#:
#: The legacy ``rewind`` / ``branch`` aliases are still accepted and treated
#: as ``fork`` / ``tree`` respectively, so an older preference file keeps
#: working. They are part of the type but not of :data:`ESCAPE_ACTIONS`.
EscapeAction: TypeAlias = Literal["tree", "fork", "clear", "rewind", "branch"]

#: Every canonical :data:`EscapeAction` value (legacy aliases excluded), as a
#: frozen tuple for menus and guards.
ESCAPE_ACTIONS: Final[tuple[EscapeAction, ...]] = ("tree", "fork", "clear")


def is_escape_action(value: object) -> TypeGuard[EscapeAction]:
    """Narrow an arbitrary value to a known (canonical) :data:`EscapeAction`."""
    return isinstance(value, str) and value in ESCAPE_ACTIONS


#: How a queue of pending turns (steering corrections or follow-up prompts)
#: is drained back into the run.
#:
#: - ``all``           — release every queued turn at once on the next handoff.
#: - ``one-at-a-time`` — release a single queued turn per handoff.
DeliveryMode: TypeAlias = Literal["all", "one-at-a-time"]

#: Every :data:`DeliveryMode` value, as a frozen tuple for menus and guards.
DELIVERY_MODES: Final[tuple[DeliveryMode, ...]] = ("all", "one-at-a-time")


def is_delivery_mode(value: object) -> TypeGuard[DeliveryMode]:
    """Narrow an arbitrary value to a known :data:`DeliveryMode`."""
    return isinstance(value, str) and value in DELIVERY_MODES


# ---------------------------------------------------------------------------
# Preference record
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Preferences:
    """Every preference an interactive coding-agent session reads, as one
    flat, fully-optional record.

    A value of this type may be all-``None`` (a brand-new install), a sparse
    project override, or a fully-populated snapshot — all three are legal.
    Concrete reads always go through the store, which layers the project file
    over the global file over :data:`DEFAULT_PREFERENCES`, so a reader never
    sees ``None`` for a key with a default.
    """

    # Named colour scheme the console renders with (e.g. "midnight").
    colour_scheme: str | None = None
    # Whether inline image content is rendered in the transcript.
    show_images: bool | None = None
    # Whether the model's reasoning / thinking text is shown as it streams.
    show_reasoning: bool | None = None
    # When True, the reasoning block is folded away even if the model emits one.
    hide_thinking: bool | None = None
    # Whether oversized images are shrunk to fit before reaching a provider.
    image_auto_resize: bool | None = None
    # When True, image content is withheld from providers entirely.
    block_images: bool | None = None
    # Whether discovered skills are surfaced as their own slash commands.
    enable_skill_commands: bool | None = None
    # How queued steering corrections are released back into the run.
    steering_mode: DeliveryMode | None = None
    # How queued follow-up prompts are released back into the run.
    follow_up_mode: DeliveryMode | None = None
    # Prefer a condensed changelog after the console updates itself.
    collapse_changelog: bool | None = None
    # Reveal the terminal's own cursor instead of the software-drawn caret.
    show_hardware_cursor: bool | None = None
    # Horizontal padding, in columns, around the prompt editor.
    editor_padding_x: int | None = None
    # Glob / id patterns selecting picker models; empty means all.
    enabled_models: tuple[str, ...] | None = None
    # Provider id the session defaults to when none is named.
    default_provider: str | None = None
    # Model id the session opens with under ``default_provider``.
    default_model: str | None = None
    # Reasoning effort the session requests by default.
    default_thinking_level: ThinkingLevel | None = None
    # Suppress the banner / tips shown on a normal interactive launch.
    quiet_startup: bool | None = None
    # The last product version whose full masthead the user has already seen;
    # the banner auto-condenses when this equals the running version.
    last_seen_version: str | None = None
    # Opt-in static colour-sweep flourish tinting the startup wordmark.
    logo_sweep: bool | None = None
    # When set, motion-flavoured flourishes (e.g. the logo sweep) are off.
    reduced_motion: bool | None = None
    # Whether the window-budget manager compacts the transcript automatically.
    auto_compact: bool | None = None
    # What a double-escape does in the console.
    double_escape_action: EscapeAction | None = None
    # Extension-package sources the launcher installs (npm / git / local).
    extension_packages: tuple[str, ...] | None = None


#: The set of legal preference keys (snake_case field names), as a Literal
#: union — the Python analogue of the TS ``keyof Preferences``.
SettingKey: TypeAlias = Literal[
    "colour_scheme",
    "show_images",
    "show_reasoning",
    "hide_thinking",
    "image_auto_resize",
    "block_images",
    "enable_skill_commands",
    "steering_mode",
    "follow_up_mode",
    "collapse_changelog",
    "show_hardware_cursor",
    "editor_padding_x",
    "enabled_models",
    "default_provider",
    "default_model",
    "default_thinking_level",
    "quiet_startup",
    "last_seen_version",
    "logo_sweep",
    "reduced_motion",
    "auto_compact",
    "double_escape_action",
    "extension_packages",
]

#: Every preference key, as a frozen tuple for iteration and validation
#: (derived from :data:`SettingKey` so the two can never drift).
SETTING_KEYS: Final[tuple[str, ...]] = get_args(SettingKey)


# ---------------------------------------------------------------------------
# Field ↔ JSON-key alias maps
# ---------------------------------------------------------------------------

#: Explicit snake_case-field → camelCase-JSON-key map, in declaration order.
#: The on-disk spelling is the TS one, kept verbatim; this map is the single
#: tie between the two namings.
FIELD_TO_JSON_KEY: Final[MappingProxyType[str, str]] = MappingProxyType(
    {
        "colour_scheme": "colourScheme",
        "show_images": "showImages",
        "show_reasoning": "showReasoning",
        "hide_thinking": "hideThinking",
        "image_auto_resize": "imageAutoResize",
        "block_images": "blockImages",
        "enable_skill_commands": "enableSkillCommands",
        "steering_mode": "steeringMode",
        "follow_up_mode": "followUpMode",
        "collapse_changelog": "collapseChangelog",
        "show_hardware_cursor": "showHardwareCursor",
        "editor_padding_x": "editorPaddingX",
        "enabled_models": "enabledModels",
        "default_provider": "defaultProvider",
        "default_model": "defaultModel",
        "default_thinking_level": "defaultThinkingLevel",
        "quiet_startup": "quietStartup",
        "last_seen_version": "lastSeenVersion",
        "logo_sweep": "logoSweep",
        "reduced_motion": "reducedMotion",
        "auto_compact": "autoCompact",
        "double_escape_action": "doubleEscapeAction",
        "extension_packages": "extensionPackages",
    }
)

#: The reverse map: camelCase JSON key → snake_case field name.
JSON_TO_FIELD_KEY: Final[MappingProxyType[str, str]] = MappingProxyType(
    {json_key: field for field, json_key in FIELD_TO_JSON_KEY.items()}
)


def canonical_key(key: str) -> str:
    """Normalise a preference key to its canonical snake_case field name.

    Accepts either the snake_case field name (the Python surface) or the
    camelCase JSON spelling (the on-disk surface). Raises :class:`KeyError`
    for anything else, so a typo is a loud error rather than a silent miss.
    """
    if key in FIELD_TO_JSON_KEY:
        return key
    field = JSON_TO_FIELD_KEY.get(key)
    if field is not None:
        return field
    raise KeyError(f"unknown preference key: {key!r}")


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

#: The fallback value for every preference, used whenever neither the project
#: nor the global tier supplies a key.
#:
#: Frozen (and tuple-valued where the TS used arrays) so it can be shared
#: without a defensive copy. Every field carries a concrete (non-``None``)
#: value — the analogue of the TS ``Required<Preferences>`` — which is what
#: lets a typed reader resolve a guaranteed result. Values are the TS
#: fallbacks, verbatim.
DEFAULT_PREFERENCES: Final[Preferences] = Preferences(
    colour_scheme="default",
    show_images=True,
    show_reasoning=True,
    hide_thinking=False,
    image_auto_resize=True,
    block_images=False,
    enable_skill_commands=True,
    steering_mode="all",
    follow_up_mode="all",
    collapse_changelog=False,
    show_hardware_cursor=False,
    editor_padding_x=1,
    enabled_models=(),
    default_provider="anthropic",
    default_model="",
    default_thinking_level="medium",
    quiet_startup=False,
    last_seen_version="",
    logo_sweep=False,
    reduced_motion=False,
    auto_compact=True,
    double_escape_action="clear",
    extension_packages=(),
)


def _default_value(field: str) -> Any:
    """The concrete default for one canonical field name."""
    return getattr(DEFAULT_PREFERENCES, field)


# The dataclass, the SettingKey union, and the alias map must always describe
# the same 23-key set, and the defaults must be fully populated; assert it
# once at import so a drift is an immediate, loud error (the Python analogue
# of the TS `Required<Preferences>` / `keyof` constraints).
_FIELD_NAMES = {field.name for field in fields(Preferences)}
assert set(SETTING_KEYS) == _FIELD_NAMES, "SettingKey must match Preferences fields"
assert set(FIELD_TO_JSON_KEY) == _FIELD_NAMES, "alias map must cover Preferences fields"
assert len(JSON_TO_FIELD_KEY) == len(FIELD_TO_JSON_KEY), "alias map must be one-to-one"
assert all(
    _default_value(name) is not None for name in SETTING_KEYS
), "DEFAULT_PREFERENCES must populate every key"
