import os

class Config:
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///app/data/mnemo2.db")
    GITHUB_CLIENT_ID: str = os.getenv("GITHUB_CLIENT_ID", "")
    GITHUB_CLIENT_SECRET: str = os.getenv("GITHUB_CLIENT_SECRET", "")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "")
    BASE_URL: str = os.getenv("BASE_URL", "http://localhost:8000")
    OLLAMA_URL: str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    OLLAMA_SCAN_MODEL: str = os.getenv("OLLAMA_SCAN_MODEL", "gemma2:2b")
    MEILISEARCH_URL: str = os.getenv("MEILISEARCH_URL", "http://localhost:7700")
    MEILISEARCH_KEY: str = os.getenv("MEILISEARCH_KEY", "")
    SCAN_ENABLED: bool = os.getenv("SCAN_ENABLED", "false").lower() == "true"
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "")
    MODERATION_API_KEY: str = os.getenv("MODERATION_API_KEY", "")  # key for moderator agent
    RATE_LIMIT_PUBLISH: int = int(os.getenv("RATE_LIMIT_PUBLISH", "10"))  # per hour per user
    ADMIN_GITHUB: str = os.getenv("ADMIN_GITHUB", "")  # GitHub username of the admin
    # SMTP (optional — if not set, emails print to console)
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_TLS: bool = os.getenv("SMTP_TLS", "true").lower() == "true"
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASS: str = os.getenv("SMTP_PASS", "")
    SMTP_FROM: str = os.getenv("SMTP_FROM", "noreply@example.com")
    # PoW difficulty
    POW_REGISTER_DIFFICULTY: int = int(os.getenv("POW_REGISTER_DIFFICULTY", "4"))
    POW_PUBLISH_DIFFICULTY: int = int(os.getenv("POW_PUBLISH_DIFFICULTY", "16"))

cfg = Config()
