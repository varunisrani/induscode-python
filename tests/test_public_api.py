"""Public-API guard (seeded at M0, extended every milestone).

Walks every module under the ``induscode`` package, imports it, and verifies
each declared ``__all__`` name actually resolves — the Python analogue of the
TS frozen-contract discipline. A new barrel that forgets an export, or an
export that vanishes, fails here first.
"""

from __future__ import annotations

import importlib
import pkgutil
import subprocess
import sys

import induscode

#: The subsystem packages the top-level barrel must re-export as lazy
#: namespaces — the Python analogue of every ``export * as <name>`` in the TS
#: ``src/index.ts``. Kept here (not imported from the barrel) so a regression
#: that silently drops one from ``_SUBSYSTEMS`` is caught.
EXPECTED_SUBSYSTEMS = (
    "addons",
    "boot",
    "briefing",
    "capability_deck",
    "channels",
    "conductor",
    "console",
    "console_slash",
    "insight",
    "kit",
    "launch",
    "runtime_bridge",
    "sessions",
    "settings",
    "transcript_export",
    "window_budget",
    "workspace",
)


def _walk_module_names() -> list[str]:
    names = ["induscode"]
    for info in pkgutil.walk_packages(induscode.__path__, prefix="induscode."):
        names.append(info.name)
    return names


def test_all_modules_import() -> None:
    names = _walk_module_names()
    assert "induscode.entry" in names
    assert "induscode.workspace" in names
    assert "induscode.workspace.brand" in names
    assert "induscode.workspace.locator" in names
    for name in names:
        importlib.import_module(name)


def test_declared_exports_resolve() -> None:
    for name in _walk_module_names():
        module = importlib.import_module(name)
        exported = getattr(module, "__all__", None)
        if exported is None:
            continue
        assert list(exported) == sorted(exported), f"{name}.__all__ not sorted"
        for symbol in exported:
            assert hasattr(module, symbol), f"{name}.__all__ names missing {symbol!r}"


def test_barrel_reexports_every_subsystem() -> None:
    """Each TS ``export * as <name>`` subsystem resolves through the barrel."""
    for name in EXPECTED_SUBSYSTEMS:
        module = getattr(induscode, name)
        assert module.__name__ == f"induscode.{name}", name
        assert module is importlib.import_module(f"induscode.{name}"), name


def test_barrel_subsystems_match_packages() -> None:
    """The barrel's lazy map stays in sync with the real subpackages on disk.

    Catches both a forgotten re-export (new package, stale barrel) and a stale
    re-export (renamed/removed package, dangling barrel entry).
    """
    on_disk = {
        info.name.removeprefix("induscode.")
        for info in pkgutil.iter_modules(induscode.__path__)
        if info.ispkg
    }
    assert set(EXPECTED_SUBSYSTEMS) == on_disk
    assert set(induscode._SUBSYSTEMS) == on_disk


def test_barrel_dir_lists_subsystems_and_version() -> None:
    listing = dir(induscode)
    assert listing == sorted(listing), "dir(induscode) not sorted"
    for name in (*EXPECTED_SUBSYSTEMS, "VERSION", "__version__"):
        assert name in listing, name


def test_unknown_attribute_raises() -> None:
    try:
        induscode.does_not_exist  # noqa: B018
    except AttributeError as exc:
        assert "does_not_exist" in str(exc)
    else:  # pragma: no cover - guard
        raise AssertionError("expected AttributeError for unknown attribute")


def test_bare_import_is_side_effect_free() -> None:
    """``import induscode`` must not eagerly drag in a subsystem or Textual.

    The barrel is PEP 562 lazy precisely so a bare import stays cheap: the
    Textual-heavy console shell (and every other subsystem) loads only when its
    attribute is first touched. Asserted in a clean subprocess so the test
    runner's already-imported modules can't mask a regression.
    """
    code = (
        "import sys\n"
        "import induscode\n"
        "loaded = sorted(\n"
        "    m for m in sys.modules\n"
        "    if m == 'textual' or m.startswith('textual.')\n"
        "    or (m.startswith('induscode.') and m not in {\n"
        "        'induscode.workspace', 'induscode.workspace.brand',\n"
        "        'induscode.workspace.locator',\n"
        "    })\n"
        ")\n"
        "print(repr(loaded))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "[]", result.stdout
