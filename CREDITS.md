# Credits

The **indusagi coding agent (Python rebuild, `induscode`)** is an independent implementation,
designed and written from scratch against a behavioral specification and the public API of the
`indusagi` framework — not by copying source from any prior codebase. It reuses no third-party
application source code.

## indusagi framework

The agent runs entirely on the **indusagi** framework (Python rebuild, installed from
`../indusagi-python-rebuild`), which provides the LLM API abstraction, agent core, Textual-based
terminal-UI primitives, MCP client, and observability. The framework is itself an independent
implementation and ships its own `CREDITS.md` / `NOTICE`.

## Third-party runtime dependencies

Standard open-source libraries used at runtime, each under its own license:
`markdown-it-py` (transcript-export markdown rendering), `pygments` (transcript-export syntax
highlighting), `python-ulid` (bridge-ledger keys), plus the framework's `[mcp,tui]` extras
(`mcp`, `textual`). Dev/test: `pytest`, `pytest-asyncio`, `build`.

See `NOTICE` for the notice that must travel with redistributions.
