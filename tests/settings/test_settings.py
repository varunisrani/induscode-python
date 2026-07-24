"""Settings subsystem — unit tests (port of the TS ``settings.test.ts``,
all 10 cases).

Everything runs against a ``tmp_path`` sandbox pinned through
``PreferenceStore.at_paths`` (plus one Python-specific constructor case that
pins home/cwd through ``WorkspaceOverrides``); the real home is never read or
written. The tests pin the public store behaviour:

1. Defaults load: a store over two non-existent files resolves every key to
   its ``DEFAULT_PREFERENCES`` value.
2. Precedence: a key present in both tiers reads from the project tier, and
   a key present only globally still resolves; a corrupt project file falls
   back to defaults without raising.
3. Round-trip: a ``set`` + ``save`` writes the project file (camelCase JSON),
   and a fresh store over the same paths reads the persisted value back.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from induscode.settings import (
    DEFAULT_PREFERENCES,
    SETTING_KEYS,
    PreferenceStore,
)
from induscode.workspace import WorkspaceOverrides, create_workspace

# ---------------------------------------------------------------------------
# Temp-dir harness
# ---------------------------------------------------------------------------


@pytest.fixture
def global_path(tmp_path: Path) -> Path:
    return tmp_path / "global" / "settings.json"


@pytest.fixture
def project_path(tmp_path: Path) -> Path:
    return tmp_path / "project" / ".pindusagi" / "settings.json"


def make_store(global_path: Path, project_path: Path) -> PreferenceStore:
    """Build a store pinned to the temp-dir tiers."""
    return PreferenceStore.at_paths(global_path, project_path)


def write_json(path: Path, value: object) -> None:
    """Write a tier file as JSON, creating its parent directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def write_raw(path: Path, contents: str) -> None:
    """Write a literal string to a path, creating its parent directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Defaults load
# ---------------------------------------------------------------------------


def test_resolves_every_key_to_its_default_when_neither_file_exists(
    global_path: Path, project_path: Path
) -> None:
    s = make_store(global_path, project_path)
    # Spot checks mirroring the TS case…
    assert s.get("colour_scheme") == DEFAULT_PREFERENCES.colour_scheme
    assert s.get("show_images") == DEFAULT_PREFERENCES.show_images
    assert s.get("steering_mode") == DEFAULT_PREFERENCES.steering_mode
    assert s.get("editor_padding_x") == DEFAULT_PREFERENCES.editor_padding_x
    assert s.get("enabled_models") == DEFAULT_PREFERENCES.enabled_models
    assert s.get("default_provider") == DEFAULT_PREFERENCES.default_provider
    assert s.get("default_thinking_level") == DEFAULT_PREFERENCES.default_thinking_level
    assert s.get("auto_compact") == DEFAULT_PREFERENCES.auto_compact
    assert s.get("double_escape_action") == DEFAULT_PREFERENCES.double_escape_action
    # …and the exhaustive sweep over all 23 keys.
    for key in SETTING_KEYS:
        assert s.get(key) == getattr(DEFAULT_PREFERENCES, key), key
    # The camelCase on-disk spelling is accepted as a read alias.
    assert s.get("colourScheme") == DEFAULT_PREFERENCES.colour_scheme


def test_yields_the_full_default_snapshot_for_two_empty_tiers(
    global_path: Path, project_path: Path
) -> None:
    assert make_store(global_path, project_path).snapshot() == DEFAULT_PREFERENCES


# ---------------------------------------------------------------------------
# 2. Project overrides global
# ---------------------------------------------------------------------------


def test_reads_the_project_tier_when_a_key_is_set_in_both(
    global_path: Path, project_path: Path
) -> None:
    write_json(global_path, {"colourScheme": "global-scheme", "quietStartup": False})
    write_json(project_path, {"colourScheme": "project-scheme"})

    s = make_store(global_path, project_path)
    # Project wins where it defines the key…
    assert s.get("colour_scheme") == "project-scheme"
    # …and global is still consulted for keys the project omits.
    assert s.get("quiet_startup") is False


def test_falls_through_global_to_the_default_for_an_unset_key(
    global_path: Path, project_path: Path
) -> None:
    write_json(global_path, {"defaultProvider": "openai"})

    s = make_store(global_path, project_path)
    assert s.get("default_provider") == "openai"
    assert s.get("show_images") == DEFAULT_PREFERENCES.show_images


def test_degrades_a_corrupt_project_file_to_defaults_without_raising(
    global_path: Path, project_path: Path
) -> None:
    write_raw(project_path, "{ this is not json")

    s = make_store(global_path, project_path)
    assert s.get("colour_scheme") == DEFAULT_PREFERENCES.colour_scheme


def test_ignores_a_project_array_value_and_reads_the_global_tier(
    global_path: Path, project_path: Path
) -> None:
    write_json(global_path, {"defaultModel": "claude-x"})
    write_json(project_path, ["not", "an", "object"])

    s = make_store(global_path, project_path)
    assert s.get("default_model") == "claude-x"


# ---------------------------------------------------------------------------
# 3. set + save + reload round-trip
# ---------------------------------------------------------------------------


def test_persists_a_staged_project_change_and_reads_it_back_from_a_fresh_store(
    global_path: Path, project_path: Path
) -> None:
    writer = make_store(global_path, project_path)
    writer.set("colour_scheme", "midnight")
    writer.set("double_escape_action", "rewind")
    writer.save()

    # On disk, the keys carry the camelCase TS spelling.
    on_disk = json.loads(project_path.read_text(encoding="utf-8"))
    assert on_disk == {"colourScheme": "midnight", "doubleEscapeAction": "rewind"}

    reader = PreferenceStore.at_paths(global_path, project_path)
    assert reader.get("colour_scheme") == "midnight"
    assert reader.get("double_escape_action") == "rewind"
    # An untouched key still resolves to its default.
    assert reader.get("auto_compact") == DEFAULT_PREFERENCES.auto_compact


def test_persists_the_expanded_preference_set_across_a_fresh_store(
    global_path: Path, project_path: Path
) -> None:
    writer = make_store(global_path, project_path)
    writer.set("image_auto_resize", False)
    writer.set("block_images", True)
    writer.set("enable_skill_commands", False)
    writer.set("steering_mode", "one-at-a-time")
    writer.set("follow_up_mode", "one-at-a-time")
    writer.set("collapse_changelog", True)
    writer.set("show_hardware_cursor", True)
    writer.set("editor_padding_x", 3)
    writer.save()

    reader = PreferenceStore.at_paths(global_path, project_path)
    assert reader.get("image_auto_resize") is False
    assert reader.get("block_images") is True
    assert reader.get("enable_skill_commands") is False
    assert reader.get("steering_mode") == "one-at-a-time"
    assert reader.get("follow_up_mode") == "one-at-a-time"
    assert reader.get("collapse_changelog") is True
    assert reader.get("show_hardware_cursor") is True
    assert reader.get("editor_padding_x") == 3


def test_save_writes_the_project_tier_only_and_never_the_global_file(
    global_path: Path, project_path: Path
) -> None:
    s = make_store(global_path, project_path)
    s.set("quiet_startup", True)
    s.save()

    # The global path was never created.
    assert not global_path.exists()
    assert project_path.exists()


def test_clears_a_project_override_by_setting_it_back_to_none(
    global_path: Path, project_path: Path
) -> None:
    write_json(global_path, {"colourScheme": "global-scheme"})

    s = make_store(global_path, project_path)
    s.set("colour_scheme", "temp")
    assert s.get("colour_scheme") == "temp"
    s.set("colour_scheme", None)
    # With the project override cleared, the global tier shows through.
    assert s.get("colour_scheme") == "global-scheme"


# ---------------------------------------------------------------------------
# Constructor seam (Python-specific): from_workspace path composition
# ---------------------------------------------------------------------------


def test_from_workspace_pins_global_to_workspace_and_project_to_cwd(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    checkout = tmp_path / "checkout"
    workspace = create_workspace(
        WorkspaceOverrides(home=home, cwd=checkout, env={})
    )

    s = PreferenceStore.from_workspace(workspace, cwd=checkout)
    locations = s.paths()
    assert locations.global_path == workspace.settings_path
    assert locations.global_path == home / ".pindusagi" / "settings.json"
    assert locations.project_path == checkout / ".pindusagi" / "settings.json"
