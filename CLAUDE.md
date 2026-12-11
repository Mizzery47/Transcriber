# CLAUDE.md

Транскрибация аудио в текст с таймкодами. Локально, на CPU, без сети после загрузки модели.
Личный инструмент, не библиотека — публичного API нет, ломать сигнатуры можно.

## Главное требование

Итог поставки — **один `Transcriber.exe`**, который запускается на чужом ПК, где нет
ни Python, ни ffmpeg, ни VC++ Redistributable. Любая правка, добавляющая внешнюю
зависимость (системный ffmpeg, отдельный рантайм, установщик), это требование нарушает.

## Команды

```bash
# запуск из исходников
.venv/Scripts/python.exe main.py                                  # окно
.venv/Scripts/python.exe main.py --cli audio.mp3 -m small -l ru   # консоль

# сборка
powershell -ExecutionPolicy Bypass -File build.ps1                # -> dist\Transcriber.exe (~95 МБ)
```

Окружение: `.venv` (Python 3.13), зависимости в `requirements.txt` (`faster-whisper`, `pyinstaller`).

## Структура

- `main.py` — точка входа, argparse, консольный режим, подключение к консоли родителя
- `transcriber/core.py` — `Engine` (загрузка модели, распознавание), `ensure_model`, писатели форматов
- `transcriber/gui.py` — окно на Tkinter, воркер в потоке + очередь событий
- `Transcriber.spec` — PyInstaller, включая подмену CRT
- `dist/models/<имя>/` — модели рядом с exe, переносятся копированием

## Грабли, проверенные на практике

**MSVCP140.dll.** PyInstaller кладёт в сборку версию 14.16 (VS2017), а `ctranslate2.dll`
собран новым MSVC и падает с access violation (0xC0000005) при создании модели.
`Transcriber.spec` подменяет CRT-DLL на копии из `System32` (`use_system_crt`). Не убирать.

**Проверять только запуском exe.** Из venv всё работает и со сломанным CRT — баг
воспроизводится исключительно в собранном виде. Тест: `dist\Transcriber.exe --cli <файл> -m tiny`.

**PID в onefile.** Родительский процесс распаковывается и порождает дочерний, окно
принадлежит дочернему. Проверять GUI по `Get-Process -Name Transcriber`, а не по PID
от `Start-Process`, иначе кажется, что окно не открылось.

**Модели — обычные папки, не HF-кэш.** `ensure_model` тянет через `snapshot_download`
с `local_dir`, потому что кэш huggingface на Windows использует симлинки и такую папку
нельзя просто скопировать на другой ПК. `WhisperModel` вызывается с `local_files_only=True`.

**Окно без консоли.** `console=False`, поэтому `sys.stdout/stderr` могут быть `None`
(`_fix_streams`), а `--cli` цепляется к консоли родителя через `AttachConsole(-1)`.
Любой `print` на старте без этих обвязок роняет оконный режим.

## Соглашения

- Интерфейс, логи и комментарии — по-русски.
- Все выходные файлы пишутся в UTF-8.
- Долгие операции — в отдельном потоке, в GUI пробрасываются через `queue.Queue`
  и `root.after`; напрямую из потока виджеты не трогать.
- Новый формат вывода = функция-рендерер + строка в `_WRITERS` и `FORMAT_LABELS`;
  GUI и CLI подхватят его сами из `FORMATS`.
