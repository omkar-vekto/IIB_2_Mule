"""Source preparation utilities for CLI archive inputs."""
from __future__ import annotations

import re
import shutil
import tarfile
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

ZIP_ARCHIVE_SUFFIXES = {".zip", ".bar", ".appzip", ".libzip", ".ear", ".war", ".par"}
TAR_ARCHIVE_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")
ARCHIVE_EXPANSION_DIR = "__extracted_archives__"
MAX_ARCHIVE_DEPTH = 8


@contextmanager
def prepared_source(source: Path) -> Iterator[Path]:
    """Prepare a source folder/archive for parsing, expanding nested packages safely."""
    source = source.resolve()
    if source.is_file() and not is_supported_archive_name(source):
        yield source
        return

    with tempfile.TemporaryDirectory(prefix=f"{source.stem}-") as temp_dir:
        prepared_root = Path(temp_dir) / safe_archive_dir_name(source.stem)
        if source.is_dir():
            shutil.copytree(source, prepared_root)
        else:
            extract_archive(source, prepared_root)

        expand_nested_archives(prepared_root)
        yield prepared_root


def is_supported_archive_name(path: Path) -> bool:
    name = path.name.lower()
    return path.suffix.lower() in ZIP_ARCHIVE_SUFFIXES or name.endswith(TAR_ARCHIVE_SUFFIXES)


def extract_archive(archive_path: Path, destination: Path) -> None:
    if archive_path.suffix.lower() in ZIP_ARCHIVE_SUFFIXES:
        extract_zip_safely(archive_path, destination)
        return

    if archive_path.name.lower().endswith(TAR_ARCHIVE_SUFFIXES):
        extract_tar_safely(archive_path, destination)
        return

    raise ValueError(f"Unsupported archive type: {archive_path}")


def extract_zip_safely(archive_path: Path, destination: Path) -> None:
    if not zipfile.is_zipfile(archive_path):
        raise ValueError(f"Not a valid ZIP-compatible archive: {archive_path}")

    destination.mkdir(parents=True, exist_ok=True)
    destination_root = destination.resolve()

    with zipfile.ZipFile(archive_path, "r") as archive:
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if destination_root not in [target, *target.parents]:
                raise ValueError(f"Archive contains unsafe path: {member.filename}")
            archive.extract(member, destination)


def extract_tar_safely(archive_path: Path, destination: Path) -> None:
    if not tarfile.is_tarfile(archive_path):
        raise ValueError(f"Not a valid TAR-compatible archive: {archive_path}")

    destination.mkdir(parents=True, exist_ok=True)
    destination_root = destination.resolve()

    with tarfile.open(archive_path, "r:*") as archive:
        for member in archive.getmembers():
            target = (destination / member.name).resolve()
            if destination_root not in [target, *target.parents]:
                raise ValueError(f"Archive contains unsafe path: {member.name}")

            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = archive.extractfile(member)
                if extracted is None:
                    continue
                with extracted, target.open("wb") as output:
                    shutil.copyfileobj(extracted, output)


def expand_nested_archives(root: Path) -> None:
    processed: set[Path] = set()
    pending: list[tuple[Path, int]] = [(path, 0) for path in iter_archive_files(root)]

    while pending:
        archive_path, depth = pending.pop(0)
        archive_path = archive_path.resolve()
        if archive_path in processed or not archive_path.exists():
            continue
        if depth >= MAX_ARCHIVE_DEPTH:
            raise ValueError(f"Archive nesting is too deep: {archive_path}")

        processed.add(archive_path)
        destination = nested_archive_destination(root, archive_path)
        extract_archive(archive_path, destination)
        pending.extend((path, depth + 1) for path in iter_archive_files(destination))


def iter_archive_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.is_file() and is_supported_archive_name(path))


def nested_archive_destination(root: Path, archive_path: Path) -> Path:
    relative = archive_path.relative_to(root)
    parts = [*relative.parts[:-1], strip_archive_suffix(relative.name)]
    destination_name = safe_archive_dir_name("__".join(parts))
    return root / ARCHIVE_EXPANSION_DIR / destination_name


def strip_archive_suffix(name: str) -> str:
    lower_name = name.lower()
    for suffix in TAR_ARCHIVE_SUFFIXES:
        if lower_name.endswith(suffix):
            return name[: -len(suffix)]
    suffix = Path(name).suffix
    return name[: -len(suffix)] if suffix else name


def safe_archive_dir_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("._") or "archive"
