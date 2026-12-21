# Authentication and identity

Phase 2 adds browser sign-in, profile settings, delivery addresses, MCP credential management, and evaluation identities. The Streamable HTTP `/mcp` endpoint and commerce tools remain scheduled for Phase 6 and later commerce work.

## Data model

```mermaid
erDiagram
    USERS ||--|| USER_PROFILES : has
    USERS ||--o{ ADDRESSES : owns
    USERS ||--o{ SESSIONS : authenticates_with
    USERS ||--o{ API_TOKENS : owns
    USERS ||--o{ USER_ALLERGENS : declares
    ALLERGENS ||--o{ USER_ALLERGENS : identifies
    AUTH_RATE_LIMITS {
        bytea key PK
        timestamptz window_start
        integer attempts
    }
```

Registration and evaluation issuance create a profile and a user in the same transaction. Browser onboarding can leave diet, city, and budget unset until the person chooses them. Regular users have normalized unique emails and password hashes. Evaluation users have neither field and cannot sign in through the browser. Timestamp columns carry timezone information. Authentication and expiry comparisons use UTC.

The migration seeds the seven official allergen tags. Profile updates retain additional restrictions as normalized declarations. A blank allergen list is only an absence of declarations. The address default is enforced by a PostgreSQL partial unique index. Address mutations lock the owner row before updating default flags and look up addresses by owner and ID together. The first address defaults automatically when no choice was supplied. Deleting the default leaves the choice open. Addresses can be saved without coordinates. An address edit that changes the location details without supplying coordinates clears the stored point. Such addresses need a manually supplied coordinate pair or a future geocoder before an ETA can be calculated. [PostgreSQL partial indexes](https://www.postgresql.org/docs/16/indexes-partial.html)

## Browser session lifecycle

1. The API normalizes the email and checks the password with Argon2id. Signup requires 15–128 characters. Verification for missing users uses a dummy Argon2id hash, and invalid logins return the same 401. PostgreSQL uniqueness resolves concurrent registrations. [Argon2-cffi API](https://argon2-cffi.readthedocs.io/en/25.1.0/api.html) · [OWASP authentication guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
2. Successful signup or login revokes the previous presented session and issues a new opaque cookie. The server stores only its digest and checks account status, expiry, and revocation on each authenticated request. The default absolute session life is 12 hours. Logout revokes the current session and expires its cookie. A browser refresh restores identity with `/api/auth/me`. [OWASP session management guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
3. Signup and login accept JSON and check browser origins when an Origin header is present. Every cookie-authenticated mutation requires `X-CSRF-Token` from the current session response. The token is derived using a session-bound HMAC and validated with a constant-time comparison. A trusted browser origin still has to present the matching CSRF token. The frontend uses credentialed fetch and keeps the CSRF value in memory. [OWASP CSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
4. PostgreSQL applies atomic, per-window limits to signup by peer, login by peer and normalized email, and evaluation issuance by peer. The defaults are 8 signups, 20 logins per peer, 10 logins per email, and 120 evaluation requests per peer in 60 seconds. Responses carry 429 and `Retry-After` at the limit. The app uses the trusted request peer. Configure proxy-header trust only for a controlled ingress and choose limits suitable for shared NATs and evaluation traffic. Rate-limit digests are operational identifiers rather than anonymized data.

## MCP and evaluation credentials

MCP tokens use 32 random bytes, a type prefix, a stored SHA-256 digest, and a display-safe prefix. Creation reveals the raw value once. List and revoke operations use the browser session and scope operations to the owner. The default lifetime is 30 days. Revoked, expired, or inactive credentials fail bearer authentication. Successful bearer use updates `last_used_at` at most once per five minutes. The reusable bearer dependency resolves a new immutable user context per request, which future MCP handlers can pass to commerce services before starting their own work.

`POST /api/eval/token` is public and needs no cookie or additional key. Every successful call atomically creates a fresh evaluation user, profile, allergy associations, default delivery location, and evaluation token. The default lifetime is 24 hours. A supplied address must match the profile city. When coordinates are omitted, the API uses the arithmetic mean of the 20 published restaurant locations for that city, rounded to five decimals. The app labels these as evaluation city references. They are approximate locations, not geocoded addresses or delivery guarantees. The app can use these aggregate values without shipping the raw release.

| City | Latitude | Longitude |
| --- | ---: | ---: |
| Bengaluru | 12.96801 | 77.58710 |
| Chennai | 13.06893 | 80.27467 |
| Delhi | 28.62248 | 77.21457 |
| Hyderabad | 17.38923 | 78.48036 |
| Mumbai | 19.05897 | 72.87822 |
| Pune | 18.51159 | 73.87447 |

Phase 2 has no automatic purge. An operator can schedule cleanup of old evaluation users after their tokens expire and the evaluation retention period is met. Restrict candidates to the evaluation account type with no valid unrevoked tokens, review the candidate count and retention rules, and delete eligible users in small transactions. Foreign keys cascade for their profiles, declarations, addresses, and credentials. Revisit cleanup once commerce data carries audit or retention obligations. Expired sessions, expired tokens, and stale rate-limit buckets likewise need a retention policy before public use.

## Local and production configuration

- Local HTTP defaults to a host-only, HTTP-only cookie with `SameSite=Lax`. Open the UI and API with the same hostname, either both `localhost` or both `127.0.0.1`. Use explicit frontend origins and the browser-facing API URL.
- Production always sets `Secure` on the cookie. Use HTTPS and explicit trusted origins, including the same-origin frontend if it sends Origin on mutations. Same-site deployment works with the default cookie setting. `SameSite=None` requires a secure cookie and may be affected by browser third-party-cookie restrictions. Never rely on SameSite alone for CSRF protection.
- Use managed secrets and an ingress rate and body-size limit for public deployment. Logs omit credentials. The project has no email verification, recovery, MFA, automated cleanup, or paid geocoding in this phase.

## PostgreSQL testing

Point `TWIGGY_TEST_DATABASE_URL` to a separate PostgreSQL server on loopback, using a database name starting with `twiggy_test`. The integration fixture creates a unique named schema, migrates it, and removes only that schema on teardown. The database is populated with synthetic users. GitHub Actions provisions a dedicated PostgreSQL service. Running pytest without this variable skips the PostgreSQL identity suite. Use a separate disposable instance for migration downgrades.

```powershell
uv run --directory backend --no-sync alembic upgrade head
uv run --directory backend --no-sync alembic check
uv run --directory backend --no-sync pytest
```

Point the app's `POSTGRES_*` settings to the intended database before running Alembic. For a migration round trip, use the disposable server and run `downgrade base` followed by `upgrade head` there only.
