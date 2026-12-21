from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from src.api.deps import ServiceDep, CheckedUploadFile
from src.api.schemas import (
    StatusResponse,
    UploadResponse,
    UrlUploadRequest,
    notes_url,
    result_url,
    status_url,
)
from src.domain.errors import (
    DurationExceedError,
    EmptyUploadError,
    ProcessingError,
    QueueFullError,
    UploadTooLargeError,
)
from src.domain.models import (
    CLIENT_ERROR_CODES,
    ErrorCode,
    Task,
    TaskError,
    TaskStatus,
)

router = APIRouter()


@router.post("/upload", status_code=202, response_model=UploadResponse)
async def upload_video(
    file: CheckedUploadFile,
    service: ServiceDep,
    head_side: Annotated[Literal["left", "right"], Form()] = "left",
) -> UploadResponse:
    try:
        task = await service.submit(file, head_side)
    except QueueFullError:
        raise HTTPException(
            503,
            "The server is busy, please try again later",
            headers={"Retry-After": "30"},
        ) from None
    except EmptyUploadError:
        raise HTTPException(
            400, "Upload file is empty"
        )
    except UploadTooLargeError as exc:
        raise HTTPException(
            413, exc.msg
        )
    except DurationExceedError as exc:
        raise HTTPException(
            400, exc.msg
        )
    except ProcessingError as exc:  # файл не читается ffprobe: не видео / повреждён
        raise HTTPException(
            422, {"code": exc.code.value, "message": exc.message}
        ) from None

    return _accepted(task)


@router.post("/upload/url", status_code=202, response_model=UploadResponse)
async def upload_video_url(payload: UrlUploadRequest, service: ServiceDep) -> UploadResponse:
    """Принимает ссылку на видео (YouTube, RuTube, VK) и ставит задачу в очередь.

    Ответ такой же, как у POST /upload: фронтенд потом просто опрашивает /status.
    """
    if not service.url_import_enabled:
        raise HTTPException(
            404,
            {"code": "url_import_disabled", "message": "Importing by URL is disabled"},
        )

    try:
        task = await service.submit_url(payload.url, payload.head_side)
    except QueueFullError:
        raise HTTPException(
            503,
            "The server is busy, please try again later",
            headers={"Retry-After": "30"},
        ) from None
    except ProcessingError as exc:
        status_code = 422 if exc.code in CLIENT_ERROR_CODES else 500
        raise HTTPException(
            status_code, {"code": exc.code.value, "message": exc.message}
        ) from None

    return _accepted(task)


def _accepted(task: Task) -> UploadResponse:
    return UploadResponse(
        task_id=task.id,
        status=task.status,
        status_url=status_url(task.id),
        result_url=result_url(task.id),
        notes_url=notes_url(task.id),
        created_at=task.created_at,
    )


@router.get("/status/{task_id}", response_model=StatusResponse)
async def get_status(task_id: str, service: ServiceDep) -> StatusResponse:
    task = await service.get(task_id)
    if task is None:
        raise _not_found()
    return StatusResponse.from_task(task)


@router.get(
    "/result/{task_id}",
    response_class=FileResponse,
    responses={
        404: {"description": "Task not found or expired"},
        409: {"description": "Task is not finished yet"},
        422: {"description": "Task failed because of the input file"},
        500: {"description": "Task failed because of a server error"},
    },
)
async def get_result(task_id: str, service: ServiceDep):
    task = await _finished_task(task_id, service)
    path = service.result_path(task_id)
    if not path.exists():
        raise _not_found()

    stem = Path(task.filename).stem if task.filename else task.id
    return FileResponse(path, media_type="audio/midi", filename=f"{stem}.mid")


@router.get(
    "/notes/{task_id}",
    response_class=FileResponse,
    responses={
        404: {"description": "Task not found or expired"},
        409: {"description": "Task is not finished yet"},
        422: {"description": "Task failed because of the input file"},
        500: {"description": "Task failed because of a server error"},
    },
)
async def get_notes(task_id: str, service: ServiceDep):
    """JSON с типом гитары и нотами (струна, лад). Формат: docs/note_format.md."""
    await _finished_task(task_id, service)
    path = service.notes_path(task_id)
    if not path.exists():
        raise _not_found()
    return FileResponse(path, media_type="application/json")


@router.get("/health")
async def health(request: Request) -> dict:
    """Какие необязательные модули реально работают (для README, демо и отладки)."""
    return {"status": "ok", "modules": request.app.state.modules}


async def _finished_task(task_id: str, service):
    """Задача, готовая к выдаче результата; иначе подходящая HTTP-ошибка."""
    task = await service.get(task_id)
    if task is None:
        raise _not_found()

    if task.status is TaskStatus.FAILED:
        error = task.error or TaskError(
            code=ErrorCode.INTERNAL_ERROR, message="Processing failed"
        )
        status_code = 422 if error.code in CLIENT_ERROR_CODES else 500
        raise HTTPException(
            status_code, {"code": error.code.value, "message": error.message}
        )

    if task.status is not TaskStatus.COMPLETED:
        raise HTTPException(
            409,
            {
                "code": "not_ready",
                "message": "The result is not ready yet",
                "status": task.status.value,
            },
            headers={"Retry-After": "5"},
        )
    return task


def _not_found() -> HTTPException:
    return HTTPException(
        404, {"code": "task_not_found", "message": "Task not found or already expired"}
    )
