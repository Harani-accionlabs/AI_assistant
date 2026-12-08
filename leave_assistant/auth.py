"""Delegated (as-you) sign-in to Microsoft Graph with an encrypted local token cache.

Read-only scopes only. The server never holds a client secret: it is a public client
and acts with exactly the permissions you consent to.
"""
import os
import threading
import time

import msal
from msal_extensions import PersistedTokenCache, build_encrypted_persistence

# Read-only. Add Mail.Send / Chat.ReadWrite / Calendars.ReadWrite later, deliberately.
SCOPES = ["Mail.Read", "Calendars.Read", "Chat.Read", "User.Read"]

CACHE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "m365_mcp", "token_cache.bin"
)


_APP = None
_LOCK = threading.Lock()
_TOKEN = {"value": None, "exp": 0.0}


def _app() -> msal.PublicClientApplication:
    global _APP
    if _APP is None:
        with _LOCK:
            if _APP is None:
                _APP = _build_app()
    return _APP


def _build_app() -> msal.PublicClientApplication:
    client_id = os.environ.get("AZURE_CLIENT_ID")
    tenant_id = os.environ.get("AZURE_TENANT_ID")
    if not client_id or not tenant_id:
        raise RuntimeError("Set AZURE_CLIENT_ID and AZURE_TENANT_ID (see README).")
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    # On Windows this encrypts the cache with DPAPI (tied to your Windows user).
    # If encryption is unavailable this raises instead of silently storing plaintext.
    cache = PersistedTokenCache(build_encrypted_persistence(CACHE_PATH))
    return msal.PublicClientApplication(
        client_id,
        authority=f"https://login.microsoftonline.com/{tenant_id}",
        token_cache=cache,
    )


def login() -> str:
    """Interactive browser sign-in. Run once via login.py, never from the MCP server."""
    result = _app().acquire_token_interactive(SCOPES)
    if "access_token" not in result:
        raise RuntimeError(result.get("error_description", str(result)))
    return result["id_token_claims"].get("preferred_username", "signed in")


def get_token() -> str:
    """Silent token fetch for the MCP server. Refreshes automatically."""
    # Reuse the in-memory token until 5 minutes before expiry (avoids disk/DPAPI work per call).
    if _TOKEN["value"] and time.time() < _TOKEN["exp"] - 300:
        return _TOKEN["value"]
    app = _app()
    accounts = app.get_accounts()
    if not accounts:
        raise RuntimeError("Not signed in. Run: python login.py")
    result = app.acquire_token_silent(SCOPES, account=accounts[0])
    if not result or "access_token" not in result:
        raise RuntimeError("Session expired. Run: python login.py")
    _TOKEN["value"] = result["access_token"]
    _TOKEN["exp"] = time.time() + int(result.get("expires_in", 3000))
    return result["access_token"]
