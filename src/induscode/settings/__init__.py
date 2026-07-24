"""Settings subsystem — public barrel (port of the TS ``src/settings``
barrel).

One import site for the typed :class:`Preferences` record and its
:data:`SettingKey` / :data:`EscapeAction` / :data:`DeliveryMode` /
``ThinkingLevel`` vocabularies, the frozen :data:`DEFAULT_PREFERENCES`, the
explicit snake_case ↔ camelCase alias maps, and the two-tier
:class:`PreferenceStore` reader/writer. Console surfaces and boot stages
depend on this module rather than reaching into the individual files.
"""

from .contract import (
    DEFAULT_PREFERENCES,
    DELIVERY_MODES,
    ESCAPE_ACTIONS,
    FIELD_TO_JSON_KEY,
    JSON_TO_FIELD_KEY,
    SETTING_KEYS,
    DeliveryMode,
    EscapeAction,
    Preferences,
    SettingKey,
    ThinkingLevel,
    canonical_key,
    is_delivery_mode,
    is_escape_action,
)
from .manager import PreferenceLocations, PreferenceStore

__all__ = [
    "DEFAULT_PREFERENCES",
    "DELIVERY_MODES",
    "DeliveryMode",
    "ESCAPE_ACTIONS",
    "EscapeAction",
    "FIELD_TO_JSON_KEY",
    "JSON_TO_FIELD_KEY",
    "PreferenceLocations",
    "PreferenceStore",
    "Preferences",
    "SETTING_KEYS",
    "SettingKey",
    "ThinkingLevel",
    "canonical_key",
    "is_delivery_mode",
    "is_escape_action",
]
