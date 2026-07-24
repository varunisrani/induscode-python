"""Overlays subsystem — public barrel (port of TS ``src/console/overlays``).

The TS barrel exported the ``OverlayHost`` mount point plus three
always-mounted group components; under the Python dialog-API inversion
(``ModalScreen[Result]`` dismissal instead of callback props — port plan
analysis 02, risk 1) the host becomes :func:`open_overlay` — an awaited
``push_screen_wait`` flow per :data:`~induscode.console.contract.ModalKind`
returning a typed :class:`OverlayOutcome` — and the groups become the flow
modules behind it (:mod:`.pickers`, :mod:`.sessions`, :mod:`.auth`). The
console App imports the router from here rather than reaching into the
individual modules; the pure mapping helpers are re-exported for tests and
for the wave-3 ``ConsoleApp`` wiring.
"""

from .auth import (
    PluginOverlayScreen,
    PluginRequest,
    login_provider_rows,
    read_entry_mode,
    read_plugin_request,
    read_provider_id,
    read_requested_provider,
    run_oauth_flow,
    run_plugin,
    run_sign_in,
    run_sign_out,
    saved_account_rows,
    seed_oauth_state,
    select_provider_model,
)
from .boards import ModelBoard, SettingsBoard
from .pickers import (
    THEME_CHOICES,
    THEME_NAMES,
    TOGGLE_VALUES,
    authenticated_providers,
    board_adapter,
    build_settings_items,
    card_catalog_id,
    list_model_refs,
    read_scoped_payload,
    ref_to_card,
    run_model_picker,
    run_scoped_models,
    run_settings_picker,
    run_theme_picker,
)
from .router import OVERLAY_HANDLERS, OverlayFlow, OverlayOutcome, open_overlay
from .sessions import (
    run_prior_turns,
    run_session_picker,
    run_tree_navigator,
    to_session_info,
    to_tree_option,
    to_turn_option,
)

__all__ = [
    "ModelBoard",
    "OVERLAY_HANDLERS",
    "OverlayFlow",
    "OverlayOutcome",
    "PluginOverlayScreen",
    "PluginRequest",
    "SettingsBoard",
    "THEME_CHOICES",
    "THEME_NAMES",
    "TOGGLE_VALUES",
    "authenticated_providers",
    "board_adapter",
    "build_settings_items",
    "card_catalog_id",
    "list_model_refs",
    "login_provider_rows",
    "open_overlay",
    "read_entry_mode",
    "read_plugin_request",
    "read_provider_id",
    "read_requested_provider",
    "read_scoped_payload",
    "ref_to_card",
    "run_model_picker",
    "run_oauth_flow",
    "run_plugin",
    "run_prior_turns",
    "run_scoped_models",
    "run_session_picker",
    "run_settings_picker",
    "run_sign_in",
    "run_sign_out",
    "run_theme_picker",
    "run_tree_navigator",
    "saved_account_rows",
    "seed_oauth_state",
    "select_provider_model",
    "to_session_info",
    "to_tree_option",
    "to_turn_option",
]
