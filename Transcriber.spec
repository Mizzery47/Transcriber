# -*- mode: python ; coding: utf-8 -*-
"""Сборка одного самодостаточного Transcriber.exe (Python внутри, ffmpeg внутри)."""

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

# PyInstaller подхватывает MSVCP140.dll версии 14.16 из старого пакета, а
# ctranslate2.dll собран новым MSVC и с ней падает (access violation при
# загрузке модели). Берём эти DLL из System32 - они и свежие, и легально
# распространяемые вместе с приложением.
CRT_DLLS = {
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll",
}


def use_system_crt(binaries):
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    patched = []
    for dest, src, kind in binaries:
        if Path(dest).name.lower() in CRT_DLLS:
            system_copy = system32 / Path(dest).name
            if system_copy.is_file():
                src = str(system_copy)
        patched.append((dest, src, kind))
    return patched

datas, binaries, hiddenimports = [], [], []

# Пакеты с нативными DLL и файлами данных, которые PyInstaller сам не находит.
for pkg in ("faster_whisper", "ctranslate2", "av", "onnxruntime", "tokenizers", "huggingface_hub"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# То, что тянется транзитивно, но в exe не нужно - режем ради размера.
EXCLUDES = [
    "matplotlib", "scipy", "pandas", "PIL", "IPython", "notebook", "jupyter",
    "pytest", "sqlalchemy", "torch", "torchaudio", "transformers", "sympy",
    "PyQt5", "PyQt6", "PySide2", "PySide6", "wx", "test", "tests",
]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ["transcriber.core", "transcriber.gui"],
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

a.binaries = use_system_crt(a.binaries)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Transcriber",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=["vcruntime140.dll", "python3*.dll"],
    runtime_tmpdir=None,
    console=False,          # окно без чёрной консоли; --cli цепляется к консоли родителя
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
