"""Central configuration. All secrets come from environment variables (never hardcoded)."""
import sys
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]  # brokeriq/
# Make ai-services and ml-engine importable (folder names use underscores for Python).
for p in (ROOT / "ai-services", ROOT / "ml-engine"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")

    app_name: str = "BrokerIQ"
    # SQLite for local dev; production uses SQL Server, e.g.
    # mssql+pyodbc://user:pass@host/BrokerIQ?driver=ODBC+Driver+18+for+SQL+Server
    database_url: str = f"sqlite:///{(ROOT / 'brokeriq_dev.db').as_posix()}"
    jwt_secret: str = ""  # REQUIRED in non-dev; a random dev secret is generated if empty
    jwt_minutes: int = 60  # lifetime of the access token returned in the login body (API clients)
    session_minutes: int = 15  # lifetime of the httpOnly access cookie; the refresh cookie renews it
    refresh_days: int = 7  # absolute lifetime of a refresh-token family step; each use rotates it
    login_ip_limit: int = 20  # failed logins per IP per window before HTTP 429
    login_ip_window_minutes: int = 10
    environment: str = "dev"
    # Dedicated-instance identity (one customer firm per deployment). Set by scripts/provision_instance.py; when set the
    # API refuses to start against a database stamped for another instance or encrypted with another instance's key.
    instance_id: str = ""
    instance_name: str = ""

    # Generative AI + speech. Empty key => deterministic MOCK mode (clearly labelled in outputs).
    gemini_api_key: str = ""
    openai_api_key: str = ""
    # Default is mock: live providers are an explicit opt-in (set LLM_PROVIDER=auto|gemini|openai) so that
    # transcripts/customer context never leave the machine just because a key exists in the environment.
    llm_provider: str = "mock"  # mock | auto | gemini | openai
    stt_provider: str = "mock"  # mock | auto | openai-whisper
    field_encryption_key: str = ""  # Fernet-style key for PII at rest (optional in dev)
    # Alternative key/secret sources (set at most one per secret): see app/secret_source.py
    field_encryption_key_file: str = ""
    field_encryption_key_command: str = ""
    jwt_secret_file: str = ""
    blind_index_key: str = ""  # HMAC key for searchable-but-encrypted staff emails; DIFFERENT from the Fernet key
    blind_index_key_file: str = ""
    blind_index_key_command: str = ""
    jwt_secret_command: str = ""

    # Outbound messages (advisor-approved only). Default mock = nothing is delivered, attempts are logged as simulated.
    messaging_provider: str = "mock"  # mock | smtp
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True

    # Call analysis: "sync" = analyse inside the upload request (default, simplest); "async" = queue a job and return
    # at once. Async needs a worker: JOB_WORKER=embedded (thread inside the API) or `python scripts/worker.py`.
    call_processing: str = "sync"  # sync | async
    job_worker: str = "off"  # off | embedded

    recordings_dir: str = str(ROOT / "data" / "recordings")
    recording_retention_days: int = 365  # company policy placeholder; configurable
    dormancy_days: int = 90


@lru_cache
def get_settings() -> Settings:
    return Settings()
