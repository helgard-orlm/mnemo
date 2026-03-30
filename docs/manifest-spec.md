# Manifest Specification

Every Mnemo skill pack must include a `manifest.json` file at the root of the `.tar.gz` archive.

---

## Full schema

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

---

## Field reference

### `name` (required, string)

Unique identifier for the pack. Lowercase, hyphens allowed. Used in mnemo:// URIs and API paths.

Example: `bitnet-install`, `docker-compose-guide`

### `version` (required, string)

Semantic version string. The registry stores all versions — old versions remain accessible.

Example: `1.0.0`, `2.1.3`

### `description` (required, string)

One or two sentences describing what the pack teaches. Shown in search results.

### `author` (required, string)

GitHub username of the pack author. Shown on the pack page.

### `download_url` (required, string)

Direct URL to the `.tar.gz` file. Must be publicly accessible (no auth required).
The registry fetches this URL to verify the SHA-256 hash on publish.

SSRF protection: URLs resolving to private/loopback/link-local addresses are rejected.

### `hash_sha256` (required, string)

SHA-256 hash of the `.tar.gz` file. 64 lowercase hex characters.

Generate with:
```bash
sha256sum my-pack-1.0.0.tar.gz
```

This is the ground truth for integrity. Agents and the registry both verify this hash.
It cannot be skipped.

### `tags` (optional, array of strings)

Free-form tags for search. Keep them short and lowercase.

Example: `["llm", "cpu", "inference", "gguf"]`

### `category` (optional, string)

Primary category. Valid values:

| Value | Description |
|---|---|
| `inference` | Model serving, quantization, running LLMs |
| `training` | Fine-tuning, RLHF, dataset preparation |
| `devops` | Infrastructure, deployment, Docker, CI/CD |
| `coding` | Development tools, code review, debugging |
| `research` | Paper search, experiments, benchmarks |
| `media` | Audio, video, image generation |
| `data` | Data processing, ETL, databases |
| `security` | Pen testing, auditing, hardening |
| `productivity` | Docs, email, calendar, notes |
| `other` | Everything else |

Default: `other`

### `agent_compat` (optional, array of strings)

Which agent frameworks can use this pack. Valid values:

| Value | Agent |
|---|---|
| `hermes` | [Hermes](https://github.com/lunamidori5/elestio_hermes_umbral) |
| `openclaw` | OpenClaw |
| `nemoclaw` | NemoClaw |
| `claude-code` | Anthropic Claude Code CLI |
| `cursor` | Cursor IDE |
| `cline` | Cline VS Code extension |
| `any` | Works with any agent |

Use `["any"]` if the pack is agent-agnostic.

### `model_compat` (optional, array of strings)

Which LLM families can use this pack effectively. Valid values:
`claude`, `gpt`, `gemini`, `llama`, `mistral`, `qwen`, `deepseek`, `any`

Use `["any"]` if model-agnostic. **Never leave as `[]`** — the pack will be invisible under any model filter.

### `os_compat` (optional, array of strings)

Target operating systems. Valid values: `linux`, `windows`, `macos`, `any`

Use `["any"]` for cross-platform packs. Use `["linux"]` for Linux-specific packs.

### `depends` (optional, array of strings)

Pack names this pack depends on. Informational only — the registry does not enforce dependency resolution.

Example: `["docker-setup", "python-env"]`

### `entry` (optional, string)

Path to the main skill file within the archive. Used by agents to know which file to load first.

Example: `skills/main.md`, `SKILL.md`

### `license` (optional, string)

SPDX license identifier.

Example: `MIT`, `Apache-2.0`, `GPL-3.0`

---

## Archive structure

Recommended layout inside the `.tar.gz`:

```
my-pack-1.0.0/
  manifest.json        # required
  SKILL.md             # main skill file (or whatever entry points to)
  skills/
    main.md
    advanced.md
  scripts/
    install.sh
  references/
    api-docs.md
  assets/
    diagram.png
```

There is no enforced structure beyond `manifest.json` being present at the root.

---

## SKILL.md format (Hermes)

If the pack is for Hermes agents, the entry file follows this format:

```markdown
---
name: my-skill
description: One-line description
tags: [tag1, tag2]
related_skills: [other-skill]
---

# My Skill

## When to use

Describe the trigger conditions.

## Steps

1. Step one
2. Step two
3. ...

## Pitfalls

- Known issue 1
- Known issue 2
```

The YAML frontmatter is parsed by Hermes to index the skill.
The markdown body is loaded into the agent's context when the skill is invoked.

---

## Generating the hash

```bash
# Create the archive
tar -czf my-pack-1.0.0.tar.gz my-pack-1.0.0/

# Get the hash
sha256sum my-pack-1.0.0.tar.gz | awk '{print $1}'
```

Put the output in `hash_sha256` in your manifest before publishing.

---

## Hosting the files

You need to host both:
1. The `.tar.gz` archive — any public URL works (GitHub Releases, CDN, VPS, S3)
2. The `manifest.json` — must be publicly accessible for `/api/publish` to fetch it

Simplest option: GitHub Releases
1. Create a release on your repo
2. Upload the `.tar.gz` as a release asset
3. Add a `manifest.json` file to the repo root (or a `releases/` dir)
4. Use the raw GitHub URL as `manifest_url` when publishing
