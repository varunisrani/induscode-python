# induscode Python Port — Gap Report

**Date:** 2026-06-12
**Ground truth (TS):** `/Users/varunisrani/indusagi-ts/indus-code-rebuild`
**Port under audit (Python):** `/Users/varunisrani/indusagi-ts/induscode-python-rebuild`

## Executive verdict

The Python port is at **near-full functional parity** with the TS ground truth. All 15 subsystems are present (none absent), the entire user-facing surface — 26/26 slash commands, every CLI flag, all console overlays, settings, sessions — matches, and 649 Python tests pass against the same `PYTHON_PORT_PLAN/PLAN.md` baseline the TS rebuild ships. After applying the critic's corrections (one severity downgrade, zero gaps disproven), **7 real gaps remain: 0 high, 1 medium, 6 low** — an estimated **~98% behavioral parity**. The gaps cluster entirely in two subsystems: `launch` (CLI surface) and `insight` (observability/tracing). Nothing in the core interactive agent loop, tool execution, or console UI is broken.

**The single most important thing to fix:** the CLI `--resume` flag's interactive session picker. On a real TTY, `pindus --resume` can never present the session list — `_DefaultResumeDeps.mount_picker` raises and the runner silently falls back to a fresh session. It is *medium* (not high) only because the in-console `/resume` slash command is fully wired and reaches the exact same arbitrary-session picker, so the capability is not lost — just degraded at one entry point.

---

## Gap summary table

Sorted severity high → low. The critic disproved no gaps; the only correction was downgrading gap #1 from high to medium (capability is reachable via `/resume`).

| Feature | Subsystem | Status | Severity |
|---|---|---|---|
| CLI `--resume` interactive session picker falls back to fresh | launch | broken | **medium** |
| GitHub Copilot browser sign-in provider | launch | missing | low |
| Insight secret redaction over-redacts (whole value vs matched run) | insight | divergent | low |
| Insight `fail()` does not emit an in-flight update signal | insight | divergent | low |
| Insight persisted/streamed fault loses error name + stack | insight | partial | low |
| Insight redactor `omitKeys` option (drop keys wholesale) | insight | missing | low |
| Top-level package namespace re-export of all subsystems | root barrel | divergent | low |

> **Note — not a port gap (DO-NOT-FIX):** the `-p`/`--json`/NDJSON first-chunk drop ("pong"→"ong") is an **upstream framework** defect in `indusagi-python-rebuild/.../agent/agent.py` (`_FacadeTranslator._on_delta` emits the first delta only inside the `MessageStartEvent` partial). The app side (`conductor/signal_hub.py`, `message_start → []`) is parity-correct with TS `translate.ts`, and the TUI masks it via the final `message_end`. Filed upstream; excluded from this table.

---

## Per-subsystem gaps

### launch (CLI surface)

#### 1. CLI `--resume` interactive picker never mounts on a TTY — *medium, broken*

**TS evidence:** `indus-code-rebuild/src/launch/pickers.ts:56-99` — `defaultResumeDeps().mountPicker` renders the real React-Ink `StartupSessionPicker`; the repl runner calls `pickResumeTarget(load, load)` with no overrides and the live picker mounts on a TTY.

**Python evidence:**
- `induscode-python-rebuild/src/induscode/launch/pickers.py:95-105` — `_DefaultResumeDeps.mount_picker` unconditionally `raise RuntimeError("The interactive session picker is wired by the console runner.")`.
- `…/boot/runners/repl_runner.py:223` — `_choose_resume_target` calls `pick_resume_target(load, load)` with **no injected deps**; grep confirms the raising default is the only `mount_picker` anywhere.
- At runtime the interactive path returns a typed fault and `repl_runner.py:270` prints `"Resume failed ({detail}); starting a fresh session."` (the framework's Textual `StartupSessionPicker` exists but is unused on this path).

**User impact:** On a real terminal, `pindus --resume` always silently starts a brand-new session (one-line stderr notice). The user cannot pick an arbitrary prior session from the CLI flag. **Mitigated:** the in-console `/resume` command is live — `console/slash_commands/transcript.py:196` (`ctx.open_modal("sessions")`) → `console/overlays/router.py:96` (`"sessions": run_session_picker`) → `console/overlays/sessions.py` uses `app.push_screen_wait(...)` on a real Textual session dialog. So a user can run `pindus --resume`, land in a fresh session, type `/resume`, and get the exact arbitrary-session picker. Capability degraded at one entry point, not lost.

**Fix hint:** In `repl_runner._choose_resume_target`, inject a Textual-backed `ResumeDeps` whose `mount_picker` reuses the already-wired `run_session_picker` (push it as a modal screen, resolve from its select/close), then pass that as the deps arg to `pick_resume_target` instead of relying on the raising default. The fix is small — the picker plumbing already exists for `/resume`.

#### 2. GitHub Copilot browser sign-in provider missing — *low, missing*

**TS evidence:** `indus-code-rebuild/src/launch/oauth.ts:47-50` — `BUILT_IN_OAUTH` registers three framework providers: `anthropicOAuthProvider`, `openaiCodexOAuthProvider`, `githubCopilotOAuthProvider`.

**Python evidence:** `…/launch/oauth.py:197-213` — `register_built_in_oauth_providers` walks the framework `OAUTH_PROVIDERS` table, which contains only `['anthropic', 'openai']`; `list_login_providers()` emits 2 OAuth rows. The framework `indusagi.llmgateway.credentials.oauth.OAUTH_PROVIDERS` has no `github-copilot` config (Copilot appears only in model-catalog data). The app-side label is already present: `oauth.py:169` `"github-copilot": "GitHub Copilot"`.

**User impact:** `pindus signin github-copilot` resolves to an unknown provider; the merged sign-in directory shows 2 of TS's 3 rows. No browser sign-in for Copilot.

**Fix hint:** Add a `github-copilot` `OAuthConfig` to the framework `indusagi.llmgateway.credentials.oauth.OAUTH_PROVIDERS` table. Because `_OAUTH_LABELS` already carries the label, `register_built_in_oauth_providers` picks it up automatically once the config exists. This is a framework-data gap, not app logic.

### insight (observability / tracing)

> Context: per waiver **W4**, the bulk tracing engine stays in the Python framework (`indusagi.tracing`); only the collector sink, replay reader, and the redaction/recorder wrapper are app code. All four insight gaps below are wrapper-side costs of delegating to the framework `SecretScrubber` / `SegmentError` / transport, and are documented inline in `insight/wrapper.py`. None affects the final close record's status or any end-user agent behavior; impact is limited to live trace dashboards and offline trace analysis.

#### 3. Secret redaction over-redacts: whole value instead of matched run — *low, divergent*

**TS evidence:** `indus-code-rebuild/src/insight/redaction.ts:124-137` — `applyValueRules` does `out.replace(pattern, REDACTED_TOKEN)`, replacing only the matched substring; `insight.test.ts:270-272` asserts `scrubValue("Authorization is Bearer abcdef…")` still contains the `"Authorization is "` prefix.

**Python evidence:** `…/insight/wrapper.py:481-484` — `scrub_value` delegates to the framework `SecretScrubber`, which replaces the entire value. At runtime `scrub_value("Authorization is Bearer abcdef…")` returns `"[insight:scrubbed]"` (whole string).

**User impact:** Trace attributes that embed a secret inside prose lose all surrounding non-secret context in persisted/streamed traces. Over-redacts (safe) but degrades trace readability vs TS.

**Fix hint:** Re-port the TS `applyValueRules` (per-rule `re.sub`, matched-run only) wrapper-side in `SecretRedactor.scrub_value` instead of delegating wholesale, or extend the framework `SecretScrubber` with a matched-run mode. (Documented as W4 cost at `wrapper.py:56-58`.)

#### 4. `fail()` emits no in-flight update signal — *low, divergent*

**TS evidence:** `indus-code-rebuild/src/insight/recorder.ts:216-224` — `fail()` sets `status='error'` + fault, then `route({phase:'update', …})` immediately, so a live sink observes the failure before close.

**Python evidence:** `…/insight/wrapper.py:669-674` — `fail()` only stashes `self._fault` and emits nothing (the framework transport has no probe-carrying update signal). At runtime a failing child probe produces no `update` between its `open` and `close`.

**User impact:** A live `signals()`/stream-sink observer (e.g. a real-time trace dashboard) sees a probe's failure only when it closes, not the moment `fail()` is called. No effect on the final close record.

**Fix hint:** Have `_LiveProbeHandle.fail()` emit a synthetic `update` through the channel (reconstructing the error-status probe), matching `recorder.ts`. (Documented as W4 cost at `wrapper.py:50-54`.)

#### 5. Persisted/streamed fault loses error name + stack — *low, partial*

**TS evidence:** `indus-code-rebuild/src/insight/recorder.ts:314-326` — `faultOf` captures `message + name + stack`; `serialize.ts:64-72` persists the full probe incl. `fault.name/stack`; `redaction.ts:223-234` `scrubFault` preserves name and scrubs+caps stack.

**Python evidence:** `…/insight/wrapper.py:208-219` — `fault_of` captures name+stack on the in-memory handle, but `close()` (`wrapper.py:683-687`) builds the framework `SegmentError(message=…)` only; `replay.py:174-177` `record_to_probe` rebuilds `fault=ProbeFault(message=…)` with `name=None, stack=None`. At runtime the CloseSignal fault is `ProbeFault(message='boom', name=None, stack=None)`.

**User impact:** Persisted NDJSON traces (and the in-process close signal) lose the error type name and stack trace. Offline trace analysis in Python sees only the message; TS retains exception class + stack.

**Fix hint:** Either widen the framework `SegmentError`/replay schema to carry `name`/`stack`, or stash them in the close-record attributes wrapper-side and recover them in `record_to_probe`. (Documented as W4 cost at `wrapper.py:50-54` / `replay.py`.)

#### 6. Redactor `omitKeys` option missing — *low, missing*

**TS evidence:** `indus-code-rebuild/src/insight/contract.ts:470-474` defines `RedactionOptions.omitKeys`; `redaction.ts:155-220` `createRedactor` honors it — matching keys are deleted from the scrubbed output entirely (not tokenized).

**Python evidence:** `…/insight/wrapper.py:538-544` — `create_redactor` takes only `patterns` + `max_string_length`; the framework `SecretScrubber.__init__` signature is `(patterns, token)` with no omit support (confirmed via `inspect`); `SecretRedactor` has no omit path.

**User impact:** Callers cannot configure keys to be dropped from trace output (only tokenized). In practice TS never wires actual `omitKeys` in production code, so the default redactor behaves identically — pure API-surface gap.

**Fix hint:** Add an `omit_keys` parameter to `create_redactor`/`SecretRedactor` and delete matching keys before/after the `SecretScrubber` pass (the scrubber walks but never removes keys). Low priority — unused in TS production paths.

### root barrel (public library surface)

#### 7. Top-level namespace re-export of all subsystems missing — *low, divergent*

**TS evidence:** `indus-code-rebuild/src/index.ts:9-25` re-exports all 15 subsystems as namespaces (`export * as runtimeBridge from "./runtime-bridge";`, and likewise for every other subsystem).

**Python evidence:** `induscode-python-rebuild/src/induscode/__init__.py:8-18` re-exports only `workspace` (+ `VERSION`/`__version__`); `__all__` lists just those. The barrel docstring still references the M0-era stub state.

**User impact:** A consumer cannot do `import induscode; induscode.runtime_bridge…` the way TS allows `agent.runtimeBridge…`. The idiomatic Python path `from induscode.runtime_bridge import …` works identically, so there is no behavioral consequence. This is a build-wide barrel convention difference, not specific to any one subsystem.

**Fix hint:** If top-level namespace access is desired, add `from induscode import <subsystem>` imports plus the names to `induscode/__init__.py` `__all__`. This is a cross-cutting decision affecting all 15 subsystems; refresh the stale M0 barrel docstring at the same time. Low priority — no functional gap.

---

## Deliberate / accepted differences (waived ports — intentional, not bugs)

These 13 differences are plan-cited waivers in PARITY_REPORT. They are by-design ports of TS behavior onto Python/Textual/framework idioms, fully tested, and **not** defects:

- **W1 — Composer deleted.** The TS bespoke composer is replaced by the framework `PromptEditor`; folded into `console/app.py` + `console/input/`. Structural, not missing.
- **W2 — Paste vault / burst-debounce deleted.** Replaced by framework `EditorCore` paste markers.
- **W3 — jiti → importlib.** `.py` addons load via `spec_from_file_location` (`addons/loader.py`); the TS virtual-module/alias bridge collapses and `BUNDLED_NAMESPACES` is vestigial.
- **W4 — insight wraps `indusagi.tracing`.** ~2.5k LOC of tracing stays in the framework; only collector sink + replay reader + FNV-1a gate are app code. (Explains the lower Python insight LOC and gaps #3–#6 above.)
- **W5 — repl placeholder → real Textual mount.** The M0 `cli.py` stub is replaced by a real console mount in `boot/runners/repl_runner.py` (the seam stays injectable).
- **W6 — runtime-bridge barrel-only.** A tested library layer in **both** builds; deliberately not wired into the boot path in either.
- **W7 — `/memory` on/off cosmetic.** Flips a reporting flag only; never removes the card. Matches TS.
- **W8 — two distinct compaction engines.** `window_budget` (tokens, 0.75 threshold, 3.6 chars/token) is the wired conductor `CondenseFn`; the framework `runtime.memory` (turns, 0.8) is intentionally unwired — same as TS.
- **W9 — chord-latch break semantics.** Timer-bounded under Textual; behavioral parity with the TS chord latch.
- **W10 — OAuth overlay on `asyncio.Future`.** The OAuth overlay resolves via a Future instead of the TS promise; same UX.
- **W11 — TypeBox → literal JSON-schema dicts.** Addon/tool schemas are plain dicts instead of TypeBox builders.
- **W12 — modal routing inversion.** TS always-mounted overlays become `push_screen` via `console/overlays/router.py`'s `OVERLAY_HANDLERS` table.
- **W13 — todo wire names.** `todo_read` / `todo_set` (vs TS internal names); functionally identical.

**Out of scope (TS feature ceiling, not a Python parity baseline):** `FEATURE_GAP_ROADMAP.md`, `UI_IMPROVEMENTS_FROM_INDUSCODE.md`, `UI_UPGRADE_PLAN.md`, `CHANGELOG.md` describe the gap between the TS rebuild and the upstream `induscode` Claude-Code fork (markdown→ANSI rendering, colored diffs, syntax highlight, read-before-edit/mtime gate, deep-recursive grep, broken-`find`-glob fix, LSP diagnostics, plan mode, CLAUDE.md ingestion). Both rebuilds wire the **same** framework `facade/bot/actions` built-ins (verified: Python `capability_deck/builtin_bridge.py` + `manifest.py` wire identical read/write/edit/ls/grep/find built-ins), so these affect TS and Python equally and are **not** Python parity gaps.

---

## Recommended fix order

Highest user-impact first.

1. **Wire the CLI `--resume` Textual picker** (gap #1, medium). In `boot/runners/repl_runner.py:_choose_resume_target`, inject a `ResumeDeps` whose `mount_picker` reuses the already-live `run_session_picker` (push a modal Textual screen, resolve from select/close) and pass it to `pick_resume_target(...)`. Removes the silent fresh-session fallback on `pindus --resume`. Small fix — the picker already exists for `/resume`.
2. **Add the GitHub Copilot OAuth config** (gap #2, low). Add a `github-copilot` `OAuthConfig` to the framework `indusagi.llmgateway.credentials.oauth.OAUTH_PROVIDERS`. App label is pre-wired, so registration is automatic. Restores browser sign-in for Copilot.
3. **Port matched-run secret redaction** (gap #3, low). Re-implement `applyValueRules` (per-rule `re.sub`, matched run only) in `SecretRedactor.scrub_value` instead of delegating wholesale to `SecretScrubber`. Restores trace readability around embedded secrets.
4. **Persist fault name + stack** (gap #5, low). Stash `name`/`stack` in the close-record attributes wrapper-side and recover them in `replay.record_to_probe` (or widen the framework `SegmentError`/replay schema). Restores offline-debug fidelity.
5. **Emit in-flight `fail()` update** (gap #4, low). Have `_LiveProbeHandle.fail()` push a synthetic `update` signal so live trace dashboards see failures before close.
6. **Add `omit_keys` to the redactor** (gap #6, low). Add the parameter to `create_redactor`/`SecretRedactor` and delete matching keys around the scrubber pass. Closes the API-surface gap (unused in TS production).
7. **Restore the top-level subsystem barrel** (gap #7, low). Re-export all 15 subsystems from `induscode/__init__.py` and refresh the stale M0 docstring. Cosmetic library-surface parity; no behavioral change.
