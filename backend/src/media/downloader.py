"""Загрузка видео по ссылке (YouTube, RuTube, VK и т.п.) через yt-dlp.

Модуль ничего не знает про обработку: он только кладёт файл в путь, который ему
дали. Дальше задача идёт по обычному конвейеру, как будто видео загрузили с
устройства.

yt-dlp запускается отдельным процессом: его падения, зависания и обновления не
должны ронять API-сервер.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from src.domain.errors import ProcessingError
from src.domain.models import ErrorCode

logger = logging.getLogger(__name__)

# yt-dlp с 2025 года требует внешний JS-рантайм для полного списка форматов YouTube.
MIN_NODE_MAJOR = 22

_BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass(frozen=True)
class VideoMeta:
    title: str | None
    duration: float | None
    is_live: bool
    filesize_approx: int | None
    extractor: str | None
    video_id: str | None


class VideoDownloader(Protocol):
    async def probe(self, url: str) -> VideoMeta: ...

    async def download(self, url: str, dest: Path, max_bytes: int) -> int: ...


def parse_allowed_hosts(raw: str) -> tuple[str, ...]:
    """Разбирает список хостов из настройки: 'youtube.com, youtu.be'."""
    return tuple(
        host.strip().lower().rstrip(".")
        for host in raw.split(",")
        if host.strip()
    )


def validate_source_url(url: str, allowed_hosts: tuple[str, ...]) -> str:
    """Проверяет ссылку до скачивания.

    Allowlist нужен не только для понятных ошибок: без него yt-dlp может пойти
    на localhost, file:// и другие внутренние адреса (SSRF).
    """
    url = url.strip()
    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        raise ProcessingError(
            ErrorCode.UNSUPPORTED_SOURCE,
            "Only http(s) video links are supported",
        )
    if parsed.username or parsed.password:
        raise ProcessingError(
            ErrorCode.UNSUPPORTED_SOURCE,
            "Links with credentials are not supported",
        )
    if not parsed.hostname:
        raise ProcessingError(
            ErrorCode.UNSUPPORTED_SOURCE,
            "The link has no host name",
        )
    if not allowed_hosts:
        raise ProcessingError(
            ErrorCode.UNSUPPORTED_SOURCE,
            "No video sources are allowed",
        )

    host = parsed.hostname.lower().rstrip(".")
    if not any(host == allowed or host.endswith("." + allowed) for allowed in allowed_hosts):
        raise ProcessingError(
            ErrorCode.UNSUPPORTED_SOURCE,
            "Unsupported video source. Allowed: " + ", ".join(allowed_hosts),
        )
    return url


def safe_filename(title: str | None, fallback: str) -> str:
    """Имя файла для ответа /result: без управляющих символов и Path-магии."""
    name = _BAD_FILENAME_CHARS.sub("_", (title or "").strip())
    name = re.sub(r"\s+", " ", name).strip(" .")[:200].strip(" .")
    return f"{name or fallback}.mp4"


class YtDlpDownloader:
    def __init__(
        self,
        *,
        max_height: int = 720,
        proxy: str | None = None,
        cookies_file: Path | None = None,
        timeout: float = 1200.0,
        probe_timeout: float = 60.0,
    ) -> None:
        self._max_height = max_height
        self._proxy = proxy or None
        self._cookies_file = cookies_file if cookies_file and cookies_file.is_file() else None
        self._timeout = timeout
        self._probe_timeout = probe_timeout
        self._js_runtime = _find_node_runtime()

        if cookies_file and self._cookies_file is None:
            logger.warning("Cookies file %s not found, continuing without cookies", cookies_file)
        if self._js_runtime:
            logger.info("yt-dlp will use Node.js as its JavaScript runtime")
        else:
            logger.info("yt-dlp JavaScript runtime not found, YouTube formats may be limited")

    def available(self) -> tuple[bool, str | None]:
        if importlib.util.find_spec("yt_dlp") is None:
            return False, "yt-dlp is not installed"
        return True, None

    async def probe(self, url: str) -> VideoMeta:
        cmd = self._base_cmd() + ["--skip-download", "--dump-single-json", url]
        stdout, _ = await self._run(cmd, self._probe_timeout, "metadata")

        try:
            info = json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ProcessingError(
                ErrorCode.DOWNLOAD_FAILED,
                "Failed to read video metadata",
            ) from None

        if not isinstance(info, dict):
            raise ProcessingError(ErrorCode.DOWNLOAD_FAILED, "Failed to read video metadata")

        if info.get("_type") in ("playlist", "multi_video"):
            raise ProcessingError(
                ErrorCode.UNSUPPORTED_SOURCE,
                "Playlists are not supported, provide a link to a single video",
            )

        live_status = info.get("live_status")
        is_live = bool(info.get("is_live")) or live_status in (
            "is_live",
            "is_upcoming",
            "post_live",
        )
        if is_live:
            raise ProcessingError(
                ErrorCode.UNSUPPORTED_SOURCE,
                "Live streams are not supported",
            )

        duration = _as_float(info.get("duration"))
        filesize = _as_int(info.get("filesize_approx") or info.get("filesize"))
        return VideoMeta(
            title=(info.get("title") or None),
            duration=duration,
            is_live=is_live,
            filesize_approx=filesize,
            extractor=info.get("extractor"),
            video_id=info.get("id"),
        )

    async def download(self, url: str, dest: Path, max_bytes: int) -> int:
        """Скачивает видео (не выше max_height) и кладёт его ровно в dest."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _remove_partials(dest.parent)

        height = self._max_height
        # Сначала пробуем h264 (его точно понимает OpenCV/MediaPipe), потом любой кодек.
        fmt = (
            f"bv*[height<={height}][vcodec^=avc1]+ba[ext=m4a]/"
            f"b[height<={height}][ext=mp4]/"
            f"bv*[height<={height}]+ba/"
            f"b[height<={height}]/b"
        )
        template = str(dest.parent / "source.%(ext)s")
        cmd = self._base_cmd()
        if max_bytes > 0:
            cmd += ["--max-filesize", str(max_bytes)]
        cmd += [
            "-f", fmt,
            "--merge-output-format", "mp4",
            "--remux-video", "mp4",
            "--restrict-filenames",
            "-o", template,
            url,
        ]

        try:
            await self._run(cmd, self._timeout, "download")

            produced = _partial_files(dest.parent)
            if not produced:
                raise ProcessingError(
                    ErrorCode.DOWNLOAD_FAILED,
                    "The download produced no video file",
                )

            source = max(produced, key=lambda path: path.stat().st_size)
            size = source.stat().st_size
            if max_bytes > 0 and size > max_bytes:
                raise ProcessingError(
                    ErrorCode.SOURCE_TOO_LARGE,
                    "The video is too large",
                )

            os.replace(source, dest)
            return size
        except BaseException:
            _remove_partials(dest.parent)
            raise
        finally:
            # После успешного os.replace в папке остаются только временные
            # дорожки/части; после ошибки - части недокачанного файла.
            _remove_partials(dest.parent)

    def _base_cmd(self) -> list[str]:
        cmd = [
            sys.executable, "-m", "yt_dlp",
            "--no-config",
            "--no-warnings",
            "--no-playlist",
            "--no-mtime",
            "--no-progress",
            "--socket-timeout", "20",
            "--retries", "3",
            "--fragment-retries", "3",
        ]
        if self._proxy:
            cmd += ["--proxy", self._proxy]
        if self._cookies_file:
            cmd += ["--cookies", str(self._cookies_file)]
        if self._js_runtime:
            cmd += ["--js-runtimes", self._js_runtime]
        return cmd

    async def _run(self, cmd: list[str], timeout: float, operation: str) -> tuple[bytes, bytes]:
        kwargs: dict = {
            "stdin": asyncio.subprocess.DEVNULL,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True

        logger.info("Starting yt-dlp (%s)", operation)
        proc = await asyncio.create_subprocess_exec(*cmd, **kwargs)
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            await _stop_process_tree(proc)
            raise ProcessingError(
                ErrorCode.DOWNLOAD_TIMEOUT,
                f"Video {operation} took too long and was aborted",
            ) from None
        except asyncio.CancelledError:
            await _stop_process_tree(proc)
            raise

        if proc.returncode != 0:
            error = stderr.decode("utf-8", errors="ignore").strip()
            logger.error("yt-dlp %s failed (%d): %s", operation, proc.returncode, error[-4000:])
            raise _map_error(error)
        return stdout, stderr


def _partial_files(directory: Path) -> list[Path]:
    return [
        path
        for path in directory.glob("source.*")
        if path.is_file() and not path.name.endswith(".part")
    ]


def _remove_partials(directory: Path) -> None:
    for path in directory.glob("source.*"):
        if path.is_file():
            path.unlink(missing_ok=True)


async def _stop_process_tree(proc: asyncio.subprocess.Process) -> None:
    """yt-dlp запускает ffmpeg для склейки; kill() оставил бы его висеть."""
    if proc.returncode is not None:
        return
    if os.name == "nt":
        with suppress(Exception):
            await asyncio.to_thread(
                subprocess.run,
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
            )
    else:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    with suppress(ProcessLookupError):
        proc.kill()
    with suppress(Exception):
        await proc.wait()


def _map_error(stderr: str) -> ProcessingError:
    text = stderr.lower()

    if "unsupported url" in text or "no suitable extractor" in text:
        return ProcessingError(ErrorCode.UNSUPPORTED_SOURCE, "This video link is not supported")
    if "max-filesize" in text or "file is larger" in text:
        return ProcessingError(ErrorCode.SOURCE_TOO_LARGE, "The video is too large")
    if "sign in to confirm" in text or "login required" in text or "--cookies" in text:
        return ProcessingError(
            ErrorCode.SOURCE_REQUIRES_AUTH,
            "The source requires authorisation (cookies)",
        )
    if "live event" in text or "is live" in text or "live stream" in text:
        return ProcessingError(ErrorCode.UNSUPPORTED_SOURCE, "Live streams are not supported")
    if any(
        marker in text
        for marker in (
            "private video",
            "video unavailable",
            "not available in your country",
            "has been removed",
            "does not exist",
            "404 not found",
        )
    ):
        return ProcessingError(ErrorCode.SOURCE_UNAVAILABLE, "The video is unavailable")
    return ProcessingError(ErrorCode.DOWNLOAD_FAILED, "Failed to download the video")


def _find_node_runtime() -> str | None:
    node = shutil.which("node")
    if node is None:
        return None
    try:
        result = subprocess.run(
            [node, "--version"],
            capture_output=True,
            timeout=5,
            check=False,
        )
        version = result.stdout.decode("utf-8", errors="ignore").strip().lstrip("v")
        major = int(version.split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if major >= MIN_NODE_MAJOR:
        return "node"
    logger.warning(
        "Node.js %s is too old for yt-dlp (need %d+), YouTube formats may be limited",
        version,
        MIN_NODE_MAJOR,
    )
    return None


def _as_float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
