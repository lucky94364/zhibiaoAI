from pathlib import Path
from typing import Literal
from pydantic import SecretStr, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ZB_", env_file=PROJECT_ROOT / ".env", extra="ignore")
    env: str = "development"
    api_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./var/zhb.db"
    storage_dir: Path = Path("var/storage")
    cors_origins: str = "http://localhost:5173"
    max_upload_mb: int = 50
    task_concurrency: Literal[1] = 1
    ai_provider: Literal["mock", "haier_workflow", "internal_model"] = "mock"
    ai_timeout_seconds: int = Field(default=120, ge=1, le=600)
    ai_max_retries: int = Field(default=1, ge=0, le=3)
    workflow_base_url: str = ""
    workflow_api_key: SecretStr = SecretStr("")
    model_base_url: str = ""
    model_api_key: SecretStr = SecretStr("")
    model_name: str = ""
    model_protocol: str = "openai_chat"
    model_json_mode: bool = False
    model_capability_file: Path | None = None
    wf02_reference_protocol: Literal["quote", "fragments_v1"] = "quote"
    material_coverage_retries: int = Field(default=0, ge=0, le=1)
    material_file_batches: bool = False
    wf01_reconcile_protocol: Literal["regenerate", "selection_v1"] = "regenerate"
    wf01_reference_protocol: Literal["quote", "fragments_v1"] = "quote"
    ai_format_retries: int = Field(default=1, ge=0, le=2)
    model_max_tokens: int = Field(default=1024, ge=1, le=65536)
    model_enable_thinking: bool | None = None
    model_reasoning_effort: str = ""
    wf01_model_id: str = ""
    wf02_model_id: str = ""
    wf03_model_id: str = ""
    # Opt-in strategy used by the direct tender intake. Legacy retry inputs keep
    # their original s06.1 plan/config; changing these never rewrites old jobs.
    requirement_semantic_target_chars: int = Field(default=5000, ge=1000, le=12000)
    requirement_semantic_max_chars: int = Field(default=16000, ge=1000, le=24000)
    requirement_semantic_max_blocks: int = Field(default=128, ge=16, le=256)
    requirement_semantic_prompt_chars: int = Field(default=180000, ge=20000, le=240000)
    # Independent WF01 model reads only; durable task claiming and writes stay serial.
    requirement_semantic_concurrency: int = Field(default=4, ge=1, le=16)
    requirement_semantic_split_depth: int = Field(default=2, ge=0, le=3)
    requirement_reuse_compatible: bool = False
    requirement_batch_blocks: int = Field(default=8, ge=1, le=100)
    requirement_batch_chars: int = Field(default=16000, ge=100, le=100000)
    requirement_merge_blocks: int = Field(default=16, ge=1, le=100)
    requirement_merge_chars: int = Field(default=32000, ge=100, le=100000)
    requirement_merge_candidates: int = Field(default=16, ge=2, le=100)
    ocr_provider: Literal["none", "paddleocr", "tesseract", "mineru"] = "none"
    mineru_base_url: str = ""
    mineru_api_key: SecretStr = SecretStr("")
    mineru_protocol: str = "haier_chat"
    mineru_model_id: str = ""
    mineru_timeout_seconds: int = Field(default=120, ge=1, le=600)
    mineru_max_tokens: int = Field(default=1024, ge=1, le=65536)
    tesseract_bin: str = "tesseract"
    tessdata_dir: Path = PROJECT_ROOT / "var/tools/tessdata"
    word_font_dir: Path = PROJECT_ROOT / "var/tools/fonts"
    ocr_languages: str = "chi_sim+eng"
    parse_timeout_seconds: int = 120
    render_scale: float = 2.0
    libreoffice_bin: str = ""
    # auto: supplied PDF first, else LibreOffice; provided_pdf: uploaded PDF only;
    # none: keep native Word text view-only with no page identity.
    layout_converter: Literal["auto", "libreoffice", "provided_pdf", "none"] = "auto"
    demo_actor_id: str = "demo-user"

    @field_validator("task_concurrency", mode="before")
    @classmethod
    def single_worker_config(cls, value):
        # Environment and dotenv values arrive as strings; retain Literal[1].
        return 1 if isinstance(value, str) and value.strip() == "1" else value

    @field_validator("storage_dir", "tessdata_dir", "word_font_dir")
    @classmethod
    def root_storage(cls, value: Path) -> Path:
        return (PROJECT_ROOT / value).resolve()

    @field_validator("libreoffice_bin")
    @classmethod
    def root_binary(cls, value: str) -> str:
        """Resolve relative converter paths before soffice changes its cwd.

        LibreOffice runs the conversion from a temporary directory.  A relative
        ZB_LIBREOFFICE_BIN would otherwise be looked up below that directory and
        silently degrade a Word-only parse to page-less native text.
        """
        if not value:
            return value
        path = Path(value).expanduser()
        if path.is_absolute():
            return str(path)
        candidate = (PROJECT_ROOT / path).resolve()
        # Leave a bare command name (for example "soffice") for PATH lookup.
        return str(candidate) if candidate.exists() or "/" in value else value

    @field_validator('model_capability_file')
    @classmethod
    def capability_path(cls,value):
        return (PROJECT_ROOT/value).resolve() if value is not None else None

    @field_validator("database_url")
    @classmethod
    def root_database(cls, value: str) -> str:
        from sqlalchemy.engine import make_url
        url = make_url(value)
        if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
            return "sqlite:///" + str((PROJECT_ROOT / url.database).resolve())
        return url.render_as_string(hide_password=False)

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
