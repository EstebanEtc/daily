# Security Policy

DAILY is designed as a single-user, local-only application. No telemetry or feed data leaves your machine except outbound HTTP requests to the RSS feeds you configure (and optional local iCloud Drive file exports).

## Built-in Defenses

- **Loopback-only binding:** The server refuses to start on any host other than `127.0.0.1` / `localhost`.
- **Host header validation:** `TrustedHostMiddleware` restricts requests to `ALLOWED_HOSTS` (`127.0.0.1`, `localhost`) to mitigate DNS rebinding attacks.
- **CSRF protection:** No CORS headers are enabled, and mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) with third-party `Origin`, `Sec-Fetch-Site`, or `Referer` headers are rejected with `403`.
- **SSRF protection:** Feed fetching and discovery validate target URLs via `is_public_url`, restricting outbound fetches to public `http`/`https` hosts (overridable only via explicit config in tests/local harnesses) and bounding response sizes during streaming.
- **Strict Content Security Policy (CSP):** The web UI is served with `default-src 'self'`, `script-src 'self'`, `style-src 'self'`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`, and `frame-ancestors 'none'`. No inline scripts or inline styles are permitted. Article HTML is stripped server-side and rendered as plain text in React; exported DAILY briefings contain no JavaScript and escape all dynamic text.
- **Prompt-injection hardening:** Untrusted feed content is clearly delimited and validated against strict JSON schemas (`pydantic`), and final DISCOVER/DAILY decisions are computed deterministically from numeric scores rather than trusting model booleans.

## Reporting a Vulnerability

If you discover a security vulnerability, please **do not open a public issue**. Instead, report it privately via GitHub Security Advisories for this repository (the **Security** tab → **Report a vulnerability**).

Please include:
- A clear description of the issue and its potential impact.
- Steps to reproduce or a minimal proof of concept.
- Affected files, versions, or configuration options.

We aim to acknowledge reports promptly and work on a fix before public disclosure.
