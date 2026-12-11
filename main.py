"""Точка входа: без аргументов - окно, с флагами - консольный режим.

Примеры:
    Transcriber.exe                              окно программы
    Transcriber.exe lecture.mp3                  окно с уже добавленным файлом
    Transcriber.exe --cli lecture.mp3 -m medium  консоль, модель medium
    Transcriber.exe --download medium            заранее скачать модель
"""
from __future__ import annotations

import argparse
import io
import multiprocessing
import os
import sys
from pathlib import Path


def _fix_streams() -> None:
    """В окне (--noconsole) stdout/stderr отсутствуют - подставляем заглушки."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            setattr(sys, name, io.StringIO())
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _attach_console() -> None:
    """Оконный exe не имеет консоли: для --cli цепляемся к консоли родителя."""
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return
    import ctypes

    ATTACH_PARENT_PROCESS = -1
    if not ctypes.windll.kernel32.AttachConsole(ATTACH_PARENT_PROCESS):
        return
    for name, target in (("stdout", "CONOUT$"), ("stderr", "CONOUT$")):
        try:
            setattr(sys, name, open(target, "w", encoding="utf-8", errors="replace", buffering=1))
        except OSError:
            pass


def _build_parser() -> argparse.ArgumentParser:
    from transcriber.core import DEFAULT_MODEL, FORMATS, MODELS

    p = argparse.ArgumentParser(
        prog="Transcriber",
        description="Транскрибация аудио в текст с таймкодами (Whisper, локально, без интернета после загрузки модели).",
    )
    p.add_argument("paths", nargs="*", type=Path, help="файлы или папки с аудио")
    p.add_argument("--cli", action="store_true", help="консольный режим без окна")
    p.add_argument("--gui", action="store_true", help="принудительно открыть окно")
    p.add_argument("-m", "--model", default=DEFAULT_MODEL, choices=list(MODELS), help=f"модель (по умолчанию {DEFAULT_MODEL})")
    p.add_argument("-l", "--language", default=None, help="код языка, например ru или en; по умолчанию автоопределение")
    p.add_argument("-f", "--formats", nargs="+", default=["txt", "srt"], choices=list(FORMATS),
                   help="txt=с таймкодами, srt/vtt=субтитры, plain=сплошной текст")
    p.add_argument("-o", "--out-dir", type=Path, default=None, help="куда сохранять (по умолчанию рядом с аудио)")
    p.add_argument("--no-vad", action="store_true", help="не отсекать тишину/шум")
    p.add_argument("--beam-size", type=int, default=5, help="ширина луча декодера (больше = точнее и медленнее)")
    p.add_argument("--threads", type=int, default=0, help="число потоков CPU (0 = авто)")
    p.add_argument("--compute-type", default="int8", help="int8 (быстро), int8_float32, float32 (точнее)")
    p.add_argument("--prompt", default=None, help="подсказка модели: имена, термины, стиль пунктуации")
    p.add_argument("--download", metavar="MODEL", choices=list(MODELS), help="скачать модель и выйти")
    return p


def _run_cli(args) -> int:
    from transcriber.core import Engine, Options, format_ts, iter_audio_files

    files = iter_audio_files(args.paths)
    if not files:
        print("Не найдено ни одного файла. Укажите путь к аудио или папке.", file=sys.stderr)
        return 2

    opts = Options(
        model=args.model,
        language=args.language,
        vad=not args.no_vad,
        beam_size=args.beam_size,
        initial_prompt=args.prompt,
        compute_type=args.compute_type,
        cpu_threads=args.threads,
        formats=args.formats,
        out_dir=args.out_dir,
    )
    engine = Engine(log=lambda msg: print(msg, flush=True))
    failed = 0
    for index, audio in enumerate(files, 1):
        print(f"\n=== [{index}/{len(files)}] {audio.name} ===", flush=True)
        try:
            result = engine.run(
                audio,
                opts,
                on_segment=lambda seg, _p: print(f"[{format_ts(seg.start, millis=False)}] {seg.text}", flush=True),
            )
        except Exception as exc:
            failed += 1
            print(f"ОШИБКА на {audio.name}: {exc}", file=sys.stderr, flush=True)
            continue
        for path in result.written:
            print(f"Сохранено: {path}", flush=True)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    _fix_streams()
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    argv = list(sys.argv[1:] if argv is None else argv)

    use_gui = not any(a.startswith("-") for a in argv) and "--gui" not in argv
    if not use_gui:
        _attach_console()

    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.download:
        from transcriber.core import Engine, Options

        Engine(log=lambda msg: print(msg, flush=True)).load(Options(model=args.download))
        return 0

    if args.gui or (use_gui and not args.cli):
        from transcriber.gui import run

        return run(list(args.paths))
    return _run_cli(args)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
