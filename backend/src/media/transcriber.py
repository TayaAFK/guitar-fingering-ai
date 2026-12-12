import logging
from abc import ABC, abstractmethod
from pathlib import Path

from src.media.pool import ProcessRunner

logger = logging.getLogger(__name__)

# Нота из аудио: (начало, конец, высота MIDI, громкость 0..1)
NoteEvent = tuple[float, float, int, float]


class Transcriber(ABC):
    @abstractmethod
    async def transcribe(self, audio_path: Path, midi_path: Path) -> list[NoteEvent]:
        """Записывает MIDI в midi_path и возвращает список нот."""

    @abstractmethod
    def close(self) -> None: ...


def _warmup_worker() -> None:
    """Инициализатор процесса: один раз загрузить TensorFlow/basic_pitch."""
    import basic_pitch.inference  # noqa: F401


def _transcribe_to_midi(audio_path: str, midi_path: str, params: dict) -> list[NoteEvent]:
    """Работает в дочернем процессе. Импорт ленивый, чтобы основной процесс был лёгким."""
    from basic_pitch.inference import predict

    _, midi_data, note_events = predict(audio_path, **params)
    midi_data.write(midi_path)
    return [(float(s), float(e), int(p), float(a)) for s, e, p, a, *_ in note_events]


class BasicPitchTranscriber(Transcriber):
    """Basic Pitch в общем пуле процессов (CPU-bound)."""

    def __init__(
        self,
        max_workers: int,
        onset_threshold: float = 0.6,  # у Basic Pitch по умолчанию 0.5; выше - меньше лишних нот
        frame_threshold: float = 0.35,  # по умолчанию 0.3
        minimum_note_length_ms: float = 120.0,
        minimum_frequency: float | None = 38.0,  # ниже E1 баса (41 Гц) гитарных нот нет
        maximum_frequency: float | None = 1400.0,  # выше 22-го лада 1-й струны (~1175 Гц) тоже
    ) -> None:
        self._params = {
            "onset_threshold": onset_threshold,
            "frame_threshold": frame_threshold,
            "minimum_note_length": minimum_note_length_ms,
            "minimum_frequency": minimum_frequency,
            "maximum_frequency": maximum_frequency,
        }
        self._runner = ProcessRunner(max_workers, initializer=_warmup_worker)

    async def transcribe(self, audio_path: Path, midi_path: Path) -> list[NoteEvent]:
        return await self._runner.run(
            _transcribe_to_midi, str(audio_path), str(midi_path), self._params
        )

    def close(self) -> None:
        self._runner.close()
