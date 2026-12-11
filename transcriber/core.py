"""Ядро транскрибации: загрузка модели, прогон аудио, запись форматов с таймкодами."""
from __future__ import annotations

import io
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

# Модели Whisper в формате CTranslate2 (тянутся с Hugging Face при первом запуске).
MODELS: dict[str, str] = {
    "tiny": "~75 МБ - самая быстрая, качество низкое",
    "base": "~145 МБ - быстрая, только для чистой речи",
    "small": "~490 МБ - разумный баланс (рекомендуется)",
    "medium": "~1.5 ГБ - заметно точнее на русском",
    "large-v3-turbo": "~1.6 ГБ - почти как large, но в разы быстрее",
    "large-v3": "~3.1 ГБ - максимальное качество, медленно",
}
DEFAULT_MODEL = "small"

AUDIO_EXTS = (
    # аудио
    ".mp3", ".wav", ".m4a", ".m4b", ".aac", ".ogg", ".oga", ".opus", ".flac",
    ".wma", ".aiff", ".aif", ".amr", ".ape", ".wv", ".mka",
    # видео - звуковая дорожка вытаскивается встроенным ffmpeg
    ".mp4", ".m4v", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".flv",
    ".mpg", ".mpeg", ".ts", ".m2ts", ".3gp", ".ogv",
)

LANGUAGES: dict[str, str] = {
    "": "Автоопределение",
    "ru": "Русский",
    "en": "English",
    "uk": "Українська",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
    "pl": "Polski",
    "tr": "Türkçe",
    "zh": "中文",
}

FORMATS = ("txt", "srt", "vtt", "plain")


class Cancelled(Exception):
    """Пользователь остановил обработку."""


def app_dir() -> Path:
    """Каталог рядом с exe (или корень проекта при запуске из исходников)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def models_dir() -> Path:
    """Папка models рядом с exe; если писать туда нельзя - уходим в LOCALAPPDATA."""
    candidate = app_dir() / "models"
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return candidate
    except OSError:
        fallback = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AudioTranscriber" / "models"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def format_ts(seconds: float, *, millis: bool = True, comma: bool = False) -> str:
    """00:01:23.450 (или 00:01:23,450 для SRT, или 00:01:23 без миллисекунд)."""
    seconds = max(0.0, float(seconds))
    whole = int(seconds)
    ms = int(round((seconds - whole) * 1000))
    if ms == 1000:
        whole, ms = whole + 1, 0
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if not millis:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    sep = "," if comma else "."
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{ms:03d}"


def _progress_tqdm(log: Callable[[str], None]):
    """tqdm, который вместо консоли пишет проценты в наш лог (шаг 5%)."""
    from tqdm.auto import tqdm as _tqdm

    class LogTqdm(_tqdm):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("file", io.StringIO())
            super().__init__(*args, **kwargs)
            self._last_pct = -5

        def update(self, n=1):
            result = super().update(n)
            total = self.total or 0
            if total > 0 and self.unit == "B":
                pct = int(self.n * 100 / total)
                if pct >= self._last_pct + 5:
                    self._last_pct = pct
                    log(f"Загрузка модели: {pct}%")
            return result

    return LogTqdm


def ensure_model(name: str, log: Callable[[str], None] | None = None) -> Path:
    """Возвращает папку с моделью, при необходимости скачав её обычными файлами."""
    log = log or (lambda msg: None)
    root = models_dir()
    target = root / name
    if (target / "model.bin").exists():
        return target

    from faster_whisper.utils import _MODELS
    from huggingface_hub import snapshot_download

    repo = _MODELS.get(name, name)
    log(f"Модели «{name}» нет в {root} - скачиваю {repo} (один раз, нужен интернет)...")
    patterns = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]
    try:
        snapshot_download(
            repo,
            local_dir=str(target),
            allow_patterns=patterns,
            tqdm_class=_progress_tqdm(log),
        )
    except TypeError:  # старый huggingface_hub без tqdm_class
        snapshot_download(repo, local_dir=str(target), allow_patterns=patterns)
    except Exception as exc:
        raise RuntimeError(
            f"Не удалось скачать модель «{name}»: {exc}\n"
            f"Скопируйте готовую папку в {target} с другого компьютера."
        ) from exc

    if not (target / "model.bin").exists():
        raise RuntimeError(f"Модель скачалась не полностью: в {target} нет model.bin")
    log(f"Модель сохранена в {target}")
    return target


@dataclass
class Segment:
    start: float
    end: float
    text: str


@dataclass
class Options:
    model: str = DEFAULT_MODEL
    language: str | None = None       # None -> автоопределение
    vad: bool = True                  # отсекать тишину/шум
    beam_size: int = 5
    word_timestamps: bool = False
    initial_prompt: str | None = None
    compute_type: str = "int8"
    cpu_threads: int = 0              # 0 -> ctranslate2 решает сам
    formats: Sequence[str] = field(default_factory=lambda: ("txt", "srt"))
    out_dir: Path | None = None       # None -> рядом с исходным файлом


@dataclass
class Result:
    source: Path
    language: str
    duration: float
    segments: list[Segment]
    written: list[Path]


class Engine:
    """Обёртка над WhisperModel: держит модель загруженной между файлами."""

    def __init__(self, log: Callable[[str], None] | None = None):
        self._log = log or (lambda msg: None)
        self._model = None
        self._key: tuple[str, str, int] | None = None
        self._lock = threading.Lock()

    def load(self, opts: Options):
        from faster_whisper import WhisperModel

        key = (opts.model, opts.compute_type, opts.cpu_threads)
        with self._lock:
            if self._model is not None and self._key == key:
                return self._model
            folder = ensure_model(opts.model, self._log)
            self._model = WhisperModel(
                str(folder),
                device="cpu",
                compute_type=opts.compute_type,
                cpu_threads=opts.cpu_threads,
                local_files_only=True,
            )
            self._key = key
            self._log(f"Модель «{opts.model}» готова.")
            return self._model

    def run(
        self,
        audio: Path,
        opts: Options,
        *,
        cancel: threading.Event | None = None,
        on_segment: Callable[[Segment, float], None] | None = None,
    ) -> Result:
        model = self.load(opts)
        segments_iter, info = model.transcribe(
            str(audio),
            language=opts.language or None,
            beam_size=opts.beam_size,
            vad_filter=opts.vad,
            word_timestamps=opts.word_timestamps,
            initial_prompt=opts.initial_prompt or None,
        )
        duration = float(getattr(info, "duration", 0.0) or 0.0)
        self._log(
            f"Язык: {info.language} ({info.language_probability:.0%}), "
            f"длительность {format_ts(duration, millis=False)}"
        )

        collected: list[Segment] = []
        for raw in segments_iter:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            text = raw.text.strip()
            if not text:
                continue
            seg = Segment(float(raw.start), float(raw.end), text)
            collected.append(seg)
            if on_segment is not None:
                progress = min(1.0, seg.end / duration) if duration > 0 else 0.0
                on_segment(seg, progress)

        written = write_outputs(audio, collected, opts)
        return Result(audio, info.language, duration, collected, written)


def _srt(segments: Sequence[Segment]) -> str:
    lines: list[str] = []
    for i, seg in enumerate(segments, 1):
        lines.append(str(i))
        lines.append(f"{format_ts(seg.start, comma=True)} --> {format_ts(seg.end, comma=True)}")
        lines.append(seg.text)
        lines.append("")
    return "\n".join(lines)


def _vtt(segments: Sequence[Segment]) -> str:
    lines = ["WEBVTT", ""]
    for seg in segments:
        lines.append(f"{format_ts(seg.start)} --> {format_ts(seg.end)}")
        lines.append(seg.text)
        lines.append("")
    return "\n".join(lines)


def _txt_timecoded(segments: Sequence[Segment]) -> str:
    body = "\n".join(
        f"[{format_ts(s.start, millis=False)} - {format_ts(s.end, millis=False)}] {s.text}"
        for s in segments
    )
    return body + "\n" if body else ""


def _txt_plain(segments: Sequence[Segment]) -> str:
    body = " ".join(s.text for s in segments).strip()
    return body + "\n" if body else ""


_WRITERS: dict[str, tuple[str, Callable[[Sequence[Segment]], str]]] = {
    "txt": (".txt", _txt_timecoded),
    "srt": (".srt", _srt),
    "vtt": (".vtt", _vtt),
    "plain": (".plain.txt", _txt_plain),
}

FORMAT_LABELS: dict[str, str] = {
    "txt": "TXT с таймкодами",
    "srt": "SRT (субтитры)",
    "vtt": "WebVTT",
    "plain": "TXT сплошным текстом",
}


def write_outputs(audio: Path, segments: Sequence[Segment], opts: Options) -> list[Path]:
    out_dir = Path(opts.out_dir) if opts.out_dir else audio.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for fmt in opts.formats:
        entry = _WRITERS.get(fmt)
        if entry is None:
            continue
        suffix, render = entry
        path = out_dir / (audio.stem + suffix)
        path.write_text(render(segments), encoding="utf-8")
        written.append(path)
    return written


def iter_audio_files(paths: Iterable[Path]) -> list[Path]:
    """Разворачивает папки в список поддерживаемых файлов, файлы оставляет как есть."""
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            found.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in AUDIO_EXTS))
        elif p.is_file():
            found.append(p)
    return found
