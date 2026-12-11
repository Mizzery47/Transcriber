"""Окно программы: список файлов, настройки, живой лог транскрипции."""
from __future__ import annotations

import json
import queue
import threading
import traceback
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, W, X, Y, StringVar, BooleanVar, Tk, Listbox, Text
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .core import (
    AUDIO_EXTS,
    DEFAULT_MODEL,
    FORMAT_LABELS,
    FORMATS,
    LANGUAGES,
    MODELS,
    Cancelled,
    Engine,
    Options,
    Segment,
    app_dir,
    format_ts,
    iter_audio_files,
    models_dir,
)

FILETYPES = [
    ("Аудио и видео", " ".join(f"*{e}" for e in AUDIO_EXTS)),
    ("Все файлы", "*.*"),
]


def settings_path() -> Path:
    return models_dir().parent / "settings.json"


class App:
    def __init__(self, root: Tk, initial_files: list[Path] | None = None):
        self.root = root
        self.root.title(f"Транскрибация аудио в текст  v{__version__}")
        self.root.geometry("880x660")
        self.root.minsize(760, 560)

        self.files: list[Path] = []
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.worker: threading.Thread | None = None
        self.engine = Engine(log=lambda msg: self.events.put(("log", msg)))

        self.model_var = StringVar(value=DEFAULT_MODEL)
        self.lang_var = StringVar(value=LANGUAGES["ru"])
        self.outdir_var = StringVar(value="")
        self.vad_var = BooleanVar(value=True)
        self.fmt_vars = {f: BooleanVar(value=f in ("txt", "srt")) for f in FORMATS}
        self.status_var = StringVar(value="Готово к работе")

        self._build()
        self._load_settings()
        if initial_files:
            self.add_paths(initial_files)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._drain_events)

    # ---------------------------------------------------------------- разметка
    def _build(self) -> None:
        pad = dict(padx=8, pady=4)

        files_frame = ttk.LabelFrame(self.root, text="Файлы")
        files_frame.pack(fill=X, **pad)

        self.listbox = Listbox(files_frame, height=6, selectmode="extended", activestyle="none")
        self.listbox.pack(side=LEFT, fill=BOTH, expand=True, padx=6, pady=6)
        scroll = ttk.Scrollbar(files_frame, orient="vertical", command=self.listbox.yview)
        scroll.pack(side=LEFT, fill=Y, pady=6)
        self.listbox.config(yscrollcommand=scroll.set)

        btns = ttk.Frame(files_frame)
        btns.pack(side=RIGHT, fill=Y, padx=6, pady=6)
        ttk.Button(btns, text="Добавить файлы", command=self.pick_files).pack(fill=X, pady=2)
        ttk.Button(btns, text="Добавить папку", command=self.pick_folder).pack(fill=X, pady=2)
        ttk.Button(btns, text="Убрать выбранное", command=self.remove_selected).pack(fill=X, pady=2)
        ttk.Button(btns, text="Очистить", command=self.clear_files).pack(fill=X, pady=2)

        opts = ttk.LabelFrame(self.root, text="Настройки")
        opts.pack(fill=X, **pad)
        opts.columnconfigure(1, weight=1)
        opts.columnconfigure(3, weight=1)

        ttk.Label(opts, text="Модель:").grid(row=0, column=0, sticky=W, padx=6, pady=4)
        model_box = ttk.Combobox(opts, textvariable=self.model_var, values=list(MODELS), state="readonly", width=18)
        model_box.grid(row=0, column=1, sticky=W, padx=6, pady=4)
        model_box.bind("<<ComboboxSelected>>", lambda _e: self._update_model_hint())
        self.model_hint = ttk.Label(opts, text="", foreground="#666")
        self.model_hint.grid(row=0, column=2, columnspan=2, sticky=W, padx=6)

        ttk.Label(opts, text="Язык:").grid(row=1, column=0, sticky=W, padx=6, pady=4)
        ttk.Combobox(
            opts, textvariable=self.lang_var, values=list(LANGUAGES.values()), state="readonly", width=18
        ).grid(row=1, column=1, sticky=W, padx=6, pady=4)
        ttk.Checkbutton(
            opts, text="Отсекать тишину и шум (VAD)", variable=self.vad_var
        ).grid(row=1, column=2, columnspan=2, sticky=W, padx=6)

        ttk.Label(opts, text="Сохранять в:").grid(row=2, column=0, sticky=W, padx=6, pady=4)
        ttk.Entry(opts, textvariable=self.outdir_var).grid(row=2, column=1, columnspan=2, sticky="ew", padx=6, pady=4)
        ttk.Button(opts, text="Обзор...", command=self.pick_outdir, width=10).grid(row=2, column=3, sticky=W, padx=6)
        ttk.Label(
            opts, text="пусто = рядом с исходным файлом", foreground="#666"
        ).grid(row=3, column=1, columnspan=3, sticky=W, padx=6)

        fmt_frame = ttk.Frame(opts)
        fmt_frame.grid(row=4, column=0, columnspan=4, sticky=W, padx=6, pady=(6, 8))
        ttk.Label(fmt_frame, text="Форматы:").pack(side=LEFT, padx=(0, 6))
        for fmt in FORMATS:
            ttk.Checkbutton(fmt_frame, text=FORMAT_LABELS[fmt], variable=self.fmt_vars[fmt]).pack(side=LEFT, padx=6)

        run = ttk.Frame(self.root)
        run.pack(fill=X, **pad)
        self.start_btn = ttk.Button(run, text="Транскрибировать", command=self.start)
        self.start_btn.pack(side=LEFT)
        self.stop_btn = ttk.Button(run, text="Стоп", command=self.stop, state="disabled")
        self.stop_btn.pack(side=LEFT, padx=6)
        ttk.Button(run, text="Открыть папку результатов", command=self.open_output).pack(side=LEFT, padx=6)
        ttk.Label(run, textvariable=self.status_var).pack(side=RIGHT)

        self.progress = ttk.Progressbar(self.root, mode="determinate", maximum=1000)
        self.progress.pack(fill=X, padx=8, pady=(0, 4))

        log_frame = ttk.LabelFrame(self.root, text="Ход работы и текст")
        log_frame.pack(fill=BOTH, expand=True, **pad)
        self.log = Text(log_frame, wrap="word", height=14, state="disabled", font=("Consolas", 9))
        self.log.pack(side=LEFT, fill=BOTH, expand=True, padx=6, pady=6)
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        log_scroll.pack(side=RIGHT, fill=Y, pady=6)
        self.log.config(yscrollcommand=log_scroll.set)

        self._update_model_hint()

    # -------------------------------------------------------------- файлы/пути
    def add_paths(self, paths) -> None:
        for path in iter_audio_files(paths):
            if path not in self.files:
                self.files.append(path)
                self.listbox.insert(END, str(path))

    def pick_files(self) -> None:
        chosen = filedialog.askopenfilenames(title="Выберите аудио", filetypes=FILETYPES)
        self.add_paths(Path(c) for c in chosen)

    def pick_folder(self) -> None:
        folder = filedialog.askdirectory(title="Выберите папку с аудио")
        if folder:
            self.add_paths([Path(folder)])

    def remove_selected(self) -> None:
        for index in sorted(self.listbox.curselection(), reverse=True):
            self.listbox.delete(index)
            del self.files[index]

    def clear_files(self) -> None:
        self.listbox.delete(0, END)
        self.files.clear()

    def pick_outdir(self) -> None:
        folder = filedialog.askdirectory(title="Куда сохранять результат")
        if folder:
            self.outdir_var.set(folder)

    def open_output(self) -> None:
        import os

        target = self.outdir_var.get().strip()
        if not target:
            target = str(self.files[0].parent) if self.files else str(app_dir())
        if Path(target).exists():
            os.startfile(target)  # noqa: S606 - штатный способ открыть проводник

    # ------------------------------------------------------------------ запуск
    def _current_options(self) -> Options | None:
        formats = [f for f in FORMATS if self.fmt_vars[f].get()]
        if not formats:
            messagebox.showwarning("Форматы", "Выберите хотя бы один формат вывода.")
            return None
        lang_code = next((code for code, name in LANGUAGES.items() if name == self.lang_var.get()), "")
        out_dir = self.outdir_var.get().strip()
        return Options(
            model=self.model_var.get(),
            language=lang_code or None,
            vad=self.vad_var.get(),
            formats=formats,
            out_dir=Path(out_dir) if out_dir else None,
        )

    def start(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        if not self.files:
            messagebox.showinfo("Нет файлов", "Сначала добавьте хотя бы один аудиофайл.")
            return
        opts = self._current_options()
        if opts is None:
            return

        self._save_settings()
        self.cancel.clear()
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.progress.config(value=0)
        self._clear_log()

        files = list(self.files)
        self.worker = threading.Thread(target=self._work, args=(files, opts), daemon=True)
        self.worker.start()

    def stop(self) -> None:
        self.cancel.set()
        self.events.put(("status", "Останавливаюсь..."))

    def _work(self, files: list[Path], opts: Options) -> None:
        total = len(files)
        try:
            for index, audio in enumerate(files, 1):
                if self.cancel.is_set():
                    break
                self.events.put(("status", f"Файл {index} из {total}"))
                self.events.put(("log", f"\n=== {audio.name} ==="))
                self.events.put(("progress", 0.0))

                def on_segment(seg: Segment, progress: float) -> None:
                    self.events.put(("segment", f"[{format_ts(seg.start, millis=False)}] {seg.text}"))
                    self.events.put(("progress", progress))

                result = self.engine.run(audio, opts, cancel=self.cancel, on_segment=on_segment)
                self.events.put(("progress", 1.0))
                for path in result.written:
                    self.events.put(("log", f"Сохранено: {path}"))
        except Cancelled:
            self.events.put(("log", "Остановлено пользователем."))
        except Exception as exc:  # показываем причину, а не молча падаем
            self.events.put(("log", f"ОШИБКА: {exc}"))
            self.events.put(("log", traceback.format_exc()))
            self.events.put(("error", str(exc)))
        finally:
            self.events.put(("done", None))

    # ------------------------------------------------------ обновление из очереди
    def _drain_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind in ("log", "segment"):
                    self._append_log(payload)
                elif kind == "progress":
                    self.progress.config(value=float(payload) * 1000)
                elif kind == "status":
                    self.status_var.set(payload)
                elif kind == "error":
                    messagebox.showerror("Ошибка", payload)
                elif kind == "done":
                    self.start_btn.config(state="normal")
                    self.stop_btn.config(state="disabled")
                    self.status_var.set("Готово" if not self.cancel.is_set() else "Остановлено")
        except queue.Empty:
            pass
        self.root.after(100, self._drain_events)

    def _append_log(self, text: str) -> None:
        self.log.config(state="normal")
        self.log.insert(END, text + "\n")
        self.log.see(END)
        self.log.config(state="disabled")

    def _clear_log(self) -> None:
        self.log.config(state="normal")
        self.log.delete("1.0", END)
        self.log.config(state="disabled")

    def _update_model_hint(self) -> None:
        self.model_hint.config(text=MODELS.get(self.model_var.get(), ""))

    # --------------------------------------------------------------- настройки
    def _save_settings(self) -> None:
        data = {
            "model": self.model_var.get(),
            "language": self.lang_var.get(),
            "out_dir": self.outdir_var.get(),
            "vad": self.vad_var.get(),
            "formats": [f for f in FORMATS if self.fmt_vars[f].get()],
        }
        try:
            settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _load_settings(self) -> None:
        try:
            data = json.loads(settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if data.get("model") in MODELS:
            self.model_var.set(data["model"])
        if data.get("language") in LANGUAGES.values():
            self.lang_var.set(data["language"])
        self.outdir_var.set(data.get("out_dir", ""))
        self.vad_var.set(bool(data.get("vad", True)))
        saved = data.get("formats")
        if isinstance(saved, list) and saved:
            for fmt in FORMATS:
                self.fmt_vars[fmt].set(fmt in saved)
        self._update_model_hint()

    def _on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askokcancel("Выход", "Идёт транскрибация. Прервать и закрыть?"):
                return
            self.cancel.set()
        self._save_settings()
        self.root.destroy()


def run(initial_files: list[Path] | None = None) -> int:
    root = Tk()
    try:
        ttk.Style().theme_use("vista")
    except Exception:
        pass
    App(root, initial_files)
    root.mainloop()
    return 0
