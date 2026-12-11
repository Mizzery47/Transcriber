# Transcriber

[Инструкция на русском](README.ru.md)

Transcriber is a portable Windows app that turns audio and video into text with timestamps or subtitles. It runs Whisper on your CPU through `faster-whisper`. The app downloads the selected model on first use and processes recordings locally.

**[Download Transcriber.exe for Windows x64](https://github.com/Mizzery47/Transcriber/releases/latest/download/Transcriber.exe)**

The Windows releases bundle FFmpeg 9.0.2 under the LGPL. [FFmpeg source, patches, and license texts](https://github.com/Mizzery47/Transcriber/releases/latest/download/FFmpeg-9.0.2-source.zip).

## Quick start

1. Open `Transcriber.exe`. The desktop interface is in Russian.
2. Click **Добавить файлы** (Add files) or **Добавить папку** (Add folder). You can also drag a recording onto the executable.
3. Select a model and a language, then click **Транскрибировать** (Transcribe).
4. Find the results next to the original recording or in the folder selected under **Сохранять в** (Save to).

The app handles common audio formats such as MP3, WAV, M4A, and FLAC, as well as video formats such as MP4, MKV, and MOV. It extracts the audio track from video using the bundled FFmpeg libraries.

| Output | File |
|---|---|
| Text with timestamps | `recording.txt` |
| SubRip subtitles | `recording.srt` |
| WebVTT subtitles | `recording.vtt` |
| Plain text | `recording.plain.txt` |

## Models and offline use

| Model | Download size | When to use it |
|---|---|---|
| `tiny` | ~75 MB | Fast previews |
| `base` | ~145 MB | Clear recordings |
| `small` | ~490 MB | Default balance of speed and accuracy |
| `medium` | ~1.5 GB | Higher accuracy, especially for Russian |
| `large-v3-turbo` | ~1.6 GB | Near-large accuracy with faster decoding |
| `large-v3` | ~3.1 GB | Highest accuracy among the available models |

Models are normally saved in `models\<model-name>` next to the executable. For an offline PC, copy the executable and the downloaded model folder together. To download a model in advance, run this command in PowerShell.

```powershell
.\Transcriber.exe --download medium
```

## Command line

```powershell
.\Transcriber.exe --cli "C:\audio\lecture.mp3" -m medium -l en -f txt srt
```

Omit `-l` for automatic language detection. Pass a directory to process supported files recursively, or use `-o` to choose an output directory. Run `.\Transcriber.exe --help` for all options.

## Build from source

Use Python 3.10 or later with Tkinter on Windows. The build was tested with Python 3.13 x64. From the repository root, run the build script in PowerShell.

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

The script creates `.venv`, installs the requirements, and builds `dist\Transcriber.exe` using [Transcriber.spec](Transcriber.spec).

To run directly from source, use these commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## Rebuild the Windows release

The download uses the LGPL variant of FFmpeg from conda-forge. To build with this variant, run the following from the repository root with Micromamba available on `PATH`.

```powershell
micromamba create -y -n transcriber-release -c conda-forge "python=3.13" "av=18.1.0" "ffmpeg=9.0.2=lgpl_he33496b_808" "libblas=*=*openblas" pip tk
micromamba run -n transcriber-release python -m pip install -r requirements.txt
micromamba run -n transcriber-release python -m PyInstaller --noconfirm --clean Transcriber.spec
```

To build with modified FFmpeg libraries, replace the matching DLLs in the environment's `Library\bin` directory before running PyInstaller.

## Publish a release

Push a version tag such as `v1.0.1` to trigger [Windows release](.github/workflows/windows-release.yml). GitHub Actions builds the executable, checks model download and offline transcription of WAV and MP4, then publishes the executable and license archives. Run the workflow manually to verify a build and download the artifacts without publishing a release.
