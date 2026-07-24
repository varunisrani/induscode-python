"""Kit subsystem — public barrel.

``kit/`` holds the agent's framework-agnostic leaf helpers: small, pure,
stdlib-only utilities with no dependency on the framework or on any sibling
subsystem. It re-exports five groups (the TS ``src/kit/index.ts``):

- **tool_fetch** — the managed-binary provisioner stub (fd / rg): managed
  path resolution, regex-driven release-asset selection, and a download-
  request builder stamped with this kit's own :data:`KIT_USER_AGENT`. The
  network is injected, never imported.
- **image** — PNG / JPEG magic-byte sniffing (interface-dictated signatures)
  and the ``{token}`` asset-name renderer.
- **shell** — POSIX shell-argument quoting and command assembly.
- **clipboard_image** — clipboard → temp PNG staging (best-effort, ``None``
  on any miss).
- **external_editor** — ``$VISUAL`` / ``$EDITOR`` / ``vi`` buffer hand-off.

Consumers import from :mod:`induscode.kit` rather than reaching into
individual modules. The upstream filler libraries (generic array / string /
date / json / etc. stdlib clones) are intentionally omitted: they had zero
consumers, so they are not rebuilt here.
"""

from .clipboard_image import ClipboardImageOptions, read_clipboard_image
from .external_editor import ExternalEditorOptions, open_in_external_editor
from .image import (
    IMAGE_SNIFF_BYTES,
    AssetNameContext,
    ByteSource,
    ImageFormat,
    ImageMediaType,
    detect_image_media_type,
    is_supported_image,
    media_type_for_image_format,
    resolve_asset_name,
    sniff_image_format,
)
from .shell import build_shell_command, needs_quoting, quote_arg
from .tool_fetch import (
    KIT_USER_AGENT,
    DownloadRequest,
    ProvisionPlan,
    ReleaseAsset,
    ReleaseInfo,
    ReleaseLookup,
    ToolDescriptor,
    build_download_request,
    pick_release_asset,
    plan_provision,
    resolve_managed_binary_path,
)

__all__ = [
    "AssetNameContext",
    "ByteSource",
    "ClipboardImageOptions",
    "DownloadRequest",
    "ExternalEditorOptions",
    "IMAGE_SNIFF_BYTES",
    "ImageFormat",
    "ImageMediaType",
    "KIT_USER_AGENT",
    "ProvisionPlan",
    "ReleaseAsset",
    "ReleaseInfo",
    "ReleaseLookup",
    "ToolDescriptor",
    "build_download_request",
    "build_shell_command",
    "detect_image_media_type",
    "is_supported_image",
    "media_type_for_image_format",
    "needs_quoting",
    "open_in_external_editor",
    "pick_release_asset",
    "plan_provision",
    "quote_arg",
    "read_clipboard_image",
    "resolve_asset_name",
    "resolve_managed_binary_path",
    "sniff_image_format",
]
