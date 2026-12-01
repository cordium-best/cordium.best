<div align="center">

<img src="static/icon.svg" width="48" height="48" alt="cordium icon">

# cordium

**A little HTML. A link to anywhere.**

Share a self-contained web page with one link. No account, build step, or API key.

[Try cordium.best](https://cordium.best) · [API & MCP](https://cordium.best/developers) · [Service status](https://cordium.best/status)

</div>

---

Cordium is a small publishing service for single-file web ideas. Drop in an HTML file (or paste the source), give it an optional name, and get a public URL. CSS and JavaScript can live in the same file, so a page can travel as one thing.

The interface is deliberately quiet: a compact editor, a live publishing state, a clear share link, and a private removal secret shown once. Dark and light themes, responsive layouts, and keyboard focus are built in.

## What it does

- Publishes HTML through the website, REST API, or an unauthenticated MCP endpoint.
- Accepts direct HTML, JSON, and multipart uploads; larger publications may enter a durable queue.
- Provides a status endpoint for queued work and idempotency keys for safe REST retries.
- Gives each new page a private deletion secret. It is returned once and never recoverable.
- Serves a browser-friendly removal flow, developer documentation, policies, and a public status page.
- Includes favicon, touch icon, app icon, and social preview artwork alongside the site UI.

Published pages are public and immutable. Keep a copy of the original HTML. Anyone with a page's removal secret can delete it; store that secret privately.

## Publish from a terminal

```sh
curl https://cordium.best/api/projects \
  -H 'Content-Type: text/html' \
  --data-binary @index.html
```

Save the deletion secret from the response somewhere private. Share only the returned public URL. A `201` means the page is ready; a `202` means it was accepted for publishing. In the latter case, wait for the publication status endpoint before sharing the URL. Follow `Retry-After` on rate-limit and temporary-unavailable responses.

The same publishing tools are available over MCP at `https://cordium.best/mcp`. Full request and response formats, limits, and examples are on the [developer page](https://cordium.best/developers).

## Run it locally

You’ll need Python 3.13 or newer. The app uses SQLite and keeps its database at `/data/cordium.sqlite3` by default.

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p /tmp/cordium-data
export DATABASE=/tmp/cordium-data/cordium.sqlite3
export PUBLIC_URL=http://127.0.0.1:8080
export ADMIN_USERNAME=local-admin
export ADMIN_PASSWORD='change-this-local-password'
export SECRET_KEY='a-long-random-local-key'
python -c 'from app import app; app.run(host="127.0.0.1", port=8080, debug=True)'
```

Open `http://127.0.0.1:8080`. Use fresh, local-only values for the three admin settings above; don’t reuse production credentials. For the production-shaped container setup, see `Dockerfile` and `compose.yaml`. The Compose file expects a deployment environment file and a cache-purge credential for its worker; those files are intentionally not included here.

## Project map

| Path | Purpose |
| --- | --- |
| `app.py` | Flask routes, page publishing, storage, and admin settings |
| `templates/` | Home, developer, policy, status, and publication pages |
| `static/` | Site styles and scripts, theme behavior, and brand assets |
| `mcp_routes.py`, `api_contract.py` | MCP endpoint and API documentation |
| `publication_queue.py`, `worker.py` | Durable publication and cache-purge jobs |
| `admin_routes.py`, `observability.py` | Protected controls and operational metrics |
| `tests/` | Focused checks for API, queue, browser, and security behavior |

## Brand assets

The small “c” mark in the header comes from [`static/icon.svg`](static/icon.svg). The project also ships [`static/favicon.ico`](static/favicon.ico), [`static/icon-192.png`](static/icon-192.png), [`static/apple-touch-icon.png`](static/apple-touch-icon.png), and [`static/social.png`](static/social.png). The social image is used for link previews; the PNG icons cover home-screen and app-icon use. These are served locally, with no third-party font or icon service.

## Security and operations

Uploads are untrusted public content. The app applies a restrictive content security policy to published pages and keeps them isolated from the main site origin. This does not make uploaded JavaScript safe for its author or visitors. Don’t publish secrets or private information.

Production settings, credentials, tunnel configuration, and database files are deployment-specific and are not part of this repository. Review [`SECURITY.md`](SECURITY.md) before reporting a vulnerability. For service behavior and current terms, use the live [policies page](https://cordium.best/policies).

## License

No license has been assigned to this repository yet. All rights are reserved unless the owner adds a license.
