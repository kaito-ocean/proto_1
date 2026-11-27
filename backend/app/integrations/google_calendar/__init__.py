"""Google Calendar integration (official REST API v3, via httpx).

auth.py       OAuth 2.0 for installed apps (PKCE, loopback redirect), token refresh, revoke
client.py     HTTP client: auth header, retries/backoff, pagination, friendly errors
...           calendar/event/availability/sync services (added in later phases)

Credentials never touch SQLite or the language model: the client file and refresh token live in the
macOS Keychain (owned by the Mac app) and are handed to this backend in memory.
"""
