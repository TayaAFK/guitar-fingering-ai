from datetime import datetime, timezone
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    upload_bytes_limit: int = 500 * 1024 * 1024
    work_dir: Path | None = None
    workers: int = 2
    queue_max_size: int = 100
    result_ttl: float = 3600.0
    cleanup_interval: float = 60.0
    ffmpeg_timeout: float = 900.0
    video_duration_limit: float = 600.0

    url_import_enabled: bool = True
    source_allowlist: str = "youtube.com,youtu.be,rutube.ru,vk.com,vkvideo.ru"
    download_max_height: int = 720
    download_timeout: float = 1200.0
    download_probe_timeout: float = 60.0
    download_proxy: str = ""
    youtube_cookies_file: Path | None = None

    cors_origin_regex: str = r"https?://(localhost|127\.0\.0\.1)(:\d+)?"

    classifier_enabled: bool = True
    classifier_model: str = "openai/clip-vit-large-patch14"
    classifier_frames: int = 12
    classifier_timeout: float = 900.0

    vision_enabled: bool = True
    vision_dir: Path = REPO_ROOT / "vision"
    vision_fps_step: int = 2
    vision_timeout: float = 1800.0

    bp_onset_threshold: float = 0.6
    bp_frame_threshold: float = 0.35
    bp_min_note_ms: float = 120.0
    bp_min_freq: float = 38.0
    bp_max_freq: float = 1400.0

    note_filter_enabled: bool = True
    note_filter_max_finger_dist: float = 2.0
    note_filter_min_conf: float = 0.2
    note_filter_unseen_min_conf: float = 0.6
    note_filter_min_coverage: float = 0.3

    pitch_offset: str = "auto"
    midi_written_pitch: bool = True


def now() -> datetime:
    return datetime.now(timezone.utc)
