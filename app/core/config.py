import re
from typing import Optional, List

from pydantic import field_validator, model_validator, ConfigDict
from pydantic_settings import BaseSettings

# Example values from docs/samples must never reach a running server.
_PLACEHOLDER = re.compile(
    r"change.?me|example|placeholder|your|^<.*>$|^\$\{.*\}$|^(secret|password|admin|test|dev)$", re.I
)
_BCRYPT_HASH = re.compile(r"^\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}$")
MIN_ADMIN_PASSWORD_LEN = 15  # NIST SP 800-63B-4: password-only login
_DEV_ENVIRONMENTS = {"development", "dev", "local"}
_KEY_HINT = 'python -c "import secrets; print(secrets.token_urlsafe(48))"'


class Settings(BaseSettings):
    # Unset or anything other than development/dev/local is treated as production (fail-closed).
    ENVIRONMENT: str = "production"
    HF_API_TOKEN: str
    ALLOWED_ORIGINS: List[str] = ["*"]

    # Server exposure
    HOST: str = "0.0.0.0"  # run.py bind address
    # Peers whose X-Forwarded-For is trusted (uvicorn forwarded_allow_ips): comma list, "*" for any.
    FORWARDED_ALLOW_IPS: str = "127.0.0.1"
    # /docs, /redoc, /openapi.json. Unset means on only when ENVIRONMENT=development.
    API_DOCS_ENABLED: Optional[bool] = None
    # Largest request body in bytes; bigger requests get 413. Tus has its own TUS_MAX_FILE_SIZE.
    MAX_UPLOAD_SIZE: int = 10 * 1024**3
    CACHE_TIMEOUT: int = 3600
    CACHE_REFRESH_INTERVAL: int = 3600  # Background cache refresh interval (seconds)
    GROUPS: List[str] = ["region", "other", "library", "license", "language", "dataset", "pipeline_tag", "deploy"]
    LIMITED_GROUPS: List[str] = ["language", "dataset"]
    LIMIT: int = 100

    # log level setting (ex: DEBUG, INFO, WARNING, ERROR, CRITICAL)
    LOG_LEVEL: str = "INFO"

    # JWT authentication settings
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # Admin account settings
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: Optional[str] = None  # Plain text, ENVIRONMENT=development only
    ADMIN_PASSWORD_HASH: Optional[str] = ""  # bcrypt, required outside development

    # Storage settings
    STORAGE_TYPE: Optional[str] = None  # aws or ceph
    
    # AWS S3 settings
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None
    AWS_REGION: Optional[str] = "ap-northeast-2"
    
    # Ceph S3 settings
    CEPH_ACCESS_KEY_ID: Optional[str] = None
    CEPH_SECRET_ACCESS_KEY: Optional[str] = None
    CEPH_ENDPOINT_URL: Optional[str] = None

    # Redis settings for Tus server state (optional)
    REDIS_HOST: Optional[str] = None
    REDIS_PORT: Optional[int] = None
    REDIS_DB: int = 0
    REDIS_PASSWORD: Optional[str] = None  # required with REDIS_HOST unless development
    REDIS_USERNAME: Optional[str] = None  # ACL user; docker-compose sets "hub-connect"
    
    # Tus protocol settings
    TUS_UPLOAD_BUCKET: str = "tus-uploads"
    TUS_UPLOAD_DIR: str = "/tmp/tus_uploads"  # Local temp storage before S3
    TUS_MAX_FILE_SIZE: int = 10 * 1024**3  # 10GB
    TUS_CHUNK_SIZE: int = 10 * 1024**2     # 10MB
    TUS_BUFFER_SIZE: int = 100 * 1024**2   # 100MB
    TUS_EXPIRATION_SECONDS: int = 86400    # 24 hours
    TUS_BUFFER_EXPIRATION: int = 3600      # 1 hour
    
    # Tus part size configuration
    TUS_PART_SIZE_MODE: str = "AUTO"       # AUTO or MANUAL
    TUS_MANUAL_PART_SIZE: int = 100 * 1024**2  # 100MB (when MANUAL)
    
    # Tus monitoring and logging
    TUS_ENABLE_METRICS: bool = True
    TUS_LOG_LEVEL: str = "INFO"
    
    # Dataset download settings
    DATASET_DOWNLOAD_DIR: Optional[str] = None  # Custom download directory
    # Only directory the download_dir query parameter may write under; unset disables download_dir.
    DOWNLOAD_BASE_DIR: Optional[str] = None

    # Kaggle marketplace settings
    KAGGLE_API_TOKEN: Optional[str] = None
    KAGGLE_USERNAME: Optional[str] = None
    KAGGLE_KEY: Optional[str] = None
    KAGGLE_TIMEOUT: int = 30
    KAGGLE_DOWNLOAD_TIMEOUT: int = 300

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT.strip().lower() in _DEV_ENVIRONMENTS

    @property
    def api_docs_enabled(self) -> bool:
        return self.is_development if self.API_DOCS_ENABLED is None else self.API_DOCS_ENABLED

    @field_validator('SECRET_KEY')
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        # HS256 needs a key of at least 256 bits (RFC 7518 3.2).
        if len(v.encode()) < 32:
            raise ValueError(f"SECRET_KEY must be at least 32 random bytes. Generate one: {_KEY_HINT}")
        if _PLACEHOLDER.search(v) or len(set(v)) < 8:
            raise ValueError(f"SECRET_KEY looks like an example or repeated value. Generate one: {_KEY_HINT}")
        return v

    @model_validator(mode="after")
    def validate_admin_credentials(self):
        hash_value = (self.ADMIN_PASSWORD_HASH or "").strip()
        if hash_value and not _BCRYPT_HASH.match(hash_value):
            raise ValueError("ADMIN_PASSWORD_HASH must be a bcrypt hash. Generate one: python scripts/generate_password_hash.py")
        if not self.is_development:
            if not hash_value:
                raise ValueError("ADMIN_PASSWORD_HASH is required unless ENVIRONMENT=development. Generate one: python scripts/generate_password_hash.py")
            if self.ADMIN_PASSWORD:
                raise ValueError("Plain-text ADMIN_PASSWORD is only allowed with ENVIRONMENT=development. Remove it and keep ADMIN_PASSWORD_HASH")
        elif not hash_value and len(self.ADMIN_PASSWORD or "") < MIN_ADMIN_PASSWORD_LEN:
            raise ValueError(f"ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_LEN} characters (or set ADMIN_PASSWORD_HASH)")
        if self.REDIS_HOST and not self.REDIS_PASSWORD and not self.is_development:
            raise ValueError(f"REDIS_PASSWORD is required when REDIS_HOST is set. Generate one: {_KEY_HINT}")
        return self

    @field_validator('HF_API_TOKEN')
    @classmethod
    def validate_hf_token(cls, v: str) -> str:
        if not v:
            raise ValueError("HF_API_TOKEN is required")
        return v
    
    @field_validator('TUS_UPLOAD_BUCKET')
    @classmethod
    def validate_tus_bucket(cls, v: str) -> str:
        if not v:
            raise ValueError("TUS_UPLOAD_BUCKET is required")
        return v
    
    @field_validator('TUS_PART_SIZE_MODE')
    @classmethod
    def validate_tus_part_size_mode(cls, v: str) -> str:
        if v not in ["AUTO", "MANUAL"]:
            raise ValueError("TUS_PART_SIZE_MODE must be 'AUTO' or 'MANUAL'")
        return v
    
    @field_validator('TUS_MAX_FILE_SIZE')
    @classmethod
    def validate_tus_max_file_size(cls, v: int) -> int:
        if v <= 0 or v > 5 * 1024**4:  # 5TB limit
            raise ValueError("TUS_MAX_FILE_SIZE must be between 1 byte and 5TB")
        return v

    # hide_input_in_errors keeps secret values out of startup error messages.
    model_config = ConfigDict(env_file=".env", hide_input_in_errors=True)

settings = Settings()

def get_settings():
    return settings
