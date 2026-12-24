from functools import lru_cache
import json
import string
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from src.lib.constants import DEFAULT_USER_PREFERENCES_PATH
from src.lib.db.enums import DbAuthMode, DbDriver
from src.lib.utils.target_hosts import parse_host_entry


ENV_FILE_MODEL_CONFIG = SettingsConfigDict(
    env_file=".env",
    env_file_encoding="utf-8",
    extra="ignore",
)


class DatabaseSettings(BaseSettings):
    model_config = ENV_FILE_MODEL_CONFIG

    db_driver: DbDriver = DbDriver.ASYNC
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "app"
    db_user: str = "app"
    db_schema: str | None = None
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle_seconds: int = 1800
    db_pool_timeout_seconds: int = 30
    db_pool_pre_ping: bool = True
    db_echo: bool = False
    db_auth_mode: DbAuthMode = DbAuthMode.PASSWORD

    db_password: str | None = None
    db_url: str | None = None

    # GCP Cloud SQL IAM workload-identity auth
    db_gcp_instance_connection_name: str | None = None
    db_gcp_iam_user: str | None = None
    db_gcp_private_ip: bool = False

    # Azure Database for PostgreSQL Microsoft Entra workload-identity auth
    db_azure_entra_user: str | None = None
    db_azure_managed_identity_client_id: str | None = None

    # AWS RDS / Aurora PostgreSQL IAM workload-identity auth
    db_aws_iam_user: str | None = None
    # Optional: falls back to AWS_REGION, then to botocore's own resolution
    # (AWS_DEFAULT_REGION, shared config file). Resolution happens in the token provider,
    # which fails fast if no region can be determined.
    db_aws_region: str | None = None

    @model_validator(mode="after")
    def validate_auth_requirements(self) -> "DatabaseSettings":
        required_fields_by_mode: dict[DbAuthMode, tuple[str, ...]] = {
            DbAuthMode.PASSWORD: ("db_password",),
            DbAuthMode.CONNECTION_STRING: ("db_url",),
            DbAuthMode.GCP_IAM: ("db_gcp_instance_connection_name", "db_gcp_iam_user"),
            DbAuthMode.AZURE_ENTRA: ("db_azure_entra_user",),
            DbAuthMode.AWS_IAM: ("db_aws_iam_user",),
        }
        # Workload-identity modes are secretless: a configured password/URL is contradictory and
        # must be rejected (see contracts/db-auth-config.md "Must NOT be set").
        forbidden_fields_by_mode: dict[DbAuthMode, tuple[str, ...]] = {
            DbAuthMode.GCP_IAM: ("db_password", "db_url"),
            DbAuthMode.AZURE_ENTRA: ("db_password", "db_url"),
            DbAuthMode.AWS_IAM: ("db_password", "db_url"),
        }

        required_fields = required_fields_by_mode.get(self.db_auth_mode, ())
        missing = [field for field in required_fields if getattr(self, field) is None]
        if missing:
            fields_label = ", ".join(missing)
            raise ValueError(f"DB auth mode '{self.db_auth_mode.value}' requires: {fields_label}.")

        forbidden_fields = forbidden_fields_by_mode.get(self.db_auth_mode, ())
        present = [field for field in forbidden_fields if getattr(self, field) is not None]
        if present:
            fields_label = ", ".join(present)
            raise ValueError(f"DB auth mode '{self.db_auth_mode.value}' must not set: {fields_label}.")
        return self


class ApiHttpSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_prefix="API_HTTP_",
    )

    # Ceilings on one attempt, and the maximum gap between stream events. A streaming target
    # earns the longer ceiling because idle_timeout_seconds can detect a stall; a non-streaming
    # one offers no progress signal, so total duration is the only instrument.
    max_duration_seconds: float = 600.0
    streaming_max_duration_seconds: float = 3600.0
    idle_timeout_seconds: float = 60.0
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 60.0
    write_timeout_seconds: float = 60.0
    pool_timeout_seconds: float = 5.0
    max_connections: int = 200
    max_keepalive_connections: int = 20


class WorkerHttpSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_prefix="WORKER_HTTP_",
    )

    # Ceilings on one attempt, and the maximum gap between stream events. A streaming target
    # earns the longer ceiling because idle_timeout_seconds can detect a stall; a non-streaming
    # one offers no progress signal, so total duration is the only instrument.
    max_duration_seconds: float = 600.0
    streaming_max_duration_seconds: float = 3600.0
    idle_timeout_seconds: float = 60.0
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 60.0
    write_timeout_seconds: float = 60.0
    pool_timeout_seconds: float = 5.0
    max_connections: int = 200
    max_keepalive_connections: int = 20


class Settings(BaseSettings):
    model_config = ENV_FILE_MODEL_CONFIG

    env: str = "prod"
    app_name: str = "aidial-scheduler"
    dial_url: str
    dial_api_key: SecretStr
    port: int = 5000
    log_level: str = "INFO"
    noop_interval_seconds: int = 60
    echo_endpoints: bool = False
    job_coalesce: bool = False
    job_max_instances: int = 1
    job_misfire_grace_time: int = 60
    user_id_path_list: list[str] = ["userId", "project"]
    scheduler_app_id: str = "public/dial_scheduler__1.0.0"
    mcp_enabled: bool = True
    mcp_path: str = "/mcp"
    readiness_db_timeout_seconds: float = 2.0
    worker_health_dir: str = "/tmp"
    worker_liveness_staleness_seconds: float = 180.0
    worker_readiness_check_interval_seconds: float = 15.0
    client_channel_signin_timeout_seconds: float = 120.0
    user_preferences_path: str = DEFAULT_USER_PREFERENCES_PATH
    allowed_target_hosts: Annotated[list[str], NoDecode] = []

    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    api_http: ApiHttpSettings = Field(default_factory=ApiHttpSettings)
    worker_http: WorkerHttpSettings = Field(default_factory=WorkerHttpSettings)

    @field_validator("allowed_target_hosts", mode="before")
    @classmethod
    def split_allowed_target_hosts(cls, v: object) -> object:
        """Accept ``ALLOWED_TARGET_HOSTS`` as a JSON array or a comma-separated string.

        Surrounding whitespace is trimmed and empty items (such as a trailing comma) are dropped.
        """
        if isinstance(v, str):
            stripped = v.strip()
            items = json.loads(stripped) if stripped.startswith("[") else stripped.split(",")
        else:
            items = v
        if not isinstance(items, list):
            return items
        stripped_items = [item.strip() if isinstance(item, str) else item for item in items]
        return [item for item in stripped_items if item != ""]

    @field_validator("allowed_target_hosts")
    @classmethod
    def validate_allowed_target_hosts(cls, v: list[str]) -> list[str]:
        """Normalise every allowlist entry, failing startup on a malformed one.

        Checked at startup so a typo stops the service at boot instead of silently blocking or
        allowing targets. The error names the offending entry.
        """
        normalised = []
        for entry in v:
            try:
                normalised.append(parse_host_entry(entry))
            except ValueError as exc:
                raise ValueError(f"ALLOWED_TARGET_HOSTS entry '{entry}' is invalid: {exc}") from exc
        return normalised

    @field_validator("user_preferences_path")
    @classmethod
    def validate_user_preferences_path(cls, v: str) -> str:
        """Require an absolute path whose only placeholder is ``{user_bucket}``.

        Checked at startup so a bad value fails the service at boot rather than raising
        ``KeyError``/``ValueError`` from ``str.format`` in the middle of a run.
        """
        error = "USER_PREFERENCES_PATH must start with '/' and contain '{user_bucket}' as its only placeholder"
        if not v.startswith("/"):
            raise ValueError(error)
        try:
            fields = [
                (name, conversion, spec)
                for _, name, spec, conversion in string.Formatter().parse(v)
                if name is not None
            ]
        except ValueError as exc:
            raise ValueError(error) from exc
        if not fields or any(field != ("user_bucket", None, "") for field in fields):
            raise ValueError(error)
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
