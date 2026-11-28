from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    firefly_url: str = ""
    firefly_token: str = ""
    firefly_dry_run: bool = False

    ollama_url: str = "http://localhost:11434"
    llm_model: str = "qwen3.8:27b-mlx"
    llm_timeout: float = 300.0
    llm_keep_alive: str = "30m"  # keep the model in memory between steps (Ollama default: 5m)
    vlm_model: str = "qwen2.5vl:7b"
    vlm_crosscheck: bool = False

    ocr_engine: str = "apple_vision"  # apple_vision | paddle
    ocr_languages: list[str] = ["de-DE", "fr-FR", "it-IT", "en-US"]
    default_currency: str = "CHF"
    pdf_dpi: int = 200
    pdf_max_pages: int = 30

    data_dir: Path = ROOT / "data"
    import_tag: str = "screenshot-import"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    def to_stored(self, path: Path) -> str:
        """Path as saved in the database: relative to data_dir, so the project folder can move."""
        return path.relative_to(self.data_dir).as_posix()

    def resolve(self, stored: str) -> Path:
        """Inverse of to_stored."""
        return self.data_dir / stored

    @property
    def db_path(self) -> Path:
        return self.data_dir / "lazy-firefly.db"

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path}"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    return s
