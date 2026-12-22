from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict


class TaskStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskStage(str, Enum):
    DOWNLOADING = "downloading"
    EXTRACTING_AUDIO = "extracting_audio"
    TRANSCRIBING = "transcribing"
    FUSING = "fusing"


class ErrorCode(str, Enum):
    INVALID_MEDIA = "invalid_media"
    NO_AUDIO_TRACK = "no_audio_track"
    TIMEOUT = "timeout"
    AUDIO_EXTRACTION_FAILED = "audio_extraction_failed"
    TRANSCRIPTION_FAILED = "transcription_failed"
    INTERNAL_ERROR = "internal_error"
    UNSUPPORTED_SOURCE = "unsupported_source"
    SOURCE_UNAVAILABLE = "source_unavailable"
    SOURCE_REQUIRES_AUTH = "source_requires_auth"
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

    model_config = ConfigDict(frozen=True)

    id: str
    status: TaskStatus = TaskStatus.QUEUED
    stage: TaskStage | None = None
    filename: str | None = None
    content_type: str
    source_url: str | None = None
    head_side: str = "left"
    size_bytes: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: TaskError | None = None
