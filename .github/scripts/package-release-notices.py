"""Package the source and license notices for the Windows release."""

import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

import yaml


def files_in_analysis(entry, prefix):
    if isinstance(entry, str):
        path = Path(entry)
        if path.is_absolute() and path.is_relative_to(prefix):
            yield path.relative_to(prefix).as_posix().casefold()
    elif isinstance(entry, (list, tuple)):
        for item in entry:
            yield from files_in_analysis(item, prefix)


def add_directory(archive, directory, label):
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            archive.write(path, f"{label}/{path.relative_to(directory).as_posix()}")


def add_python_notices(archive, site_packages):
    for distribution in sorted(site_packages.glob("*.dist-info")):
        for path in sorted(distribution.iterdir()):
            if path.name == "licenses":
                add_directory(archive, path, f"python/{distribution.name}/licenses")
            elif path.is_file() and path.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
                archive.write(path, f"python/{distribution.name}/{path.name}")
    for path in sorted((site_packages / "onnxruntime").iterdir()):
        if path.is_file() and ("LICENSE" in path.name.upper() or "NOTICE" in path.name.upper()):
            archive.write(path, f"python/onnxruntime/{path.name}")


def main():
    prefix = Path(sys.prefix)
    dist = Path("dist")
    ffmpeg_record, = (prefix / "conda-meta").glob("ffmpeg-*-lgpl_*.json")
    ffmpeg = json.loads(ffmpeg_record.read_text(encoding="utf-8"))
    ffmpeg_info = Path(ffmpeg["extracted_package_dir"]) / "info"
    configuration = subprocess.check_output(["ffmpeg", "-version"], text=True).split()
    if "--disable-gpl" not in configuration or "--enable-nonfree" in configuration:
        raise RuntimeError("The release requires the LGPL FFmpeg build.")

    toc = Path("build/Transcriber/Analysis-00.toc").read_text(encoding="utf-8")
    bundled = set(files_in_analysis(ast.literal_eval(toc), prefix))
    if not any(path.startswith("library/bin/avcodec-") for path in bundled):
        raise RuntimeError("The packaged executable is missing the conda-forge FFmpeg libraries.")
    if any("x264" in path or "x265" in path for path in bundled):
        raise RuntimeError("The packaged executable contains the x264 or x265 encoders.")

    recipe = yaml.safe_load((ffmpeg_info / "recipe/meta.yaml").read_text(encoding="utf-8"))
    source = recipe["source"]
    with urlopen(source["url"], timeout=60) as response:
        source_bytes = response.read()
    if hashlib.sha256(source_bytes).hexdigest() != source["sha256"]:
        raise RuntimeError("FFmpeg source archive does not match the conda-forge recipe.")

    source_name = f"ffmpeg-{ffmpeg['version']}.tar.gz"
    with ZipFile(dist / f"FFmpeg-{ffmpeg['version']}-source.zip", "w", ZIP_DEFLATED) as archive:
        archive.writestr(source_name, source_bytes)
        for directory in ("recipe", "licenses"):
            add_directory(archive, ffmpeg_info / directory, directory)

    with ZipFile(dist / "Third-party-notices.zip", "w", ZIP_DEFLATED) as archive:
        for record_path in sorted((prefix / "conda-meta").glob("*.json")):
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if bundled.intersection(path.casefold() for path in record["files"]):
                licenses = Path(record["extracted_package_dir"]) / "info" / "licenses"
                add_directory(archive, licenses, f"conda/{record_path.stem}")
        add_python_notices(archive, prefix / "Lib/site-packages")


if __name__ == "__main__":
    main()
