# Changelog

## 0.1.4 — 2026-06-28

Interaction and reliability fixes for the live turn, the Ctrl+C / exit flow,
and the picker boards. Requires `indusagi >= 0.1.3` (the background-free user
turn). The version is single-sourced from `[project].version` via
`importlib.metadata`, so `--version` and the banner pick it up after a
reinstall.

### Live turn

- **Working spinner.** A new animated row — `⠴ Noodling… (5s · esc to
  interrupt)` — shows while a turn is in flight: a braille spinner, a rotating
  whimsical word (a concrete `Running tools` / `Compacting context` label
  during those phases instead), an elapsed-seconds clock, and the interrupt
  hint. It self-animates only while busy and hides itself when idle.
- **Spinner spans the whole turn.** Busy state is no longer cleared on the
  per-round `turn_end` the framework emits between tool rounds, so the spinner
  stays up *through* tool calls until the final answer lands — it clears only
  at true settlement (`idle` / fault / abort).

### Pickers

- **`/model` and `/settings` boards rebuilt to match the design.** Both are now
  hand-rolled modal screens rather than thin restyles of the framework
  dialogs: a teal round-bordered `⌕` search box, a saffron `›` cursor on the
  selected row, per-row value tinting, a `↓ N more below` window hint, and a
  description / choices detail line — matching the Saffron reference boards.

### Ctrl+C, exit & abort

- **Ctrl+C no longer hard-quits on the first press.** The first Ctrl+C now
  shows `Press Ctrl+C again to exit.` and the confirm window widened to 2s. A
  `SIGINT` handler routes Ctrl+C that arrives as a signal (some terminals
  deliver it that way) through the same flow, so it no longer kills the app on
  the first press.
- **Silent abort.** Stopping a running turn with Ctrl+C / Esc no longer raises
  a red `turn aborted by caller` error toast — the turn just stops quietly.
- **Clean exit.** The conversation transcript is no longer dumped into the
  terminal scrollback on an interactive exit; it is emitted only when a host
  explicitly captures it.

### Fixes

- **`/clear` (and `/new`, `/reset`) crash.** These commands dispatched raw
  `dict` events, which the live reducer rejected with `AttributeError: 'dict'
  object has no attribute 'type'`; they now dispatch the proper event
  dataclasses (`RowsSet` / `BlocksClear` / `StatusClear`, and `ToggleReasoning`
  for `/debug`).

## 0.1.3 — 2026-06-26

Saffron interface refresh and live multi-agent visibility. The console gains
a per-session welcome experience, a saffron theme as the default, denser
in-chat tooling, and a pinned view onto background agents — including
drill-in sub-agent progress streamed live from the task tool. No new
subsystem packages; the version is single-sourced from this file's
`[project].version` via `importlib.metadata`, so `--version` and the startup
banner pick it up after a reinstall (the dev-checkout fallback is unchanged).

### Theme & welcome

- **Saffron theme is the new default** — the saffron scheme registers as the
  startup console theme, replacing the prior default.
- **Per-session saffron welcome card** — shown once per session, with a
  rotating mascot, a rotating tip, and a *What's new* line summarising this
  release.
- **INDUS CODE chat masthead** — a saffron masthead is stamped above the
  transcript after the first message of a session.

### Pickers & menus

- **Saffron `/settings` board** — the settings overlay re-skinned in the
  saffron palette.
- **Saffron `/model` board** — the model picker re-skinned to match.
- **2-column saffron slash menu** — the slash-command autocomplete renders as
  a two-column saffron menu.

### Tool output & activity

- **Concise tool output** — tool results collapse to a 3-line preview by
  default, expandable to ~20 lines with **Ctrl+O**.
- **Live Tool Activity panel disabled** — the streaming tool-activity panel is
  turned off behind the `SHOW_TOOL_ACTIVITY` flag (default off).
- **Workflow tool hidden** — the workflow tool is removed from the capability
  deck behind the `WORKFLOW_TOOL_ENABLED` flag (default off).

### Background agents

- **Pinned Background Agents panel** — a saffron panel pinned in the console
  listing active background agents.
- **Subagent drill-in view** — press **←** on a background agent to open a
  dedicated Subagent View.
- **Live sub-agent progress** — sub-agent token counts and activity stream
  live from the task tool into the panel and drill-in view.

## 0.1.0 — 2026-06-11

First release of the Python rebuild. Full port of the TypeScript
`indusagi-coding-agent` (lineage **v0.1.62**, `indus-code-rebuild`) onto the
Python `indusagi` framework, built milestone-by-milestone (M0–M6) per
`indus-code-rebuild/PYTHON_PORT_PLAN/PLAN.md`. **649 tests green**, lineage
scan clean, wheel verified in a fresh venv.

### Subsystems

- **workspace** — brand/version (single-sourced via `importlib.metadata`,
  literal fallback) and the `~/.pindusagi` locator composed over the
  framework `Locator` (`INDUSAGI_CODING_AGENT_DIR` > `INDUSAGI_HOME`).
- **kit** — leaf utilities.
- **settings** — two-tier `PreferenceStore` (project-write-only).
- **briefing** — system-prompt composition, macro scanner, SKILL.md walker.
- **window_budget** — context-window budgeting and condense seam
  (3.6 chars/token heuristic kept).
- **insight** — tracing wrapper over `indusagi.tracing` with collector sink,
  replay, and FNV-1a gate.
- **transcript_export** — SGR state machine, theme bridge, HTML publisher on
  `markdown-it-py` + `pygments` (replacing `marked` + `highlight.js`).
- **conductor** — turn loop with retry/queue-drain/persist-tail, condense
  seam, fork/navigate, signal hub (10-tag translator table), model
  catalog/matcher over `indusagi.ai`, branchable NDJSON `TranscriptStore`,
  message⇄dict codec (`serialize.py`), skill parsing.
- **runtime_bridge** — snapshot sink (mutable builder, per-push frozen
  snapshots), broker (route/exchange/resume-tap), exchange driver + dialect
  parsers.
- **capability_deck** — builtin-bridge factory table, `PROFILE_TABLE`
  provisioning, cards (todo ledger, bg-process daemon table on asyncio
  subprocesses with SIGTERM→SIGKILL grace, task/saas/memory), bridge ledger
  with ULID keys (`python-ulid`) and `mount_protocol_bridge` networking.
- **addons** — discovery walk, importlib loader, event dispatcher
  (gate-throw fails open, transform-throw keeps prior payload), host with
  reserved names and first-wins conflicts.
- **launch / boot / channels / sessions** — 17-flag invocation table on the
  extended framework parser (`@file` attachments, `--`, list flags, `-pi`
  clustering), credentials + OAuth adapter, multi-account `AuthVault` as the
  single `auth.json` writer (0600, tolerant of framework single-record
  shape), boot orchestrator + runners (oneshot/link/repl), NDJSON channel
  framer (U+2028/29 escapes), session ops + link server + dialog bridge,
  `SessionLibrary` over the transcript store.
- **console / console_slash** — Textual TUI replacing the Ink console:
  theme engine (4 schemes as native Textual themes), reducer, chrome
  widgets, editor/keybindings with chord latch, autocomplete, overlays as
  `push_screen` flows (incl. OAuth sign-in on `asyncio.Future`), and **26
  slash commands** (18 transcript/workbench built-ins + 8 integration
  commands, plus dynamic skill/template commands).
- **entry** — console scripts `pindus` and `induscode`.

### Key decisions

- **Clean-room discipline** — independent implementation; no source copied
  from any prior codebase; enforced by `scripts/lineage_scan.py` and the
  public-API guard test, both release gates.
- **Framework reuse over reinvention** — LLM abstraction, agent core, MCP
  client, Textual shell primitives, and stage runner come from `indusagi`
  (`[mcp,tui]` extras required); the agent keeps only its own seams
  (transcript tree, vault, signal translation, deck).
- **Behavioral parity with the TS lineage** — suites ported at full
  strength (649 pytest cases vs the TS line's 332 vitest cases, never
  weakened); versioning restarts at 0.1.0 while the TS line was at 0.1.62.
- **Library swaps** — `marked`/`highlight.js` → `markdown-it-py`/`pygments`;
  `ulid` → `python-ulid`; Ink/React → Textual; jiti virtual modules →
  plain `importlib` addon loading.
- **Packaging** — hatchling build; `py.typed` shipped; `NOTICE` and
  `CREDITS.md` embedded via PEP 639 `license-files`; wheel gate = fresh
  venv install (framework wheel first) + `--version`/`--help`/
  `--list-models`/subsystem-import smokes.
