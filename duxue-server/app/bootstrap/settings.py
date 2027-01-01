from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from dotenv import load_dotenv

# Load server-root env file before reading os.environ. Existing process env wins
# (override=False), so tests and Docker-injected vars are not clobbered.
# Prefer ENV_FILE=.env.prod.cn (or .env.prod.us) when you intentionally want another file.
_SERVER_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = Path(os.getenv("ENV_FILE", ".env"))
if not _ENV_FILE.is_absolute():
    _ENV_FILE = _SERVER_ROOT / _ENV_FILE
if _ENV_FILE.is_file():
    load_dotenv(_ENV_FILE, override=False)


class ConfigurationError(RuntimeError):
    """Raised before startup when required runtime configuration is absent."""


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigurationError(f"Missing required environment variable: {name}")
    return value


def _integer(name: str, default: str) -> int:
    value = os.getenv(name, default)
    try:
        return int(value)
    except ValueError as error:
        raise ConfigurationError(f"Environment variable {name} must be an integer") from error


@dataclass(frozen=True)
class Settings:
    tutoring_assessment_mode: str = os.getenv("TUTORING_ASSESSMENT_MODE", "off").lower()
    database_url: str = _required("DATABASE_URL").replace("postgresql+asyncpg://", "postgresql+psycopg://")
    db_pool_size: int = _integer("DB_POOL_SIZE", "20")
    db_max_overflow: int = _integer("DB_MAX_OVERFLOW", "20")
    secret_key: str = os.getenv("JWT_SECRET_KEY", "").strip() or os.getenv("SECRET_KEY", "").strip()
    access_token_minutes: int = _integer("ACCESS_TOKEN_MINUTES", "15")
    refresh_token_days: int = _integer("REFRESH_TOKEN_DAYS", "30")
    gateway_credentials: str = os.getenv("GATEWAY_CREDENTIALS_JSON", "[]")
    frame_retention_days: int = _integer("FRAME_RETENTION_DAYS", "90")
    capture_interval_seconds: int = _integer("CAPTURE_INTERVAL_SECONDS", "15")
    heartbeat_timeout_seconds: int = _integer("HEARTBEAT_TIMEOUT_SECONDS", "180")
    app_env: str = os.getenv("APP_ENV", "development").lower()
    deploy_region: str = os.getenv("DEPLOY_REGION", "cn").strip().lower() or "cn"
    cors_allow_origins: tuple[str, ...] = tuple(
        value.strip() for value in os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:4173,http://127.0.0.1:4173").split(",") if value.strip()
    )
    auto_create_schema: bool = os.getenv("AUTO_CREATE_SCHEMA", "").lower() in {"1", "true", "yes"}
    upload_dir: Path = Path(os.getenv("LOCAL_UPLOAD_DIR", "./data/uploads"))
    storage_backend: str = os.getenv("STORAGE_BACKEND", "local")
    public_base_url: str = os.getenv("APP_BASE_URL") or os.getenv("PUBLIC_BASE_URL", "http://localhost:8000")
    oss_endpoint: str = os.getenv("OSS_ENDPOINT_PUBLIC") or os.getenv("OSS_ENDPOINT", "")
    oss_endpoint_internal: str = os.getenv("OSS_ENDPOINT_INTERNAL") or os.getenv("OSS_ENDPOINT_PUBLIC") or os.getenv("OSS_ENDPOINT", "")
    oss_camera_endpoint: str = os.getenv("OSS_CAMERA_ENDPOINT_PUBLIC") or os.getenv("OSS_ENDPOINT_PUBLIC") or os.getenv("OSS_ENDPOINT", "")
    oss_camera_endpoint_internal: str = os.getenv("OSS_CAMERA_ENDPOINT_INTERNAL") or os.getenv("OSS_CAMERA_ENDPOINT_PUBLIC") or os.getenv("OSS_ENDPOINT_INTERNAL") or os.getenv("OSS_ENDPOINT_PUBLIC") or os.getenv("OSS_ENDPOINT", "")
    oss_presign_expire_seconds: int = _integer("OSS_PRESIGN_EXPIRE_SECONDS", "300")
    oss_bucket: str = os.getenv("OSS_BUCKET_NAME") or os.getenv("OSS_BUCKET", "")
    oss_camera_bucket: str = os.getenv("OSS_BUCKET_CAMERA", "")
    oss_access_key_id: str = os.getenv("OSS_ACCESS_KEY_ID", "")
    oss_access_key_secret: str = os.getenv("OSS_ACCESS_KEY_SECRET", "")
    s3_region: str = os.getenv("S3_REGION") or os.getenv("AWS_REGION", "")
    s3_bucket: str = os.getenv("S3_BUCKET_NAME") or os.getenv("S3_BUCKET", "")
    s3_camera_bucket: str = os.getenv("S3_BUCKET_CAMERA", "")
    s3_endpoint_url: str = os.getenv("S3_ENDPOINT_URL", "").strip()
    s3_access_key_id: str = os.getenv("S3_ACCESS_KEY_ID", "").strip()
    s3_secret_access_key: str = os.getenv("S3_SECRET_ACCESS_KEY", "").strip()
    s3_presign_expire_seconds: int = _integer("S3_PRESIGN_EXPIRE_SECONDS", os.getenv("OSS_PRESIGN_EXPIRE_SECONDS", "300"))
    dashscope_api_key: str = os.getenv("VLM_API_KEY") or os.getenv("DASHSCOPE_API_KEY", "")
    dashscope_base_url: str = os.getenv("VLM_BATCH_BASE_URL") or os.getenv("VLM_API_BASE_URL") or os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    ai_openai_providers: str = os.getenv("AI_OPENAI_PROVIDERS", "").strip()
    bedrock_enabled: bool = os.getenv("BEDROCK_ENABLED", "").strip().lower() in {"1", "true", "yes"}
    bedrock_region: str = os.getenv("BEDROCK_REGION") or os.getenv("AWS_REGION", "")
    bedrock_aws_access_key_id: str = os.getenv("BEDROCK_AWS_ACCESS_KEY_ID", "").strip()
    bedrock_aws_secret_access_key: str = os.getenv("BEDROCK_AWS_SECRET_ACCESS_KEY", "").strip()
    bedrock_endpoint_url: str = os.getenv("BEDROCK_ENDPOINT_URL", "").strip()
    default_ai_provider: str = os.getenv("AI_DEFAULT_PROVIDER", "").strip().lower()
    vlm_model: str = os.getenv("VLM_MODEL_NAME") or os.getenv("VLM_MODEL", "qwen3-vl-flash-2026-01-22")
    # Deprecated: non-empty overrides are rejected; Agent settings come from Admin.
    ai_model_overrides: str = os.getenv("AI_MODEL_OVERRIDES", "").strip()
    iqs_api_key: str = os.getenv("IQS_API_KEY", "").strip()
    search_budget_ms: int = _integer("TUTOR_SEARCH_BUDGET_MS", "4000")
    agent_model_timeout_seconds: int = _integer("AGENT_MODEL_TIMEOUT_SECONDS", "20")
    agent_model_enabled: bool = os.getenv("AGENT_MODEL_ENABLED", "").lower() in {"1", "true", "yes"}
    batch_completion_window: str = os.getenv("VLM_BATCH_COMPLETION_WINDOW", "24h")
    observation_live_invitations_enabled: bool = os.getenv("OBSERVATION_LIVE_INVITATIONS_ENABLED", "false").lower() in {"true", "1"}
    batch_submit_hour: int = int(os.getenv("VLM_BATCH_SUBMIT_HOUR", "22"))
    batch_fallback_after_hours: int = int(os.getenv("VLM_BATCH_FALLBACK_AFTER_HOURS", "20"))
    # Real-time ASR is optional at startup so existing non-voice deployments
    # remain available until the provider workspace has been configured.
    asr_api_key: str = os.getenv("ASR_API_KEY") or os.getenv("VLM_API_KEY") or os.getenv("DASHSCOPE_API_KEY", "")
    asr_model: str = os.getenv("ASR_MODEL", "qwen-audio-3.1-asr-flash-message")
    speech_task_url: str = os.getenv("SPEECH_TASK_URL", "")
    tutor_tts_model: str = os.getenv("TUTOR_TTS_MODEL", "qwen-audio-3.1-tts-flash")
    tutor_tts_voice: str = os.getenv("TUTOR_TTS_VOICE", "longanhuan_v3.1")
    asr_workspace_id: str = os.getenv("ASR_WORKSPACE_ID", "")
    asr_websocket_url: str = os.getenv("ASR_WEBSOCKET_URL", "")
    asr_max_record_seconds: int = _integer("ASR_MAX_RECORD_SECONDS", "60")
    asr_vocabulary_id: str = os.getenv("ASR_VOCABULARY_ID", "").strip()
    asr_context_correction_enabled: bool = (
        os.getenv("ASR_CONTEXT_CORRECTION_ENABLED", "true").lower() in {"1", "true", "yes"}
    )
    asr_correction_model: str = os.getenv("ASR_CORRECTION_MODEL", "").strip()
    asr_correction_timeout_seconds: float = float(
        os.getenv("ASR_CORRECTION_TIMEOUT_SECONDS", "2.5")
    )
    # 标准语音合成。Appkey 与 OSS AccessKey 必须属于同一个阿里云账号。
    # 未配置时发音教学卡仍可返回，点读映射为 tts_error。
    tts_appkey: str = os.getenv("TTS_APPKEY", "").strip()
    tts_gateway_url: str = os.getenv(
        "TTS_GATEWAY_URL", "https://nls-gateway-cn-shenzhen.aliyuncs.com/stream/v1/tts",
    ).strip()
    tts_token_url: str = os.getenv(
        "TTS_TOKEN_URL", "https://nls-meta.cn-shanghai.aliyuncs.com/",
    ).strip()

    redis_url: str = os.getenv("REDIS_URL") or ""
    redis_host: str = os.getenv("REDIS_HOST", "").strip()
    redis_port: int = _integer("REDIS_PORT", "6379")
    redis_username: str = os.getenv("REDIS_USERNAME", "")
    redis_password: str = os.getenv("REDIS_PASSWORD", "")
    redis_db: int = _integer("REDIS_DB", "0")
    redis_scheme: str = os.getenv("REDIS_SCHEME", "redis")
    mail_host: str = os.getenv("MAIL_HOST", "").strip()
    mail_port: int = _integer("MAIL_PORT", "0")
    mail_secure: bool = os.getenv("MAIL_SECURE", "true").strip().lower() in {"1", "true", "yes", "ssl", "tls"}
    mail_user: str = os.getenv("MAIL_USER", "").strip()
    mail_password: str = os.getenv("MAIL_PASSWORD", "")
    mail_from: str = os.getenv("MAIL_FROM", "").strip()

    def __post_init__(self) -> None:
        missing: list[str] = []
        if not self.secret_key:
            missing.append("JWT_SECRET_KEY (or SECRET_KEY)")
        if not self.redis_url and not self.redis_host:
            missing.append("REDIS_URL (or REDIS_HOST)")
        has_bedrock = bool(self.bedrock_enabled or self.bedrock_region)
        if not self.dashscope_api_key and not has_bedrock:
            missing.append("VLM_API_KEY (or DASHSCOPE_API_KEY / BEDROCK_REGION)")
        if self.storage_backend not in {"local", "oss", "s3"}:
            raise ConfigurationError("STORAGE_BACKEND must be 'local', 'oss', or 's3'")
        if self.storage_backend == "oss":
            if not self.oss_endpoint:
                missing.append("OSS_ENDPOINT_PUBLIC (or OSS_ENDPOINT)")
            if not self.oss_bucket:
                missing.append("OSS_BUCKET_NAME (or OSS_BUCKET)")
            if not self.oss_camera_bucket:
                missing.append("OSS_BUCKET_CAMERA")
            if not self.oss_access_key_id:
                missing.append("OSS_ACCESS_KEY_ID")
            if not self.oss_access_key_secret:
                missing.append("OSS_ACCESS_KEY_SECRET")
        elif self.storage_backend == "s3":
            if not self.s3_region:
                missing.append("S3_REGION (or AWS_REGION)")
            if not self.s3_bucket:
                missing.append("S3_BUCKET_NAME (or S3_BUCKET)")
            if not self.s3_camera_bucket:
                missing.append("S3_BUCKET_CAMERA")
        if missing:
            raise ConfigurationError(
                "Missing required runtime configuration: " + ", ".join(missing),
            )
        if self.tutoring_assessment_mode not in {"off", "shadow", "active"}:
            raise ConfigurationError(
                "TUTORING_ASSESSMENT_MODE must be one of off, shadow, active"
            )
        if (
            not self.auto_create_schema
            and self.app_env != "production"
            and self.database_url.startswith("sqlite")
        ):
            object.__setattr__(self, "auto_create_schema", True)
        if not self.redis_url:
            if self.redis_username:
                credentials = f"{quote(self.redis_username, safe='')}:{quote(self.redis_password, safe='')}@"
            elif self.redis_password:
                credentials = f":{quote(self.redis_password, safe='')}@"
            else:
                credentials = ""
            object.__setattr__(self, "redis_url", f"{self.redis_scheme}://{credentials}{self.redis_host}:{self.redis_port}/{self.redis_db}")

        redis = urlsplit(self.redis_url)
        postgres = urlsplit(self.database_url)
        database = unquote(postgres.path.lstrip("/"))
        if not self.app_env.isascii() or not self.app_env.isalnum() or self.app_env == "prod":
            raise ConfigurationError("Invalid APP_ENV for Redis namespace; use production for prod")
        username = unquote(redis.username or "")
        if (database == "duxue-prod" or username == "duxue_prod") and not (
            self.app_env == "production"
            and database == "duxue-prod"
            and "dbname" not in parse_qs(postgres.query)
            and redis.scheme in {"redis", "rediss"}
            and username == "duxue_prod"
            and redis.password
            and redis.path == "/0"
            and not redis.query
        ):
            raise ConfigurationError("Production requires duxue-prod and authenticated duxue_prod on Redis /0")
        shared_debug = database == "duxue-test" or username == "duxue_test"
        if shared_debug and not (
            self.app_env == "test"
            and postgres.scheme.startswith("postgresql")
            and database == "duxue-test"
            and "dbname" not in parse_qs(postgres.query)
            and redis.scheme in {"redis", "rediss"}
            and username == "duxue_test"
            and redis.password
            and redis.path == "/1"
            and not redis.query
        ):
            raise ConfigurationError("Shared debug Redis requires APP_ENV=test, duxue-test PostgreSQL and duxue_test on Redis /1")
        if any(
            os.getenv(key) not in {None, "", self.redis_url}
            for key in ("CELERY_BROKER_URL", "CELERY_RESULT_BACKEND", "CELERY_BROKER_READ_URL", "CELERY_BROKER_WRITE_URL")
        ):
            raise ConfigurationError("Celery endpoints must match the validated Redis URL")

    @property
    def redis_key_prefix(self) -> str:
        environment = "prod" if self.app_env == "production" else self.app_env
        return f"duxue:{environment}:"


settings = Settings()
if (
    _ENV_FILE.name == ".env"
    and _ENV_FILE.is_file()
    and settings.app_env == "production"
    and urlsplit(settings.database_url).path == "/duxue-prod"
):
    raise ConfigurationError("Refusing production connections from local .env; select .env.prod.cn or .env.prod.us explicitly")
