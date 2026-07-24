'''Page-shell template — the standalone HTML/CSS scaffold the transcript
publisher fills.

Port of TS ``src/transcript-export/template.ts`` (constants verbatim; the
embedded client renderer stays JavaScript).

This module is a freshly authored single-file page: its own element names
(``<main class="xscript">``, ``.turn``, ``.turn-tag``, ``.turn-body``,
``.tool-frame``, ``.aside-note``), its own stylesheet, and its own
``{{TOKEN}}`` placeholder names — the
:data:`~induscode.transcript_export.contract.SHELL_SLOTS` values from the
transcript-export contract (``THEME_VARS``/``PAGE_SURFACE``/…/``MARKED_LIB``/
``HIGHLIGHT_LIB``). None of the class names, DOM structure, placeholder
tokens, or color values are carried over from any prior export template.

The publisher computes a value for every slot and calls :func:`fill` to splice
them in. The page is self-contained: theme colors arrive as CSS custom
properties in ``:root``, the library license notices are inlined, the session
payload is embedded as base64, and a small client renderer (the ``SCRIPT``
slot) hydrates the transcript on load.

Port note: the TS client script carried an in-browser ``highlight.js``
fallback (re-highlighting code fences when a turn arrived without
pre-rendered HTML). In this port every turn ships fully rendered at publish
time — markdown through markdown-it-py, fences through Pygments — so the
in-browser highlighter path is dropped; the client renderer only decodes the
payload and injects the already-built HTML.
'''

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, TypeAlias

from .contract import SHELL_SLOTS

__all__ = [
    "CLIENT_SCRIPT",
    "PAGE_SHELL",
    "PAGE_STYLES",
    "SlotValues",
    "fill",
]


# ---------------------------------------------------------------------------
# Stylesheet
# ---------------------------------------------------------------------------

#: The page stylesheet, emitted into the ``STYLES`` slot. Reads its colors
#: from the ``--x-*`` custom properties the ``THEME_VARS`` slot defines, so
#: re-theming is a matter of changing the variables, not the rules. Class
#: names are this page's own (``xscript``, ``turn``, ``tool-frame``,
#: ``aside-note``, the ``sgr-*`` family the painter emits, and the highlight
#: ``xhl`` block).
PAGE_STYLES: Final[str] = """
:root { color-scheme: dark light; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  background: var(--x-page-surface);
  color: var(--x-ink);
  font: 15px/1.6 ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  -webkit-font-smoothing: antialiased;
}
.xscript {
  max-width: 56rem;
  margin: 0 auto;
  padding: 2.5rem 1.25rem 6rem;
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}
.xscript-head {
  border-bottom: 1px solid var(--x-border);
  padding-bottom: 1rem;
  margin-bottom: 0.5rem;
}
.xscript-head h1 {
  margin: 0;
  font-size: 1.35rem;
  font-weight: 650;
  letter-spacing: -0.01em;
}
.xscript-head .xscript-meta {
  margin-top: 0.35rem;
  color: var(--x-ink-muted);
  font-size: 0.85rem;
}
.turn {
  background: var(--x-card-surface);
  border: 1px solid var(--x-border);
  border-radius: 0.65rem;
  padding: 1rem 1.15rem;
  overflow: hidden;
}
.turn[data-role="user"] { border-left: 3px solid var(--x-user-role); }
.turn[data-role="agent"] { border-left: 3px solid var(--x-agent-role); }
.turn[data-role="tool"] { border-left: 3px solid var(--x-tool-role); }
.turn-tag {
  display: inline-block;
  font-size: 0.72rem;
  font-weight: 650;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 0.6rem;
  color: var(--x-ink-muted);
}
.turn[data-role="user"] .turn-tag { color: var(--x-user-role); }
.turn[data-role="agent"] .turn-tag { color: var(--x-agent-role); }
.turn[data-role="tool"] .turn-tag { color: var(--x-tool-role); }
.turn-body { word-break: break-word; }
.turn-body > :first-child { margin-top: 0; }
.turn-body > :last-child { margin-bottom: 0; }
.turn-body a { color: var(--x-accent); text-decoration: none; }
.turn-body a:hover { text-decoration: underline; }
.turn-body p { margin: 0.6rem 0; }
.turn-body img { max-width: 100%; border-radius: 0.4rem; }
.turn-body code {
  font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;
  font-size: 0.88em;
  background: var(--x-note-surface);
  padding: 0.1em 0.35em;
  border-radius: 0.3rem;
}
.turn-body pre {
  background: var(--x-note-surface);
  border: 1px solid var(--x-border);
  border-radius: 0.5rem;
  padding: 0.9rem 1rem;
  overflow-x: auto;
  margin: 0.75rem 0;
}
.turn-body pre code { background: none; padding: 0; }
.tool-frame {
  font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;
  font-size: 0.85rem;
  background: var(--x-note-surface);
  border: 1px solid var(--x-border);
  border-radius: 0.5rem;
  padding: 0.85rem 1rem;
  margin: 0.5rem 0;
  overflow-x: auto;
  white-space: pre-wrap;
}
.aside-note {
  background: var(--x-note-surface);
  border: 1px dashed var(--x-border);
  border-radius: 0.5rem;
  padding: 0.75rem 1rem;
  color: var(--x-ink-muted);
  font-size: 0.9rem;
}
.sgr-bold { font-weight: 700; }
.sgr-dim { opacity: 0.72; }
.sgr-italic { font-style: italic; }
.sgr-underline { text-decoration: underline; }
.sgr-strike { text-decoration: line-through; }
.sgr-underline.sgr-strike { text-decoration: underline line-through; }
.sgr-blink { animation: x-blink 1.1s steps(2, start) infinite; }
.sgr-hidden { visibility: hidden; }
@keyframes x-blink { 50% { opacity: 0; } }
.xhl-keyword { color: var(--x-accent); }
.xhl-string { color: var(--x-user-role); }
.xhl-comment { color: var(--x-ink-muted); font-style: italic; }
.xhl-number, .xhl-literal { color: var(--x-tool-role); }
""".strip()


# ---------------------------------------------------------------------------
# Client renderer
# ---------------------------------------------------------------------------

#: The client-side renderer, emitted into the ``SCRIPT`` slot — JavaScript,
#: kept as JavaScript. Decodes the base64 session payload, walks its turns,
#: and injects each turn's already-built HTML into the ``.xscript`` root.
#: Pre-rendered markdown, highlighted fences (the page's own ``xhl-*``
#: classes), tool widgets, and SGR-painted text all arrive already-HTML in the
#: payload and are inserted verbatim; a turn that somehow lacks ``html`` falls
#: back to escaped text.
CLIENT_SCRIPT: Final[str] = """
(function () {
  "use strict";
  var root = document.getElementById("xscript-root");
  if (!root) return;

  var raw;
  try {
    raw = JSON.parse(decodeURIComponent(escape(atob(window.__XSCRIPT_PAYLOAD__ || ""))));
  } catch (err) {
    root.textContent = "Unable to decode transcript payload.";
    return;
  }

  function md(text) {
    var div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function el(tag, cls) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    return node;
  }

  function renderTurn(turn) {
    if (turn.kind === "note") {
      var note = el("div", "aside-note");
      note.innerHTML = turn.html != null ? turn.html : md(turn.text || "");
      return note;
    }
    var card = el("section", "turn");
    card.setAttribute("data-role", turn.role || "agent");
    var tag = el("span", "turn-tag");
    tag.textContent = turn.label || turn.role || "";
    card.appendChild(tag);
    var body = el("div", "turn-body");
    if (turn.html != null) {
      body.innerHTML = turn.html;
    } else if (turn.frame) {
      var frame = el("div", "tool-frame");
      frame.innerHTML = turn.frame;
      body.appendChild(frame);
    } else {
      body.innerHTML = md(turn.text || "");
    }
    card.appendChild(body);
    return card;
  }

  var turns = Array.isArray(raw.turns) ? raw.turns : [];
  for (var i = 0; i < turns.length; i++) {
    root.appendChild(renderTurn(turns[i]));
  }
})();
""".strip()


# ---------------------------------------------------------------------------
# The shell
# ---------------------------------------------------------------------------

#: The HTML page shell carrying every :data:`SHELL_SLOTS` placeholder as a
#: ``{{TOKEN}}`` marker. :func:`fill` replaces each marker with its computed
#: value. The structure: a themed ``:root``, the inlined stylesheet, the two
#: preserved library notices, the base64 payload bound to
#: ``window.__XSCRIPT_PAYLOAD__``, and the client renderer that hydrates
#: ``#xscript-root``.
PAGE_SHELL: Final[str] = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Session Transcript</title>
<style>
:root {
{{THEME_VARS}}
  --x-page-surface: {{PAGE_SURFACE}};
  --x-card-surface: {{CARD_SURFACE}};
  --x-note-surface: {{NOTE_SURFACE}};
}
{{STYLES}}
</style>
</head>
<body>
<main class="xscript">
  <header class="xscript-head">
    <h1>Session Transcript</h1>
    <div class="xscript-meta">Self-contained HTML export</div>
  </header>
  <div id="xscript-root"></div>
</main>
<script>
/* {{MARKED_LIB}} */
</script>
<script>
/* {{HIGHLIGHT_LIB}} */
</script>
<script>
window.__XSCRIPT_PAYLOAD__ = "{{PAYLOAD}}";
</script>
<script>
{{SCRIPT}}
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Fill
# ---------------------------------------------------------------------------

#: The map a :func:`fill` call supplies — one value per
#: :data:`~induscode.transcript_export.contract.ShellSlot` token. A value may
#: be omitted, in which case its placeholder is replaced with the empty string
#: (so a partial fill leaves no stray ``{{TOKEN}}`` in the output).
SlotValues: TypeAlias = Mapping[str, str]


def fill(template: str, values: SlotValues) -> str:
    """Replace every ``{{TOKEN}}`` placeholder in a template with the value
    supplied for that slot, returning the filled string.

    Walks the known :data:`SHELL_SLOTS` (not an open scan), so only
    sanctioned placeholders are substituted and a stray ``{{…}}`` in user
    content is left untouched. Each token is replaced globally; a slot with no
    supplied value collapses to the empty string. The replacement is
    value-literal (plain ``str.replace``, no pattern language), so nothing in
    a value is ever interpreted.

    :param template: the shell carrying ``{{TOKEN}}`` markers
    :param values: the per-slot values to splice in
    """
    out = template
    for token in SHELL_SLOTS.values():
        value = values.get(token, "")
        out = out.replace("{{" + token + "}}", value)
    return out
