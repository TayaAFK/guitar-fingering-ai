from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict


class TaskStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskStage(str, Enum):
    DOWNLOADING = "downloading"  # видео по ссылке ещё качается на сервер
    EXTRACTING_AUDIO = "extracting_audio"
    TRANSCRIBING = "transcribing"  # звук -> ноты, тип гитары и пальцы идут параллельно
    FUSING = "fusing"  # подбор струны и лада для каждой ноты


class ErrorCode(str, Enum):
    INVALID_MEDIA = "invalid_media"  # file is broken / not a video
    NO_AUDIO_TRACK = "no_audio_track"  # video has no audio
    TIMEOUT = "timeout"
    AUDIO_EXTRACTION_FAILED = "audio_extraction_failed"
    TRANSCRIPTION_FAILED = "transcription_failed"
    INTERNAL_ERROR = "internal_error"
    # Импорт по ссылке
    UNSUPPORTED_SOURCE = "unsupported_source"  # домен не из allowlist / live / плейлист
    SOURCE_UNAVAILABLE = "source_unavailable"  # видео удалено, приватное, гео-блок
    SOURCE_REQUIRES_AUTH = "source_requires_auth"  # нужны cookies
    SOURCE_TOO_LARGE = "source_too_large"
    VIDEO_TOO_LONG = "video_too_long"
    DOWNLOAD_FAILED = "download_failed"
    DOWNLOAD_TIMEOUT = "download_timeout"


CLIENT_ERROR_CODES = {
    ErrorCode.INVALID_MEDIA,
    ErrorCode.NO_AUDIO_TRACK,
    ErrorCode.UNSUPPORTED_SOURCE,
    ErrorCode.SOURCE_UNAVAILABLE,
    ErrorCode.SOURCE_REQUIRES_AUTH,
    ErrorCode.SOURCE_TOO_LARGE,
    ErrorCode.VIDEO_TOO_LONG,
}


class TaskError(BaseModel):
    code: ErrorCode
    message: str


class Task(BaseModel):
    """Immutable task snapshot. Updates produce a new object (see repository)."""

    model_config = ConfigDict(frozen=True)

    id: str
    status: TaskStatus = TaskStatus.QUEUED
    stage: TaskStage | None = None
    filename: str | None = None
    content_type: str
    source_url: str | None = None  # задан, если видео импортируется по ссылке
    head_side: str = "left"  # где гриф на видео: left | right
    size_bytes: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: TaskError | None = None
