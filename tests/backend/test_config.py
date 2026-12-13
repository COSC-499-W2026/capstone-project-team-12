import pytest
from pydantic import ValidationError

from app.config import PHOTO_READ_SECONDS, Settings, get_settings


def test_defaults_point_to_local_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = Settings(_env_file=None)
    assert settings.database_url == "postgresql+psycopg://hunt:hunt@localhost:5432/hunt"
    assert settings.smtp_port == 1025


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/test")
    monkeypatch.setenv("SMTP_PORT", "2525")
    settings = Settings(_env_file=None)
    assert settings.database_url == "postgresql+psycopg://u:p@db:5432/test"
    assert settings.smtp_port == 2525


def test_invalid_port_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMTP_PORT", "not-a-number")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_gps_radius_accepts_a_positive_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GPS_RADIUS_METERS", "45")
    assert Settings(_env_file=None).gps_radius_meters == 45


@pytest.mark.parametrize("radius", ["0", "-30"])
def test_gps_radius_must_be_positive(monkeypatch: pytest.MonkeyPatch, radius: str) -> None:
    monkeypatch.setenv("GPS_RADIUS_METERS", radius)
    with pytest.raises(ValidationError, match="gps_radius_meters"):
        Settings(_env_file=None)


def test_upload_limits_default_to_5_mb_and_60_seconds() -> None:
    settings = Settings(_env_file=None)
    assert (settings.max_media_file_mb, settings.max_audio_seconds) == (5, 60)


def test_request_body_limits_default_to_500_mb_for_zips_and_1_mb_otherwise() -> None:
    settings = Settings(_env_file=None)
    assert (settings.max_import_zip_mb, settings.max_request_body_mb) == (500, 1)


def test_upload_limits_can_be_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_MEDIA_FILE_MB", "8")
    monkeypatch.setenv("MAX_AUDIO_SECONDS", "90")
    settings = Settings(_env_file=None)
    assert (settings.max_media_file_mb, settings.max_audio_seconds) == (8, 90)


def test_import_limits_default_to_1000_rows_and_512_kb(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)
    assert (settings.max_import_rows, settings.max_import_file_kb) == (1000, 512)
    monkeypatch.setenv("MAX_IMPORT_ROWS", "50")
    monkeypatch.setenv("MAX_IMPORT_FILE_KB", "64")
    settings = Settings(_env_file=None)
    assert (settings.max_import_rows, settings.max_import_file_kb) == (50, 64)


def test_import_file_limit_defaults_to_100(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).max_import_files == 100
    monkeypatch.setenv("MAX_IMPORT_FILES", "50")
    assert Settings(_env_file=None).max_import_files == 50


def test_photo_pixel_limit_defaults_to_25_megapixels(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).max_photo_megapixels == 25
    monkeypatch.setenv("MAX_PHOTO_MEGAPIXELS", "12")
    assert Settings(_env_file=None).max_photo_megapixels == 12


def test_expire_sessions_batch_cap_defaults_to_20(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).expire_sessions_max_batches == 20
    monkeypatch.setenv("EXPIRE_SESSIONS_MAX_BATCHES", "5")
    assert Settings(_env_file=None).expire_sessions_max_batches == 5


def test_photo_processing_timeout_defaults_to_120_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).photo_processing_timeout_seconds == 120
    monkeypatch.setenv("PHOTO_PROCESSING_TIMEOUT_SECONDS", "300")
    assert Settings(_env_file=None).photo_processing_timeout_seconds == 300


# with no more than the seconds a photo is read in, every upload would be OCR_BUSY
@pytest.mark.parametrize(("seconds", "allowed"), [(PHOTO_READ_SECONDS, False), (7, True)])
def test_photo_processing_timeout_leaves_time_to_read_a_photo(
    monkeypatch: pytest.MonkeyPatch, seconds: int, allowed: bool
) -> None:
    monkeypatch.setenv("PHOTO_PROCESSING_TIMEOUT_SECONDS", str(seconds))
    if allowed:
        assert Settings(_env_file=None).photo_processing_timeout_seconds == seconds
    else:
        with pytest.raises(ValidationError, match="photo_processing_timeout_seconds"):
            Settings(_env_file=None)


def test_photo_retention_defaults_to_90_days(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).photo_retention_days == 90
    monkeypatch.setenv("PHOTO_RETENTION_DAYS", "30")
    assert Settings(_env_file=None).photo_retention_days == 30


@pytest.mark.parametrize(
    "variable",
    [
        "MAX_MEDIA_FILE_MB",
        "MAX_AUDIO_SECONDS",
        "MAX_IMPORT_ROWS",
        "MAX_IMPORT_FILE_KB",
        "MAX_IMPORT_FILES",
        "MAX_PHOTO_MEGAPIXELS",
        "EXPIRE_SESSIONS_MAX_BATCHES",
        "MAX_IMPORT_ZIP_MB",
        "MAX_REQUEST_BODY_MB",
        "PHOTO_PROCESSING_TIMEOUT_SECONDS",
        "PHOTO_RETENTION_DAYS",
    ],
)
def test_positive_limits_must_be_positive(monkeypatch: pytest.MonkeyPatch, variable: str) -> None:
    monkeypatch.setenv(variable, "0")
    with pytest.raises(ValidationError, match=variable.lower()):
        Settings(_env_file=None)


# a typo, and a directory name (ZoneInfo raises OSError for it)
@pytest.mark.parametrize("name", ["America/Vancover", "America"])
def test_app_timezone_must_exist(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("APP_TIMEZONE", name)
    with pytest.raises(ValidationError, match="app_timezone"):
        Settings(_env_file=None)


@pytest.mark.parametrize(("reset", "interval"), [("20", "25"), ("25", "25")])
def test_trend_reset_must_exceed_the_interval(
    monkeypatch: pytest.MonkeyPatch, reset: str, interval: str
) -> None:
    monkeypatch.setenv("GPS_TREND_RESET_SECONDS", reset)
    monkeypatch.setenv("GPS_TREND_INTERVAL_SECONDS", interval)
    with pytest.raises(ValidationError, match="gps_trend_reset_seconds"):
        Settings(_env_file=None)


def test_ocr_confidences_default_to_the_spec_values(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)
    assert (settings.ocr_match_confidence, settings.ocr_unclear_confidence) == (0.60, 0.45)
    monkeypatch.setenv("OCR_MATCH_CONFIDENCE", "0.7")
    monkeypatch.setenv("OCR_UNCLEAR_CONFIDENCE", "0.7")  # equal is allowed: no UNCLEAR band
    settings = Settings(_env_file=None)
    assert (settings.ocr_match_confidence, settings.ocr_unclear_confidence) == (0.7, 0.7)


@pytest.mark.parametrize("name", ["OCR_MATCH_CONFIDENCE", "OCR_UNCLEAR_CONFIDENCE"])
@pytest.mark.parametrize("value", ["-0.1", "1.1"])
def test_ocr_confidences_must_be_between_0_and_1(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_ocr_unclear_confidence_must_not_exceed_the_match_confidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OCR_UNCLEAR_CONFIDENCE", "0.65")
    with pytest.raises(ValidationError, match="ocr_unclear_confidence"):
        Settings(_env_file=None)


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


@pytest.mark.parametrize(
    ("variable", "value", "message"),
    [
        ("APP_BASE_URL", "http://localhost:5173", "APP_BASE_URL and MAIL_FROM"),
        ("APP_BASE_URL", "http://127.0.0.1:5173", "APP_BASE_URL and MAIL_FROM"),
        ("SMTP_USERNAME", "apikey", "SMTP_STARTTLS"),  # the password would be sent in the clear
        ("MAIL_FROM", "no-reply", "MAIL_FROM needs an address"),
    ],
)
def test_unsafe_email_settings(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str, message: str
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_BASE_URL", "https://lingohunt.example.ca")
    monkeypatch.setenv("MAIL_FROM", "LingoHunt <no-reply@lingohunt.example.ca>")
    monkeypatch.setenv("ACCESS_TOKEN_SECRET_KEY", "a-valid-secret-key-123")
    assert Settings(_env_file=None).app_env == "production"  # fine until one value is unsafe
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError, match=message):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("app_env", "cookie_secure", "expected"),
    [
        ("development", None, False),
        ("production", None, True),
        ("production", "false", False),  # staging or test server on plain http
        ("development", "true", True),
    ],
)
def test_refresh_cookie_secure(
    monkeypatch: pytest.MonkeyPatch, app_env: str, cookie_secure: str | None, expected: bool
) -> None:
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("ACCESS_TOKEN_SECRET_KEY", "a-valid-secret-key-123")
    monkeypatch.setenv("APP_BASE_URL", "https://lingohunt.example.ca")
    monkeypatch.setenv("MAIL_FROM", "LingoHunt <no-reply@lingohunt.example.ca>")
    if cookie_secure is None:
        monkeypatch.delenv("COOKIE_SECURE", raising=False)
    else:
        monkeypatch.setenv("COOKIE_SECURE", cookie_secure)
    assert Settings(_env_file=None).refresh_cookie_secure is expected


@pytest.mark.parametrize(
    ("variable", "value", "message"),
    [
        (
            "ACCESS_TOKEN_SECRET_KEY",
            "change-me",
            "ACCESS_TOKEN_SECRET_KEY must be changed from default value",
        ),
        ("ACCESS_TOKEN_SECRET_KEY", "", "ACCESS_TOKEN_SECRET_KEY not set"),
        (
            "ACCESS_TOKEN_SECRET_KEY",
            "abcd",
            "ACCESS_TOKEN_SECRET_KEY must be at least 16 characters.",
        ),
    ],
)
def test_unsafe_token_settings(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str, message: str
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ACCESS_TOKEN_SECRET_KEY", "a-valid-secret-key-123")
    monkeypatch.setenv("APP_BASE_URL", "https://lingohunt.example.ca")
    monkeypatch.setenv("MAIL_FROM", "LingoHunt <no-reply@lingohunt.example.ca>")
    assert Settings(_env_file=None).app_env == "production"  # fine until one value is unsafe
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError, match=message):
        Settings(_env_file=None)


def test_rate_limits_default_to_the_spec_values() -> None:
    settings = Settings(_env_file=None)
    assert settings.global_rate_limit == 120
    assert settings.login_attempts_per_email == 5
    assert settings.login_attempts_per_ip == 100
    assert settings.register_attempts_per_ip == 100
    assert settings.photo_uploads_per_user == 10


@pytest.mark.parametrize(
    "name",
    [
        "GLOBAL_RATE_LIMIT",
        "LOGIN_ATTEMPTS_PER_EMAIL",
        "LOGIN_ATTEMPTS_PER_IP",
        "REGISTER_ATTEMPTS_PER_IP",
    ],
)
@pytest.mark.parametrize("value", ["0", "-5"])
def test_rate_limits_must_be_positive(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)
