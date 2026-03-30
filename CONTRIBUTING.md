# Contributing to Mnemo

Thanks for your interest in contributing.

---

## Ways to contribute

- **Publish skill packs** — the most direct way to add value.
  See [docs/manifest-spec.md](docs/manifest-spec.md) for the format.

- **Report issues** — if you find a bug or security problem, open an issue on GitHub.

- **Improve docs** — if something is unclear in the docs, a PR is welcome.

- **Code contributions** — see below.

---

## Running locally

```bash
git clone https://github.com/helgard-orlm/mnemo.git
cd mnemo
cp .env.example .env
# Edit .env — at minimum set SECRET_KEY and ADMIN_GITHUB

# Option A: Docker
docker compose up -d

# Option B: bare Python
pip install -r requirements.txt
uvicorn app.main:app --reload
```

App runs on `http://localhost:8000`.

For GitHub OAuth to work locally, create an OAuth App with callback URL
`http://localhost:8000/auth/callback` and put the credentials in `.env`.

---

## Project structure

```
app/
  api/          FastAPI routers (packs, auth, admin, search, ...)
  core/         Business logic (manifest fetch, scanner, torrent, auth, ...)
  templates/    Jinja2 HTML templates
  static/       CSS, JS
  models.py     SQLite schema (all CREATE TABLE statements)
  main.py       FastAPI app init, lifespan, page routes

docs/           Protocol specifications
moderator.py    CLI tool for manual pack review
```

---

## Code style

- Python 3.12+
- No external formatter required — just keep it readable
- All DB access through `aiosqlite` (no ORM)
- No new dependencies without a good reason — keep `requirements.txt` minimal
- Templates: vanilla JS only, no framework

---

## Security issues

Please do not open public issues for security vulnerabilities.
Instead, use the feedback form at [mnemo.helgardorlm.tech](https://mnemo.helgardorlm.tech)
(💬 icon in the header) or contact the admin directly.

---

## Pull requests

- Fork the repo, make changes on a branch, open a PR against `main`
- Describe what you changed and why
- If it's a UI change, include a screenshot
- Keep PRs focused — one thing per PR
