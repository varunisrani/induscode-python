"""Startup gathering — behavioural tests over the pure fs survey
(TS ``startup.ts`` had no dedicated vitest suite; these pin the gatherer per
the M5 plan: startup map sections against a tmp tree, path shortening,
section capping, and the full changelog mode matrix).

Everything drives :func:`gather_startup` / :func:`gather_changelog` against
``tmp_path`` sandboxes — read-only probes, no global state, no mocks.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from induscode.console import (
    StartupChangelog,
    StartupInputs,
    StartupMap,
    gather_changelog,
    gather_startup,
)
from induscode.workspace import BRAND

PROFILE_DIR = BRAND.profile_dir_name  # ".pindusagi"


# ---------------------------------------------------------------------------
# fixtures / builders
# ---------------------------------------------------------------------------


@pytest.fixture()
def roots(tmp_path: Path) -> tuple[Path, Path]:
    cwd = tmp_path / "proj"
    home = tmp_path / "home"
    cwd.mkdir()
    home.mkdir()
    return cwd, home


def inputs(cwd: Path, home: Path, **kwargs: object) -> StartupInputs:
    return StartupInputs(cwd=str(cwd), home=str(home), version="0.2.0", **kwargs)  # type: ignore[arg-type]


def write_skill(root: Path, name: str) -> Path:
    skill_dir = root / PROFILE_DIR / "skills" / name
    skill_dir.mkdir(parents=True)
    manifest = skill_dir / "SKILL.md"
    manifest.write_text(
        "---\ndescription: A demo capability card for the startup map.\n---\nBody.\n",
        encoding="utf-8",
    )
    return manifest


def write_macro(root: Path, name: str) -> Path:
    commands = root / PROFILE_DIR / "commands"
    commands.mkdir(parents=True, exist_ok=True)
    macro = commands / f"{name}.md"
    macro.write_text("Say hello to the operator.\n", encoding="utf-8")
    return macro


def section_titles(survey: StartupMap) -> list[str]:
    return [section.title for section in survey.sections]


def section_by_title(survey: StartupMap, title: str):
    for section in survey.sections:
        if section.title == title:
            return section
    raise AssertionError(f"no {title!r} section in {survey}")


# ---------------------------------------------------------------------------
# the startup map
# ---------------------------------------------------------------------------


class TestGatherStartup:
    def test_a_bare_checkout_yields_no_sections(self, roots: tuple[Path, Path]) -> None:
        cwd, home = roots
        survey = gather_startup(inputs(cwd, home))
        assert survey == StartupMap(sections=())

    def test_surfaces_context_documents_with_shortened_paths(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        (cwd / "AGENTS.md").write_text("conventions", encoding="utf-8")
        (home / "CLAUDE.md").write_text("global notes", encoding="utf-8")

        survey = gather_startup(inputs(cwd, home))
        context = section_by_title(survey, "Context")
        # cwd collapses to ./…, home to ~/…; cwd files come first.
        assert context.lines == ("./AGENTS.md", "~/CLAUDE.md")
        assert context.count == 2

    def test_surfaces_skills_with_name_and_shortened_location(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        write_skill(cwd, "demo-skill")

        survey = gather_startup(inputs(cwd, home))
        skills = section_by_title(survey, "Skills")
        assert skills.lines == (
            f"demo-skill  ./{PROFILE_DIR}/skills/demo-skill/SKILL.md",
        )
        assert skills.count == 1

    def test_a_project_skill_shadows_a_user_skill_of_the_same_name(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        write_skill(cwd, "demo-skill")
        write_skill(home, "demo-skill")

        survey = gather_startup(inputs(cwd, home))
        skills = section_by_title(survey, "Skills")
        # Project before user: the project-local card wins, once.
        assert skills.count == 1
        assert skills.lines[0].startswith("demo-skill  ./")

    def test_surfaces_prompt_templates_deduped_project_first(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        write_macro(cwd, "foo")
        write_macro(home, "foo")  # shadowed by the project foo
        write_macro(home, "bar")

        survey = gather_startup(inputs(cwd, home))
        prompts = section_by_title(survey, "Prompts")
        assert prompts.lines == (
            f"/foo  ./{PROFILE_DIR}/commands/foo.md",
            f"/bar  ~/{PROFILE_DIR}/commands/bar.md",
        )
        assert prompts.count == 2

    def test_sections_appear_in_display_order(self, roots: tuple[Path, Path]) -> None:
        cwd, home = roots
        (cwd / "CLAUDE.md").write_text("x", encoding="utf-8")
        write_skill(cwd, "demo-skill")
        write_macro(cwd, "foo")

        survey = gather_startup(inputs(cwd, home))
        assert section_titles(survey) == ["Context", "Skills", "Prompts"]

    def test_caps_a_long_section_at_six_lines_plus_a_more_marker(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        for i in range(8):
            write_macro(cwd, f"macro-{i}")

        survey = gather_startup(inputs(cwd, home))
        prompts = section_by_title(survey, "Prompts")
        assert prompts.count == 8
        assert len(prompts.lines) == 7
        assert prompts.lines[-1] == "... 2 more"
        for line in prompts.lines[:6]:
            assert line.startswith("/macro-")

    def test_never_throws_on_unreadable_roots(self, roots: tuple[Path, Path]) -> None:
        cwd, home = roots
        # A *file* where the skills directory should be: the loaders treat it
        # as nothing-found rather than raising.
        (cwd / PROFILE_DIR).mkdir()
        (cwd / PROFILE_DIR / "skills").write_text("not a dir", encoding="utf-8")
        (cwd / PROFILE_DIR / "commands").write_text("not a dir", encoding="utf-8")

        survey = gather_startup(inputs(cwd, home))
        assert survey.sections == ()


# ---------------------------------------------------------------------------
# the changelog survey
# ---------------------------------------------------------------------------

CHANGELOG = """# Changelog

## [0.3.0] - 2026-06-01

- newest entry

## [0.2.0]

- middle entry

## [0.1.0]

- oldest entry
"""


class TestGatherChangelog:
    def test_no_changelog_path_yields_none(self, roots: tuple[Path, Path]) -> None:
        cwd, home = roots
        survey = gather_changelog(inputs(cwd, home))
        assert survey == StartupChangelog(mode="none", version="0.2.0")

    def test_a_missing_file_yields_none(self, roots: tuple[Path, Path]) -> None:
        cwd, home = roots
        survey = gather_changelog(
            inputs(cwd, home, changelog_path=str(cwd / "CHANGELOG.md"))
        )
        assert survey.mode == "none"

    def test_no_version_change_yields_none(self, roots: tuple[Path, Path]) -> None:
        cwd, home = roots
        path = cwd / "CHANGELOG.md"
        path.write_text(CHANGELOG, encoding="utf-8")
        survey = gather_changelog(
            inputs(cwd, home, last_seen_version="0.2.0", changelog_path=str(path))
        )
        assert survey.mode == "none"

    def test_an_unreadable_path_yields_none(self, roots: tuple[Path, Path]) -> None:
        cwd, home = roots
        # A directory exists but cannot be read as a file.
        survey = gather_changelog(inputs(cwd, home, changelog_path=str(cwd)))
        assert survey.mode == "none"

    def test_a_version_bump_surfaces_the_condensed_body_newest_last(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        path = cwd / "CHANGELOG.md"
        path.write_text(CHANGELOG, encoding="utf-8")

        survey = gather_changelog(
            inputs(cwd, home, last_seen_version="0.1.0", changelog_path=str(path))
        )
        assert survey.mode == "full"
        assert survey.version == "0.2.0"
        assert survey.markdown is not None
        # Everything at or below the last-seen release is dropped.
        assert "## [0.1.0]" not in survey.markdown
        assert "oldest entry" not in survey.markdown
        # The preamble stays on top; the release blocks are reversed so the
        # NEWEST renders at the bottom, closest to the prompt.
        assert survey.markdown.startswith("# Changelog")
        assert survey.markdown.index("## [0.2.0]") < survey.markdown.index("## [0.3.0]")
        assert "middle entry" in survey.markdown
        assert "newest entry" in survey.markdown

    def test_no_last_seen_anchor_surfaces_condensed_only(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        path = cwd / "CHANGELOG.md"
        path.write_text(CHANGELOG, encoding="utf-8")

        # With no last-seen anchor we cannot tell a true bump from a first
        # launch, so the body is suppressed to the one-line note.
        survey = gather_changelog(inputs(cwd, home, changelog_path=str(path)))
        assert survey == StartupChangelog(mode="condensed", version="0.2.0")

    def test_an_empty_changelog_body_surfaces_condensed(
        self, roots: tuple[Path, Path]
    ) -> None:
        cwd, home = roots
        path = cwd / "CHANGELOG.md"
        path.write_text("   \n\n", encoding="utf-8")

        survey = gather_changelog(
            inputs(cwd, home, last_seen_version="0.1.0", changelog_path=str(path))
        )
        assert survey == StartupChangelog(mode="condensed", version="0.2.0")

    def test_a_fully_seen_body_falls_back_to_the_whole_changelog(
        self, roots: tuple[Path, Path]
    ) -> None:
        # parity: when the last-seen version is the changelog's FIRST entry
        # and there is no preamble, everything is dropped — and the TS
        # condenser deliberately falls back to the full body rather than
        # going empty, so the survey still reports mode "full".
        cwd, home = roots
        path = cwd / "CHANGELOG.md"
        path.write_text("## [0.1.0]\n\n- only entry\n", encoding="utf-8")

        survey = gather_changelog(
            inputs(cwd, home, last_seen_version="0.1.0", changelog_path=str(path))
        )
        assert survey.mode == "full"
        assert survey.markdown is not None
        assert "only entry" in survey.markdown
