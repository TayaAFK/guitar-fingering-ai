import asyncio
import json
import logging
from contextlib import suppress
from pathlib import Path

import pretty_midi

from src.domain.errors import ProcessingError, TaskNotFoundError
from src.domain.models import ErrorCode, Task, TaskError, TaskStage, TaskStatus
from src.fusion import estimate_pitch_offset, filter_notes, fuse, program_for
from src.media.audio import extract_audio
from src.media.downloader import VideoDownloader, safe_filename
from src.media.modules import SideModule
from src.media.transcriber import Transcriber
from src.repositories.base import TaskRepository
from src.services.duration import get_duration
from src.settings import now
from src.storage.files import TaskFiles

logger = logging.getLogger(__name__)


class MidiTaskProcessor:
    """Весь конвейер одной задачи и обновление её статуса.

    ffmpeg -> [Basic Pitch | тип гитары | vision] параллельно -> фильтр по видео -> fusion -> .mid + notes.json

    Видео главнее звука: ноты, которых нет под пальцами гитариста (фоновая музыка,
    шум), отбрасываются до fusion, и в .mid попадают только оставшиеся ноты.

    Basic Pitch обязателен. Тип гитары и vision - необязательные модули: если они
    недоступны или упали, результат всё равно выдаётся, а причина записывается в
    notes.json (поле "modules"), чтобы интерфейс и отчёт не скрывали пропуск.
    """

    def __init__(
        self,
        repository: TaskRepository,
        files: TaskFiles,
        transcriber: Transcriber,
        ffmpeg_timeout: float,
        instrument: SideModule | None = None,
        vision: SideModule | None = None,
        note_filter: dict | None = None,  # параметры filter_notes; None = фильтр выключен
        pitch_offset: str | int = "auto",  # "auto" | число полутонов | 0
        midi_written_pitch: bool = True,
        downloader: VideoDownloader | None = None,
        download_bytes_limit: int = 0,
        video_duration_limit: float = 0.0,
    ) -> None:
        self._note_filter = note_filter
        self._pitch_offset = pitch_offset
        self._midi_written_pitch = midi_written_pitch
        self._repo = repository
        self._files = files
        self._transcriber = transcriber
        self._ffmpeg_timeout = ffmpeg_timeout
        self._instrument = instrument
        self._vision = vision
        self._downloader = downloader
        self._download_bytes_limit = download_bytes_limit
        self._video_duration_limit = video_duration_limit

    async def process(self, task_id: str) -> None:
        task = await self._repo.get(task_id)
        if task is None:
            logger.warning("Task %s not found, skipping", task_id)
            return

        side: list[asyncio.Task] = []
        try:
            stage = TaskStage.DOWNLOADING if task.source_url else TaskStage.EXTRACTING_AUDIO
            await self._repo.update(
                task_id,
                status=TaskStatus.PROCESSING,
                stage=stage,
                started_at=now(),
            )
            if task.source_url:
                task = await self._download(task_id, task)
            await self._repo.update(task_id, stage=TaskStage.EXTRACTING_AUDIO)
            video = self._files.input_path(task_id)
            await extract_audio(video, self._files.audio_path(task_id), self._ffmpeg_timeout)

            await self._repo.update(task_id, stage=TaskStage.TRANSCRIBING)
            if self._instrument is not None:
                side.append(asyncio.create_task(self._instrument.run(video)))
            if self._vision is not None:
                side.append(asyncio.create_task(self._vision.run(video, task.head_side)))
            instrument_run = side[0] if self._instrument is not None else None
            vision_run = side[-1] if self._vision is not None else None

            try:
                events = await self._transcriber.transcribe(
                    self._files.audio_path(task_id), self._files.raw_midi_path(task_id)
                )
            except Exception as exc:
                logger.exception("Transcription failed for task %s", task_id)
                raise ProcessingError(
                    ErrorCode.TRANSCRIPTION_FAILED, "Failed to transcribe audio to MIDI"
                ) from exc

            instrument = await instrument_run if instrument_run else None
            vision = await vision_run if vision_run else None

            await self._repo.update(task_id, stage=TaskStage.FUSING)
            instrument_info = instrument.value if instrument and instrument.ok else None
            vision_data = vision.value if vision and vision.ok else None
            raw_notes = [
                {
                    "start": s, "end": e, "pitch": p,
                    "confidence": min(1.0, max(0.0, a)),
                    "velocity": max(1, min(127, int(round(a * 127)))),
                }
                for s, e, p, a in events
            ]
            itype = instrument_info["type"] if instrument_info else None
            offset, offset_info = await asyncio.to_thread(
                self._resolve_offset, raw_notes, itype, vision_data
            )
            logger.info("Task %s pitch offset: %+d (%s)", task_id, offset, offset_info)
            filter_stats = None
            if self._note_filter is not None:
                raw_notes, filter_stats = await asyncio.to_thread(
                    lambda: filter_notes(
                        raw_notes, itype, vision_data, pitch_offset=offset, **self._note_filter
                    )
                )
                logger.info("Task %s note filter: %s", task_id, filter_stats)
            notes = await asyncio.to_thread(fuse, raw_notes, itype, vision_data, offset)
            offset_doc = {"value": offset, **offset_info}

            await asyncio.to_thread(
                self._write_outputs, task_id, task.filename, itype, instrument_info,
                notes, instrument, vision, filter_stats, offset_doc,
            )

            await self._repo.update(
                task_id, status=TaskStatus.COMPLETED, stage=None, finished_at=now()
            )
            logger.info("Task %s completed: %d notes", task_id, len(notes))

        except ProcessingError as exc:
            await self._fail(task_id, TaskError(code=exc.code, message=exc.message))
        except TaskNotFoundError:
            logger.warning("Task %s disappeared during processing", task_id)
        except Exception:
            logger.exception("Unexpected error in task %s", task_id)
            await self._fail(
                task_id,
                TaskError(code=ErrorCode.INTERNAL_ERROR, message="Internal error"),
            )
        finally:
            for t in side:
                t.cancel()
            await asyncio.gather(*side, return_exceptions=True)
            # the uploaded video, the wav and the raw midi are no longer needed
            await asyncio.to_thread(self._files.remove_intermediate, task_id)

    async def _download(self, task_id: str, task: Task) -> Task:
        """Скачивает видео по ссылке в input.bin и обновляет метаданные задачи."""
        if self._downloader is None:
            raise ProcessingError(
                ErrorCode.UNSUPPORTED_SOURCE,
                "Importing by URL is disabled",
            )

        meta = await self._downloader.probe(task.source_url)
        if (
            self._video_duration_limit > 0
            and meta.duration is not None
            and meta.duration > self._video_duration_limit
        ):
            raise ProcessingError(
                ErrorCode.VIDEO_TOO_LONG,
                f"Video duration exceeds {int(self._video_duration_limit)} seconds",
            )
        if (
            self._download_bytes_limit > 0
            and meta.filesize_approx is not None
            and meta.filesize_approx > self._download_bytes_limit
        ):
            raise ProcessingError(ErrorCode.SOURCE_TOO_LARGE, "The video is too large")

        size = await self._downloader.download(
            task.source_url,
            self._files.input_path(task_id),
            self._download_bytes_limit,
        )

        # Метаданные источника могут врать (live, склеенные потоки) - проверяем
        # уже скачанный файл тем же ffprobe, что и обычную загрузку.
        duration = await get_duration(self._files.input_path(task_id))
        if self._video_duration_limit > 0 and duration > self._video_duration_limit:
            raise ProcessingError(
                ErrorCode.VIDEO_TOO_LONG,
                f"Video duration exceeds {int(self._video_duration_limit)} seconds",
            )

        logger.info("Task %s downloaded %d bytes from %s", task_id, size, task.source_url)
        return await self._repo.update(
            task_id,
            filename=safe_filename(meta.title, task_id),
            size_bytes=size,
            content_type="video/mp4",
        )

    def _resolve_offset(self, raw_notes, itype, vision_data) -> tuple[int, dict]:
        setting = str(self._pitch_offset).strip().lower()
        if setting != "auto":
            return int(setting), {"mode": "manual"}
        offset, info = estimate_pitch_offset(raw_notes, itype, vision_data)
        return offset, {"mode": "auto", **info}

    def _write_outputs(
        self, task_id, filename, itype, instrument_info, notes, instrument, vision,
        filter_stats=None,
        offset_doc=None,
    ) -> None:
        # MIDI собирается из отфильтрованных нот (а не из сырого вывода Basic Pitch)
        midi = pretty_midi.PrettyMIDI()
        inst = pretty_midi.Instrument(program=program_for(itype), name="Guitar")
        for n in notes:
            if n["end"] <= n["start"]:
                continue
            inst.notes.append(
                pretty_midi.Note(
                    velocity=n.get("velocity", 80),
                    pitch=n["pitch"] if self._midi_written_pitch else n["audio_pitch"],
                    start=n["start"], end=n["end"],
                )
            )
        midi.instruments.append(inst)
        midi.write(str(self._files.result_path(task_id)))

        doc = {
            "video": filename,
            "instrument": instrument_info,  # {"type", "confidence"} или null
            "notes": notes,
            "pitch_offset": offset_doc,  # сдвиг звука относительно пальцев
            "filtering": filter_stats,  # сколько нот убрано и почему; null, если фильтр выключен
            "modules": {
                "audio": {"status": "ok"},
                "instrument": _module_state(self._instrument, instrument),
                "vision": _module_state(self._vision, vision),
            },
        }
        self._files.notes_path(task_id).write_text(
            json.dumps(doc, ensure_ascii=False), encoding="utf-8"
        )

    async def _fail(self, task_id: str, error: TaskError) -> None:
        logger.error("Task %s failed: %s - %s", task_id, error.code.value, error.message)
        with suppress(TaskNotFoundError):
            await self._repo.update(
                task_id,
                status=TaskStatus.FAILED,
                stage=None,
                finished_at=now(),
                error=error,
            )


def _module_state(module, outcome) -> dict:
    if module is None:
        return {"status": "disabled"}
    if outcome is None:
        return {"status": "unavailable"}
    if outcome.ok:
        return {"status": "ok", **(outcome.info or {})}
    return {"status": outcome.status, "reason": outcome.reason}
