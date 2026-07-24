"""Built-in external-runtime catalog — the shipped
:class:`~induscode.runtime_bridge.contract.ExternalRuntimeSpec` entries and
the helper that *annotates* a model with one (port of TS
``src/runtime-bridge/bridges/builtins.ts``).

The model catalog (:mod:`induscode.conductor.catalog`) owns the model list;
this layer never re-catalogues. Instead it carries a small table of the
three runtimes this build ships and a single sanctioned way to stamp a
runtime onto a model: rewrite the model's ``baseUrl`` to the synthetic
``bridge:<adapter>`` endpoint (so a card has a stable, non-HTTP address) and
return the runtime annotation alongside it.

Why a ``baseUrl`` rewrite rather than a new field on the card: the catalog
card shape is frozen and the framework ``Model`` has a fixed shape; the
``bridge:<adapter>`` convention lets a routing consumer recognize a
runtime-backed model purely from its address
(``baseUrl.startswith(scheme)``), with the full spec resolved from this
table — no schema change to the catalog.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

# The single cross-subsystem import (runtime-bridge → conductor), exactly as
# in the TS source.
from induscode.conductor.catalog import CatalogCard
from induscode.runtime_bridge.contract import (
    RUNTIME_ENDPOINT_SCHEME,
    ExternalRuntimeSpec,
    Model,
    RuntimeAdapterId,
    runtime_endpoint,
)

__all__ = [
    "BUILTIN_ADAPTERS",
    "BUILTIN_RUNTIME_SPECS",
    "RuntimeAnnotatedModel",
    "annotate_card",
    "builtin_runtime_spec",
    "spec_from_model",
    "with_runtime_endpoint",
]


# ---------------------------------------------------------------------------
# Shipped runtime specs
# ---------------------------------------------------------------------------

#: The three runtimes this build ships, keyed by adapter id.
#:
#: Each is ``external-cli`` (the spawned child owns its own login), so a
#: model bound to one is offered as available with an empty credential
#: vault. The ``binaryPath`` names the default executable the broker
#: launches when a model's spec does not override it; ``args`` are extra
#: flags prepended ahead of the bridge's own protocol flags.
BUILTIN_RUNTIME_SPECS: Final[Mapping[RuntimeAdapterId, ExternalRuntimeSpec]] = {
    "claude-cli": ExternalRuntimeSpec(
        adapter="claude-cli",
        authMode="external-cli",
        binaryPath="claude",
        args=("--output-format", "stream-json", "--verbose"),
    ),
    "codex-cli": ExternalRuntimeSpec(
        adapter="codex-cli",
        authMode="external-cli",
        binaryPath="codex",
        args=("--json",),
    ),
    "indusagi-cli": ExternalRuntimeSpec(
        adapter="indusagi-cli",
        authMode="external-cli",
        binaryPath="indusagi",
        args=("--rpc",),
    ),
}

#: The shipped adapter ids, in catalog order.
BUILTIN_ADAPTERS: Final[tuple[RuntimeAdapterId, ...]] = (
    "claude-cli",
    "codex-cli",
    "indusagi-cli",
)


def builtin_runtime_spec(adapter: RuntimeAdapterId) -> ExternalRuntimeSpec | None:
    """Look up a shipped :class:`ExternalRuntimeSpec` by adapter id
    (``None`` if none)."""
    return BUILTIN_RUNTIME_SPECS.get(adapter)


# ---------------------------------------------------------------------------
# Annotation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RuntimeAnnotatedModel:
    """A model annotated with its external runtime (TS
    ``RuntimeAnnotatedModel``): the rewritten framework model (its
    ``baseUrl`` now the ``bridge:<adapter>`` synthetic endpoint) paired with
    the resolved :class:`ExternalRuntimeSpec`. This is the value a routing
    consumer stores in its side table keyed by canonical id."""

    #: The framework model with its ``baseUrl`` rewritten to the synthetic endpoint.
    model: Model
    #: The runtime spec the broker drives this model through.
    spec: ExternalRuntimeSpec


def _model_field(model: Any, key: str) -> Any:
    """Tolerant model-field read (dataclass attribute or mapping key) —
    catalog cards retain raw records verbatim, which test sources may supply
    as plain mappings."""
    if isinstance(model, Mapping):
        return model.get(key)
    return getattr(model, key, None)


def with_runtime_endpoint(model: Model, spec: ExternalRuntimeSpec) -> Model:
    """Rewrite a framework ``Model``'s ``baseUrl`` to the synthetic
    ``bridge:<adapter>`` endpoint for ``spec.adapter``. Returns a fresh
    model; the input is never mutated (TS object spread →
    :func:`dataclasses.replace`)."""
    endpoint = runtime_endpoint(spec.adapter)
    if dataclasses.is_dataclass(model) and not isinstance(model, type):
        return dataclasses.replace(model, baseUrl=endpoint)
    # Mapping-shaped raw records (test/catalog sources): the TS spread idiom.
    return {**model, "baseUrl": endpoint}  # type: ignore[return-value]


def annotate_card(
    card: CatalogCard,
    adapter: RuntimeAdapterId,
    spec: ExternalRuntimeSpec | None = None,
) -> RuntimeAnnotatedModel | None:
    """Annotate one :class:`~induscode.conductor.catalog.CatalogCard` with a
    runtime spec.

    Resolves the spec from ``spec`` when given explicitly, else from the
    shipped table by ``adapter``. Returns the card's framework model
    rewritten to the synthetic endpoint plus the resolved spec, or ``None``
    when no spec is known for ``adapter`` (so a caller can skip non-runtime
    adapters).

    :param card: the catalog card whose model to annotate
    :param adapter: the runtime adapter to bind the model to
    :param spec: an explicit spec override; defaults to the shipped one
    """
    resolved = spec if spec is not None else builtin_runtime_spec(adapter)
    if resolved is None:
        return None
    return RuntimeAnnotatedModel(model=with_runtime_endpoint(card.model, resolved), spec=resolved)


def spec_from_model(model: Model) -> ExternalRuntimeSpec | None:
    """Decode the runtime annotation off a framework ``Model``, the inverse
    of :func:`with_runtime_endpoint`. Returns the shipped
    :class:`ExternalRuntimeSpec` for the adapter named in a
    ``bridge:<adapter>`` ``baseUrl``, or ``None`` when the model is a plain
    HTTP-provider model (its ``baseUrl`` is a real URL) or the named adapter
    is not a shipped runtime.

    This is the lookup a broker uses to recognize a runtime-backed model
    purely from its address.

    :param model: the model whose ``baseUrl`` to inspect
    """
    base_url = _model_field(model, "baseUrl")
    if not isinstance(base_url, str) or not base_url.startswith(RUNTIME_ENDPOINT_SCHEME):
        return None
    adapter = base_url[len(RUNTIME_ENDPOINT_SCHEME) :]
    return builtin_runtime_spec(adapter) if len(adapter) > 0 else None
