import asyncio
import logging
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src.api.routes import router
from src.instrument import classifier
from src.media import vision_runner
from src.media.downloader import YtDlpDownloader, parse_allowed_hosts
from src.media.modules import SideModule
from src.media.pool import ProcessRunner
from src.media.transcriber import BasicPitchTranscriber
from src.queues.in_memory import InMemoryTaskQueue
from src.repositories.in_memory import InMemoryTaskRepository
from src.services.cleaner import ExpiredTaskCleaner
from src.services.processor import MidiTaskProcessor
from src.services.task_service import TaskService
from src.services.worker import Worker
from src.settings import REPO_ROOT, Settings
from src.storage.files import TaskFiles

logger = logging.getLogger(__name__)

# Собранный фронтенд (npm run build в папке frontend). Если его нет - backend работает как чистый API.
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


def build_modules(settings: Settings) -> tuple[SideModule | None, SideModule | None]:
    instrument = vision = None
    if settings.classifier_enabled:
        instrument = SideModule(
            "instrument",
            ProcessRunner(1),
            classifier.classify_video,
            lambda video, head: (str(video), settings.classifier_model, settings.classifier_frames),
            settings.classifier_timeout,
            classifier.check_available(),
        )
    if settings.vision_enabled:
        vision = SideModule(
            "vision",
            ProcessRunner(1),
            vision_runner.analyze,
            lambda video, head: (str(video), str(settings.vision_dir), head, settings.vision_fps_step),
            settings.vision_timeout,
            vision_runner.check_available(settings.vision_dir),
            vision_runner.summarize,
        )
    return instrument, vision


def build_downloader(settings: Settings) -> YtDlpDownloader | None:
    if not settings.url_import_enabled:
        return None
    return YtDlpDownloader(
        max_height=settings.download_max_height,
        proxy=settings.download_proxy or None,
        cookies_file=settings.youtube_cookies_file,
        timeout=settings.download_timeout,
        probe_timeout=settings.download_probe_timeout,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        msg = "ffmpeg/ffprobe not found in PATH"
        raise RuntimeError(msg)

    settings = Settings()
    owns_work_dir = settings.work_dir is None
    work_dir = settings.work_dir or Path(tempfile.mkdtemp(prefix="video2midi-"))
    work_dir.mkdir(parents=True, exist_ok=True)

    repository = InMemoryTaskRepository()
    queue = InMemoryTaskQueue(settings.queue_max_size)
    files = TaskFiles(work_dir)
    transcriber = BasicPitchTranscriber(
        max_workers=settings.workers,
        onset_threshold=settings.bp_onset_threshold,
        frame_threshold=settings.bp_frame_threshold,
        minimum_note_length_ms=settings.bp_min_note_ms,
        minimum_frequency=settings.bp_min_freq,
        maximum_frequency=settings.bp_max_freq,
    )
    instrument, vision = build_modules(settings)
    downloader = build_downloader(settings)

    app.state.modules = {
        "audio": {"status": "ok"},
        "instrument": _state(instrument),
        "vision": _state(vision),
        "url_import": _url_import_state(downloader, settings.url_import_enabled),
    }
    for name, state in app.state.modules.items():
        logger.info("module %-10s %s", name, state)

    processor = MidiTaskProcessor(
        repository, files, transcriber, settings.ffmpeg_timeout, instrument, vision,
        pitch_offset=settings.pitch_offset,
        midi_written_pitch=settings.midi_written_pitch,
        downloader=downloader,
        download_bytes_limit=settings.upload_bytes_limit,
        video_duration_limit=settings.video_duration_limit,
        note_filter=(
            {
                "max_finger_dist": settings.note_filter_max_finger_dist,
                "min_conf": settings.note_filter_min_conf,
                "unseen_min_conf": settings.note_filter_unseen_min_conf,
                "min_coverage": settings.note_filter_min_coverage,
            }
            if settings.note_filter_enabled
            else None
        ),
    )
    app.state.service = TaskService(
        repository,
        queue,
        files,
        settings.upload_bytes_limit,
        settings.video_duration_limit,
        allowed_hosts=parse_allowed_hosts(settings.source_allowlist),
        url_import_enabled=settings.url_import_enabled,
    )

    background = [
        asyncio.create_task(
            Worker(queue, processor, settings.workers).run(), name="worker"
        ),
        asyncio.create_task(
            ExpiredTaskCleaner(
                repository, files, settings.result_ttl, settings.cleanup_interval
            ).run(),
            name="cleaner",
        ),
    ]
    try:
        yield
    finally:
        for t in background:
            t.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        transcriber.close()
        for module in (instrument, vision):
            if module is not None:
                module.close()
        if owns_work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)


def _state(module: SideModule | None) -> dict:
    if module is None:
        return {"status": "disabled"}
    ok, reason = module.available
    return {"status": "ok"} if ok else {"status": "unavailable", "reason": reason}


def _url_import_state(downloader: YtDlpDownloader | None, enabled: bool) -> dict:
    if not enabled:
        return {"status": "disabled"}
    if downloader is None:
        return {"status": "unavailable", "reason": "downloader is not configured"}
    ok, reason = downloader.available()
    return {"status": "ok"} if ok else {"status": "unavailable", "reason": reason}


def create_app() -> FastAPI:
    app = FastAPI(title="Guitar Fingering AI", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=Settings().cors_origin_regex,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Retry-After", "Content-Disposition"],
    )
    app.include_router(router)

    # Монтируем после роутера: /upload, /status, /result, /notes, /health обрабатывает API,
    # всё остальное - страница.
    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app
