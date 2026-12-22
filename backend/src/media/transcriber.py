import logging
from abc import ABC, abstractmethod
from pathlib import Path

from src.media.pool import ProcessRunner

logger = logging.getLogger(__name__)

NoteEvent = tuple[float, float, int, float]


class Transcriber(ABC):
    @abstractmethod
    async def transcribe(self, audio_path: Path, midi_path: Path) -> list[NoteEvent]: ...

    @abstractmethod
    def close(self) -> None: ...


def _warmup_worker() -> None:
    import basic_pitch.inference


def _transcribe_to_midi(audio_path: str, midi_path: str, params: dict) -> list[NoteEvent]:
    from basic_pitch.inference import predict

    _, midi_data, note_events = predict(audio_path, **params)
    midi_data.write(midi_path)
    return [(float(s), float(e), int(p), float(a)) for s, e, p, a, *_ in note_events]


class BasicPitchTranscriber(Transcriber):

    def __init__(
        self,
        max_workers: int,
        onset_threshold: float = 0.6,
        frame_threshold: float = 0.35,
        minimum_note_length_ms: float = 120.0,
        minimum_frequency: float | None = 38.0,
        maximum_frequency: float | None = 1400.0,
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
