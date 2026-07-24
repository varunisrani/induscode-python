"""Addons subsystem — M3 behavioral tests (ports ``addons.test.ts``, all 9
cases, no real import, no disk for the host-pipeline cases).

Every host-pipeline test injects a fake :class:`ModuleLoader` that maps a
source path to a scripted :class:`AddonManifest`, so the full host pipeline —
discover (via ``explicit_paths``, which never touches the filesystem) → load
→ register against a fresh :class:`AddonSurface` → fold into one registry →
wire the :class:`EventDispatcher` and :class:`InterceptorChain` → collect
commands/tools — runs end-to-end without a single real import or ``stat``.

Four concerns, exercised purely (the TS suite's structure, preserved):

1. An addon that records a ``tool:before`` *observe* plus a ``chat:params``
   *transform* gets both wired: dispatching runs the observe and folds the
   transform; a ``gate`` handler can veto.
2. A :class:`ToolInterceptor` an addon registers wraps a tool call — its
   ``enter``/``exit`` straddle the execution and observe before/after.
3. Commands and tools an addon contributes are collected on the bundle.
4. Two addons compose with order preserved; a reserved action name is
   rejected as a conflict fault and dropped.

On top of the direct ports, this file pins the Python-port seams:

- the :data:`EVENT_TRAITS` key-coverage test (cross-cutting rule 1: the
  13-event ``HookEvent`` taxonomy == trait-table rows; the gate-bearing set
  is exactly ``tool:before`` / ``input:submit`` / ``compact:before``);
- one **real importlib** load: a ``tmp_path`` ``.py`` addon file under
  ``<ws>/.indus/addons`` discovers, loads, and registers through the default
  loader (plain ``import`` of installed packages works — the jiti machinery
  is gone);
- the discovery walk conventions (``*.py`` + dirs with ``__init__.py``,
  hidden entries skipped, never-throws, sorted);
- the verbatim path-hygiene helpers (``scrub_invisible`` / ``expand_path`` /
  ``resolve_path``).
"""

from __future__ import annotations

import os
import textwrap
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args

from induscode.addons import (
    AddonDiscovery,
    AddonFault,
    AddonManifest,
    AddonSurface,
    AddonTool,
    AgentToolResult,
    ArgsRewrite,
    CommandContext,
    CommandSpec,
    FrameworkHandles,
    GateDecision,
    GateHandler,
    HookEvent,
    InterceptorStage,
    ObserveHandler,
    ToolEnterContext,
    TransformHandler,
    addon_id,
    create_addon_host,
    discover_addons,
    discover_sources,
    expand_path,
    resolve_path,
    scrub_invisible,
)
from induscode.addons.dispatch import (
    EVENT_TRAITS,
    RESERVED_EVENTS,
    AddonEventDispatcher,
)

# ---------------------------------------------------------------------------
# test doubles
# ---------------------------------------------------------------------------


@dataclass
class ScriptedManifest:
    """An :class:`AddonManifest`-shaped scripted addon: a register callback
    plus the optional declared ``id`` / ``version`` the host duck-reads."""

    register_fn: Callable[[AddonSurface], None]
    id: str | None = None
    version: str | None = None

    def register(self, surface: AddonSurface) -> None:
        self.register_fn(surface)


class FakeLoader:
    """A fake :class:`ModuleLoader` that resolves a path to a scripted
    :class:`AddonManifest` from an in-memory table — no importlib, no disk.
    An unknown path raises, exercising the host's load-fault isolation."""

    def __init__(self, table: Mapping[str, AddonManifest]) -> None:
        self._table = table

    async def load(self, path: str) -> AddonManifest:
        manifest = self._table.get(path)
        if manifest is None:
            raise RuntimeError(f"no scripted addon at {path}")
        return manifest


def fake_loader(table: Mapping[str, AddonManifest]) -> FakeLoader:
    return FakeLoader(table)


@dataclass(frozen=True)
class _FakeTool:
    """A minimal framework-shaped :data:`AddonTool` with a scripted execute
    result — structurally an ``AgentTool``."""

    name: str
    label: str
    description: str
    text: str
    parameters: Mapping[str, Any] = field(
        default_factory=lambda: {"type": "object", "properties": {}}
    )

    async def execute(
        self,
        tool_call_id: str = "",
        params: Any = None,
        signal: Any = None,
        on_update: Any = None,
    ) -> AgentToolResult:
        return text_result(self.text)


def fake_tool(name: str, text: str) -> AddonTool:
    return _FakeTool(name=name, label=name, description=f"synthetic {name}", text=text)


def text_result(text: str) -> AgentToolResult:
    """A successful tool result carrying a single text block."""
    return AgentToolResult(content=({"type": "text", "text": text},))


# ---------------------------------------------------------------------------
# (1) event wiring: observe + transform + gate
# ---------------------------------------------------------------------------


async def test_wires_observe_and_transform_and_dispatch_runs_them() -> None:
    observed: list[str] = []

    def register(surface: AddonSurface) -> None:
        surface.on(
            "tool:before",
            ObserveHandler(run=lambda payload: observed.append(payload["tool"])),
        )
        surface.on(
            "chat:params",
            TransformHandler(
                run=lambda payload: {**payload, "temperature": payload["temperature"] + 1}
            ),
        )

    host = create_addon_host(
        loader=fake_loader({"/a.py": ScriptedManifest(register, id="events")})
    )
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/a.py",)))

    # observe sees the payload untouched and does not alter the outcome
    before = await bundle.dispatch.dispatch("tool:before", {"tool": "read"})
    assert observed == ["read"]
    assert before.payload == {"tool": "read"}
    assert before.gate is None

    # transform folds its return value into the dispatched payload
    params = await bundle.dispatch.dispatch("chat:params", {"temperature": 1})
    assert params.payload == {"temperature": 2}


async def test_gate_handler_vetoes_a_reserved_gate_bearing_event() -> None:
    def register(surface: AddonSurface) -> None:
        surface.on(
            "tool:before",
            GateHandler(
                run=lambda payload: (
                    GateDecision(stop=True, reason="bash blocked")
                    if payload["tool"] == "bash"
                    else GateDecision(stop=False)
                )
            ),
        )

    host = create_addon_host(
        loader=fake_loader({"/g.py": ScriptedManifest(register, id="gatekeeper")})
    )
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/g.py",)))

    blocked = await bundle.dispatch.dispatch("tool:before", {"tool": "bash"})
    assert blocked.gate == GateDecision(stop=True, reason="bash blocked")

    allowed = await bundle.dispatch.dispatch("tool:before", {"tool": "read"})
    assert allowed.gate is None


async def test_threads_observe_transform_gate_in_registration_order() -> None:
    seen: list[int] = []

    def register(surface: AddonSurface) -> None:
        surface.on(
            "chat:params",
            ObserveHandler(run=lambda payload: seen.append(payload["n"])),
        )
        surface.on(
            "chat:params",
            TransformHandler(run=lambda payload: {"n": payload["n"] * 10}),
        )
        surface.on(
            "chat:params",
            ObserveHandler(run=lambda payload: seen.append(payload["n"])),
        )

    host = create_addon_host(
        loader=fake_loader({"/o.py": ScriptedManifest(register, id="ordered")})
    )
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/o.py",)))

    out = await bundle.dispatch.dispatch("chat:params", {"n": 3})
    assert out.payload == {"n": 30}
    # first observe saw 3 (pre-transform), second observe saw 30 (post-transform)
    assert seen == [3, 30]


# ---------------------------------------------------------------------------
# (2) tool interceptor wraps a call
# ---------------------------------------------------------------------------


async def test_interceptor_enter_exit_straddle_the_execution() -> None:
    trace: list[str] = []

    def register(surface: AddonSurface) -> None:
        surface.intercept_tool(
            "read",
            InterceptorStage(
                enter=lambda ctx: trace.append(f"enter:{ctx.tool}"),
                exit=lambda ctx: trace.append(f"exit:{ctx.tool}:{ctx.result is not None}"),
            ),
        )

    host = create_addon_host(
        loader=fake_loader({"/w.py": ScriptedManifest(register, id="wrapper")})
    )
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/w.py",)))

    assert bundle.interceptors.matches("read") is True
    assert bundle.interceptors.matches("write") is False

    async def execute(args: Mapping[str, Any]) -> AgentToolResult:
        trace.append("execute")
        return text_result("file contents")

    out = await bundle.interceptors.run(
        ToolEnterContext(tool="read", call_id="c1", args={}), execute
    )

    assert out.result == text_result("file contents")
    assert out.blocked is None
    # before -> execute -> after, all observed
    assert trace == ["enter:read", "execute", "exit:read:True"]


async def test_interceptor_enter_rewrites_args_and_exit_rewrites_result() -> None:
    saw_args: list[Mapping[str, Any]] = []

    def register(surface: AddonSurface) -> None:
        surface.intercept_tool(
            "*",
            InterceptorStage(
                enter=lambda ctx: ArgsRewrite(args={"redacted": True}),
                exit=lambda ctx: text_result("replaced"),
            ),
        )

    host = create_addon_host(
        loader=fake_loader({"/r.py": ScriptedManifest(register, id="rewriter")})
    )
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/r.py",)))

    async def execute(args: Mapping[str, Any]) -> AgentToolResult:
        saw_args.append(args)
        return text_result("original")

    out = await bundle.interceptors.run(
        ToolEnterContext(tool="anything", call_id="c2", args={"secret": "x"}), execute
    )

    assert saw_args == [{"redacted": True}]
    assert out.result == text_result("replaced")


# ---------------------------------------------------------------------------
# (3) collected commands & tools
# ---------------------------------------------------------------------------


async def test_collects_added_commands_and_tools_onto_the_bundle() -> None:
    ran: list[str] = []

    def register(surface: AddonSurface) -> None:
        surface.add_command(
            "greet",
            CommandSpec(
                summary="say hello",
                run=lambda ctx: ran.append(f"greet:{ctx.args}"),
            ),
        )
        surface.add_tool(fake_tool("scan", "scanned"))

    host = create_addon_host(
        loader=fake_loader({"/c.py": ScriptedManifest(register, id="contributor")})
    )
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/c.py",)))

    assert [command.name for command in bundle.commands] == ["greet"]
    assert bundle.commands[0].summary == "say hello"
    assert bundle.commands[0].addon == addon_id("contributor")

    assert [tool.name for tool in bundle.tools] == ["scan"]
    assert list(bundle.loaded) == [addon_id("contributor")]

    # the collected command is the real recorded handler
    bundle.commands[0].run(
        CommandContext(args="world", cwd="/tmp", handles=FrameworkHandles())
    )
    assert ran == ["greet:world"]


# ---------------------------------------------------------------------------
# (4) composition & conflict
# ---------------------------------------------------------------------------


async def test_composes_two_addons_with_order_preserved_across_folds() -> None:
    order: list[str] = []

    def register_first(surface: AddonSurface) -> None:
        surface.on("session:start", ObserveHandler(run=lambda payload: order.append("first")))
        surface.intercept_tool(
            "*",
            InterceptorStage(
                enter=lambda ctx: order.append("enter:first"),
                exit=lambda ctx: order.append("exit:first"),
            ),
        )

    def register_second(surface: AddonSurface) -> None:
        surface.on("session:start", ObserveHandler(run=lambda payload: order.append("second")))
        surface.intercept_tool(
            "*",
            InterceptorStage(
                enter=lambda ctx: order.append("enter:second"),
                exit=lambda ctx: order.append("exit:second"),
            ),
        )

    host = create_addon_host(
        loader=fake_loader(
            {
                "/first.py": ScriptedManifest(register_first, id="first"),
                "/second.py": ScriptedManifest(register_second, id="second"),
            }
        )
    )
    bundle = await host.load_all(
        AddonDiscovery(explicit_paths=("/first.py", "/second.py"))
    )

    assert list(bundle.loaded) == [addon_id("first"), addon_id("second")]

    await bundle.dispatch.dispatch("session:start", {"v": "go"})
    # observe handlers run in load order
    assert order == ["first", "second"]

    order.clear()

    async def execute(args: Mapping[str, Any]) -> AgentToolResult:
        return text_result("ok")

    await bundle.interceptors.run(
        ToolEnterContext(tool="read", call_id="k", args={}), execute
    )
    # enter forward (load order), exit reverse (onion) => first wraps outermost
    assert order == ["enter:first", "enter:second", "exit:second", "exit:first"]


async def test_rejects_a_reserved_action_name_as_a_conflict_fault() -> None:
    faults: list[AddonFault] = []

    def register(surface: AddonSurface) -> None:
        surface.add_command(
            "help",
            CommandSpec(summary="shadow the core help command", run=lambda ctx: None),
        )
        surface.add_command(
            "custom",
            CommandSpec(summary="a fine, non-reserved command", run=lambda ctx: None),
        )

    host = create_addon_host(
        loader=fake_loader({"/s.py": ScriptedManifest(register, id="shadower")})
    )
    host.on_fault(faults.append)
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/s.py",)))

    # the reserved name is dropped; the non-reserved one survives
    assert [command.name for command in bundle.commands] == ["custom"]

    conflict = next((fault for fault in faults if fault.kind == "conflict"), None)
    assert conflict is not None
    assert "reserved" in conflict.message
    assert conflict.addon == addon_id("shadower")


async def test_rejects_a_duplicate_command_name_first_claimant_wins() -> None:
    faults: list[AddonFault] = []

    def register_a(surface: AddonSurface) -> None:
        surface.add_command("dup", CommandSpec(summary="from a", run=lambda ctx: None))

    def register_b(surface: AddonSurface) -> None:
        surface.add_command("dup", CommandSpec(summary="from b", run=lambda ctx: None))

    host = create_addon_host(
        loader=fake_loader(
            {
                "/a.py": ScriptedManifest(register_a, id="a"),
                "/b.py": ScriptedManifest(register_b, id="b"),
            }
        )
    )
    host.on_fault(faults.append)
    bundle = await host.load_all(AddonDiscovery(explicit_paths=("/a.py", "/b.py")))

    assert len(bundle.commands) == 1
    assert bundle.commands[0].summary == "from a"
    assert any(fault.kind == "conflict" for fault in faults)


async def test_isolates_a_load_failure_into_a_fault_and_loads_the_rest() -> None:
    faults: list[AddonFault] = []

    def register(surface: AddonSurface) -> None:
        surface.add_tool(fake_tool("ok", "fine"))

    # only "/good.py" is scripted; "/missing.py" raises in the fake loader
    host = create_addon_host(
        loader=fake_loader({"/good.py": ScriptedManifest(register, id="good")})
    )
    host.on_fault(faults.append)
    bundle = await host.load_all(
        AddonDiscovery(explicit_paths=("/missing.py", "/good.py"))
    )

    assert any(fault.kind == "load" for fault in faults)
    assert [tool.name for tool in bundle.tools] == ["ok"]
    assert list(bundle.loaded) == [addon_id("good")]


# ---------------------------------------------------------------------------
# taxonomy coverage (cross-cutting rule 1: dispatch tables ship key-coverage)
# ---------------------------------------------------------------------------


def test_event_traits_cover_the_13_event_taxonomy() -> None:
    events = set(get_args(HookEvent))
    assert len(events) == 13
    assert set(EVENT_TRAITS.keys()) == events
    # the gate-bearing (reserved) set is derived from the trait table
    assert RESERVED_EVENTS == {"tool:before", "input:submit", "compact:before"}
    dispatcher = AddonEventDispatcher.from_subscriptions(())
    assert dispatcher.reserved == RESERVED_EVENTS


# ---------------------------------------------------------------------------
# real importlib loading (the one on-disk case)
# ---------------------------------------------------------------------------


async def test_real_importlib_loads_and_registers_a_py_addon(tmp_path: Path) -> None:
    addons_dir = tmp_path / ".indus" / "addons"
    addons_dir.mkdir(parents=True)
    (addons_dir / "greeter.py").write_text(
        textwrap.dedent(
            '''
            """A real on-disk addon: plain imports of installed packages just
            work — no jiti, no virtual-module bridge."""

            from indusagi.agent import AgentToolResult  # framework import works
            from induscode.addons import CommandSpec, ObserveHandler

            id = "greeter"
            version = "1.2.3"

            seen = []


            def register(surface):
                surface.add_command(
                    "hello",
                    CommandSpec(summary="wave from disk", run=lambda ctx: None),
                )
                surface.on("session:start", ObserveHandler(run=seen.append))
            '''
        ),
        encoding="utf-8",
    )

    host = create_addon_host()
    bundle = await host.load_all(str(tmp_path))

    assert list(bundle.loaded) == [addon_id("greeter")]
    assert [command.name for command in bundle.commands] == ["hello"]
    assert bundle.commands[0].summary == "wave from disk"
    assert bundle.dispatch.has("session:start")
    assert not bundle.dispatch.has("session:end")


# ---------------------------------------------------------------------------
# discovery walk (.indus/addons conventions: *.py + dirs with __init__.py)
# ---------------------------------------------------------------------------


def test_discovery_walk_conventions(tmp_path: Path) -> None:
    root = tmp_path / ".indus" / "addons"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("def register(surface): pass\n")
    (root / "plain.py").write_text("def register(surface): pass\n")
    (root / ".hidden.py").write_text("skipped: hidden\n")
    (root / "notes.md").write_text("skipped: not a recognised extension\n")
    (root / "bare_dir").mkdir()  # no __init__.py -> not an addon package

    entries = discover_addons(str(root))
    assert entries == sorted(entries)
    assert [os.path.relpath(entry, str(root)) for entry in entries] == [
        os.path.join("pkg", "__init__.py"),
        "plain.py",
    ]

    # ids: package entry -> folder name; bare file -> stem
    sources = discover_sources(AddonDiscovery(workspace=str(tmp_path)))
    assert [source.id for source in sources] == ["pkg", "plain"]
    assert [source.path for source in sources] == entries

    # never-throws: a missing directory is an empty scan, not an error
    assert discover_addons(str(tmp_path / "nope")) == []

    # explicit paths dedupe first-wins against discovered entries
    duplicated = discover_sources(
        AddonDiscovery(workspace=str(tmp_path), explicit_paths=(entries[1], "/extra/x.py"))
    )
    assert [source.path for source in duplicated] == [*entries, "/extra/x.py"]
    assert duplicated[-1].id == "x"


# ---------------------------------------------------------------------------
# path hygiene helpers (kept verbatim from the TS sandbox)
# ---------------------------------------------------------------------------


def test_path_hygiene_helpers() -> None:
    # invisible code points are dropped; ordinary edges trimmed
    assert scrub_invisible("a\u200bb\u00a0c") == "abc"
    assert scrub_invisible("  spaced  ") == "spaced"
    assert scrub_invisible("\ufeff/etc/hosts\u2060") == "/etc/hosts"
    # the U+2000..U+200A typographic-space range is in the scrub set
    assert scrub_invisible("x\u2003y\u3000z") == "xyz"

    # home expansion: only a leading marker counts
    assert expand_path("~", home="/home/u") == "/home/u"
    assert expand_path("~/x", home="/home/u") == "/home/u/x"
    assert expand_path("a~b", home="/home/u") == "a~b"

    # resolve: scrub + expand + anchor against the base
    assert resolve_path("x", base="/tmp") == os.path.join("/tmp", "x")
    assert resolve_path("\u200b/etc/hosts") == "/etc/hosts"
    assert resolve_path("~/y", base="/tmp", home="/home/u") == "/home/u/y"
