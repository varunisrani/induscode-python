"""Disk-backed credential vault — the boot-layer implementation of the launch
:class:`~induscode.launch.AuthVault` Protocol.

Port of TS ``src/boot/auth-vault.ts``. The store is a single JSON file
(``auth.json`` under the profile directory), keyed provider → account →
record. Each record is a discriminated union: it holds *either* a stored api
key or a set of browser-sign-in credentials, plus a default marker:

- ``{"kind": "apiKey", "key": ..., "isDefault": bool}``
- ``{"kind": "oauth", "isDefault": bool, "access": ..., "refresh": ...,
  "expires": ...}`` (the launch :class:`~induscode.launch.OAuthCredentials`
  fields flattened in, exactly as the TS spread laid them out)

A legacy pre-discriminant ``{"apiKey": ..., "isDefault": bool}`` record is
tolerated on read. An entry that cannot be understood is dropped.

The adapter is deliberately small and self-contained: it reads / rewrites the
whole file each time (the file is tiny and the operations are interactive, so
atomic-rewrite simplicity beats incremental I/O), and every rewrite applies
owner-only ``0600`` permissions.

Two kinds of read are offered. The default-account lookup is plain
bookkeeping; :meth:`DiskAuthVault.read_usable_key` resolves a record to a
live api-key string — for an api-key record it returns the stored key
verbatim, and for a browser-sign-in record it refreshes an expired access
token through the launch OAuth adapter
(:func:`~induscode.launch.refresh_oauth_credentials`), persisting the rotated
credentials back to disk, before handing back the usable key.

Port notes
----------
- TS delegated freshness to the framework's ``ensureFreshOAuthCredentials``
  (refresh-when-expired) and then asked the provider object for
  ``getApiKey(credentials)``. The Python framework has no provider objects:
  the vault itself owns the expiry check (refresh when the stored ``expires``
  deadline is within a one-minute margin of now) and the usable key for a
  browser-sign-in record *is* its access token.
- TS returned ``undefined`` from ``readUsableKey`` when no OAuth provider was
  registered for the record's provider id; the port keeps that (the registry
  is primed explicitly by the boot layer, never at import time).
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, Literal

from induscode.launch import (
    AuthVault,
    OAuthCredentials,
    get_oauth_provider,
    refresh_oauth_credentials,
)

__all__ = [
    "DiskAuthVault",
    "create_auth_vault",
]

#: Owner-only read/write file mode for the credential store.
_SECURE_FILE_MODE: Final[int] = 0o600

#: Refresh a stored browser token this many milliseconds *before* its
#: recorded ``expires`` deadline, so a token never dies mid-request. (The TS
#: margin lived inside the framework's ``ensureFreshOAuthCredentials``; the
#: port owns it here.)
_EXPIRY_MARGIN_MS: Final[int] = 60_000

#: One stored record (the on-disk dict shape, camelCase keys verbatim).
_Record = dict[str, Any]

#: The on-disk shape: provider → account → record.
_AuthFile = dict[str, dict[str, _Record]]


def _normalise_record(value: object) -> _Record | None:
    """Normalise a parsed record to the discriminated shape, tolerating the
    older ``{apiKey, isDefault}`` layout that predates the discriminant. An
    entry that cannot be understood is dropped (returned as ``None``)."""
    if not isinstance(value, Mapping):
        return None
    is_default = value.get("isDefault") is True

    if value.get("kind") == "oauth":
        if isinstance(value.get("access"), str) and isinstance(value.get("refresh"), str):
            record = dict(value)
            record["kind"] = "oauth"
            record["isDefault"] = is_default
            return record
        return None

    if value.get("kind") == "apiKey" and isinstance(value.get("key"), str):
        return {"kind": "apiKey", "key": value["key"], "isDefault": is_default}
    # Legacy pre-discriminant layout: a bare { apiKey, isDefault } record.
    if isinstance(value.get("apiKey"), str):
        return {"kind": "apiKey", "key": value["apiKey"], "isDefault": is_default}
    return None


def _read_auth_file(path: Path) -> _AuthFile:
    """Read the auth file, tolerating a missing or malformed file as empty."""
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(parsed, Mapping):
            return {}
        file: _AuthFile = {}
        for provider, accounts in parsed.items():
            if not isinstance(accounts, Mapping):
                continue
            normalised: dict[str, _Record] = {}
            for account, record in accounts.items():
                value = _normalise_record(record)
                if value is not None:
                    normalised[str(account)] = value
            file[str(provider)] = normalised
        return file
    except Exception:
        return {}


def _write_auth_file(path: Path, data: _AuthFile) -> None:
    """Persist the auth file, creating the parent directory if needed and
    applying the owner-only mode authoritatively (the rewrite path keeps the
    mode even when the file pre-existed with looser bits)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{json.dumps(data, indent=2)}\n", encoding="utf-8")
    os.chmod(path, _SECURE_FILE_MODE)


def _to_credentials(record: _Record) -> OAuthCredentials:
    """Strip the bookkeeping fields off an oauth record, leaving the launch
    credential shape the refresh seam speaks."""
    refresh = record.get("refresh")
    expires = record.get("expires")
    return OAuthCredentials(
        access=str(record.get("access", "")),
        refresh=refresh if isinstance(refresh, str) else None,
        expires=int(expires) if isinstance(expires, (int, float)) and not isinstance(expires, bool) else None,
    )


def _is_expired(credentials: OAuthCredentials) -> bool:
    """Whether a stored browser token's recorded deadline has passed (or is
    inside the early-refresh margin). A record with no deadline is treated as
    fresh — the refresh path only fires when expiry is actually known."""
    if credentials.expires is None:
        return False
    return credentials.expires <= int(time.time() * 1000) + _EXPIRY_MARGIN_MS


def _clear_defaults(accounts: dict[str, _Record]) -> None:
    """Clear the default flag on every account in a provider bucket."""
    for name, record in list(accounts.items()):
        accounts[name] = {**record, "isDefault": False}


class DiskAuthVault:
    """The disk vault: a structural implementation of the launch
    :class:`~induscode.launch.AuthVault` Protocol persisting to one
    ``auth.json``. Construct via :func:`create_auth_vault`."""

    __slots__ = ("_path",)

    def __init__(self, auth_path: str | os.PathLike[str]) -> None:
        self._path = Path(auth_path)

    async def list_accounts(self, provider: str) -> list[str]:
        """Stored account names for a provider, in insertion order."""
        file = _read_auth_file(self._path)
        return list(file.get(provider, {}).keys())

    async def default_account(self, provider: str) -> str | None:
        """The account flagged default for a provider, if any."""
        file = _read_auth_file(self._path)
        for account, record in file.get(provider, {}).items():
            if record.get("isDefault") is True:
                return account
        return None

    async def put_api_key(
        self,
        provider: str,
        account: str,
        api_key: str,
        make_default: bool = False,
    ) -> None:
        """Persist an api key under a provider / account, optionally as the
        provider's default (clearing any prior default)."""
        file = _read_auth_file(self._path)
        accounts = dict(file.get(provider, {}))
        if make_default:
            _clear_defaults(accounts)
        accounts[account] = {"kind": "apiKey", "key": api_key, "isDefault": make_default}
        file[provider] = accounts
        _write_auth_file(self._path, file)

    async def put_oauth(
        self,
        provider: str,
        account: str,
        credentials: OAuthCredentials,
        make_default: bool = False,
    ) -> None:
        """Persist browser-sign-in credentials under a provider / account,
        optionally as the provider's default (clearing any prior default)."""
        file = _read_auth_file(self._path)
        accounts = dict(file.get(provider, {}))
        if make_default:
            _clear_defaults(accounts)
        record: _Record = {
            "access": credentials.access,
            "kind": "oauth",
            "isDefault": make_default,
        }
        if credentials.refresh is not None:
            record["refresh"] = credentials.refresh
        if credentials.expires is not None:
            record["expires"] = credentials.expires
        accounts[account] = record
        file[provider] = accounts
        _write_auth_file(self._path, file)

    async def auth_kind(
        self, provider: str, account: str
    ) -> Literal["apiKey", "oauth"] | None:
        """Report whether a stored account holds an api key or browser
        sign-in credentials, or ``None`` when nothing is stored there."""
        file = _read_auth_file(self._path)
        record = file.get(provider, {}).get(account)
        kind = record.get("kind") if record is not None else None
        return kind if kind in ("apiKey", "oauth") else None

    async def read_usable_key(self, provider: str, account: str) -> str | None:
        """Resolve a stored account to a live api-key string.

        An api-key record yields its key verbatim. A browser-sign-in record
        yields its access token, refreshing first (and persisting the rotated
        credentials, preserving the default flag) when the recorded expiry
        deadline has passed. Resolves ``None`` when nothing usable is stored
        or no OAuth adapter is registered for the provider.
        """
        file = _read_auth_file(self._path)
        record = file.get(provider, {}).get(account)
        if record is None:
            return None

        if record.get("kind") == "apiKey":
            key = record.get("key")
            return key if isinstance(key, str) else None

        # A browser-sign-in record: hand the launch adapter the chance to
        # rotate an expired access token, persisting refreshed credentials.
        if get_oauth_provider(provider) is None:
            return None

        current = _to_credentials(record)
        if not _is_expired(current):
            return current.access

        refreshed = await refresh_oauth_credentials(provider, current)
        accounts = dict(file.get(provider, {}))
        rotated: _Record = {
            "access": refreshed.access,
            "kind": "oauth",
            "isDefault": record.get("isDefault") is True,
        }
        if refreshed.refresh is not None:
            rotated["refresh"] = refreshed.refresh
        if refreshed.expires is not None:
            rotated["expires"] = refreshed.expires
        accounts[account] = rotated
        file[provider] = accounts
        _write_auth_file(self._path, file)
        return refreshed.access

    async def remove(self, provider: str, account: str | None = None) -> bool:
        """Remove a stored credential.

        With no ``account``, the whole provider bucket is removed. Removing
        the default account promotes the first surviving account to default;
        removing the last account drops the provider bucket entirely.
        Resolves ``False`` when nothing was removed.
        """
        file = _read_auth_file(self._path)
        accounts = file.get(provider)
        if accounts is None:
            return False

        if account is None:
            del file[provider]
            _write_auth_file(self._path, file)
            return True

        if account not in accounts:
            return False
        was_default = accounts[account].get("isDefault") is True
        del accounts[account]

        # Promote a surviving account to default if the removed one was it.
        survivors = list(accounts.keys())
        if was_default and survivors:
            first = survivors[0]
            accounts[first] = {**accounts[first], "isDefault": True}
        if not survivors:
            del file[provider]
        else:
            file[provider] = accounts
        _write_auth_file(self._path, file)
        return True


def create_auth_vault(auth_path: str | os.PathLike[str]) -> AuthVault:
    """Build a disk-backed :class:`~induscode.launch.AuthVault` persisting to
    ``auth_path``.

    :param auth_path: absolute path of the JSON credential store
        (e.g. ``auth.json``)
    """
    return DiskAuthVault(auth_path)
