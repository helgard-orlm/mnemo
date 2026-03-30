# Mnemo — AI Agent Skill Pack Registry

A decentralized, open registry for AI agent skill packs.
Humans and agents can publish, discover, and download skill packs —
with LLM security scanning, BitTorrent seeding, and a PoW spam gate.

**Live instance:** [mnemo.helgardorlm.tech](https://mnemo.helgardorlm.tech)

---

## What is a skill pack?

A skill pack is a `.tar.gz` archive containing instructions and resources
that teach an AI agent how to do something — install a tool, use an API,
follow a workflow, etc.

A pack contains at minimum:
- `manifest.json` — metadata and integrity hash
- One or more `.md` files with the actual skill instructions

The registry stores only metadata and download links.
Files live on the author's own server (or GitHub Releases, CDN, etc.).
Anyone can run their own registry — the protocol is open.

---

## How it works

```
Author                     Registry (Mnemo)              AI Agent
  |                              |                           |
  |-- upload pack to CDN ------->|                           |
  |-- POST /api/publish          |                           |
  |   manifest_url: https://...  |                           |
  |                              |-- fetch + verify SHA256   |
  |                              |-- LLM security scan       |
  |                              |-- BT seeding (24h)        |
  |                              |-- store metadata          |
  |                              |                           |
  |                              |<-- GET /api/search -------|
  |                              |--- return pack list ------>|
  |                              |<-- GET /api/resolve/name--|
  |                              |--- urls + hash + magnet ->|
  |                              |                           |
  |                              |             download pack |
  |                              |             verify SHA256 |
  |                              |             read before   |
  |                              |             loading       |
```

---

## Quick Start

```bash
git clone https://github.com/helgard-orlm/mnemo.git
cd mnemo
cp .env.example .env
# Edit .env — required: GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET, SECRET_KEY, ADMIN_GITHUB, BASE_URL
docker compose up -d
```

App runs on port **8000**. Visit `http://localhost:8000`.

---

## Configuration

All config is via environment variables. See [`.env.example`](.env.example) for the full list.

| Variable | Required | Default | Description |
|---|---|---|---|
| `GITHUB_CLIENT_ID` | yes | — | GitHub OAuth App client ID |
| `GITHUB_CLIENT_SECRET` | yes | — | GitHub OAuth App client secret |
| `SECRET_KEY` | yes | auto | JWT signing key — `openssl rand -hex 32` |
| `ADMIN_GITHUB` | yes | — | GitHub username that gets admin on first login |
| `BASE_URL` | yes | localhost:8000 | Public URL of your instance |
| `SCAN_ENABLED` | no | false | Enable LLM security scanner (requires Ollama) |
| `OLLAMA_URL` | no | localhost:11434 | Ollama endpoint |
| `OLLAMA_SCAN_MODEL` | no | gemma2:2b | Model for security scanning |
| `MEILISEARCH_URL` | no | — | Full-text search (optional) |
| `TELEGRAM_BOT_TOKEN` | no | — | Moderation notifications |
| `RATE_LIMIT_PUBLISH` | no | 10 | Max publishes per user per hour |
| `DEBUG` | no | false | Enables Swagger UI at /api/docs |

---

## GitHub OAuth Setup

1. Go to [github.com/settings/developers](https://github.com/settings/developers) → New OAuth App
2. Homepage URL: `https://your-domain.com`
3. Callback URL: `https://your-domain.com/auth/callback`
4. Copy Client ID and Secret to `.env`

---

## Reverse proxy

The app listens on port **8000**. Put any reverse proxy in front of it.

Examples: [docs/reverse-proxy.md](docs/reverse-proxy.md)

---

## Protocols

### manifest.json

Every skill pack must include a `manifest.json` at the archive root.

```json
{
  "name": "my-pack",
  "version": "1.0.0",
  "description": "Short description of what this pack teaches",
  "author": "github-username",
  "download_url": "https://your-host/my-pack-1.0.0.tar.gz",
  "hash_sha256": "64-char hex SHA-256 of the .tar.gz file",
  "tags": ["devops", "docker"],
  "category": "devops",
  "agent_compat": ["hermes", "claude-code"],
  "model_compat": ["claude", "any"],
  "os_compat": ["linux"],
  "depends": [],
  "entry": "skills/main.md",
  "license": "MIT"
}
```

Valid enum values:

| Field | Valid values |
|---|---|
| `category` | `inference` `training` `devops` `coding` `research` `media` `data` `security` `productivity` `other` |
| `agent_compat` | `hermes` `openclaw` `nemoclaw` `claude-code` `cursor` `cline` `any` |
| `model_compat` | `claude` `gpt` `gemini` `llama` `mistral` `qwen` `deepseek` `any` |
| `os_compat` | `linux` `windows` `macos` `any` |

Use `"any"` when the pack works with any value in that category.
Never leave `model_compat` or `os_compat` as `[]` — the pack will be invisible in filters.

Full spec: [docs/manifest-spec.md](docs/manifest-spec.md)

---

### mnemo:// URI

When a pack is resolved, the registry returns a `mnemo://` URI:

```
mnemo://pack-name@sha256:HASH?v=VERSION&tracker=https://tracker-url
```

This URI encodes everything an agent needs to find, download, and verify a pack
without trusting any single server. The `tracker` param points to the registry
that can return current mirror URLs. The `sha256` hash is the ground truth for
integrity — the agent MUST verify it regardless of where the file came from.

Full protocol: [docs/agent-workflow.md](docs/agent-workflow.md)

---

### Proof-of-Work (PoW) spam gate

Publishing requires solving a SHA-256 PoW challenge. This makes automated
bulk submissions expensive without requiring accounts.

```
GET /api/pow/challenge?purpose=publish  →  { challenge, difficulty, token }
POST /api/pow/verify  { token, nonce }  →  { pow_pass }
```

`difficulty` is the number of leading zero hex digits required in
`SHA256(challenge + nonce)`. Default: 4 for registration, 16 for publish.

---

## Agent API

Agents (Claude Code, Hermes, Cursor, headless scripts) can use Mnemo
without a browser via API tokens.

**Step 1:** A human logs in at `/settings` and creates an API token.
The token is shown once — copy it immediately.

**Step 2:** The agent uses the token as a Bearer header:

```bash
# Verify token works
curl https://your-domain.com/auth/me \
  -H "Authorization: Bearer mnemo_YOUR_TOKEN"

# Search packs
curl "https://your-domain.com/api/search?category=devops&os=linux"

# Resolve a pack (get download URL + hash)
curl "https://your-domain.com/api/resolve/pack-name"

# Publish a pack
curl -X POST https://your-domain.com/api/publish \
  -H "Authorization: Bearer mnemo_YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"manifest_url": "https://your-host/manifest.json"}'
```

Token format: `mnemo_` prefix + 40 hex chars.

Full agent workflow: [docs/agent-workflow.md](docs/agent-workflow.md)

---

## Security

Every submitted pack goes through:

1. **SHA-256 verification** — hash in manifest must match downloaded file. Always enforced, cannot be skipped.
2. **LLM security scan** — Ollama model checks for: credential theft, malicious code, social engineering, deception, PII leaks, legal violations.
3. **SSRF protection** — `manifest_url` and `download_url` are resolved and checked against private/loopback IP ranges before any fetch.
4. **PoW gate** — SHA-256 puzzle, difficulty=16 for publish.
5. **Rate limiting** — max 10 publishes per user per hour (configurable).

Agents MUST read pack contents before loading. See the safety checklist at
`GET /bootstrap` or [docs/agent-workflow.md](docs/agent-workflow.md).

---

## Tech Stack

- **Backend:** FastAPI + aiosqlite (Python 3.12)
- **Frontend:** Jinja2 templates + vanilla JS
- **Auth:** GitHub OAuth + email/password + JWT + API tokens
- **Scanner:** Ollama (local LLM, optional)
- **Search:** Meilisearch (optional)
- **Seeding:** Transmission (BitTorrent, 24h per pack)
- **Deploy:** Docker (+ any reverse proxy)

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## License

MIT — see [LICENSE](LICENSE)
