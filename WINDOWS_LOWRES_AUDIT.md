# Windows + Low-Resource Laptop Fitness Audit — induscode-python-rebuild
_induscode (Python/Textual) v0.1.4 — generated 2026-06-30 via 16-agent verified workflow_

**Verdict:** PARTIALLY OPTIMIZED — usable on a mainstream 64-bit Windows laptop but not tuned for low-resource hardware. The packaging and path-portability stories are genuinely good (pure-Python wheel, no compiler, pathlib everywhere), but a self-inflicted cold-start import floor, an unbounded in-session transcript leak, and an uncapped 8-way sub-agent fan-out make it heavier than it needs to be on a 4-8GB / 2-4-core machine. None of the issues are crashes; most are fixable cheaply.

**Scores:** Windows compatibility 58/100 · Low-resource (RAM/CPU/startup) 50/100

**Confirmed findings:** 38 of 41 verified (by severity: {"high":5,"medium":7,"low":16,"info":10})

## Top risks
1. Cold-start import floor: workspace/brand.py:28 + boot/__init__.py:27-62 pull indusagi.shell_app → mcp on EVERY command (even --version), giving ~1-1.8s warm / 4-10s first-run on a slow-disk Windows laptop
2. Unbounded RAM growth: TranscriptStore (transcript_store.py:399-406) pins full message content for the whole session and the condenser never prunes it; auto-compaction re-flattens the growing branch every turn (~O(N²)) — drives swapping on a 4-8GB box
3. Uncapped 8-way sub-agent fan-out (delegate_runner.py:270-358) on 2-4 cores — the TS lineage shipped INDUS_MAX_PARALLEL_TASKS=2 for exactly this; the Python rebuild dropped it
4. Background-process stop() (bg_process.py:149) kills only the cmd.exe wrapper, orphaning dev servers/watchers that keep holding RAM and ports — the one thing a 4-8GB laptop can't afford
5. Non-atomic auth.json write rewritten on every OAuth refresh (auth_vault.py:130) — an AV/OneDrive lock or crash mid-write truncates the credential store, forcing a full re-login

## Quick wins
1. brand.py:28 — hardcode '.pindusagi' (already in the comment) instead of importing indusagi.shell_app, removing mcp + framework from --version/--help and from `import induscode`
2. session.py:39 — defer `from indusagi.mcp import …` into the live-session builder so mcp loads only when a session actually enrolls MCP tools
3. delegate_runner.py:270-358 — add a shared asyncio.Semaphore (default 2, INDUS_MAX_PARALLEL_TASKS, sized from os.cpu_count()) before spawning sub-agents
4. auth_vault.py:130 + manager.py:137 + transcript_store.py:149 + apply.py:87 — route all whole-file rewrites through one atomic helper (temp file → fsync → os.replace)
5. external_editor.py:40 — use `notepad` on win32 instead of `vi`
6. integrations.py:787,813 — wrap transcript export in asyncio.to_thread and run `gh gist create` via create_subprocess_exec with a timeout so the TUI keeps painting
7. conductor.py:1050-1071 — cap recorded-bash output with a byte ceiling + truncation marker before decode and before storing it as a node

## induscode-python-rebuild — Low-Resource Windows Audit

**Bottom line:** induscode (Python 3.11+ rebuild) is *runnable* on a low-end Windows laptop and installs cleanly without a compiler — a real advantage over the Node and Rust lineages — but it is **not tuned** for constrained hardware. The dominant problems are a cold-start import floor that loads `mcp` + the framework `shell_app` barrel on *every* command (even `--version`), an unbounded transcript store that pins full message content in RAM for the whole session, and an uncapped 8-way sub-agent fan-out that the TS lineage explicitly capped at 2. All findings point at code actually read; no crashes, mostly graceful degradation.

| Score | Value | For context |
|-------|-------|-------------|
| **Windows compatibility** | **58 / 100** | Node TS 47, Rust 60 |
| **Low-resource fitness** | **50 / 100** | Node TS 36, Rust 74 |

Python lands above the Node version on both axes (no V8 heap drama, pure-wheel install, lazy `textual`) but below native Rust on low-resource fitness — CPython startup import cost and per-object memory are the structural weak spots, and this build amplifies the startup cost rather than minimizing it.

### Findings (by severity)

| Sev | Finding | File:line | Category | Fix |
|-----|---------|-----------|----------|-----|
| HIGH | Reading the brand constant eagerly imports the whole `indusagi.shell_app` barrel → `mcp` (~165ms) on EVERY invocation | `src/induscode/workspace/brand.py:28` | low-resource | Hardcode `".pindusagi"` (already in the comment) or defer the framework read behind a function; add a test asserting it matches the framework brand |
| HIGH | `induscode.boot` `__init__` is a non-lazy barrel pulling runners+mcp+capability_deck before the `--version`/`--help` short-circuit runs | `src/induscode/boot/__init__.py:27-62` | low-resource | Make `boot/__init__` lazy (PEP 562 `__getattr__`) or handle meta requests in `entry.py` before importing the barrel |
| HIGH | `TranscriptStore` keeps every message node (full content) resident forever; condense never prunes the store | `src/induscode/conductor/transcript_store.py:399-406`; `conductor.py:836-837` | low-resource | After a successful condense, evict/digest the summarized head from `_state.nodes`; keep full NDJSON on disk for navigation |
| HIGH | Sub-agent (`task`) fan-out uncapped — up to 8 concurrent sub-agents on 2 cores (TS capped at 2) | `src/induscode/boot/runners/delegate_runner.py:270-358` | low-resource | Share an `asyncio.Semaphore` (default ~2, `INDUS_MAX_PARALLEL_TASKS`, sized from `os.cpu_count()`) across all delegate runs |
| HIGH | Background-process `stop()` kills only the `cmd.exe` wrapper, orphaning the real child tree (dev servers/watchers leak RAM + ports) | `src/induscode/capability_deck/cards/bg_process.py:149,205,218` | both | Spawn with `CREATE_NEW_PROCESS_GROUP` + a Win32 Job (kill-on-close), or `taskkill /T /F /PID`; track/kill the descendant tree |
| MED | Auto-compaction rebuilds + re-summarizes the FULL unpruned store branch every turn past 200 messages (~O(N²) over a session) | `src/induscode/conductor/conductor.py:660-672,824-837` | low-resource | Gate condense on a token budget; run against the agent's already-bounded message list; track a high-water mark to skip re-summarizing the head |
| MED | Recorded bash buffers entire stdout (no cap), copies it, and persists it as a permanent transcript node | `src/induscode/conductor/conductor.py:1050-1071,1079-1084,725-746` | low-resource | Stream + cap output (reuse the bg-process ring buffer / byte ceiling with a `…truncated` marker) before decode and before storing |
| MED | `mcp` (165ms, `mcp.types` 60ms) loads on every run despite only being needed for a live session | `src/induscode/boot/runners/session.py:39` | low-resource | Defer `from indusagi.mcp import …` into the function that builds the live session conductor |
| MED | ~88 MB baseline RSS from eager `textual`+`mcp`; `mcp` ~doubles RSS even with no MCP servers configured | `src/induscode/boot/runners/session.py:39`; `console/app.py:80-85` | both | Lazy-import `mcp` and other heavy framework barrels only when MCP is configured / console launches |
| MED | Transcript export runs Pygments + markdown-it synchronously on the event loop → TUI freezes | `src/induscode/console/slash_commands/integrations.py:787,807` | both | `await asyncio.to_thread(_export_transcript_html, …)` on a snapshot of `conductor.messages()` |
| MED | `/share` runs `gh gist create` with blocking `subprocess.run` on the loop | `src/induscode/console/slash_commands/integrations.py:813-817` | both | Use `await asyncio.create_subprocess_exec(...)` + `communicate()` with a timeout |
| MED | `auth.json` written via non-atomic truncate+write, rewritten on every OAuth token refresh | `src/induscode/boot/auth_vault.py:130` (callers 199,225,277,295,312) | windows-compat | Temp file in same dir → write/flush/`fsync` → `os.replace()` (atomic on NTFS); share helper across all config writers |
| LOW | `import induscode` advertises a cheap lazy barrel but loads ~796 modules incl. `mcp`+`shell_app` | `src/induscode/__init__.py:15` | low-resource | Source `VERSION` via `importlib.metadata` directly; stop importing the `shell_app`-tainted brand at top level |
| LOW | Ships only a pure-Python wheel — ~745+ modules byte-compiled + Defender-scanned on first run | `pyproject.toml:1-7` | both | Precompile on install (`pip install --compile` / `compileall`); consider a zipapp/PyInstaller onefile; document a Defender exclusion |
| LOW | `TranscriptStore._commit` copies the whole nodes dict per appended message (~O(N²) churn) | `src/induscode/conductor/transcript_store.py:399-406` | low-resource | Mutate one owned dict in place, or use a persistent map with structural sharing |
| LOW | `SessionLibrary.list(deep=True)` opens + parses every saved session concurrently (transient spike) | `src/induscode/sessions/library.py:94-97,234-256` | low-resource | Bound concurrency with a semaphore; release each store after extracting preview/count |
| LOW | `[mcp]` extra pulls `cryptography` (win_amd64-only wheels) → sdist compile fails on 32-bit / ARM64 Windows | `pyproject.toml:39` | windows-compat | Document 64-bit-only, or ask upstream to make the mcp server stack optional; recommend `--only-binary=:all:` to fail fast |
| LOW | ~70-90MB / ~40-pkg closure (cryptography + uvicorn/starlette + pywin32) — slow cold install on HDD + Defender | `pyproject.toml:39` | both | Make the mcp server stack opt-in for client-only users; document install size/time |
| LOW | External editor falls back to `vi` (absent on Windows) → silent no-op | `src/induscode/kit/external_editor.py:40,62,108` | windows-compat | `notepad` on win32; resolve `.cmd`/`.bat` launchers via `shutil.which()` |
| LOW | Clipboard-image reader has no Windows path (returns None); image paste dead on Windows | `src/induscode/kit/clipboard_image.py:140-154,200` | windows-compat | Add a win32 branch (`Get-Clipboard -Format Image` or Pillow `ImageGrab.grabclipboard()`) |
| LOW | `os.chmod(auth.json, 0o600)` is a no-op on NTFS — credential file not actually restricted despite "authoritatively" docstring | `src/induscode/boot/auth_vault.py:65,131` | windows-compat | Set a restrictive ACL on win32 (`icacls`/`SetNamedSecurityInfo`); drop the misleading wording |
| LOW | settings.json / transcript branch-rewrite / upgrade marker also use non-atomic `write_text` | `settings/manager.py:137`; `conductor/transcript_store.py:149`; `boot/upgrade/apply.py:87` | windows-compat | Route all whole-file rewrites through the atomic helper |
| LOW | Session scope dir embeds the full cwd into a filename; no `\\?\` long-path handling → MAX_PATH risk | `src/induscode/boot/runners/session.py:466-481` | windows-compat | Use a readable prefix + short hash of the cwd; or prefix Windows paths with `\\?\` |
| LOW | Tab path-completion only recognizes `/`, not Windows backslashes | `src/induscode/console/input/providers.py:227,245,252,265` | windows-compat | Split on last `/` or `\\`; append `os.sep` for directory suggestions |
| LOW | `/copy` clipboard write uses blocking `subprocess.run` on the loop, no timeout | `src/induscode/console/slash_commands/integrations.py:217-222` | both | Run via `asyncio.to_thread` / `create_subprocess_exec` with a small timeout |
| LOW | POSIX-only shell quoting (single quotes) breaks paths with spaces under cmd.exe (conditional on framework dispatch) | `src/induscode/kit/shell.py:50-89` | windows-compat | Branch quoting on `sys.platform`, or pass argv lists without a shell |
| LOW | Open-ended `>=` floors, no lockfile — fresh installs drift to latest majors | `pyproject.toml:31-43` | both | Add tested upper bounds on textual/mcp/pydantic/indusagi, or ship a constraints file |
| INFO | bg ring buffer caps line count but not line length (chatty no-newline daemon can retain tens of MB) | `src/induscode/capability_deck/cards/bg_process.py:67,81-91,119-125` | low-resource | Add a per-stream byte ceiling / per-line length cap |
| INFO | SIGTERM→SIGKILL grace escalation is a no-op on Windows; "signalled" branch unreachable | `src/induscode/capability_deck/cards/bg_process.py:183,198-221` | windows-compat | Use `CTRL_BREAK_EVENT` for graceful phase; document "signalled" as POSIX-only |
| INFO | `write_text` default translates `\n→\r\n` on Windows, contradicting "byte-compatible with TS" intent | `boot/upgrade/apply.py:87`; `settings/manager.py:137`; `boot/auth_vault.py:130` | windows-compat | Pass `newline=""` (or write bytes) to config/transcript writers |
| INFO | Branch/reset builds the full transcript file string in memory (O(n) spike — but NOT per turn) | `src/induscode/conductor/transcript_store.py:408-413` | low-resource | No action for typical use; stream node lines if huge transcripts + frequent branching become common |
| INFO | One-shot shell exec + catastrophic-command guard are framework-delegated; no del/rd/format guard in this package | `src/induscode/capability_deck/builtin_bridge.py:54-66,243-250` | windows-compat | Audit `indusagi.create_bash_tool` for Windows shell selection + Windows destructive-verb coverage |
| INFO | Paste-image (Ctrl+V) spawns a blocking subprocess on the loop (fast-fails on Windows; feature is a no-op) | `src/induscode/console/app.py:2045`; `kit/clipboard_image.py:71-76` | both | Offload via `asyncio.to_thread`; add a Windows image path |
| INFO | Per-streamed-delta scroll does two `query_one` DOM walks + immediate scroll | `src/induscode/console/app.py:1491-1492,1234-1255` | low-resource | Cache the two VerticalScroll refs after compose; coalesce scroll with `call_after_refresh` |

### Windows compatibility

The path-construction story is genuinely solid: real filesystem paths use `pathlib`/`os.path.join`, the config root resolves through `Path.home()`/`expanduser` with env overrides, the per-cwd session slug sanitizes drive-letter colons and backslashes, transcript reads are CRLF-tolerant, managed binaries get a `.exe` suffix, and the SIGINT loop-handler is correctly guarded for Windows (`NotImplementedError` → key path). The asyncio loop is left at the correct 3.8+ default (Proactor on ≥3.11, so subprocess works without an explicit policy).

The weaknesses are durability and feature-parity, not path syntax: non-atomic credential/settings writes (worst because `auth.json` is rewritten on every token refresh — exactly the file Defender/OneDrive briefly lock), a `chmod` that doesn't actually restrict the credential file on NTFS, a `vi` editor fallback and clipboard-image reader that are dead on a stock Windows console, an orphaned-child-tree leak on `bg_process.stop()`, and no `\\?\` long-path handling. None block startup; they degrade gracefully or silently.

### Low-resource fitness (RAM / CPU / startup)

This is the package's weaker axis, for a non-obvious reason: `textual` is genuinely lazy (deferred behind the console-mount seam, `repl_runner.py:159-205`), but the **brand/version constant** drags in the entire `indusagi.shell_app` barrel → `mcp` on every single invocation, including `--version`/`--help`. Combined with the non-lazy `boot/__init__` barrel, the lightest commands pay the heaviest import — measured ~745-932 modules, ~0.41s warm / 2.37s cold on a *fast* Mac, which extrapolates to ~1.0-1.8s warm / 4-10s first-run on a slow-disk Windows laptop with Defender scanning each `.pyc`.

Memory: ~88 MB baseline RSS before any model/session (mcp alone ~doubles it even with no MCP servers). That's acceptable for 4-8GB, but it compounds with **unbounded in-session growth** — `TranscriptStore` pins full message content forever and the condenser only bounds what's sent to the model, not resident RAM; auto-compaction re-flattens the growing branch every turn (~O(N²)); and recorded bash buffers uncapped output then stores it permanently. A single `cat bigfile` can spike RAM by hundreds of MB and bloat the session for its lifetime.

Real strengths worth crediting: **no `cpu_count`-sized executors and no busy-poll loops** anywhere, idle Textual timers are paused, disk I/O is consistently pushed off the loop via `asyncio.to_thread`, the on-disk transcript appends are O(1) (not a per-turn full rewrite), the bg-process card uses bounded ring buffers, and the UI caps mounted rows at 240. The foundation is sound; the regressions are the import floor, the persistent-store leak, and the uncapped fan-out.

### Packaging / install

The strongest dimension. `pip install induscode` on 64-bit Windows 10/11 with CPython 3.11-3.13 resolves entirely to prebuilt wheels — the package ships a pure-Python `py3-none-any` wheel with zero in-package native code, every native transitive dep (pydantic-core, rpds-py, regex) publishes Windows wheels, and the console-script entry points produce proper `.exe` launchers. There is no post-install or runtime binary download (the fd/rg fetcher is an inert stub; self-update is no-op migrations), so a firewalled/offline laptop isn't blocked.

Caveats: the mandatory `[mcp]` extra forces `cryptography` (win_amd64-only wheels — a hard install break on 32-bit / ARM64 Windows) plus a full uvicorn/starlette ASGI server stack + pywin32, inflating the closure to ~70-90MB of many small files (multi-minute cold install on HDD + Defender). Open `>=` floors with no lockfile are a minor reproducibility risk. Solidly fine for mainstream x86-64 Windows; a real blocker only on the narrow 32-bit/ARM64 population.

---

## Completeness critic — additional missed gaps

Based on reading the actual source, here are the genuine Windows/low-resource risks the prior audit MISSED, plus dimensions that are genuinely fine.

## Missed gaps (confirmed in source)

**1. HIGH — Redirected-stdout `UnicodeEncodeError` in `--print`/oneshot/link mode (the canonical Python-on-Windows gotcha; the entire "Windows console encoding & TTY" dimension produced ZERO confirmed findings).**
`src/induscode/boot/runners/oneshot_runner.py:42` and `src/induscode/boot/runners/link_runner.py:38-39` both stream raw model output via `sys.stdout.write(chunk)` with no encoding guard. Nowhere in the package is `sys.stdout.reconfigure(encoding="utf-8")` / `errors=` / `PYTHONIOENCODING` applied (a repo-wide grep for `reconfigure` hits only a docstring in `briefing/contract.py:217`). On Windows the REAL console is special-cased to UTF-16 so interactive use survives, but `induscode -p "..." > out.txt` or piping to another program makes Python encode via the locale code page (cp1252) with `errors="strict"` — and LLM output routinely contains em-dashes, smart quotes, box-drawing, and emoji → mid-stream crash. The only stdout safety net is `entry.py:104`'s `BrokenPipeError` catch, which does not cover `UnicodeEncodeError`. Same exposure for the meta paths `boot.py:88` (`--help`) and `boot.py:94` (`--version`) and the `launch/*` pickers, though those are usually ASCII.

**2. MEDIUM — Subprocess output decoded as UTF-8, but Windows console programs emit the OEM/ANSI code page.**
`src/induscode/conductor/conductor.py:1065` (`stdout.decode("utf-8", errors="replace")`) and `src/induscode/capability_deck/cards/bg_process.py:125` (`chunk.decode("utf-8", errors="replace")`) decode command output as UTF-8. Commands run through `asyncio.create_subprocess_shell` (`conductor.py:1056`, `bg_process.py:149`) i.e. cmd.exe via COMSPEC, and Windows tools (`dir`, `tree`, `findstr`, most native CLIs) emit cp850/cp437/cp1252. Non-ASCII bytes get silently mangled into replacement chars in the tool results the model reads back. (Faithful to the TS `Buffer.toString("utf8")`, but still a real Windows correctness gap — and distinct from the encode-side stdout issue above.)

**3. LOW–MEDIUM — No CI at all, therefore no `windows-latest` leg.** There is no `.github/workflows` directory anywhere in the repo (only `scripts/lineage_scan.py`), yet `pyproject.toml` advertises 3.11–3.13 support. None of the Windows-specific paths above (encoding, tree-kill, atomic writes, MAX_PATH) is exercised by any platform matrix. The 649-test suite proves intent but runs only on the author's macOS.

**4. LOW — `/copy` pipes UTF-8 bytes to Windows `clip.exe`.** `src/induscode/console/slash_commands/integrations.py:194-224`: `CLIPBOARD_WRITERS` correctly includes `clip` for Windows (good intent), but `subprocess.run(..., input=text, encoding="utf-8")` feeds UTF-8 to `clip.exe`, which expects the console code page / UTF-16 → non-ASCII clipboard text becomes mojibake. (The image-clipboard "no Windows path" finding already exists; this is the text path, which was assumed to work.)

**5. LOW/INFO — Credential + package command routing executes BEFORE the `--help`/`--version` short-circuit.** In `boot.py`, `_run_credential` (172) and `_run_package` (179) run before the meta short-circuit at 185-190. `_run_credential` unconditionally calls `register_built_in_oauth_providers()` (126) and constructs the disk vault/preference store on EVERY invocation, including `--version`. This compounds the already-flagged eager-barrel cold-start cost on a slow Windows disk.

**6. LOW — git-branch probe decodes with the locale code page.** `src/induscode/console/app.py:258-263` runs `git rev-parse` with `text=True` and no `encoding=`, so it decodes via `locale.getpreferredencoding()` (cp1252 on Windows) rather than UTF-8; a non-ASCII branch name raises/garbles (caught at 265, so the branch is silently dropped from the footer). Minor.

## Dimensions genuinely fine (credit)

- **asyncio & concurrency is sound for Windows.** `entry.py:90` uses plain `asyncio.run`, which on Windows 3.8+ defaults to `ProactorEventLoop` — correct for the `create_subprocess_shell` usage. A package-wide grep finds NO `loop.add_reader`/`add_writer` (the Proactor-incompatible stdin pattern), so not pinning an event-loop policy is the right call, not a gap. The verifier's "policy not pinned" worry does not apply here.
- **SIGINT handling is explicitly Windows-aware (real strength):** `console/app.py:1100-1107` wraps `loop.add_signal_handler(SIGINT, ...)` in `try/except (NotImplementedError, ...)` and falls back to the key path on platforms (Windows) where it is unimplemented.
- **`requires-python = ">=3.11"`** (`pyproject.toml`) floors out the old-asyncio-on-Windows bug surface.
- **`shutil.which` is used for all optional binaries** (clipboard writers, `gh`), so Windows PATHEXT resolution (`.exe`/`.cmd`) is handled for free.
- **`~/.pindusagi` root is NOT a real OneDrive risk.** `workspace/locator.py:231` resolves via `Path.home()` (USERPROFILE), which OneDrive Known-Folder-Move does not redirect (only Documents/Desktop/Pictures), so the global profile root is safe; only a `<cwd>/.pindusagi` that happens to sit inside a synced folder would sync, which is a user-location choice, not a code defect.
