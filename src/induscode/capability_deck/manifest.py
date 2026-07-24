"""Capability catalog — the deck's single source of truth.

This module owns :data:`CAPABILITY_CARDS`: the one hand-maintained-in-one-place
tuple of :class:`CapabilityCard` rows the rest of the deck reads from. Every
index, lookup, and profile-membership query is *derived* from this tuple, so
there is never a second parallel map to keep in sync.

The catalog is exactly the framework built-ins — read/write/edit/ls/grep/find/
bash/process/the checklist pair/web search & fetch — projected out of the
single :data:`BUILTIN_BRIDGE` table in :mod:`.builtin_bridge`. The app-novel
cards (checklist, daemon proxy, delegate, SaaS actions, working memory) live
in :mod:`.cards` and are concatenated onto the built-in selection by the
provisioner's profile table, exactly as the TS lineage did.

A :class:`CapabilityCard` is metadata plus a builder: the wire-facing id, the
deck-side title/summary prose, and a ``build(ctx)`` that mints the live
:data:`Capability`. The card does not carry profile membership — that lives in
the profile table the provisioner consults — so the card shape stays the small
catalog row the contract froze.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from .builtin_bridge import BuiltinDescriptor, builtin_descriptors
from .contract import CapabilityCard, CapabilityId, CardProfiles, DeckProfile

__all__ = [
    "CAPABILITY_CARDS",
    "CAPABILITY_INDEX",
    "CARD_PROFILES",
    "capability_ids",
    "cards_for_profile",
    "find_card",
    "has_capability",
]


# ---------------------------------------------------------------------------
# Card projection
# ---------------------------------------------------------------------------


def _card_of(descriptor: BuiltinDescriptor) -> CapabilityCard:
    """Project one :class:`BuiltinDescriptor` into the contract's
    :class:`CapabilityCard` shape — drop the profile membership (the
    provisioner reads that from the profile table) and keep id, prose, and the
    build closure."""
    return CapabilityCard(
        id=descriptor.id,
        title=descriptor.title,
        summary=descriptor.summary,
        build=descriptor.build,
    )


# ---------------------------------------------------------------------------
# The catalog
# ---------------------------------------------------------------------------

#: The static capability catalog — the deck's single source of truth.
#:
#: One ordered tuple of catalog rows, every row a framework built-in projected
#: from the bridge table. Consumers never hand-build a parallel list — they
#: read this tuple (or the derived :data:`CAPABILITY_INDEX` /
#: :data:`CARD_PROFILES` below).
CAPABILITY_CARDS: tuple[CapabilityCard, ...] = tuple(
    _card_of(descriptor) for descriptor in builtin_descriptors()
)

#: The catalog keyed by wire-facing :data:`CapabilityId`, derived from
#: :data:`CAPABILITY_CARDS`. Resolves a ``--tools name1,name2`` selection or a
#: model-named tool to its card in O(1) without a second hand-maintained map.
CAPABILITY_INDEX: Mapping[CapabilityId, CapabilityCard] = MappingProxyType(
    {card.id: card for card in CAPABILITY_CARDS}
)

#: Profile membership for every catalog row, keyed by id and derived from the
#: bridge table. The data-driven provisioner intersects this with a requested
#: profile to assemble a session's capability set — no per-profile build
#: functions, just a table walk.
CARD_PROFILES: Mapping[CapabilityId, CardProfiles] = MappingProxyType(
    {descriptor.id: descriptor.profiles for descriptor in builtin_descriptors()}
)


# ---------------------------------------------------------------------------
# Derived lookups
# ---------------------------------------------------------------------------


def capability_ids() -> list[CapabilityId]:
    """The wire-facing ids of every catalog row, in catalog order."""
    return [card.id for card in CAPABILITY_CARDS]


def has_capability(id: CapabilityId) -> bool:
    """True when a catalog row exists under this id."""
    return id in CAPABILITY_INDEX


def find_card(id: CapabilityId) -> CapabilityCard | None:
    """Fetch a catalog row by id, or ``None`` when the id is unknown."""
    return CAPABILITY_INDEX.get(id)


def cards_for_profile(profile: DeckProfile) -> list[CapabilityCard]:
    """The catalog rows that participate in a profile, in catalog order.

    ``all`` returns every row; a named profile keeps only the rows whose
    membership (read from :data:`CARD_PROFILES`) admits it. The single place
    profile filtering happens, so the provisioner stays a thin walk over this
    result.

    :param profile: the requested deck profile
    """
    if profile == "all":
        return list(CAPABILITY_CARDS)
    selected: list[CapabilityCard] = []
    for card in CAPABILITY_CARDS:
        profiles = CARD_PROFILES.get(card.id)
        if profiles is not None and profile in profiles:
            selected.append(card)
    return selected
