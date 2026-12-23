import pytest

from src.lib.db.enums import DbAuthMode, DbDriver
from src.lib.settings import ApiHttpSettings, DatabaseSettings, Settings, WorkerHttpSettings, get_settings


class TestDatabaseSettings:
    def test_password_mode_requires_db_password(self):
        with pytest.raises(ValueError, match="db_password"):
            DatabaseSettings(db_auth_mode=DbAuthMode.PASSWORD, db_password=None)

    def test_connection_string_mode_requires_db_url(self):
        with pytest.raises(ValueError, match="db_url"):
            DatabaseSettings(db_auth_mode=DbAuthMode.CONNECTION_STRING, db_url=None)

    def test_password_mode_valid(self):
        s = DatabaseSettings(db_auth_mode=DbAuthMode.PASSWORD, db_password="secret")
        assert s.db_password == "secret"
        assert s.db_auth_mode == DbAuthMode.PASSWORD

    def test_connection_string_mode_valid(self):
        s = DatabaseSettings(
            db_auth_mode=DbAuthMode.CONNECTION_STRING,
            db_url="postgresql+asyncpg://user:pass@localhost/db",
        )
        assert s.db_url == "postgresql+asyncpg://user:pass@localhost/db"

    def test_default_driver_is_async(self):
        s = DatabaseSettings(db_auth_mode=DbAuthMode.PASSWORD, db_password="x")
        assert s.db_driver == DbDriver.ASYNC


class TestSettings:
    def test_populates_all_fields_from_env(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "test-key")
        monkeypatch.setenv("APP_NAME", "my-scheduler")
        monkeypatch.setenv("ENV", "production")
        monkeypatch.setenv("PORT", "8080")
        monkeypatch.setenv("DB_PASSWORD", "dbpass")

        s = Settings()

        assert s.dial_url == "https://dial.example.com"
        assert s.dial_api_key.get_secret_value() == "test-key"
        assert s.app_name == "my-scheduler"
        assert s.env == "production"
        assert s.port == 8080


@pytest.fixture(autouse=True)
def clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class TestGetSettings:
    def test_returns_same_cached_instance(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")

        s1 = get_settings()
        s2 = get_settings()

        assert s1 is s2


class TestUserIdPathList:
    def test_default_user_id_path_list(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")

        s = Settings()

        assert s.user_id_path_list == ["userId", "project"]

    def test_user_id_path_list_override(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")
        monkeypatch.setenv("USER_ID_PATH_LIST", '["project", "sub"]')

        s = Settings()

        assert s.user_id_path_list == ["project", "sub"]


class TestSchedulerAppId:
    def test_default_scheduler_app_id(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")

        s = Settings()

        assert s.scheduler_app_id == "public/dial_scheduler__1.0.0"

    def test_scheduler_app_id_override(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")
        monkeypatch.setenv("SCHEDULER_APP_ID", "custom_app")

        s = Settings()

        assert s.scheduler_app_id == "custom_app"


class TestWorkerSettings:
    def test_noop_interval_seconds_default(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")

        s = Settings()

        assert s.noop_interval_seconds == 60

    def test_noop_interval_seconds_override(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")
        monkeypatch.setenv("NOOP_INTERVAL_SECONDS", "120")

        s = Settings()

        assert s.noop_interval_seconds == 120

    def test_worker_health_settings_defaults(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")

        s = Settings()

        assert s.worker_health_dir == "/tmp"
        assert s.worker_liveness_staleness_seconds == 180.0
        assert s.worker_readiness_check_interval_seconds == 15.0

    def test_worker_health_settings_override(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")
        monkeypatch.setenv("WORKER_HEALTH_DIR", "/var/run/worker-health")
        monkeypatch.setenv("WORKER_LIVENESS_STALENESS_SECONDS", "90")
        monkeypatch.setenv("WORKER_READINESS_CHECK_INTERVAL_SECONDS", "5")

        s = Settings()

        assert s.worker_health_dir == "/var/run/worker-health"
        assert s.worker_liveness_staleness_seconds == 90.0
        assert s.worker_readiness_check_interval_seconds == 5.0


class TestApiHttpSettings:
    def test_defaults(self):
        s = ApiHttpSettings()

        assert s.connect_timeout_seconds == 5.0
        assert s.read_timeout_seconds == 60.0
        assert s.write_timeout_seconds == 60.0
        assert s.pool_timeout_seconds == 5.0
        assert s.max_connections == 200
        assert s.max_keepalive_connections == 20

    def test_split_timeout_defaults(self):
        s = ApiHttpSettings()

        assert s.max_duration_seconds == 600.0
        assert s.streaming_max_duration_seconds == 3600.0
        assert s.idle_timeout_seconds == 60.0

    def test_override_via_env(self, monkeypatch):
        monkeypatch.setenv("API_HTTP_CONNECT_TIMEOUT_SECONDS", "10.0")

        s = ApiHttpSettings()

        assert s.connect_timeout_seconds == 10.0

    def test_split_timeouts_override_via_env(self, monkeypatch):
        monkeypatch.setenv("API_HTTP_MAX_DURATION_SECONDS", "25.0")
        monkeypatch.setenv("API_HTTP_STREAMING_MAX_DURATION_SECONDS", "900.0")
        monkeypatch.setenv("API_HTTP_IDLE_TIMEOUT_SECONDS", "15.0")

        s = ApiHttpSettings()

        assert s.max_duration_seconds == 25.0
        assert s.streaming_max_duration_seconds == 900.0
        assert s.idle_timeout_seconds == 15.0


class TestWorkerHttpSettings:
    def test_defaults(self):
        s = WorkerHttpSettings()

        assert s.connect_timeout_seconds == 5.0
        assert s.read_timeout_seconds == 60.0
        assert s.write_timeout_seconds == 60.0
        assert s.pool_timeout_seconds == 5.0
        assert s.max_connections == 200
        assert s.max_keepalive_connections == 20

    def test_split_timeout_defaults(self):
        s = WorkerHttpSettings()

        assert s.max_duration_seconds == 600.0
        assert s.streaming_max_duration_seconds == 3600.0
        assert s.idle_timeout_seconds == 60.0

    def test_streaming_ceiling_exceeds_the_general_one(self):
        """The longer ceiling is earned by having an idle detector; a non-streaming target has
        no progress signal, so its only instrument must stay tighter."""
        s = WorkerHttpSettings()

        assert s.streaming_max_duration_seconds > s.max_duration_seconds

    def test_override_via_env(self, monkeypatch):
        monkeypatch.setenv("WORKER_HTTP_READ_TIMEOUT_SECONDS", "90.0")

        s = WorkerHttpSettings()

        assert s.read_timeout_seconds == 90.0

    def test_split_timeouts_override_via_env(self, monkeypatch):
        monkeypatch.setenv("WORKER_HTTP_MAX_DURATION_SECONDS", "7200.0")
        monkeypatch.setenv("WORKER_HTTP_STREAMING_MAX_DURATION_SECONDS", "10800.0")
        monkeypatch.setenv("WORKER_HTTP_IDLE_TIMEOUT_SECONDS", "120.0")

        s = WorkerHttpSettings()

        assert s.max_duration_seconds == 7200.0
        assert s.streaming_max_duration_seconds == 10800.0
        assert s.idle_timeout_seconds == 120.0

    def test_removed_timeout_seconds_env_var_is_ignored(self, monkeypatch):
        """Deployments still setting the removed variable must start and keep the run defaults."""
        monkeypatch.setenv("WORKER_HTTP_TIMEOUT_SECONDS", "45.0")

        s = WorkerHttpSettings()

        assert not hasattr(s, "timeout_seconds")
        assert s.max_duration_seconds == 600.0
        assert s.idle_timeout_seconds == 60.0


class TestAllowedTargetHosts:
    @pytest.fixture(autouse=True)
    def required_env(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")
        monkeypatch.delenv("ALLOWED_TARGET_HOSTS", raising=False)

    def test_defaults_to_empty_list(self):
        assert Settings(_env_file=None).allowed_target_hosts == []

    def test_empty_string_is_empty_list(self, monkeypatch):
        monkeypatch.setenv("ALLOWED_TARGET_HOSTS", "")

        assert Settings().allowed_target_hosts == []

    def test_comma_separated_values_are_normalised(self, monkeypatch):
        monkeypatch.setenv("ALLOWED_TARGET_HOSTS", "api.example.com, *.Trusted.org ,")

        assert Settings().allowed_target_hosts == ["api.example.com", "*.trusted.org"]

    def test_json_array_is_accepted(self, monkeypatch):
        monkeypatch.setenv("ALLOWED_TARGET_HOSTS", '["api.example.com", "*.trusted.org"]')

        assert Settings().allowed_target_hosts == ["api.example.com", "*.trusted.org"]

    def test_malformed_entry_fails_naming_it(self, monkeypatch):
        from pydantic import ValidationError

        monkeypatch.setenv("ALLOWED_TARGET_HOSTS", "api.*.com")

        with pytest.raises(ValidationError, match=r"api\.\*\.com"):
            Settings()

    def test_malformed_json_entry_fails_naming_it(self, monkeypatch):
        from pydantic import ValidationError

        monkeypatch.setenv("ALLOWED_TARGET_HOSTS", '["ok.com", "https://bad.com"]')

        with pytest.raises(ValidationError, match="https://bad.com"):
            Settings()


class TestUserPreferencesPath:
    @pytest.fixture(autouse=True)
    def required_env(self, monkeypatch):
        monkeypatch.setenv("DIAL_URL", "https://dial.example.com")
        monkeypatch.setenv("DIAL_API_KEY", "key")
        monkeypatch.setenv("DB_PASSWORD", "pass")
        monkeypatch.delenv("USER_PREFERENCES_PATH", raising=False)

    def test_defaults_to_user_config_file(self):
        from src.lib.constants import DEFAULT_USER_PREFERENCES_PATH

        assert Settings().user_preferences_path == DEFAULT_USER_PREFERENCES_PATH

    def test_custom_path_from_env_is_accepted(self, monkeypatch):
        monkeypatch.setenv("USER_PREFERENCES_PATH", "/x/{user_bucket}/y.json")

        assert Settings().user_preferences_path == "/x/{user_bucket}/y.json"

    @pytest.mark.parametrize(
        "value",
        [
            "/v1/files/static.json",
            "/v1/{user_bucket}/{other}",
            "v1/{user_bucket}/a.json",
            "/v1/{user_bucket!r}/a.json",
            "/v1/{user_bucket:>10}/a.json",
            "/v1/{}/a.json",
            "/v1/{user_bucket/a.json",
        ],
    )
    def test_invalid_path_is_rejected(self, monkeypatch, value):
        from pydantic import ValidationError

        monkeypatch.setenv("USER_PREFERENCES_PATH", value)

        with pytest.raises(ValidationError, match="USER_PREFERENCES_PATH"):
            Settings()
