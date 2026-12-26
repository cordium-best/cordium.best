<div align="center">

<img src="static/icon.svg" width="72" alt="cordium logo">

# cordium

**A little HTML. A link to anywhere.**

Put a web page online and get a link to share. Free, no account, no API key.

[**Open cordium**](https://cordium.best) · [API & MCP](https://cordium.best/developers) · [Status](https://cordium.best/status)

<a href="https://cordium.best">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/home-dark.png">
    <img src="docs/images/home-light.png" width="100%" alt="The cordium home page: paste HTML, choose a file or drop one to put it online">
  </picture>
</a>

</div>

## How it works

1. **Add your page.** Paste HTML, choose a file or drop one in.
2. **Check it.** See a real preview before anything goes online.
3. **Share the link.** Send it to anyone. It opens in any browser.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-home-dark.png">
    <img src="docs/images/phone-home-light.png" width="42%" alt="cordium on a phone">
  </picture>
  &nbsp;
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-preview-dark.png">
    <img src="docs/images/phone-preview-light.png" width="42%" alt="Checking a page on a phone before publishing it">
  </picture>
</p>

## Good to know

- **Pages are public.** Anyone with the link can open them, so keep private information out.
- **One file holds everything.** Put your CSS, JavaScript and images inside the HTML.
- **Pages can't be edited.** To change one, publish it again and share the new link.
- **You can delete your pages.** Each one has a private deletion key. The website remembers it in your browser. Save a copy too, because it can't be recovered.

## Publish from a terminal

```sh
curl https://cordium.best/api/projects \
  -H 'Content-Type: text/html' \
  --data-binary @index.html
```

The answer contains the page's `url` and its `deletion_secret`. Share the first and keep the second private.

- `201` means the page is online.
- `202` means it's saved and waiting. Check `status_url` until its `state` is `published`.
- `429` or `503` means try again later. Wait for the time in `Retry-After`.

Every format, limit and error is in the [API guide](https://cordium.best/developers).

## Use it with an AI assistant

cordium has an [MCP](https://modelcontextprotocol.io) server, so an assistant can publish a page when you ask it to. Add this address to your MCP client. It uses Streamable HTTP and needs no sign-in.

```text
https://cordium.best/mcp
```

## Run it yourself

<details>
<summary><b>On your computer</b></summary>

<br>

You need Python 3.13 or newer. Set it up once:

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Save these settings as `local.env`. They're for local use only:

```sh
export DATABASE=/tmp/cordium.sqlite3
export PUBLIC_URL=http://127.0.0.1:8080
export ADMIN_USERNAME=local-admin
export ADMIN_PASSWORD=local-only-password
export SECRET_KEY=change-me-to-32-or-more-characters
```

Start the website:

```sh
source .venv/bin/activate
source local.env
gunicorn --bind 127.0.0.1:8080 app:app
```

Start the worker in a second terminal. It puts saved pages online:

```sh
source .venv/bin/activate
source local.env
python worker.py
```

Open <http://127.0.0.1:8080>. The admin area is at `/admin`.

</details>

<details>
<summary><b>On a server, with Docker Compose</b></summary>

<br>

1. Copy the settings file, limit who can read it, and replace every sample value:

   ```sh
   cp .env.example .env
   chmod 600 .env
   ```

   Set `PUBLIC_URL` to your public HTTPS address. Turn on `TRUST_CLOUDFLARE` only when all traffic arrives through Cloudflare.

2. Create the Cloudflare token file. The worker uses it to clear deleted pages from the cache. Leave it empty if you don't use Cloudflare. The Health page then shows a cache notice after a page is deleted, which you can ignore:

   ```sh
   mkdir -p credentials
   touch credentials/cache-purge-token
   ```

   With Cloudflare, put in a token that can only purge your zone's cache, and set your zone ID in `cache_invalidation.py`.

3. Start the website and four workers:

   ```sh
   docker compose up -d --build \
     --scale worker=4 app worker
   ```

The app listens on `127.0.0.1:4320`. Keep it behind a reverse proxy or a tunnel, and never open that port to the internet. The optional `tunnel` profile runs a Cloudflare Tunnel with your own files from `cloudflared/runtime/`.

**Data and backups.** Everything is in the Compose volume `data`. Back it up before each update and keep a copy on another machine. `scripts/` has tools for backups, restore checks and health checks.

</details>

<details>
<summary><b>Updating a database from before December 2026</b></summary>

<br>

Older databases need line counts for existing pages. Back up first, then run:

```sh
docker compose build app worker
docker compose stop app worker
docker compose run --rm --no-deps app \
  python scripts/migrate_page_lines.py
docker compose up -d --no-build \
  --scale worker=4 app worker
```

It only counts lines, and it's safe to run again.

</details>

## For developers

cordium is a small Flask app with SQLite and plain CSS and JavaScript. There's no front-end build step.

- **`app.py`**: pages, publishing API and security headers
- **`publication_queue.py`**, **`worker.py`**: the queue that puts pages online
- **`mcp_routes.py`**, **`api_contract.py`**: MCP server and OpenAPI description
- **`admin_routes.py`**, **`observability.py`**, **`analytics.py`**: admin area, health and usage totals
- **`templates/`**, **`static/`**: everything you see
- **`tests/`**: API, queue, security, browser and layout tests

<details>
<summary><b>Running the tests</b></summary>

<br>

The main tests use temporary databases:

```sh
python tests/run_suite.py
```

The browser tests need [Playwright](https://playwright.dev) and a separate copy of the app with empty data. **Never point them at a live site.** Set `CORDIUM_TEST_URL` to that copy and `SHOTS` to a folder for screenshots, then run:

```sh
node tests/browser.cjs
node tests/layout.cjs
```

- `browser.cjs` covers the whole publishing flow. Set `BROWSER` to `firefox` or `webkit` to try other engines.
- `layout.cjs` checks every page at six screen sizes, in light and dark.
- `admin.cjs` tests the admin area and **deletes every page** at the end. It only runs on a local copy with `CORDIUM_DISPOSABLE=yes`.

</details>

<details>
<summary><b>Changing the design</b></summary>

<br>

- Public pages use `cordium.css`, `home.js` and `theme.js` from `static/`. The admin area adds `cordium-admin.css` and `admin.js`.
- When you change one of these files, raise its `?v=` number in the templates. Browsers and Cloudflare keep them for a day.
- `site.*`, `ux.css`, `studio.js`, `admin.css` and `admin-ux.css` are left from version 1. No page uses them.

</details>

## Security

Uploaded pages can run JavaScript, so each one opens in a locked-down sandbox, separate from cordium itself. Don't type passwords or private details into a page you don't trust.

Found a problem? Please report it privately. [SECURITY.md](SECURITY.md) explains how, and how cordium is protected.

## Help and contact

For help, abuse reports or removal requests, write to [cordium@inpriv.xyz](mailto:cordium@inpriv.xyz).

## License

© cordium. All rights reserved. The code is public to read, but there's no open-source license.

The fonts in `static/fonts/`, Schibsted Grotesk and a small part of Inter, have their own licenses in that folder.
