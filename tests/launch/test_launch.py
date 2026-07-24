"""Launch subsystem — unit tests (port of the TS ``launch.test.ts``, all 25
cases).

No network and no real terminal: every effectful seam is injected. The tests
pin the public launch surface assembled from the contract:

1. ``read_invocation`` parses a representative argv into the right
   ``Invocation`` (mode, prompt, model, mcp list, thinking, no-tools).
2. ``render_usage`` is generated from ``FLAG_SPECS`` alone — every flag
   description appears, proving the one-source-of-truth invariant.
3. ``gather_attachments`` resolves an ``@file`` in a tmpdir and raises a
   typed ``AttachmentError`` for a missing and an oversized file.
4. ``run_credential_command`` stores an api key through an injected fake
   vault for the api-key path, and drives the browser sign-in for an
   OAuth-capable provider (persisting the returned credentials).
5. ``print_model_catalog`` lists models from an injected source.
6. ``register_built_in_oauth_providers`` primes the adapter registry and
   ``list_login_providers`` surfaces both kinds.

Port notes
----------
- The TS fake OAuth *provider object* (with its own ``login(callbacks)``)
  becomes a fake **config** registered into the adapter registry plus a
  monkeypatched ``exchange_code`` — the assertion intent is unchanged: a
  login drives the callbacks and persists credentials into the vault.
- The TS suite pinned the framework's three provider objects (``anthropic``,
  ``openai-codex``, ``github-copilot``); the Python framework's
  ``OAUTH_PROVIDERS`` table carries ``anthropic`` and ``openai`` (confirmed
  at port time), so the priming/directory tests pin *that* set, derived from
  the same table the adapter primes from.
- The registry is primed by an explicit fixture (the TS barrel primed on
  import; the port forbids import-time registration).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from indusagi.llmgateway.credentials.oauth import OAUTH_PROVIDERS, OAuthConfig, OAuthTokens

import induscode.launch.credentials as credentials_mod
import induscode.launch.oauth as oauth_mod
from induscode.launch import (
    FLAG_SPECS,
    PROVIDER_DIRECTORY,
    AttachmentError,
    AttachmentOptions,
    CatalogFilter,
    OAuthAuthorization,
    OAuthCredentials,
    OAuthLoginCallbacks,
    OAuthProviderAdapter,
    gather_attachments,
    get_oauth_providers,
    is_oauth_capable,
    list_login_providers,
    print_model_catalog,
    read_invocation,
    register_built_in_oauth_providers,
    register_oauth_provider,
    render_usage,
    run_credential_command,
    start_oauth_login,
)

# ---------------------------------------------------------------------------
# Shared harness
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def primed_oauth_registry():
    """Prime the adapter registry for every test (the TS barrel primed it on
    import; the Python port primes explicitly), and clear it afterwards so
    fake providers never leak between tests."""
    oauth_mod._reset_oauth_providers_for_tests()
    register_built_in_oauth_providers()
    yield
    oauth_mod._reset_oauth_providers_for_tests()


@pytest.fixture(autouse=True)
def hermetic_env(monkeypatch: pytest.MonkeyPatch):
    """Strip the env-shortcut variables the api-key flow probes, so a key
    exported on the developer machine never short-circuits the prompts."""
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_OAUTH_TOKEN",
        "OPENAI_API_KEY",
        "GROQ_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


class FakeVault:
    """An in-memory ``AuthVault`` the credential tests drive instead of
    disk. Records are ``("apiKey", key, is_default)`` or
    ``("oauth", credentials, is_default)`` tuples."""

    def __init__(self) -> None:
        self.records: dict[str, dict[str, tuple[str, Any, bool]]] = {}

    async def list_accounts(self, provider: str) -> list[str]:
        return list(self.records.get(provider, {}).keys())

    async def default_account(self, provider: str) -> str | None:
        for account, (_, _, is_default) in self.records.get(provider, {}).items():
            if is_default:
                return account
        return None

    async def put_api_key(
        self, provider: str, account: str, api_key: str, make_default: bool = False
    ) -> None:
        self.records.setdefault(provider, {})[account] = ("apiKey", api_key, make_default)

    async def put_oauth(
        self,
        provider: str,
        account: str,
        credentials: OAuthCredentials,
        make_default: bool = False,
    ) -> None:
        self.records.setdefault(provider, {})[account] = ("oauth", credentials, make_default)

    async def auth_kind(self, provider: str, account: str) -> str | None:
        record = self.records.get(provider, {}).get(account)
        return record[0] if record is not None else None

    async def read_usable_key(self, provider: str, account: str) -> str | None:
        record = self.records.get(provider, {}).get(account)
        if record is None:
            return None
        kind, payload, _ = record
        return payload if kind == "apiKey" else payload.access

    async def remove(self, provider: str, account: str | None = None) -> bool:
        accounts = self.records.get(provider)
        if accounts is None:
            return False
        if account is None:
            del self.records[provider]
            return True
        return accounts.pop(account, None) is not None


def scripted_io(answers: list[str], secrets: list[str]):
    """A scripted ``CredentialIo`` that captures output and feeds canned
    answers."""
    output: list[str] = []
    asks = list(answers)
    secret_answers = list(secrets)

    class _Io:
        def print(self, line: str) -> None:
            output.append(line)

        async def ask(self, prompt: str) -> str:
            return asks.pop(0) if asks else ""

        async def ask_secret(self, prompt: str) -> str:
            return secret_answers.pop(0) if secret_answers else ""

    return _Io(), output


def fake_oauth_config(provider_id: str = "anthropic") -> OAuthConfig:
    """A deterministic, network-free framework config for a fake adapter."""
    return OAuthConfig(
        provider=provider_id,  # type: ignore[arg-type]  # runtime str is fine
        authorize_url="https://example.test/consent",
        token_url="https://example.test/token",
        client_id="fake-client",
        redirect_uri="http://localhost:0/callback",
        scopes=("fake:scope",),
    )


# ---------------------------------------------------------------------------
# 1. read_invocation — representative argv
# ---------------------------------------------------------------------------


def test_parses_a_representative_argv_into_the_right_invocation() -> None:
    inv = read_invocation(
        [
            "-p",
            "prompt",
            "-m",
            "model",
            "--mcp",
            "a",
            "--mcp",
            "b",
            "--thinking",
            "high",
            "--no-tools",
        ]
    )

    # `--print` without `--interactive` resolves to the non-interactive json
    # mode.
    assert inv.mode == "json"
    assert inv.print is True
    assert inv.interactive is False

    assert inv.prompt == "prompt"
    assert inv.model == "model"

    # Repeated list flag accumulates both endpoints in order.
    assert inv.mcp == ("a", "b")

    assert inv.thinking == "high"
    assert inv.no_tools is True


def test_derives_rpc_mode_from_json_and_accumulates_a_comma_list() -> None:
    inv = read_invocation(["--json", "--mcp", "x,y,z"])
    assert inv.mode == "rpc"
    assert inv.mcp == ("x", "y", "z")


def test_keeps_text_mode_when_interactive_overrides_print() -> None:
    inv = read_invocation(["-p", "-i", "hello"])
    assert inv.mode == "text"
    assert inv.interactive is True


# ---------------------------------------------------------------------------
# 2. render_usage — generated from FLAG_SPECS (one source of truth)
# ---------------------------------------------------------------------------


def test_usage_emits_every_flag_description_from_flag_specs() -> None:
    usage = render_usage()
    for spec in FLAG_SPECS:
        assert spec.describe in usage


def test_usage_emits_every_flag_name_and_the_file_and_terminator_conventions() -> None:
    usage = render_usage()
    for spec in FLAG_SPECS:
        assert spec.name in usage
    assert "@file" in usage
    assert "--" in usage


# ---------------------------------------------------------------------------
# 3. gather_attachments — tmpdir @file + typed errors
# ---------------------------------------------------------------------------


async def test_resolves_an_at_file_text_reference_in_a_tmpdir(tmp_path: Path) -> None:
    file = tmp_path / "note.md"
    file.write_text("hello world", encoding="utf-8")

    attachments = await gather_attachments([str(file)], AttachmentOptions(cwd=str(tmp_path)))
    assert attachments.media == ()
    assert "hello world" in attachments.prose
    assert str(file) in attachments.prose


async def test_raises_a_typed_not_found_attachment_error(tmp_path: Path) -> None:
    missing = str(tmp_path / "absent.txt")
    with pytest.raises(AttachmentError) as first:
        await gather_attachments([missing], AttachmentOptions(cwd=str(tmp_path)))
    assert first.value.kind == "not-found"
    with pytest.raises(AttachmentError):
        await gather_attachments([missing], AttachmentOptions(cwd=str(tmp_path)))


async def test_raises_a_typed_too_large_attachment_error(tmp_path: Path) -> None:
    big = tmp_path / "huge.txt"
    # Just over the 10 MB text cap.
    big.write_text("a" * (10 * 1024 * 1024 + 1), encoding="utf-8")

    with pytest.raises(AttachmentError) as raised:
        await gather_attachments([str(big)], AttachmentOptions(cwd=str(tmp_path)))
    assert raised.value.kind == "too-large"


# ---------------------------------------------------------------------------
# 4. run_credential_command — api-key + signout + listing
# ---------------------------------------------------------------------------


async def test_returns_handled_false_for_a_non_credential_leading_token() -> None:
    vault = FakeVault()
    result = await run_credential_command(
        ["not-a-verb"], vault=vault, profile_dir="/tmp/profile"
    )
    assert result.handled is False


async def test_stores_an_api_key_via_the_injected_vault_on_api_key_signin() -> None:
    vault = FakeVault()
    api_key = "sk-test-0123456789abcdefghij"
    io, _ = scripted_io([], [api_key])

    # anthropic is OAuth-capable, so an explicit --method pins the api-key
    # path.
    result = await run_credential_command(
        ["signin", "anthropic", "--method", "api-key"],
        vault=vault,
        profile_dir="/tmp/profile",
        io=io,
    )

    assert result.handled is True
    assert result.verb == "signin"
    assert result.fault is None

    assert await vault.list_accounts("anthropic") == ["default"]
    assert await vault.auth_kind("anthropic", "default") == "apiKey"
    assert await vault.read_usable_key("anthropic", "default") == api_key
    # First account is stored as the provider default.
    assert await vault.default_account("anthropic") == "default"


async def test_stores_an_api_key_for_a_provider_with_no_browser_signin() -> None:
    vault = FakeVault()
    api_key = "gsk-test-0123456789abcdefghij"
    io, _ = scripted_io([], [api_key])

    # groq is api-key only, so no method flag is needed.
    result = await run_credential_command(
        ["signin", "groq"], vault=vault, profile_dir="/tmp/profile", io=io
    )

    assert result.fault is None
    assert await vault.auth_kind("groq", "default") == "apiKey"
    assert await vault.read_usable_key("groq", "default") == api_key


async def test_removes_a_stored_credential_on_signout() -> None:
    vault = FakeVault()
    await vault.put_api_key("openai", "default", "sk-existing-key-0123456789ab", True)
    io, _ = scripted_io([], [])

    result = await run_credential_command(
        ["signout", "openai"], vault=vault, profile_dir="/tmp/profile", io=io
    )

    assert result.handled is True
    assert result.verb == "signout"
    assert result.fault is None
    assert await vault.list_accounts("openai") == []


def test_keeps_the_api_key_directory_intact_with_conventional_env_vars() -> None:
    assert len(PROVIDER_DIRECTORY) > 0
    for provider in PROVIDER_DIRECTORY:
        assert isinstance(provider.env_key, str)
        assert len(provider.env_key) > 0


async def test_rejects_a_browser_signin_for_a_provider_that_cannot_do_one() -> None:
    vault = FakeVault()
    # groq is api-key only; an explicit --method oauth is a typed fault.
    result = await run_credential_command(
        ["signin", "groq", "--method", "oauth"],
        vault=vault,
        profile_dir="/tmp/profile",
    )
    assert result.handled is True
    assert result.fault is not None
    assert result.fault.kind == "unknown-provider"


async def test_accepts_login_logout_as_aliases_of_signin_signout() -> None:
    vault = FakeVault()
    io, _ = scripted_io([], [])
    # `logout` maps to the signout verb (named provider, so no prompting).
    logout = await run_credential_command(
        ["logout", "--provider", "anthropic", "--account", "default"],
        vault=vault,
        profile_dir="/tmp/profile",
        io=io,
    )
    assert logout.handled is True
    assert logout.verb == "signout"

    # A token that is neither verb nor alias still falls through to a launch.
    other = await run_credential_command(
        ["frobnicate"], vault=vault, profile_dir="/tmp/profile"
    )
    assert other.handled is False


async def test_lists_saved_accounts_on_login_list_without_prompting() -> None:
    vault = FakeVault()
    await vault.put_api_key("openai", "default", "sk-list-0123456789abcdefghij", True)
    await vault.put_api_key("openai", "work", "sk-list-work-0123456789abcdef", False)
    io, output = scripted_io([], [])

    result = await run_credential_command(
        ["login", "--list"], vault=vault, profile_dir="/tmp/profile", io=io
    )

    assert result.handled is True
    assert result.verb == "signin"
    assert result.fault is None
    text = "\n".join(output)
    assert "default (default)" in text
    assert "work" in text
    assert "api key" in text


async def test_reports_none_when_login_list_finds_no_saved_accounts() -> None:
    vault = FakeVault()
    io, output = scripted_io([], [])

    result = await run_credential_command(
        ["signin", "--list"], vault=vault, profile_dir="/tmp/profile", io=io
    )

    assert result.handled is True
    assert "(none)" in "\n".join(output)


# ---------------------------------------------------------------------------
# 4b. OAuth — registry priming, merged directory, and the browser flow
# ---------------------------------------------------------------------------


def test_primes_the_adapter_registry_with_the_framework_providers() -> None:
    # The fixture already primed; an explicit call is idempotent and reports
    # the registered ids — the two framework OAUTH_PROVIDERS configs
    # (anthropic + openai) plus the app-side github-copilot device-flow
    # adapter the port owns (the framework has no Copilot config/device-code
    # primitive, so it is registered app-side; matches the TS three-provider
    # built-in set).
    ids = register_built_in_oauth_providers()
    expected = {str(provider) for provider in OAUTH_PROVIDERS} | {"github-copilot"}
    assert set(ids) == expected
    assert "anthropic" in ids
    assert "openai" in ids
    assert "github-copilot" in ids
    live = [provider.id for provider in get_oauth_providers()]
    assert set(live) == set(ids)


def test_merges_both_auth_kinds_into_the_login_directory() -> None:
    directory = list_login_providers()
    oauth_ids = [p.id for p in directory if p.auth_kind == "oauth"]
    api_key_ids = [p.id for p in directory if p.auth_kind == "apiKey"]
    for provider in OAUTH_PROVIDERS:
        assert str(provider) in oauth_ids
    # The app-side Copilot adapter is a third browser-sign-in row.
    assert "github-copilot" in oauth_ids
    assert len(api_key_ids) == len(PROVIDER_DIRECTORY)
    # Every entry is tagged with exactly one of the two kinds.
    for entry in directory:
        assert entry.auth_kind in ("oauth", "apiKey")


def test_reports_oauth_capability_for_registered_providers_only() -> None:
    assert is_oauth_capable("anthropic") is True
    assert is_oauth_capable("openai") is True
    assert is_oauth_capable("github-copilot") is True
    assert is_oauth_capable("groq") is False


async def test_drives_a_provider_login_and_persists_the_returned_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A deterministic, network-free provider registered just for this test:
    # the TS fake provider object becomes a fake config + a monkeypatched
    # token exchange, so the flow is exercised end-to-end without touching a
    # real consent server.
    register_oauth_provider(
        OAuthProviderAdapter(
            id="fake-oauth", name="Fake Sign-in", config=fake_oauth_config()
        )
    )

    exchanged: dict[str, str] = {}

    async def fake_exchange(cfg: OAuthConfig, code: str, verifier: str) -> OAuthTokens:
        exchanged["code"] = code
        exchanged["verifier"] = verifier
        return OAuthTokens(
            access_token="fake-access-token",
            refresh_token="fake-refresh-token",
            expires_at=1_700_000_000_000,
        )

    monkeypatch.setattr(oauth_mod, "exchange_code", fake_exchange)

    url_seen: list[str] = []
    progress: list[str] = []

    def on_auth(info: OAuthAuthorization) -> None:
        url_seen.append(info.url)

    async def on_prompt(prompt: object) -> str:
        return "fake-code"

    vault = FakeVault()
    result = await start_oauth_login(
        "fake-oauth",
        OAuthLoginCallbacks(
            on_auth=on_auth, on_prompt=on_prompt, on_progress=progress.append
        ),
        vault,
    )

    assert result.provider == "fake-oauth"
    assert result.account == "default"
    assert result.made_default is True
    # The consent url derives from the fake config's authorize endpoint
    # (PKCE/state query parameters are appended by the adapter).
    assert len(url_seen) == 1
    assert url_seen[0].startswith("https://example.test/consent")
    # The pasted code reached the exchange, with a PKCE verifier in hand.
    assert exchanged["code"] == "fake-code"
    assert len(exchanged["verifier"]) >= 43
    assert await vault.auth_kind("fake-oauth", "default") == "oauth"
    assert await vault.read_usable_key("fake-oauth", "default") == "fake-access-token"


async def test_routes_an_oauth_capable_signin_through_the_browser_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A second registered provider lets the command-level OAuth route run with
    # no network: the first account stored becomes the provider default.
    register_oauth_provider(
        OAuthProviderAdapter(
            id="fake-route", name="Fake Route", config=fake_oauth_config()
        )
    )

    async def fake_exchange(cfg: OAuthConfig, code: str, verifier: str) -> OAuthTokens:
        return OAuthTokens(access_token="a", refresh_token="r", expires_at=None)

    monkeypatch.setattr(oauth_mod, "exchange_code", fake_exchange)

    opened: list[str] = []

    async def fake_open(url: str) -> bool:
        opened.append(url)
        return True

    monkeypatch.setattr(credentials_mod, "open_login_url", fake_open)

    vault = FakeVault()
    # The single scripted answer is the pasted authorization code.
    io, output = scripted_io(["route-code"], [])
    # No --method: the OAuth-capable provider prefers the browser path.
    result = await run_credential_command(
        ["signin", "fake-route"], vault=vault, profile_dir="/tmp/profile", io=io
    )

    assert result.handled is True
    assert result.fault is None
    assert await vault.auth_kind("fake-route", "default") == "oauth"
    assert await vault.default_account("fake-route") == "default"
    text = "\n".join(output)
    assert "Starting browser sign-in" in text
    # The consent url was handed to the (stubbed) browser opener.
    assert len(opened) == 1
    assert opened[0].startswith("https://example.test/consent")


# ---------------------------------------------------------------------------
# 4c. GitHub Copilot — the app-side device-authorization-grant provider
# ---------------------------------------------------------------------------


class _FakeResponse:
    """A minimal httpx-response stand-in for the Copilot device flow."""

    def __init__(self, status: int, payload: Any) -> None:
        self.status_code = status
        self.is_success = 200 <= status < 300
        self._payload = payload

    @property
    def text(self) -> str:
        return str(self._payload)

    def json(self) -> Any:
        return self._payload


def _fake_copilot_client(record: list[tuple[str, str]]):
    """Build a fake ``httpx.AsyncClient`` class that scripts the three GitHub
    device-flow endpoints: device-code init, access-token poll (one pending
    then granted), and the copilot-token exchange. ``record`` captures the
    (method, url) sequence so the test can assert the flow's shape."""

    class _Client:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_Client":
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def post(
            self, url: str, json: Any = None, headers: Any = None
        ) -> _FakeResponse:
            record.append(("POST", url))
            if url.endswith("/login/device/code"):
                return _FakeResponse(
                    200,
                    {
                        "device_code": "DEVICE-CODE",
                        "user_code": "WXYZ-1234",
                        "verification_uri": "https://github.com/login/device",
                        "interval": 0,
                        "expires_in": 60,
                    },
                )
            if url.endswith("/login/oauth/access_token"):
                polls = sum(1 for m, u in record if u.endswith("access_token"))
                if polls == 1:
                    return _FakeResponse(200, {"error": "authorization_pending"})
                return _FakeResponse(200, {"access_token": "gho_GITHUB_TOKEN"})
            raise AssertionError(f"unexpected POST {url}")

        async def get(self, url: str, headers: Any = None) -> _FakeResponse:
            record.append(("GET", url))
            assert url.endswith("/copilot_internal/v2/token")
            return _FakeResponse(
                200, {"token": "copilot-bearer", "expires_at": 2_000_000_000}
            )

    return _Client


async def test_github_copilot_runs_the_device_flow_and_persists_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The fixture already primed the registry, so github-copilot is live with
    # its app-side device-flow driver. A fake httpx client scripts the three
    # GitHub endpoints; no network is touched.
    import httpx

    record: list[tuple[str, str]] = []
    monkeypatch.setattr(httpx, "AsyncClient", _fake_copilot_client(record))

    auths: list[tuple[str, str | None]] = []
    progress: list[str] = []

    def on_auth(info: OAuthAuthorization) -> None:
        auths.append((info.url, info.instructions))

    async def on_prompt(prompt: object) -> str:
        # Empty enterprise host → the default github.com flow.
        return ""

    vault = FakeVault()
    result = await start_oauth_login(
        "github-copilot",
        OAuthLoginCallbacks(
            on_auth=on_auth, on_prompt=on_prompt, on_progress=progress.append
        ),
        vault,
    )

    assert result.provider == "github-copilot"
    assert result.account == "default"
    assert result.made_default is True

    # The verification URL + user code reached the consent callback.
    assert len(auths) == 1
    assert auths[0][0] == "https://github.com/login/device"
    assert auths[0][1] is not None and "WXYZ-1234" in auths[0][1]

    # The flow hit the three endpoints (init → poll → poll → copilot token).
    assert ("POST", "https://github.com/login/device/code") in record
    assert ("GET", "https://api.github.com/copilot_internal/v2/token") in record

    # The Copilot bearer is the stored access; the GitHub token is the refresh.
    assert await vault.auth_kind("github-copilot", "default") == "oauth"
    stored = vault.records["github-copilot"]["default"][1]
    assert stored.access == "copilot-bearer"
    assert stored.refresh == "gho_GITHUB_TOKEN"
    # The 5-minute safety margin is applied to the epoch-ms deadline.
    assert stored.expires == 2_000_000_000 * 1000 - 5 * 60 * 1000


async def test_github_copilot_signin_command_drives_the_device_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Drives the same flow through the top-level credential command so
    # `pindus signin --provider github-copilot` is pinned end-to-end.
    import httpx

    record: list[tuple[str, str]] = []
    monkeypatch.setattr(httpx, "AsyncClient", _fake_copilot_client(record))

    async def fake_open(url: str) -> bool:
        return True

    monkeypatch.setattr(credentials_mod, "open_login_url", fake_open)

    vault = FakeVault()
    # The single scripted answer is the (blank) enterprise-host prompt.
    io, output = scripted_io([""], [])
    result = await run_credential_command(
        ["signin", "--provider", "github-copilot"],
        vault=vault,
        profile_dir="/tmp/profile",
        io=io,
    )

    assert result.handled is True
    assert result.verb == "signin"
    assert result.provider == "github-copilot"
    assert result.fault is None
    assert await vault.auth_kind("github-copilot", "default") == "oauth"
    stored = vault.records["github-copilot"]["default"][1]
    assert stored.access == "copilot-bearer"
    text = "\n".join(output)
    assert "Starting browser sign-in" in text


# ---------------------------------------------------------------------------
# 5. print_model_catalog — injected source
# ---------------------------------------------------------------------------


def fake_model(
    provider: str,
    id: str,
    *,
    reasoning: bool = False,
    image: bool = False,
    context: int = 200_000,
    max_output: int = 8_192,
) -> dict[str, Any]:
    """Build a minimal Model-shaped record for the catalog source seam."""
    return {
        "id": id,
        "name": id,
        "api": "anthropic-messages",
        "provider": provider,
        "baseUrl": "",
        "reasoning": reasoning,
        "input": ["text", "image"] if image else ["text"],
        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
        "contextWindow": context,
        "maxTokens": max_output,
    }


class FakeSource:
    """A model source backed by an injected map of provider → models."""

    def __init__(self, models: dict[str, list[dict[str, Any]]]) -> None:
        self._models = models

    def providers(self) -> list[str]:
        return list(self._models.keys())

    def models(self, provider: str) -> list[dict[str, Any]]:
        return self._models.get(provider, [])


class CaptureIo:
    """Capture catalog output lines."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def print(self, line: str) -> None:
        self.lines.append(line)


def test_lists_models_from_the_injected_source() -> None:
    io = CaptureIo()
    source = FakeSource(
        {
            "anthropic": [fake_model("anthropic", "claude-x", reasoning=True, image=True)],
            "openai": [fake_model("openai", "gpt-y")],
        }
    )

    print_model_catalog(io, CatalogFilter(), source)

    text = "\n".join(io.lines)
    assert "Provider" in text
    assert "Model" in text
    assert "claude-x" in text
    assert "gpt-y" in text


def test_applies_a_case_insensitive_substring_filter() -> None:
    io = CaptureIo()
    source = FakeSource(
        {
            "anthropic": [fake_model("anthropic", "claude-x")],
            "openai": [fake_model("openai", "gpt-y")],
        }
    )

    print_model_catalog(io, CatalogFilter(search="CLAUDE"), source)

    text = "\n".join(io.lines)
    assert "claude-x" in text
    assert "gpt-y" not in text


def test_prints_a_notice_when_nothing_matches_the_filter() -> None:
    io = CaptureIo()
    source = FakeSource({"anthropic": [fake_model("anthropic", "claude-x")]})

    print_model_catalog(io, CatalogFilter(search="no-such-model"), source)

    assert "No models match" in "\n".join(io.lines)
