# Low-Resource MAC Laptop Fitness Audit — induscode-python-rebuild
_induscode (Python/Textual) v0.1.4 — 8GB Apple-Silicon / fanless MacBook Air focus — generated 2026-07-01 via verified workflow_

**Verdict:** MOSTLY OPTIMIZED — strong macOS fit and native-arm64-clean by construction, with one real streaming-CPU hot path and several free atomicity/arch-guard wins outstanding.

**Scores:** macOS integration 88/100 · Low-resource (RAM/CPU/battery/thermal) 72/100

**Confirmed findings:** 13 of 13 verified (by severity: {"medium":3,"low":6,"info":4})

> NOTE: review:startup and review:mem agents dropped on transient connection errors; synthesis still complete.

## Top risks
1. O(transcript) re-projection (list(messages)+derive_agent_runs+MessageList.sync+project_snapshot) runs on EVERY streaming token delta via unconditional _refresh_view() at app.py:1450, pinning one core for the full length of every reply on a fanless Air — cost grows with conversation length (app.py:1313, 1450).
2. No interpreter-arch guard (entry.py:76-90): an x86 CPython under Rosetta 2 silently runs the whole stack ~2x slower and ~2x RAM, accelerating swap on an 8GB unified-memory machine and pushing the passive CPU into thermal throttle — with nothing surfacing the cause.
3. Auth vault rewritten non-atomically on every OAuth refresh/login (auth_vault.py:125-131): a crash mid-write on a swapping 8GB Air can truncate auth.json and silently log the user out of all providers; chmod 0600 is also applied AFTER the write, leaving a brief umask-default window.

## Quick wins
1. Debounce/coalesce _refresh_view during streaming: for text/thinking deltas do only the incremental _stream_delta paint and schedule at most one full snapshot per ~30-60ms (app.py:1450, called from 1354/1356).
2. Short-circuit derive_agent_runs on pure deltas: only recompute on tool_start/tool_end/tool_update (or behind a 'task seen' flag) so the full-transcript walk stops running per token (background_agents.py:92-144 via app.py:1313).
3. Add a one-time Rosetta hint in entry.run(): if platform.machine()=='arm64' but Python is x86_64 (or sysctl proc_translated==1), print a single stderr line suggesting an arm64 Python — pure stdlib, negligible cost (entry.py:76-90).
4. Add a shared atomic_write_text(path, text, mode) helper (temp file + chmod + os.replace, atomic on APFS) and route auth_vault.py:125-131, settings/manager.py:131-137, transcript_store.py:145-151, and boot/upgrade/apply.py:77-87 through it; this also closes the chmod-after-write credential window.
5. Offload /export and /share rendering to asyncio.to_thread and prefer get_lexer_by_name('text') fallback over guess_lexer (integrations.py:359; publish.py:197-234) so the export doesn't freeze the event loop.
6. Document/ship a runtime-only install (without [dev]) so pip (~11MB) and _pytest (~3MB) don't bloat per-project venvs on a small SSD (pyproject.toml:31-51).

## Is induscode-python-rebuild optimized for a low-resource Mac laptop?

**Bottom line: MOSTLY YES.** On the native macOS dev platform this package is in very good shape — secrets are chmod-0600, the clipboard works on a stock install with no Homebrew, there is no background file-watcher to drain the battery, and the shipped artifact is a pure `py3-none-any` wheel whose every runtime native dependency installs as native arm64/universal2 (no Rosetta, no compiler). The one resource-efficiency wart that actually matters on an 8GB fanless Air is the **streaming hot path**: a full O(transcript) re-projection fires on every single token delta, pinning one core for the length of every reply. The rest are free, low-frequency durability/arch-guard wins (atomic writes, a Rosetta hint). None of them are showstoppers; the agent is fundamentally well-behaved for the target machine.

**macScore: 88 / 100** &nbsp;|&nbsp; **lowResourceScore: 72 / 100**

macOS compatibility scores high because macOS is the native platform and the integration is genuinely correct. The low-resource score is held back by the per-token re-projection (sustained single-core heat/battery during replies) and the missing Rosetta guardrail (swap/thermal blowup if the interpreter is x86), partially offset by an excellent O(1) transcript-append hot path and a small, fully-arm64 native footprint.

### Findings

| Sev | ID | Finding | File:line | Mac vs low-res | Fix |
|-----|----|---------|-----------|----------------|-----|
| Medium | CPU-1 | Unconditional `_refresh_view()` re-projects whole transcript (`list(messages)` + `derive_agent_runs` + `MessageList.sync` + `project_snapshot`) on EVERY streaming token delta — GIL serializes it onto one core for the full reply | `console/app.py:1450` (from 1354/1356); 1258-1332 | both (degrades) | Debounce: do only incremental `_stream_delta` paint on text/thinking; run the full snapshot at most once per ~30-60ms frame, or only on segment/tool/turn boundaries |
| Medium | AS-01 | No interpreter-arch guard — x86 CPython under Rosetta runs the whole stack ~2x slower / ~2x RAM with no warning | `entry.py:76-90` | low-resource (degrades) | One-time startup check: `platform.machine()=='arm64'` but Python is x86_64 (or `sysctl proc_translated==1`) → single stderr hint to reinstall on arm64 Python. Pure stdlib |
| Medium | disk-01 | Auth vault rewritten non-atomically on every OAuth refresh/login (`write_text`); crash mid-write truncates `auth.json` → silent logout of all providers. chmod 0600 applied AFTER write (brief umask-default window) | `boot/auth_vault.py:125-131` | mac-compat (degrades) | temp file → `os.chmod(tmp, 0o600)` → `os.replace(tmp, path)` (atomic on APFS, preserves secure mode, no looser-mode window) |
| Low | CPU-2 | `derive_agent_runs` full-transcript scan (with per-message splitting) runs on every delta even when no sub-agent is active — additive single-core burn on top of CPU-1 | `console/components/background_agents.py:92-144` (via `app.py:1313`) | both (degrades) | Short-circuit before the scan: recompute runs only on tool_start/tool_end/tool_update, or behind a 'task ever seen' flag |
| Low | CPU-3 | `/export` and `/share` run pygments highlighting (incl. `guess_lexer`) + markdown render synchronously on the event loop → multi-second UI freeze + CPU spike on a long transcript | `console/slash_commands/integrations.py:359`; `publish.py:197-234` | both (degrades) | `await asyncio.to_thread(...)`; prefer `get_lexer_by_name(..., 'text')` over `guess_lexer` |
| Low | disk-02 | Project-tier settings written non-atomically; crash corrupts `settings.json` → silent loss of per-checkout overrides | `settings/manager.py:131-137` | mac-compat (degrades) | Route through shared atomic_write helper |
| Low | disk-03 | Transcript full-file rewrite on `/fork`/tree-navigate is non-atomic → crash can truncate the whole session file (append hot path is already safe) | `conductor/transcript_store.py:145-151` | mac-compat (degrades) | Make `rewrite` use temp + `os.replace`; KEEP the O(1) append exactly as-is |
| Low | disk-04 | Upgrade marker rewritten non-atomically; corruption re-runs (idempotent) migrations next launch | `boot/upgrade/apply.py:77-87` | mac-compat (degrades) | Same atomic_write helper |
| Low | AS-02 | Managed-tool fetcher selects helper-binary assets by descriptor regex; a descriptor omitting the arch token could pull an x86 helper onto arm64 (optional addon path, not core runtime) | `kit/tool_fetch.py:176-205` | mac-compat (none) | Populate `arch` from `platform.machine()` (arm64↔aarch64 aliases); prefer arch-tagged assets |
| Info | disk-05 | Runtime venv ships build/test-only packages (pip ~11MB, _pytest ~3MB); universal2 fat binaries double native-lib bytes on an arm64-only machine | `pyproject.toml:31-51` | low-resource (degrades) | Document a runtime-only install (no `[dev]`); dep declaration itself is already clean |
| Info | MAC-SEC-001 | Brief world-readable window on `auth.json` before chmod 0600 (negligible on single-user Mac) | `boot/auth_vault.py:129-131` | mac-compat (none) | Subsumed by disk-01's atomic-create-with-mode fix |
| Info | MAC-SEC-002 | Profile dir created 0o755; only file-level 0o600 protects secrets (harmless single-user) | `workspace/locator.py:258-261` | mac-compat (none) | Optional: create profile root mode 0o700 |
| Info | AS-03 | STRENGTH: native-arm64-clean by construction — pure wheel, all runtime native deps ship arm64/universal2, no compiler, no heavy native LLM deps | `pyproject.toml:31-43` | both (none) | No change; optionally CI-pin arm64 wheel availability for pydantic-core/rpds-py/cryptography across 3.11-3.13 |

### macOS integration & security
In very good shape — little to fix. `auth.json` is written then narrowed to 0o600 (verified `-rw-------`; chmod genuinely restricts on macOS). No secret is printed or logged. Clipboard works on a stock install with zero Homebrew dependency: `pbcopy` for text, and for images `pngpaste` with a graceful `osascript «class PNGf»` fallback. URL/OAuth opening goes through `webbrowser.open` behind an http/https-only guard. Distribution is a pure wheel via pip, so there is NO Gatekeeper/notarization/quarantine surface and NO Rosetta concern from the artifact itself. A real battery/thermal bonus: there is **no background file-watcher** (no FSEvents/inotify/polling daemon) — all FS access is on-demand via `os.scandir`, so nothing spins the CPU at idle. Residual notes (MAC-SEC-001/002) are info-level on a single-user laptop.

### Low-resource (RAM / CPU / battery / thermal) fitness
Idle behaviour is genuinely good: there is no busy-poll anywhere (every `while True` awaits real I/O, a modal dialog, or advances a parser index), the WorkingIndicator spinner is created `pause=True` and only resumes while a turn is in flight, and the only other `set_interval` (a 0.5s clock) is scoped to the AgentsView overlay. There is no `os.cpu_count()`-sized fan-out — the delegate path runs exactly ONE sub-agent per call (the "8" is `MAX_VISIBLE_RUNS`, a display cap); any true parallel dispatch lives in the external framework. No `caffeinate`/power-assertion calls, so it never keeps the machine awake.

The real efficiency cost is during STREAMING, not idle. `_refresh_view()` (`app.py:1450`) is called unconditionally at the tail of `on_conductor_signal_message` for **every** signal — including every text/thinking token delta — and each call does O(transcript) work (`list(conductor.messages())`, a full `derive_agent_runs` scan that splits every assistant message, `MessageList.sync` re-grouping, and `project_snapshot`). Because the GIL serializes this onto one core, a long session streaming a long reply pins a single core for the duration of every response — sustained heat and battery draw on a passive Air, growing with conversation length (CPU-1/CPU-2). The framework's `MessageList.sync` caps the actual re-render to the changed tail, so this is event-loop CPU overhead, not a render storm — a debounce removes most of it. `/export` and `/share` add a one-shot synchronous render freeze (CPU-3).

### Startup / Apple Silicon / install
Native-arm64-clean by construction (AS-03). The shipped artifact is a pure `py3-none-any` wheel with zero compiled code; every transitive native dependency that runs at runtime ships native arm64/universal2 (pydantic_core, rpds_py, cryptography, cffi, regex, charset_normalizer, nh3) and installs without a compiler. Crucially the agent ships NO heavy native LLM deps (no tiktoken/tokenizers/numpy/uvloop/SDKs) — the framework reaches LLMs through httpx + pydantic, keeping the native footprint small and fully arm64-covered. The single residual architecture risk is intrinsic to the pure-wheel model: an x86 CPython under Rosetta (Intel-Homebrew Python migrated to Apple Silicon, or a Rosetta terminal) silently installs x86 wheels and runs ~2x slower with ~2x RAM, and nothing detects or warns (AS-01). Install footprint (~106MB site-packages) is reasonable for a Python TUI; the only trim is dropping dev-only packages from runtime venvs (disk-05).

### Quick wins (ordered)
1. **Debounce `_refresh_view` during streaming** (CPU-1) — biggest single low-resource win; stops per-token core pinning.
2. **Short-circuit `derive_agent_runs` on pure deltas** (CPU-2) — recompute only on tool signals.
3. **Add the Rosetta arch hint in `entry.run()`** (AS-01) — pure stdlib, prevents the worst swap/thermal outcome.
4. **Introduce one `atomic_write_text(path, text, mode)` helper** and route auth vault, settings, transcript rewrite, and upgrade marker through it (disk-01/02/03/04 + MAC-SEC-001 in one shot).
5. **Offload `/export` and `/share` to `asyncio.to_thread`** and drop `guess_lexer` (CPU-3).
6. **Document a runtime-only (`no [dev]`) install** (disk-05).

### Bigger efforts
- Re-architect the conductor→view projection to be **incremental/event-typed** rather than recomputing `list(messages)` + `derive_agent_runs` + `project_snapshot` from scratch — make full snapshots a boundary event, not a per-delta one. This is the durable fix behind CPU-1/CPU-2.
- Harden the managed-tool fetcher's arch selection (AS-02) to require arch-tagged assets and map arm64↔aarch64, so no wrong-arch helper can ever land on disk.
- Optionally CI-pin arm64/universal2 wheel availability for the critical native deps across CPython 3.11-3.13 so a future bump can't regress arm64 users into a source build.

---

## Completeness critic — additional missed gaps

No always-on insight timer. I have a complete and confirmed picture of what was missed. Let me compile the findings.

## Missed low-resource Mac risks (confirmed against source)

**1. No App Nap / keep-awake handling during long turns and detached background processes — battery & responsiveness.** Nothing in the package opts out of macOS App Nap or asserts a power-management activity. When IndusCode sits idle in a backgrounded Terminal tab while a long model turn streams (`conductor.run`) or while detached daemons run, macOS can throttle the process's timers and I/O under App Nap, stalling the streaming UI and the `_watch_exit`/`_pump` tasks. More importantly, the inverse: `capability_deck/cards/bg_process.py:173` launches detached children with `asyncio.create_task(self._watch_exit(handle))` and pumps that the user expects to keep making progress (`bg_process.py` doc: "a server, a watcher, a build in --watch mode … you start once and observe over time"), but neither the parent nor the child requests a `caffeinate`-style assertion, so a fanless Air going to sleep / napping silently pauses them. There is no `caffeinate`, `NSProcessInfo beginActivity`, or any keep-awake anywhere (grep for `caffeinate|appnap|NSProcessInfo|beginActivity` returns nothing). This is a real Mac-specific gap the Windows audit wouldn't surface.

**2. Credentials stored in a plaintext `auth.json` rather than the macOS Keychain — security.** `workspace/locator.py:151` maps `auth_path` to a plaintext `auth.json` under `~/.pindusagi`, and `boot/auth_vault.py` writes OAuth tokens / API keys there as JSON. The only protection is the file-mode `chmod 0600` (and the confirmed brief world-readable window + non-atomic rewrite). On macOS the idiomatic secure store is the Keychain (`security`/`SecItem`/`keyring`), which the codebase never touches (grep `keychain|keyring|SecItem` finds only a comment in `runtime_bridge/contract.py:140`). Plaintext-on-disk is materially weaker on Mac than what the platform offers, and it means tokens land in any Time Machine backup in cleartext. The confirmed findings only flag the *window* and *atomicity*, not the *plaintext-vs-Keychain* decision itself — that's the larger missed point.

**3. Per-message transcript appends call `mkdir(parents=True, exist_ok=True)` on every write — redundant SSD syscalls + FSEvents/Spotlight churn.** `conductor/transcript_store.py:139` re-runs `root.mkdir(...)` inside `_append` on *every* persisted node (not just first write), and the profile dir lives under `~/.pindusagi` (`workspace/locator.py:217`) — i.e. inside the user's home, which Spotlight indexes and Time Machine backs up by default. Each turn produces multiple `*.ndjson` appends (one per node via `_persist_tail`), so a busy session generates a steady stream of file-modification FSEvents that trigger Spotlight re-index and TM snapshot churn. Excluding the profile dir from Spotlight/TM, or at least not re-`mkdir`-ing per append, would cut idle-ish background I/O on a small SSD. The confirmed disk findings cover non-atomic *rewrites* but miss this per-append `mkdir` and the Spotlight/Time-Machine-location angle entirely.

**4. No QoS / efficiency-core hinting for the offloaded blocking work — thermal/battery on Apple Silicon.** All blocking filesystem and subprocess work is pushed to the default `asyncio.to_thread` pool (`transcript_store.py:135,143`, `sessions/library.py:131,145`, `boot/runners/link_runner.py:56`). On Apple Silicon these threads inherit the process's default QoS and will happily land on performance cores. Genuinely background work (transcript persistence, session enumeration, the `/export` + `/share` pygments highlight) would be more battery- and thermal-friendly pinned to the efficiency cores via a `QOS_CLASS_UTILITY/BACKGROUND` hint. Python can't set QoS portably, so this is a known limitation rather than a bug — but it's an unaddressed Apple-Silicon efficiency axis the audit didn't note. (Minor; flag as info.)

## Dimensions / concerns that are genuinely FINE — credit where due

- **FSEvents vs polling: fine.** There is no file-watcher poll loop anywhere. `dir_reader.py:94` (`os.scandir`) is on-demand autocomplete only; `bg_process.py` reads child output via event-driven `asyncio.StreamReader` pumps, not interval polling; the link server (`channels/link/server.py`) and driver are pure `async for` over the frame stream. No busy-wait CPU drain.

- **Idle CPU: fine.** The spinner timer (`console/components/working_indicator.py:185`) is created **paused** and only `resume()`s on the busy edge, `pause()`ing the instant a turn settles — an idle console does zero animation work. There's also a `reducedMotion` setting honored at `console/app.py:929`. No idle-CPU leak (unlike the Rust sibling's flagged idle-CPU bug).

- **OAuth polling: fine.** The device-flow loop (`launch/oauth.py:655-664`) sleeps on the server-supplied `interval`, honors `slow_down` by backing off, and is deadline-bounded — no tight network poll draining battery.

- **Memory blow-ups from images: fine.** Clipboard capture is hard-capped at 50MB (`kit/clipboard_image.py:56,82`) and the image kit only sniffs magic bytes (`kit/image.py`) — no full decode/resize RAM spike.

- **Gatekeeper / notarization: N/A by design.** The distributed artifact is a pure `py3-none-any` wheel + sdist (`dist/induscode-0.1.4-py3-none-any.whl`), run by the user's own `python3`. There's no shipped Mach-O binary to notarize/staple, so Gatekeeper quarantine doesn't apply to the package (it would only ever apply to the managed helper binaries `fd`/`rg` fetched at runtime by `kit/tool_fetch.py` — and those are already covered by the confirmed arch-selection finding).

- **Accidental Rosetta of the artifact itself: N/A.** Being arch-independent Python, the wheel never forces x86; the only Rosetta risk is the *interpreter* the user happens to run under, which is exactly the confirmed `entry.py` no-arch-guard finding — correctly captured.

- **In-memory transcript growth (unified-memory/swap):** real, but framework-delegated — `conductor.messages()` returns `self._agent.state.messages` (`conductor/conductor.py:364`), and bounding is via the injected `CondenseFn` window-budget seam, not this package. Worth noting as framework-delegated rather than a new local finding.
