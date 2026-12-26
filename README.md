<div align="center">

<img src="static/icon.svg" width="48" height="48" alt="cordium icon">

# cordium

**A little HTML. A link to anywhere.**

Share a self-contained web page with one link. No account or API key needed.

[cordium.best](https://cordium.best) · [API & MCP](https://cordium.best/developers) · [Status](https://cordium.best/status)

</div>

---

Cordium hosts small, self-contained HTML pages. Paste your source or upload a file, then share the link. CSS and JavaScript can live in the same document, so there’s no build step.

Pages are public and can’t be edited after publishing. Each new page gets a private deletion secret, shown once. Keep the original HTML and save that secret somewhere private.

The home page includes a running line total and URL-guess estimate, shown as both odds and a percentage. The line count is derived from line breaks only; it doesn’t inspect code for meaning or run it. The URL estimate assumes one uniformly random guess against the current live pages, so it isn’t a privacy guarantee.

## Publish from a terminal

```sh
curl https://cordium.best/api/projects \
  -H 'Content-Type: text/html' \
  --data-binary @index.html
```

The first response includes the public URL and a one-time deletion secret. Keep the secret private; only share the URL. A `201` means the page is live. A `202` means it was saved and queued, so poll the returned status URL before sharing it. Follow `Retry-After` on `429` and `503` responses.

The same publishing tools are available through the MCP endpoint at `https://cordium.best/mcp`. Request formats, limits, and examples are on the [developer page](https://cordium.best/developers).

## Run locally

Python 3.13 or newer is required.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p /tmp/cordium-data
export DATABASE=/tmp/cordium-data/cordium.sqlite3
export PUBLIC_URL=http://127.0.0.1:8080
export ADMIN_USERNAME=local-admin
export ADMIN_PASSWORD='use-a-local-only-password'
export SECRET_KEY='use-a-random-value-at-least-32-characters-long'
python -c 'from app import app; app.run(host="127.0.0.1", port=8080, debug=True)'
```

Then open `http://127.0.0.1:8080`. These values are for local development; don’t reuse production credentials.

## Deploy with Compose

The Compose setup runs the web app, background worker, and (optionally) a Cloudflare Tunnel. Start by copying `.env.example` to `.env`, then replace the sample admin credentials and secret key. Restrict the file to the deployment account with `chmod 600 .env`; keep it out of version control.

The worker can invalidate Cloudflare cache entries after a page is removed. For that, provide a zone-scoped cache-purge token at `credentials/cache-purge-token`. The tunnel service also needs its Cloudflare runtime configuration and credentials under `cloudflared/runtime/`. Those deployment files are deliberately excluded from the repo. Keep the app bound to loopback or behind a trusted reverse proxy; don’t expose its origin port directly to the internet.

Once the environment file and deployment credentials are in place, build and start the app and workers with `docker compose up -d --build --scale worker=4`. Start the tunnel with `docker compose --profile tunnel up -d cloudflared`. Set `PUBLIC_URL` to the public HTTPS address, and enable `TRUST_CLOUDFLARE` only when requests arrive through Cloudflare.

The SQLite database is stored in the Compose `data` volume. Back it up before upgrades and keep an off-host copy. The scripts in `scripts/` include backup, restore verification, and health-check helpers.

When upgrading an existing database to add the line-count display, back up first, then build the image, stop the app and workers, backfill, and restart:

```sh
docker compose build app worker
docker compose stop app worker
docker compose run --rm --no-deps app python scripts/migrate_page_lines.py
docker compose up -d --no-build --scale worker=4 app worker
```

The migration reads live HTML only to count its lines. It doesn’t print or interpret the source, and it’s safe to run again.

## Project map

| Path | Purpose |
| --- | --- |
| `app.py` | Web routes, publishing, storage, and admin settings |
| `templates/` | Home, developer, policy, status, and publication pages |
| `static/` | Styles, browser behavior, and brand assets |
| `mcp_routes.py`, `api_contract.py` | MCP endpoint and API documentation |
| `publication_queue.py`, `worker.py` | Durable publishing and background work |
| `admin_routes.py`, `observability.py` | Admin controls and operational metrics |
| `tests/` | API, queue, browser, and security checks |

Run the Python regression suites with `python tests/run_suite.py`. Browser checks need Playwright and an isolated copy of the app with empty data: set `CORDIUM_TEST_URL`, then run `tests/browser.cjs` (`BROWSER=firefox` or `webkit` for the other engines) and `tests/layout.cjs`, which checks every page at six screen sizes in both themes. `tests/admin.cjs` does the same for the admin area and ends by deleting every page, so it only runs with `CORDIUM_DISPOSABLE=yes` on a local copy.

Public pages use `static/cordium.css`, `static/home.js` and `static/theme.js`. The admin area adds `static/cordium-admin.css` and `static/admin.js`. Raise their `?v=` number in the templates whenever they change, because browsers and Cloudflare cache them for a day. `site.css`, `ux.css`, `studio.js`, `site.*`, `admin.css` and `admin-ux.css` belong to version 1 and are no longer used by any page.

Asset minification uses the pinned packages in `package-lock.json`. Run `npm ci` followed by `npm run build:assets` after changing the source CSS or JavaScript.

## Brand assets

The “c” mark is [`static/icon.svg`](static/icon.svg). Favicon and app icons are in `static/`, along with [`static/social.png`](static/social.png) for link previews. The site serves these assets locally; it doesn’t load third-party fonts or icon libraries.

## Security

Uploaded pages are untrusted public content and may run JavaScript. Cordium isolates them from the main site origin and applies a restrictive content security policy, but visitors should not enter sensitive information into uploaded pages. See [`SECURITY.md`](SECURITY.md) for the application’s security boundaries.

For support, abuse reports, removal requests, or security concerns, email [cordium@inpriv.xyz](mailto:cordium@inpriv.xyz).

## License

This repository currently has no open-source license. All rights are reserved.
