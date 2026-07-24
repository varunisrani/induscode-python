"""Kit — behavioral tests for the leaf helpers (port of the 10-case TS
``src/kit/kit.test.ts``).

Three independent surfaces, all pure and offline:

1. image magic-byte detection sniffs PNG and JPEG from their leading bytes
   and rejects non-images;
2. the tool-fetch provisioner builds a download request stamped with the
   fresh kit User-Agent and resolves a platform-correct managed binary path;
3. the shell helper quotes arguments that carry metacharacters and passes
   safe ones through.
"""

from __future__ import annotations

import os
import re

from induscode.kit import (
    IMAGE_SNIFF_BYTES,
    KIT_USER_AGENT,
    ReleaseAsset,
    ReleaseInfo,
    ToolDescriptor,
    build_download_request,
    build_shell_command,
    detect_image_media_type,
    is_supported_image,
    needs_quoting,
    pick_release_asset,
    plan_provision,
    quote_arg,
    resolve_managed_binary_path,
    sniff_image_format,
)

# ---------------------------------------------------------------------------
# 1. Image magic-byte detection
# ---------------------------------------------------------------------------

PNG_HEAD = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x01]
JPEG_HEAD = [0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10]


class TestImageSniff:
    def test_sniffs_png_from_its_eight_byte_signature(self) -> None:
        assert sniff_image_format(PNG_HEAD) == "png"
        assert sniff_image_format(bytes(PNG_HEAD)) == "png"
        assert detect_image_media_type(PNG_HEAD) == "image/png"
        assert is_supported_image(PNG_HEAD) is True

    def test_sniffs_jpeg_from_its_soi_marker(self) -> None:
        assert sniff_image_format(JPEG_HEAD) == "jpeg"
        assert detect_image_media_type(JPEG_HEAD) == "image/jpeg"
        assert is_supported_image(JPEG_HEAD) is True

    def test_rejects_non_images_and_truncated_heads(self) -> None:
        assert sniff_image_format([0x00, 0x01, 0x02, 0x03]) is None
        assert sniff_image_format([]) is None
        # A PNG signature truncated below the full window cannot match.
        assert sniff_image_format([0x89, 0x50, 0x4E]) is None
        assert detect_image_media_type([0x47, 0x49, 0x46]) is None
        assert is_supported_image([0x00]) is False
        assert IMAGE_SNIFF_BYTES == 8


# ---------------------------------------------------------------------------
# 2. Tool-fetch URL builder + managed path
# ---------------------------------------------------------------------------


class TestToolFetchProvisioner:
    def test_stamps_the_fresh_user_agent_on_a_download_request(self) -> None:
        request = build_download_request(
            ReleaseAsset(
                name="fd-x86_64-linux.tar.gz",
                url="https://example.invalid/fd-x86_64-linux.tar.gz",
            )
        )
        assert request.headers["User-Agent"] == KIT_USER_AGENT
        assert KIT_USER_AGENT == "indusagi-kit-provisioner/1.0"
        assert request.headers["Accept"] == "application/octet-stream"
        assert request.asset_name == "fd-x86_64-linux.tar.gz"
        assert request.url == "https://example.invalid/fd-x86_64-linux.tar.gz"

    def test_resolves_a_platform_correct_managed_binary_path(self) -> None:
        assert resolve_managed_binary_path("/opt/bin", "fd", "linux") == os.path.join(
            "/opt/bin", "fd"
        )
        assert resolve_managed_binary_path("/opt/bin", "fd", "darwin") == os.path.join(
            "/opt/bin", "fd"
        )
        # Windows gets the .exe suffix.
        assert resolve_managed_binary_path("/opt/bin", "rg", "win32") == os.path.join(
            "/opt/bin", "rg.exe"
        )

    async def test_picks_the_host_asset_by_regex_and_plans_a_full_provision(self) -> None:
        descriptor = ToolDescriptor(
            bin="fd",
            repo="owner/fd",
            asset_matcher=re.compile(r"fd-.*-x86_64-linux\.tar\.gz$"),
        )
        release = ReleaseInfo(
            tag="v1.2.3",
            assets=(
                ReleaseAsset(name="fd-1.2.3-aarch64-darwin.tar.gz", url="https://h/darwin"),
                ReleaseAsset(name="fd-1.2.3-x86_64-linux.tar.gz", url="https://h/linux"),
            ),
        )

        picked = pick_release_asset(descriptor, release)
        assert picked is not None
        assert picked.name == "fd-1.2.3-x86_64-linux.tar.gz"

        async def lookup(repo: str) -> ReleaseInfo:
            return release

        plan = await plan_provision(descriptor, "/opt/bin", lookup, "linux")
        assert plan is not None
        assert plan.bin == "fd"
        assert plan.tag == "v1.2.3"
        assert plan.target_path == os.path.join("/opt/bin", "fd")
        assert plan.download.url == "https://h/linux"
        assert plan.download.headers["User-Agent"] == KIT_USER_AGENT

        # No host asset -> None, so the caller can fall back to a system binary.
        no_match = ToolDescriptor(
            bin="fd",
            repo="owner/fd",
            asset_matcher=re.compile(r"no-such-asset"),
        )
        assert await plan_provision(no_match, "/opt/bin", lookup, "linux") is None


# ---------------------------------------------------------------------------
# 3. Shell-argument quoting
# ---------------------------------------------------------------------------


class TestShellQuoting:
    def test_passes_safe_arguments_through_unquoted(self) -> None:
        assert quote_arg("fd") == "fd"
        assert quote_arg("src/kit/index.ts") == "src/kit/index.ts"
        assert needs_quoting("plain-value") is False

    def test_single_quotes_arguments_carrying_metacharacters(self) -> None:
        assert quote_arg("a b") == "'a b'"
        assert quote_arg("$HOME") == "'$HOME'"
        assert quote_arg("") == "''"
        assert needs_quoting("a b") is True
        assert needs_quoting("") is True

    def test_escapes_embedded_single_quotes_with_the_posix_idiom(self) -> None:
        # The conventional close-escape-reopen dance.
        assert quote_arg("it's") == "'it'\\''s'"

    def test_assembles_a_full_command_line(self) -> None:
        assert build_shell_command(["rg", "--json", "foo bar", "src"]) == (
            "rg --json 'foo bar' src"
        )
        assert build_shell_command([]) == ""
