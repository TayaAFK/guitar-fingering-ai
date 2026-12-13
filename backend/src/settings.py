from datetime import datetime, timezone
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    upload_bytes_limit: int = 500 * 1024 * 1024  # 0 = unlimited; совпадает с лимитом фронтенда
    work_dir: Path | None = None  # None = private temp dir, removed on shutdown
    workers: int = 2  # concurrently processed tasks
    queue_max_size: int = 100  # tasks waiting in the queue
    result_ttl: float = 3600.0  # how long finished tasks are kept
    cleanup_interval: float = 60.0  # seconds
    ffmpeg_timeout: float = 900.0  # seconds
    video_duration_limit: float = 600.0  # seconds

    # Импорт видео по ссылке (YouTube, RuTube, VK). Скачивание идёт через yt-dlp.
    url_import_enabled: bool = True
    source_allowlist: str = "youtube.com,youtu.be,rutube.ru,vk.com,vkvideo.ru"
    download_max_height: int = 720
    download_timeout: float = 1200.0  # скачивание целиком
    download_probe_timeout: float = 60.0  # только метаданные
    download_proxy: str = ""  # пусто = системный VPN/прокси
    youtube_cookies_file: Path | None = None  # файл Netscape cookies.txt, если нужен

    # CORS: страница и API обычно на одном адресе, но для dev-сервера Vite (5173) разрешаем localhost
    cors_origin_regex: str = r"https?://(localhost|127\.0\.0\.1)(:\d+)?"

    # Тип гитары (CLIP). Первый запуск скачает веса с Hugging Face (~1.7 ГБ для large)
    classifier_enabled: bool = True
    classifier_model: str = "openai/clip-vit-large-patch14"
    classifier_frames: int = 12
    classifier_timeout: float = 900.0

    # Рука и гриф (MediaPipe + YOLO). Нужны vision/data/hand_landmarker.task и vision/models/neck.pt
    vision_enabled: bool = True
    vision_dir: Path = REPO_ROOT / "vision"
    vision_fps_step: int = 2
    vision_timeout: float = 1800.0

    # Basic Pitch: пороги строже, чем по умолчанию (меньше лишних нот)
    bp_onset_threshold: float = 0.6
    bp_frame_threshold: float = 0.35
    bp_min_note_ms: float = 120.0
    bp_min_freq: float = 38.0
    bp_max_freq: float = 1400.0

    # Фильтр нот по видео: оставляем только то, что играет гитарист в кадре
    note_filter_enabled: bool = True
    note_filter_max_finger_dist: float = 2.0  # в ладах; больше - мягче
    note_filter_min_conf: float = 0.2
    note_filter_unseen_min_conf: float = 0.6
    note_filter_min_coverage: float = 0.3

    # Сдвиг высоты звука относительно пальцев (каподастр, строй). "auto" - определить по видео,
    # число - задать вручную (например 3 = звук на 3 полутона выше), 0 - не учитывать.
    pitch_offset: str = "auto"
    # True: в .mid пишется «нотная» высота (как играют пальцы, без каподастра), False: реальный звук
    midi_written_pitch: bool = True


def now() -> datetime:
    return datetime.now(timezone.utc)
