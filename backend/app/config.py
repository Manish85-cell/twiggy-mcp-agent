"""Application settings and database URL handling."""
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"

# libpq-only query parameters that asyncpg.connect() rejects.
_UNSUPPORTED_PG_PARAMS = {
    "sslmode",
    "ssl",
    "channel_binding",
    "sslrootcert",
    "sslcert",
    "sslkey",
    "sslcrl",
    "sslnegotiation",
    "gssencmode",
    "options",
    "pgbouncer",
    "supa",
    "connection_limit",
    "connect_timeout",
    "application_name",
    "target_session_attrs",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    DATABASE_URL: str = "sqlite+aiosqlite:///./twiggy.db"
    JWT_SECRET: str = "dev-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_HOURS: int = 72
    LLM_PROVIDER: str = "gemini"
    LLM_MODEL: str = "gemini-3.8-flash"
    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""
    OPENROUTER_API_KEY: str = ""
    ALLOWED_HOSTS: str = "*"
    FRONTEND_URL: str = "http://localhost:3000"
    # MCP endpoint Genie connects to. Empty means this server on 127.0.0.1.
    LOCAL_MCP_URL: str = ""
    PORT: int = 8000

    def get_async_database_url(self) -> str:
        """Return DATABASE_URL rewritten for an async SQLAlchemy driver."""
        url = self.DATABASE_URL.strip().strip("\"'")
        scheme, separator, rest = url.partition("://")
        if not separator:
            raise ValueError("DATABASE_URL must look like '<driver>://...'")

        if scheme in {"postgres", "postgresql", "postgresql+psycopg2", "postgresql+asyncpg"}:
            return _normalize_postgres_url(rest)
        if scheme in {"sqlite", "sqlite+aiosqlite"}:
            return _normalize_sqlite_url(rest)
        return url


def _normalize_postgres_url(rest: str) -> str:
    parts = urlsplit(f"postgresql+asyncpg://{rest}")
    params = parse_qsl(parts.query, keep_blank_values=True)
    lookup = {key.lower(): value for key, value in params}
    kept = [(k, v) for k, v in params if k.lower() not in _UNSUPPORTED_PG_PARAMS]

    # asyncpg takes the libpq mode names through its "ssl" argument.
    ssl_mode = lookup.get("sslmode") or lookup.get("ssl")
    if ssl_mode:
        ssl_mode = {"true": "require", "false": "disable"}.get(ssl_mode.lower(), ssl_mode.lower())
        kept.append(("ssl", ssl_mode))

    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))


def _normalize_sqlite_url(rest: str) -> str:
    """Anchor relative SQLite paths to backend/ so the working directory is irrelevant."""
    path, question, query = rest.partition("?")
    file_path = path[1:] if path.startswith("/") else path
    if file_path and file_path != ":memory:" and not file_path.startswith("file:"):
        candidate = Path(file_path)
        if not candidate.is_absolute():
            path = "/" + (BACKEND_DIR / candidate).resolve().as_posix()
    return f"sqlite+aiosqlite://{path}{question}{query}"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
