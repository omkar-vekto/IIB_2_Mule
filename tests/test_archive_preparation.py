from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

import pytest

from cli.utils.utils import prepared_source


def test_prepared_source_extracts_nested_par_inside_tar(tmp_path: Path) -> None:
    nested_par = tmp_path / "OrderCreate.par"
    with zipfile.ZipFile(nested_par, "w") as archive:
        archive.writestr("OrderApp/OrderCreate.msgflow", "<flow/>")
        archive.writestr("OrderApp/BuildOrder.esql", "CREATE COMPUTE MODULE BuildOrder END MODULE;")
        archive.writestr("OrderApp/lib/order-support.jar", b"jar-bytes")

    source_tar = tmp_path / "OrderCreate.tar"
    with tarfile.open(source_tar, "w") as archive:
        archive.add(nested_par, arcname="archives/OrderCreate.par")

    with prepared_source(source_tar) as prepared:
        assert (prepared / "archives" / "OrderCreate.par").exists()
        assert list(prepared.rglob("OrderCreate.msgflow"))
        assert list(prepared.rglob("BuildOrder.esql"))
        assert list(prepared.rglob("order-support.jar"))


def test_prepared_source_rejects_zip_path_traversal(tmp_path: Path) -> None:
    unsafe_zip = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(unsafe_zip, "w") as archive:
        archive.writestr("../evil.msgflow", "<flow/>")

    with pytest.raises(ValueError, match="unsafe path"):
        with prepared_source(unsafe_zip):
            pass
