"""Image kit — magic-byte sniffing for the two raster formats the agent ships
support for, plus a tiny asset-naming helper.

This is a leaf utility: framework-agnostic, stdlib-only, and pure apart from
the byte reads it is handed. Two unrelated jobs live here because both are
small and both are about turning opaque bytes / platform tuples into a stable
name:

- :func:`sniff_image_format` / :func:`detect_image_media_type` classify a byte
  buffer as PNG or JPEG by inspecting its leading signature bytes. The
  signatures are an interface-dictated constant — they are fixed by the PNG
  and JFIF/EXIF container specifications, not a choice we make.
- :func:`resolve_asset_name` renders a release-asset file name from a small
  template by substituting platform / architecture / version tokens, so a
  provisioner can locate the right download for the host without a per-tool
  switch.

Nothing here performs I/O: callers read the bytes (a file head, a clipboard
blob, a fetched body) and pass them in. That keeps the module trivially
testable and usable from any host.

Port of TS ``src/kit/image.ts``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal, Sequence, TypeAlias

__all__ = [
    "AssetNameContext",
    "ByteSource",
    "IMAGE_SNIFF_BYTES",
    "ImageFormat",
    "ImageMediaType",
    "detect_image_media_type",
    "is_supported_image",
    "media_type_for_image_format",
    "resolve_asset_name",
    "sniff_image_format",
]

# ---------------------------------------------------------------------------
# Image format detection
# ---------------------------------------------------------------------------

#: The raster image formats this kit can recognise from their leading bytes.
#:
#: Deliberately tiny — the agent only ever needs to tell PNG and JPEG apart
#: for its attachment / clipboard paths; anything else is reported as
#: unrecognised (``None``) rather than guessed.
ImageFormat: TypeAlias = Literal["png", "jpeg"]

#: The IANA media types :data:`ImageFormat` values map to.
#:
#: Used when a recognised format must be handed to the framework attachment
#: model, which speaks media-type strings.
ImageMediaType: TypeAlias = Literal["image/png", "image/jpeg"]

#: The PNG file signature: the eight fixed bytes every PNG stream opens with.
#:
#: ``89 50 4E 47 0D 0A 1A 0A`` — interface-dictated by the PNG container
#: format (the high bit set on the first byte, the ASCII tag, then CR LF SUB
#: LF to catch transfer corruption). Not a value we are free to change.
_PNG_SIGNATURE: Final[tuple[int, ...]] = (0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A)

#: The JPEG Start-Of-Image marker: the first three bytes of every JFIF / EXIF
#: stream.
#:
#: ``FF D8 FF`` — interface-dictated by the JPEG/JFIF container; the third
#: byte begins the first marker segment. Three bytes is enough to distinguish
#: JPEG from the other formats the agent handles.
_JPEG_SIGNATURE: Final[tuple[int, ...]] = (0xFF, 0xD8, 0xFF)

#: The widest signature checked, so a caller knows the minimum head to read.
IMAGE_SNIFF_BYTES: Final[int] = len(_PNG_SIGNATURE)

#: A byte source this module can read a leading window from.
#:
#: ``bytes`` / ``bytearray`` and a plain list of ints all satisfy this, so a
#: caller never has to convert before sniffing (the Python analogue of the TS
#: ``ArrayLike<number>``).
ByteSource: TypeAlias = Sequence[int]


def _starts_with(data: ByteSource, signature: tuple[int, ...]) -> bool:
    """Whether ``data`` opens with the given fixed signature.

    Compares byte-for-byte from offset zero; a buffer shorter than the
    signature can never match (and short-circuits without reading past its
    end).
    """
    if len(data) < len(signature):
        return False
    for index, expected in enumerate(signature):
        if data[index] != expected:
            return False
    return True


def sniff_image_format(data: ByteSource) -> ImageFormat | None:
    """Classify a byte buffer as PNG or JPEG by its leading signature.

    Reads at most :data:`IMAGE_SNIFF_BYTES` bytes from the front of ``data``
    and returns the matching :data:`ImageFormat`, or ``None`` when neither
    signature matches (an empty buffer, a truncated head, or any other
    format). Pure: it inspects the buffer and allocates nothing.

    :param data: the leading bytes of a candidate image (a file head is enough)
    """
    if _starts_with(data, _PNG_SIGNATURE):
        return "png"
    if _starts_with(data, _JPEG_SIGNATURE):
        return "jpeg"
    return None


def media_type_for_image_format(format: ImageFormat) -> ImageMediaType:
    """Map a recognised :data:`ImageFormat` to its IANA media type."""
    return "image/png" if format == "png" else "image/jpeg"


def detect_image_media_type(data: ByteSource) -> ImageMediaType | None:
    """Detect the media type of a byte buffer, or ``None`` when unrecognised.

    A convenience over :func:`sniff_image_format` for callers that speak
    media-type strings (e.g. the framework attachment model) rather than the
    internal :data:`ImageFormat` tag.

    :param data: the leading bytes of a candidate image
    """
    format = sniff_image_format(data)
    return None if format is None else media_type_for_image_format(format)


def is_supported_image(data: ByteSource) -> bool:
    """Whether ``data`` is a buffer this kit recognises as a supported image."""
    return sniff_image_format(data) is not None


# ---------------------------------------------------------------------------
# Asset-name resolution
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AssetNameContext:
    """The platform / architecture / version facts a :func:`resolve_asset_name`
    template can interpolate.

    Field names mirror the substitution tokens; every member is optional so a
    template that only references some of them can be rendered from a partial
    context (a missing token resolves to an empty string).
    """

    # The host operating system, e.g. ``"darwin"`` / ``"linux"`` / ``"win32"``.
    platform: str | None = None
    # The host CPU architecture, e.g. ``"arm64"`` / ``"x64"``.
    arch: str | None = None
    # The release version, e.g. ``"1.2.3"`` (with or without a leading ``v``).
    version: str | None = None
    # The bare tool / binary name, e.g. ``"fd"`` / ``"rg"``.
    name: str | None = None


#: The substitution tokens :func:`resolve_asset_name` understands inside a
#: template, each written as ``{token}``.
_ASSET_TOKENS: Final[tuple[str, ...]] = ("platform", "arch", "version", "name")


def resolve_asset_name(template: str, context: AssetNameContext) -> str:
    """Render a release-asset file name from a ``{token}`` template.

    Replaces each ``{platform}`` / ``{arch}`` / ``{version}`` / ``{name}``
    occurrence with the matching :class:`AssetNameContext` field (an absent
    field becomes the empty string), leaving every other character verbatim.
    This lets a provisioner declare one template per tool — e.g.
    ``"{name}-{version}-{arch}-{platform}.tar.gz"`` — instead of branching on
    the host. Pure string work, no I/O.

    :param template: the asset-name pattern with ``{token}`` placeholders
    :param context: the platform / arch / version / name facts to substitute
    """
    rendered = template
    for token in _ASSET_TOKENS:
        value: str | None = getattr(context, token)
        rendered = rendered.replace(f"{{{token}}}", value if value is not None else "")
    return rendered
