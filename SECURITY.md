# Security

## Report a problem

Please email [cordium@inpriv.xyz](mailto:cordium@inpriv.xyz) and don't open a public issue. It helps to include:

- what you found, and where
- the steps to see it happen
- what someone could do with it

Test only with pages you published yourself. Never include other people's data or deletion keys.

## In short

- **Uploaded pages are untrusted.** They can run JavaScript, but in a sandbox without access to cordium's own storage or cookies.
- **Links are not passwords.** Anyone with a link can open the page.
- **Deletion keys are shown once.** The server keeps only a SHA-256 fingerprint, so a lost key can't be recovered. The website also keeps keys in the browser that published the page.
- **The admin area is separate**, with its own session, stricter browser rules and checks on every change.

The rest of this page describes the details for developers.

## Uploaded pages

Anonymous publishing intentionally serves untrusted HTML and JavaScript. Public pages retain CSP sandbox without allow-same-origin, object-src none, base-uri none, and frame-ancestors self. form-action none prevents form submission; it does not stop arbitrary scripts from making allowed HTTPS requests or collecting information a visitor types. Do not enter sensitive information in untrusted publications.

The home page previews unpublished HTML in `/preview`, an empty page served with the same sandbox policy as published pages. The HTML reaches it through `postMessage` and is not sent to the server. Never add allow-same-origin to that frame or to published pages: the site keeps deletion keys in `localStorage` under `cordium-pages`, and the opaque origin is what stops uploaded scripts from reading them.

Application scripts use external same-origin files. Admin scripts keep a stricter policy, with no unsafe-inline permission for scripts or styles. Titles, errors, search terms, and operator metrics render as escaped template text or textContent. SQL values are parameterized; dynamic sort expressions come from a fixed whitelist. Uploaded HTML is deliberately returned verbatim only on its isolated public route.

## Links and authors

Project records cannot be updated. SQLite triggers prohibit mutation/replacement of live IDs and modification/deletion of permanent reservations. Both completed and queued IDs participate in allocation checks. Removed IDs cannot acquire different content.

New publications generate 256-bit random deletion secrets and store only SHA-256 verifiers. Secrets appear only on initial submission responses, never public page URLs or status responses. Idempotency replays do not reissue them. Missing/wrong secrets return 403; IP addresses never establish ownership. Existing publications without verifiers require administrator removal. No secret recovery mechanism exists.

Author and admin removal preserve ID reservations and create durable cache invalidations. Purge credentials are zone-scoped and read-only mounted into workers. Failed purges retry with backoff/jitter and a short claim lease. Five-minute edge TTL plus 30-second revalidation bounds stale delivery when purging fails. Third-party copies and private backups cannot be recalled by page deletion.

## Administration

Signed cookies carry a random session identifier verified against a hashed server-side session record. Sessions expire after 30 minutes; logout revokes them. Cookie attributes remain Secure, HttpOnly, SameSite Strict, and path /admin. Credential changes invalidate sessions through a keyed credential tag. SECRET_KEY must have at least 32 bytes.

Admin writes require action-bound CSRF tokens and reject cross-site/null origins. Individual deletion requires confirmation. Bulk deletion requires password re-entry, DELETE ALL, and a transactionally checked inventory snapshot; it revokes other sessions. Storage changes require password re-entry and cannot lower the ceiling below live plus queued HTML. Search/sort values do not enter arbitrary SQL.

Admin responses remain uncached, uncompressed, noindex, frame-denied, and outside wildcard CORS. The metrics endpoints require the same owner session. REST CORS is wildcard without credentials. MCP browser origins use an explicit allowlist without credentials; arbitrary and null origins are rejected.

## Durable work and resource limits

Request-count and request-body byte limits use keyed client/window identifiers and commit atomically. Trusted Cloudflare client headers are accepted only from configured proxy networks; origin binding remains loopback. Invalid publishing attempts count. Publication write charges have a global daily budget tied to the storage ceiling, in addition to live/queued storage and count ceilings.

Publication jobs commit before an accepted response. Workers insert content and acknowledge completion in one transaction; process death cannot leave half a publication. SQLite WAL retains the default FULL synchronous setting for correctness writes. Body parsing has blocking per-process slots; the web process/thread pool and Docker memory/CPU limits bound concurrency. The queue has capacity bounded by storage and project-count reservations. No external proxy, shell execution, archive extraction, or arbitrary server-side fetch is exposed by uploads.

The storage budget includes live/queued HTML plus 4 KiB per allocated ID, including deleted IDs. Each new publication charges HTML bytes plus 4 KiB against daily writes. Deletion frees HTML but retains the permanent metadata reservation. Logical storage quota is not a physical disk quota. Database metadata, WAL, indexes and backups require additional reserve. Metrics are bounded to 24 hours, but permanent ID and idempotency metadata grow over time. Monitor host disk and off-host backups. There is no promise of unlimited throughput or of survival of every possible hardware/filesystem failure.

## MCP

The three advertised protocol revisions, original publication/info tools, publish_preview prompt, and guide/OpenAPI resources remain supported. Added status/deletion tools expose no administrator operations or enumeration. Requests are stateless JSON; no MCP session is stored. Notifications cannot invoke writes. Unknown origins, batch envelopes, unsupported revisions and arbitrary resource URIs are rejected. Page metadata does not return untrusted HTML to the model.

Clients must honour Retry-After plus jitter and poll queued status. Server instructions describe that policy; third-party client compliance is outside the server's control. Publish only when the author asks to make content public, and remove only when explicitly requested with the matching secret.

## Verification and limits of the review

The test runner uses temporary databases and generated credentials. Suites exercise publication formats/size boundaries, immutable/reserved IDs, queue crash/restart recovery, quota boundaries, independent REST/MCP attempt limits and shared upload-byte budget, author deletion, admin sessions/CSRF/search/bulk actions, application/published CSP, CORS separation and docs. Browser tests exercise mobile/desktop flows, reduced motion, keyboard focus, theme, queued progress, secret download, deletion, and actual form-action enforcement.

Dependency versions are pinned. Passing tests or an advisory query is not a blanket security guarantee. Host kernel, full image OS package scans, internet-wide reachability and third-party MCP host retry implementations require separate verification. Never print credentials, cookies, request bodies, deletion secrets, or database contents in diagnostic output.
