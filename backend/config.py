import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Load .env into os.environ at import.
#
# Settings below reads .env too, but only into ITSELF - it does not populate
# os.environ, and API keys are deliberately not Settings fields (a secret in
# a settings object gets printed by any repr of it). Ingestors read
# os.environ directly, per SPEC.md, and they reach this module through
# backend.db, so this one call is what makes OE_API_KEY visible to
# "python -m backend.ingestion.oxford_economics" as well as to Streamlit.
#
# override=False: a real environment variable beats the file.
load_dotenv(PROJECT_ROOT / ".env", override=False)


class Settings(BaseSettings):
    """
    Configuration for the SQLite-backed register.

    Holds no secrets. The database is a local file, so the Supabase URL /
    service-role key / Postgres DSN that used to live here are gone, and
    DATABASE_PATH is a path rather than a credential, safe to default.

    API keys are NOT fields here on purpose - OE_API_KEY is read from
    os.environ at the point of use (backend/ingestion/oxford_economics.py)
    so it never lands in this object, its repr, or a settings dump. The
    load_dotenv call above is what puts it in os.environ.
    """

    # Relative paths resolve against the project root (see database_path), so
    # the default works no matter which directory you run from.
    DATABASE_PATH: str = "data/risk_register.db"
    PORT: int = 8000

    model_config = SettingsConfigDict(
        env_file=os.path.join(PROJECT_ROOT, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def database_path(self) -> Path:
        path = Path(self.DATABASE_PATH).expanduser()
        return path if path.is_absolute() else PROJECT_ROOT / path


settings = Settings()
