"""Welcome-card content tests (TS ``components/welcome.test.ts`` parity).

The TS source exercised only the pure data + selection maths (no Ink mounted):
``pickWelcomeVariant`` determinism and totality, and the rectangular mascot
geometry. Those port verbatim — this module imports the pure
:mod:`induscode.console.components.welcome` and pins the same invariants.
"""

from __future__ import annotations

from induscode.console.components import (
    MASCOTS,
    TIPS,
    WHATS_NEW,
    MascotSegment,
    WelcomeVariant,
    mascot_rows,
    pick_welcome_variant,
    random_welcome_seed,
)


def _row_width(row: tuple[MascotSegment, ...]) -> int:
    return sum(len(seg.text) for seg in row)


def test_pick_welcome_variant_is_deterministic() -> None:
    """Same seed in, same variant out — no clock, no state."""
    first = pick_welcome_variant(12345)
    second = pick_welcome_variant(12345)
    assert first == second
    assert isinstance(first, WelcomeVariant)
    assert first.mascot in MASCOTS
    assert first.tip in TIPS


def test_pick_welcome_variant_wraps_to_a_valid_mascot() -> None:
    """Every seed in a full mascot cycle lands on the matching face in order."""
    for index in range(len(MASCOTS) * 3):
        variant = pick_welcome_variant(index)
        assert variant.mascot is MASCOTS[index % len(MASCOTS)]


def test_pick_welcome_variant_is_total_over_negative_seeds() -> None:
    """A negative seed still lands on a valid mascot and tip (no negative index)."""
    for seed in (-1, -7, -123, -1_000_000_001):
        variant = pick_welcome_variant(seed)
        assert variant.mascot in MASCOTS
        assert variant.tip in TIPS


def test_pick_welcome_variant_mascot_and_tip_do_not_lock_step() -> None:
    """The tip advances on a different stride than the mascot.

    Stepping the seed by exactly one mascot cycle holds the mascot index fixed
    while advancing the tip, so the two axes vary independently.
    """
    base = pick_welcome_variant(0)
    stepped = pick_welcome_variant(len(MASCOTS))
    assert stepped.mascot is base.mascot
    assert stepped.tip != base.tip


def test_mascot_rows_are_width_rectangular() -> None:
    """The head block is a constant nine cells wide for every face.

    The four head rows (top, eyes, mouth, base) are all nine cells, so swapping
    expressions never shifts the columns; the fifth (feet) row is the narrower
    centred row by design (TS ``"  ╹   ╹"``), so it is excluded from the
    rectangularity check.
    """
    for face in MASCOTS:
        rows = mascot_rows(face)
        head_widths = {_row_width(row) for row in rows[:4]}
        assert head_widths == {9}, f"{face.key} head rows not rectangular: {head_widths}"
        assert _row_width(rows[4]) == 7, f"{face.key} feet row width changed"


def test_mascot_rows_carry_expected_tones() -> None:
    """The eyes/mouth segments carry the matching face glyphs and tones."""
    face = MASCOTS[0]
    rows = mascot_rows(face)
    eye_row = rows[1]
    eyes = [seg.text for seg in eye_row if seg.tone == "eye"]
    assert eyes == [face.eyes[0], face.eyes[1]]
    mouth_row = rows[2]
    mouths = [seg.text for seg in mouth_row if seg.tone == "mouth"]
    assert mouths == [face.mouth]
    assert any(seg.tone == "feet" for seg in rows[4])


def test_copy_pools_are_non_empty() -> None:
    assert len(TIPS) == 6
    assert len(WHATS_NEW) == 3
    assert len(MASCOTS) == 6


def test_random_welcome_seed_in_range() -> None:
    for _ in range(50):
        seed = random_welcome_seed()
        assert 0 <= seed <= 999_999_999
