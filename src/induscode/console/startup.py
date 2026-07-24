"""Startup gathering — the pure resource/notices/changelog reader the banner
draws.

Port of TS ``src/console/startup.ts``. The interactive console opens with a
one-shot survey of what the session has to work with: which context documents
the agent will read, which capability cards (skills) and prompt templates
(commands) were discovered on disk, and a count of each. This module
*gathers* that survey and nothing else — it returns a small, render-agnostic
:class:`StartupMap` the banner turns into a bordered panel. It performs only
read-only filesystem probes (existence checks plus the briefing loaders) and
holds no state; given the same disk it returns the same value, so a test can
drive it against a temp tree.

It also reads (when present) a ``CHANGELOG.md`` at the app root and folds it
into a :class:`StartupChangelog` the banner shows on a version bump — full on
the first sight of a new version, a one-line "updated to" note otherwise. The
decision of *which* of those to show is the gatherer's: it is handed the
running version and the last-seen version and reports a ``mode``, so the
banner stays a dumb renderer.

Nothing here imports Textual or Rich. The banner imports the *shapes* below
and the surface calls :func:`gather_startup` once at mount; the two never
share mutable state.

Port note: the TS module hardcoded its brand profile directory
(``.indusagi``); the Python build sources it from the single
:data:`~induscode.workspace.BRAND` record (``.pindusagi``) so a rebrand edits
one file, per the workspace contract.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Final, Literal, TypeAlias

from induscode.briefing import Macro, MacroOrigin, SkillCard, SkillRoot
from induscode.briefing import gather_skill_cards, load_macros
from induscode.workspace import BRAND

__all__ = [
    "StartupChangelog",
    "StartupChangelogMode",
    "StartupInputs",
    "StartupMap",
    "StartupNotice",
    "StartupNoticeKind",
    "StartupSection",
    "gather_changelog",
    "gather_startup",
]


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StartupSection:
    """One labelled group inside the startup map.

    A section is a title, the per-entry display lines (already shortened for
    the terminal), and the *full* count the lines were derived from — which
    may exceed the number of lines when the renderer elides a long list. A
    section with no entries is omitted by :func:`gather_startup` rather than
    emitted empty.
    """

    # The group heading (e.g. ``"Context"``, ``"Skills"``).
    title: str
    # The display lines, one per surfaced entry, already path-shortened.
    lines: tuple[str, ...]
    # How many entries the section spans (>= ``len(lines)``).
    count: int


@dataclass(frozen=True, slots=True)
class StartupMap:
    """The gathered survey the banner renders as the "Startup Map" panel.

    A flat ordered list of :class:`StartupSection` values. Empty when nothing
    was found, in which case the banner renders no panel at all.
    """

    # The discovered sections, in display order.
    sections: tuple[StartupSection, ...]


#: The changelog survey the banner may render as a "What is new" block.
#:
#: - ``none``      — no changelog to show (no file, or no version change).
#: - ``full``      — the running version is newer than last-seen *and* the
#:   full body is worth showing; ``markdown`` carries it.
#: - ``condensed`` — a version change with no body to expand (or the body
#:   suppressed); only the one-line note is shown.
StartupChangelogMode: TypeAlias = Literal["none", "full", "condensed"]


@dataclass(frozen=True, slots=True)
class StartupChangelog:
    """The gathered changelog survey, with the running version it was keyed
    to."""

    # Which of the three presentations the banner should render.
    mode: StartupChangelogMode
    # The running product version this survey was computed against.
    version: str
    # The condensed changelog body (present for ``full``), markdown source.
    markdown: str | None = None


#: The per-line tone a startup notice carries.
StartupNoticeKind: TypeAlias = Literal["error", "warning", "info"]


@dataclass(frozen=True, slots=True)
class StartupNotice:
    """One out-of-band notice the banner renders above the wordmark region."""

    # The tone the line is themed with.
    kind: StartupNoticeKind
    # The notice text.
    text: str


@dataclass(frozen=True, slots=True)
class StartupInputs:
    """What :func:`gather_startup` is handed to compute the survey."""

    # The working directory the session is scoped to.
    cwd: str
    # The user's home directory (where global resources live).
    home: str
    # The running product version (for the changelog survey).
    version: str
    # The last version the user has already seen a changelog for, if any.
    last_seen_version: str | None = None
    # Absolute path of the app-root ``CHANGELOG.md``, if the app knows one.
    changelog_path: str | None = None


# ---------------------------------------------------------------------------
# Roots
# ---------------------------------------------------------------------------

#: The brand profile directory the standard resource roots sit under
#: (``.pindusagi``; sourced from the brand record — see the module docstring).
_PROFILE_DIR: Final[str] = BRAND.profile_dir_name

#: The context filenames the agent reads from a directory, in display order.
_CONTEXT_FILES: Final[tuple[str, ...]] = ("AGENTS.md", "CLAUDE.md")


def _skill_roots(cwd: str, home: str) -> list[SkillRoot]:
    """The skill roots to scan, project before user so a project-local card
    shadows a user-global one of the same name. Every root is optional."""
    return [
        SkillRoot(dir=os.path.join(cwd, _PROFILE_DIR, "skills"), origin="project"),
        SkillRoot(dir=os.path.join(home, _PROFILE_DIR, "skills"), origin="user"),
    ]


@dataclass(frozen=True, slots=True)
class _MacroRoot:
    """One prompt-template root, with its origin tag and display label."""

    dir: str
    origin: MacroOrigin
    label: str


def _macro_roots(cwd: str, home: str) -> list[_MacroRoot]:
    """The prompt-template (command) roots to scan, project before user."""
    return [
        _MacroRoot(
            dir=os.path.join(cwd, _PROFILE_DIR, "commands"),
            origin="project",
            label="project",
        ),
        _MacroRoot(
            dir=os.path.join(home, _PROFILE_DIR, "commands"),
            origin="user",
            label="user",
        ),
    ]


# ---------------------------------------------------------------------------
# Path display
# ---------------------------------------------------------------------------


def _shorten_path(path: str, cwd: str, home: str) -> str:
    """Shorten an absolute path for display: collapse the cwd to ``./…`` and
    the home directory to ``~/…``, leaving anything outside both untouched."""
    if len(cwd) > 0 and path.startswith(cwd):
        rest = path[len(cwd) :].lstrip("/\\")
        return f"./{rest}" if len(rest) > 0 else "."
    if len(home) > 0 and path.startswith(home):
        return f"~{path[len(home):]}"
    return path


#: The longest list a single section surfaces before the renderer elides it.
_MAX_SECTION_LINES: Final[int] = 6


def _cap_lines(lines: list[str]) -> list[str]:
    """Cap a line list, replacing the overflow tail with a single "… N more"
    marker so a section with many entries stays a few lines tall."""
    if len(lines) <= _MAX_SECTION_LINES:
        return list(lines)
    head = lines[:_MAX_SECTION_LINES]
    return [*head, f"... {len(lines) - _MAX_SECTION_LINES} more"]


def _section(title: str, lines: list[str]) -> StartupSection | None:
    """Build a section from a title and its raw lines, returning ``None``
    when the group is empty (so the caller can drop it). ``count`` is the
    full pre-cap span."""
    filtered = [line.strip() for line in lines]
    filtered = [line for line in filtered if len(line) > 0]
    if len(filtered) == 0:
        return None
    return StartupSection(title=title, lines=tuple(_cap_lines(filtered)), count=len(filtered))


# ---------------------------------------------------------------------------
# Resource discovery
# ---------------------------------------------------------------------------


def _gather_context(cwd: str, home: str) -> list[str]:
    """The context documents the agent reads, gathered from the cwd and the
    home directory. Each surfaced as a shortened path; duplicates (the same
    file resolved via two roots) are not possible since cwd and home are
    distinct roots, but a path seen twice is de-duplicated defensively."""
    seen: set[str] = set()
    out: list[str] = []
    for root in (cwd, home):
        if len(root) == 0:
            continue
        for name in _CONTEXT_FILES:
            path = os.path.join(root, name)
            if path in seen:
                continue
            seen.add(path)
            if os.path.exists(path):
                out.append(_shorten_path(path, cwd, home))
    return out


def _gather_skills(cwd: str, home: str) -> list[str]:
    """The capability cards discovered under the skill roots, each rendered
    as its name plus shortened location. Never throws — a missing or
    unreadable root yields nothing."""
    cards: list[SkillCard]
    try:
        cards = list(gather_skill_cards(_skill_roots(cwd, home)).cards)
    except Exception:
        cards = []
    return [f"{card.name}  {_shorten_path(card.location, cwd, home)}" for card in cards]


def _gather_prompts(cwd: str, home: str) -> list[str]:
    """The prompt templates discovered under the command roots, each rendered
    as a slash token plus shortened source. Deduped by name across roots
    (project wins). Never throws."""
    lines: list[str] = []
    claimed: set[str] = set()
    for root in _macro_roots(cwd, home):
        loaded: list[Macro]
        try:
            loaded = load_macros(root.dir, origin=root.origin, label=root.label)
        except Exception:
            loaded = []
        for macro in loaded:
            if macro.name in claimed:
                continue
            claimed.add(macro.name)
            lines.append(f"/{macro.name}  {_shorten_path(macro.source, cwd, home)}")
    return lines


# ---------------------------------------------------------------------------
# The survey
# ---------------------------------------------------------------------------


def gather_startup(inputs: StartupInputs) -> StartupMap:
    """Gather the startup map: the context documents, skills, and prompt
    templates the session opens with, each as a :class:`StartupSection`.
    Empty sections are dropped, so a brand-new checkout with nothing on disk
    yields ``StartupMap(sections=())`` and the banner renders no panel.

    Pure with respect to its :class:`StartupInputs`: only read-only
    filesystem probes, no writes, no caching.

    :param inputs: the roots and version context to survey against
    """
    cwd, home = inputs.cwd, inputs.home
    sections: list[StartupSection] = []

    context = _section("Context", _gather_context(cwd, home))
    if context is not None:
        sections.append(context)

    skills = _section("Skills", _gather_skills(cwd, home))
    if skills is not None:
        sections.append(skills)

    prompts = _section("Prompts", _gather_prompts(cwd, home))
    if prompts is not None:
        sections.append(prompts)

    return StartupMap(sections=tuple(sections))


# ---------------------------------------------------------------------------
# Changelog
# ---------------------------------------------------------------------------

#: One top-level release heading (``## 1.2.3`` or ``## [1.2.3] …``).
_ENTRY_HEADING_RE: Final[re.Pattern[str]] = re.compile(r"^##\s+\[?(\d+\.\d+\.\d+)\]?")


def _condense_changelog(markdown: str, last_seen: str | None) -> str:
    """Condense a changelog markdown body to the entries above the last-seen
    version.

    The body is split on top-level ``## `` headings (one per release).
    Entries are kept until the first heading whose version matches
    ``last_seen``; that and everything older is dropped. With no last-seen
    version, or no matching heading, the whole body is returned.
    """
    if last_seen is None or len(last_seen) == 0:
        return markdown.strip()
    kept: list[str] = []
    for line in markdown.split("\n"):
        heading = _ENTRY_HEADING_RE.match(line)
        if heading is not None and heading.group(1) == last_seen:
            break
        kept.append(line)
    joined = "\n".join(kept).strip()
    return joined if len(joined) > 0 else markdown.strip()


def _reverse_changelog_entries(markdown: str) -> str:
    """Reorder the release entries in a changelog body so the NEWEST is last.

    The condensed body arrives newest-first (matching the on-disk
    ``CHANGELOG.md``). At startup we want the latest release rendered at the
    BOTTOM of the "What is new" block — closest to the prompt — so this
    splits the body on top-level ``## `` release headings, preserves any
    leading preamble (e.g. the ``# Changelog`` title) at the top, reverses
    the order of the release blocks, and rejoins. Each block's internal
    content order is left untouched.
    """

    def is_entry_heading(line: str) -> bool:
        return _ENTRY_HEADING_RE.match(line) is not None

    lines = markdown.split("\n")
    first_entry = next((i for i, line in enumerate(lines) if is_entry_heading(line)), -1)
    if first_entry == -1:
        return markdown.strip()

    preamble = "\n".join(lines[:first_entry]).strip()
    blocks: list[list[str]] = []
    for line in lines[first_entry:]:
        if is_entry_heading(line):
            blocks.append([line])
        elif len(blocks) > 0:
            blocks[-1].append(line)
    blocks.reverse()

    body = "\n\n".join(
        joined for joined in ("\n".join(block).strip() for block in blocks) if len(joined) > 0
    )
    return f"{preamble}\n\n{body}" if len(preamble) > 0 else body


def gather_changelog(inputs: StartupInputs) -> StartupChangelog:
    """Gather the changelog survey for the banner.

    The presentation depends on the version delta:

    - no ``CHANGELOG.md``, or the running version equals the last-seen
      version → ``mode="none"`` (nothing shown);
    - a version change with a non-empty condensed body → ``mode="full"`` and
      the body in ``markdown``;
    - a version change whose condensed body is empty → ``mode="condensed"``
      (only the one-line "updated to" note).

    When the app does not track a last-seen version (``last_seen_version``
    absent), a present ``CHANGELOG.md`` is always surfaced condensed so the
    note still appears.

    :param inputs: the version context and optional changelog path
    """
    version = inputs.version
    last_seen_version = inputs.last_seen_version
    changelog_path = inputs.changelog_path

    none = StartupChangelog(mode="none", version=version)

    if changelog_path is None or not os.path.exists(changelog_path):
        return none
    if last_seen_version is not None and last_seen_version == version:
        return none

    try:
        with open(changelog_path, encoding="utf-8") as handle:
            raw = handle.read()
    except Exception:
        return none

    condensed = _condense_changelog(raw, last_seen_version)
    if len(condensed) == 0:
        return StartupChangelog(mode="condensed", version=version)
    # With no last-seen anchor we cannot tell a true bump from a first
    # launch, so the body is surfaced condensed (one-line) rather than as a
    # full block.
    if last_seen_version is None:
        return StartupChangelog(mode="condensed", version=version)
    # Render newest-at-bottom in the startup "What is new" block (closest to
    # the prompt), even though CHANGELOG.md is stored newest-first.
    return StartupChangelog(
        mode="full",
        version=version,
        markdown=_reverse_changelog_entries(condensed),
    )
