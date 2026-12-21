# Copyright (C) 2016 - 2026 ANSYS, Inc. and/or its affiliates.
# Copyright (C) 2016 - 2026 Synopsys, Inc. and ANSYS, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Unit tests for the ``MapdlGrpc`` file, input and query mixins.

They run without MAPDL: each test builds a bare ``MapdlGrpc`` and mocks the
gRPC stub and the MAPDL queries the code under test needs.
"""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from ansys.mapdl.core._mapdl_grpc import queries as grpc_queries
from ansys.mapdl.core.errors import MapdlError, MapdlExitedError, MapdlRuntimeError
from ansys.mapdl.core.mapdl_grpc import MapdlGrpc
from conftest import requires
import numpy as np


@pytest.fixture
def grpc_client(monkeypatch, tmp_path):
    """Bare remote ``MapdlGrpc`` with a mocked stub and job name ``file``."""
    monkeypatch.setattr(MapdlGrpc, "jobname", "file")
    monkeypatch.setattr(MapdlGrpc, "directory", tmp_path)
    client = MapdlGrpc.__new__(MapdlGrpc)
    client._local = False
    client._exited = False
    client._stub = MagicMock()
    client._log = Mock()
    client._prioritize_thermal = False
    client._apdl_log = None
    client._store_commands = False
    client._stored_commands = []
    client._ignore_errors = False
    client._session_id_ = None
    client._get_lock = False
    client._vget_lock = False
    client._db = None
    return client


# ``download_result``


def test_download_result_rejects_unknown_preference(grpc_client):
    with pytest.raises(ValueError, match="must be either 'rst' or 'rth'"):
        grpc_client.download_result("dir", preference="rsx")


@pytest.mark.parametrize(
    ("files", "prioritize_thermal", "preference", "expected"),
    [
        (["file.rth", "file.rst"], True, None, "file.rth"),
        (["file.rth", "file.rst"], False, "rth", "file.rth"),
        (["file.rth", "file.rst"], False, None, "file.rst"),
        (["file.rth"], False, None, "file.rth"),
    ],
)
def test_download_result_non_distributed(
    grpc_client, files, prioritize_thermal, preference, expected
):
    grpc_client._prioritize_thermal = prioritize_thermal
    grpc_client.list_files = Mock(return_value=files)
    grpc_client._download = Mock()

    out = grpc_client.download_result("out", preference=preference)

    assert out == os.path.join("out", expected)
    grpc_client._download.assert_called_once_with(
        expected, os.path.join("out", expected), progress_bar=False
    )


@pytest.mark.parametrize(
    ("files", "prioritize_thermal", "preference", "expected_targets", "ext"),
    [
        (["file0.rst", "file0.rth"], False, "rst", ["file0.rst"], "rst"),
        (["file0.rst", "file0.rth"], False, "rth", ["file0.rth"], "rth"),
        (
            ["file0.rst", "file1.rst", "other.txt"],
            False,
            None,
            ["file0.rst", "file1.rst"],
            "rst",
        ),
        (["file0.rth"], False, None, ["file0.rth"], "rth"),
    ],
)
def test_download_result_distributed(
    grpc_client, files, prioritize_thermal, preference, expected_targets, ext
):
    grpc_client._prioritize_thermal = prioritize_thermal
    grpc_client.list_files = Mock(return_value=files)
    grpc_client._download = Mock()

    out = grpc_client.download_result("out", preference=preference)

    assert out == os.path.join("out", f"file0.{ext}")
    assert [
        call.args[0] for call in grpc_client._download.call_args_list
    ] == expected_targets


def test_download_result_distributed_prioritizes_thermal(grpc_client):
    grpc_client._prioritize_thermal = True
    grpc_client.list_files = Mock(return_value=["file0.rth", "file1.rth", "file0.rst"])
    grpc_client._download = Mock()

    # Existing behavior: the thermal files are downloaded, but building the
    # returned path fails because ``preference`` is never set on this branch.
    with pytest.raises(TypeError):
        grpc_client.download_result("out")

    assert [call.args[0] for call in grpc_client._download.call_args_list] == [
        "file0.rth",
        "file1.rth",
    ]


def test_download_result_distributed_needs_preference(grpc_client):
    grpc_client.list_files = Mock(return_value=["file0.rst", "file0.rth"])

    with pytest.raises(ValueError, match="Found both structural and thermal"):
        grpc_client.download_result("out")


def test_download_result_adds_underscore_to_numeric_jobname(grpc_client, monkeypatch):
    monkeypatch.setattr(MapdlGrpc, "jobname", "job1")
    grpc_client.list_files = Mock(return_value=["job1_0.rst"])
    grpc_client._download = Mock()

    assert grpc_client.download_result("out") == os.path.join("out", "job1_0.rst")


def test_download_result_defaults_to_cwd(grpc_client):
    grpc_client.list_files = Mock(return_value=["file.rst"])
    grpc_client._download = Mock()

    assert grpc_client.download_result() == os.path.join(os.getcwd(), "file.rst")


# ``download`` and its local/remote helpers


def test_download_rejects_large_chunks(grpc_client):
    with pytest.raises(ValueError, match="bigger than 4 MB"):
        grpc_client.download("file.txt", chunk_size=5 * 1024 * 1024)


def test_download_warns_recursive_on_remote(grpc_client, tmp_path):
    grpc_client._download_from_remote = Mock(return_value=["file.txt"])

    with pytest.warns(UserWarning, match="'recursive' parameter is ignored"):
        grpc_client.download("file.txt", target_dir=str(tmp_path), recursive=True)


def test_download_on_local_copies_a_directory_name(grpc_client, tmp_path):
    (tmp_path / "subdir").mkdir()
    target = tmp_path / "target"
    target.mkdir()

    assert grpc_client._download_on_local("subdir", target_dir=str(target)) == []


def test_download_on_local_rejects_non_string_list(grpc_client, tmp_path):
    with pytest.raises(ValueError, match="should only contain strings"):
        grpc_client._download_on_local(["a", 1], target_dir=str(tmp_path))


def test_download_on_local_rejects_unsupported_type(grpc_client, tmp_path):
    with pytest.raises(ValueError, match="is not supported"):
        grpc_client._download_on_local(1, target_dir=str(tmp_path))


def test_download_from_remote_rejects_non_string_list(grpc_client, tmp_path):
    with pytest.raises(ValueError, match="should only contain strings"):
        grpc_client._download_from_remote(["a", 1], target_dir=str(tmp_path))


def test_download_from_remote_rejects_unsupported_type(grpc_client, tmp_path):
    with pytest.raises(ValueError, match="is not supported"):
        grpc_client._download_from_remote(1, target_dir=str(tmp_path))


# ``os.path.normpath`` returns backslash paths on Windows, which this POSIX
# remote-path check does not split.
@requires("nowindows")
@pytest.mark.parametrize(
    ("path", "match"),
    [
        ("/abs/file.rst", "Absolute paths"),
        ("C:/file.rst", "Drive-letter paths"),
        ("../escape.rst", "Parent directory references"),
        (".", "is invalid"),
    ],
)
def test_validate_remote_relative_path_rejects(path, match):
    with pytest.raises(ValueError, match=match):
        MapdlGrpc._validate_remote_relative_path(path)


def test_validate_files_rejects_non_string_extension(grpc_client):
    with pytest.raises(TypeError, match="must be a string"):
        grpc_client._validate_files("file", extension=1)


# Raw transfers through the gRPC stub


def test_download_uses_target_name_when_no_output_name(
    grpc_client, monkeypatch, tmp_path
):
    saved = Mock(return_value=10)
    monkeypatch.setattr("ansys.mapdl.core._mapdl_grpc.files.save_chunks_to_file", saved)
    monkeypatch.chdir(tmp_path)

    grpc_client._download("file.txt")

    assert saved.call_args.args[1] == "file.txt"


@pytest.mark.parametrize(
    "call",
    [
        lambda m: m._download("file.txt"),
        lambda m: m._download_as_raw("file.txt"),
    ],
)
def test_transfers_need_an_initialized_stub(grpc_client, call):
    grpc_client._stub = None

    with pytest.raises(MapdlRuntimeError, match="stub not initialized"):
        call(grpc_client)


def test_upload_needs_an_initialized_stub(grpc_client, tmp_path):
    local_file = tmp_path / "file.txt"
    local_file.write_text("data")
    grpc_client._stub = None

    with pytest.raises(MapdlRuntimeError, match="stub not initialized"):
        grpc_client.upload(str(local_file), progress_bar=False)


def test_upload_raises_when_nothing_is_uploaded(grpc_client, tmp_path):
    local_file = tmp_path / "file.txt"
    local_file.write_text("data")
    grpc_client._stub.UploadFile.return_value = SimpleNamespace(length=0)

    with pytest.raises(IOError, match="File failed to upload"):
        grpc_client.upload(str(local_file), progress_bar=False)


def test_upload_raw_raises_on_partial_upload(grpc_client):
    grpc_client._stub.UploadFile.return_value = SimpleNamespace(length=1)

    with pytest.raises(IOError, match="Raw Bytes failed to upload"):
        grpc_client._upload_raw(b"data", "file.txt")


# ``list_error_file``


def test_list_error_file_local(grpc_client, tmp_path):
    grpc_client._local = True
    error_file = tmp_path / "file.err"
    error_file.write_text("*** ERROR ***")
    grpc_client._error_files = Mock(return_value=(error_file, []))

    assert grpc_client.list_error_file() == "*** ERROR ***"


@pytest.mark.parametrize("local", [True, False])
def test_list_error_file_returns_none_without_error_file(grpc_client, local):
    grpc_client._local = local
    grpc_client._error_files = Mock(return_value=(None, []))

    assert grpc_client.list_error_file() is None


def test_list_error_file_remote_exited(grpc_client):
    grpc_client._exited = True

    with pytest.raises(MapdlExitedError, match="Cannot list error file"):
        grpc_client.list_error_file()


def test_list_error_file_remote(grpc_client):
    grpc_client._error_files = Mock(return_value=(Path("file0.err"), []))
    grpc_client._download_as_raw = Mock(return_value=b"*** ERROR ***")

    assert grpc_client.list_error_file() == "*** ERROR ***"
    grpc_client._download_as_raw.assert_called_once_with("file0.err")


# ``_distributed_result_file``


def _distributed(monkeypatch, value):
    monkeypatch.setattr(MapdlGrpc, "_distributed", value)


def test_distributed_result_file_none_when_not_distributed(grpc_client, monkeypatch):
    _distributed(monkeypatch, False)

    assert grpc_client._distributed_result_file is None


@pytest.mark.parametrize("inquire", [Mock(return_value=""), Mock(side_effect=OSError)])
def test_distributed_result_file_falls_back_to_jobname(
    grpc_client, monkeypatch, tmp_path, inquire
):
    _distributed(monkeypatch, True)
    monkeypatch.setattr(MapdlGrpc, "jobname", "job1")
    grpc_client.inquire = inquire
    (tmp_path / "job1_0.rst").write_text("result")

    assert grpc_client._distributed_result_file == tmp_path / "job1_0.rst"


@pytest.mark.parametrize("exists", [True, False])
def test_distributed_result_file_prioritizes_thermal(
    grpc_client, monkeypatch, tmp_path, exists
):
    _distributed(monkeypatch, True)
    grpc_client.inquire = Mock(return_value="file")
    grpc_client._prioritize_thermal = True
    if exists:
        (tmp_path / "file0.rth").write_text("result")
        assert grpc_client._distributed_result_file == tmp_path / "file0.rth"
    else:
        with pytest.raises(FileNotFoundError, match="Thermal Result not available"):
            grpc_client._distributed_result_file


def test_distributed_result_file_thermal_only(grpc_client, monkeypatch, tmp_path):
    _distributed(monkeypatch, True)
    grpc_client.inquire = Mock(return_value="file")
    (tmp_path / "file0.rth").write_text("result")

    assert grpc_client._distributed_result_file == tmp_path / "file0.rth"


# ``_stream_input`` and ``_flush_stored``


def test_stream_input_uses_jobname_when_only_ext_given(grpc_client):
    grpc_client._get_file_name = Mock(side_effect=ValueError("stop"))

    with pytest.raises(ValueError, match="stop"):
        grpc_client._stream_input(ext="inp")

    grpc_client._get_file_name.assert_called_once_with(fname="file", ext="inp")


def test_stream_input_rejects_non_integer_line(grpc_client):
    grpc_client._get_file_name = Mock(return_value="file.inp")

    with pytest.raises(ValueError, match="Only integers are supported"):
        grpc_client._stream_input("file.inp", line="LABEL")


def test_stream_input_cdread_all_needs_iges_archive(grpc_client, monkeypatch):
    grpc_client._get_file_name = Mock(return_value="file.cdb")
    monkeypatch.setattr(MapdlGrpc, "_get_time_step_stream", lambda self, value: 200)

    with pytest.raises(ValueError, match="'fnamei' argument"):
        grpc_client._stream_input("file.cdb", orig_cmd="CDREAD", cd_read_option="ALL")


def test_stream_input_local_ignores_missing_temporary_files(
    grpc_client, monkeypatch, tmp_path, capsys
):
    grpc_client._local = True
    grpc_client._get_file_name = Mock(return_value="file.inp")
    grpc_client._get_file_path = Mock(return_value="file.inp")
    monkeypatch.setattr(MapdlGrpc, "_get_time_step_stream", lambda self, value: 200)
    monkeypatch.setattr(
        "ansys.mapdl.core._mapdl_grpc.input.random_string", lambda: "id"
    )

    def _run(request, metadata):
        # MAPDL writes the output file, then the client deletes both files.
        (tmp_path / "_input_tmp_id_.out").write_text("output")
        return []

    grpc_client._stub.InputFileS.side_effect = _run
    remove = Mock(side_effect=OSError)
    monkeypatch.setattr("ansys.mapdl.core._mapdl_grpc.input.os.remove", remove)

    out = grpc_client._stream_input(
        "file.inp", dir_=str(tmp_path), verbose=False, orig_cmd="/INP"
    )

    assert out == "output"
    assert remove.call_count == 2
    assert capsys.readouterr().out == ""


def test_stream_input_prints_cdread_all_output_when_verbose(
    grpc_client, monkeypatch, capsys
):
    grpc_client._get_file_name = Mock(return_value="file.cdb")
    monkeypatch.setattr(MapdlGrpc, "_get_time_step_stream", lambda self, value: 200)
    grpc_client._upload_raw = Mock()
    grpc_client._stub.InputFileS.return_value = []
    grpc_client._download_as_raw = Mock(return_value=b"CDREAD output")
    grpc_client.slashdelete = Mock()
    grpc_client.list_files = Mock(return_value=[])

    out = grpc_client._stream_input(
        "file.cdb",
        verbose=True,
        orig_cmd="CDREAD",
        cd_read_option="ALL",
        fnamei="file.iges",
    )

    assert out == "CDREAD output"
    assert "CDREAD output" in capsys.readouterr().out


def test_flush_stored_regenerates_colliding_tmp_name_and_warns_on_cleanup(
    grpc_client, monkeypatch
):
    grpc_client._store_commands = True
    grpc_client._stored_commands = ["/PREP7"]
    grpc_client._stream_input = Mock(return_value="LINE=       0\nok")
    grpc_client._raise_errors = Mock()
    names = iter(["first", "second"])
    monkeypatch.setattr(
        "ansys.mapdl.core._mapdl_grpc.input.random_string", lambda: next(names)
    )
    isfile = Mock(side_effect=[True, False])
    monkeypatch.setattr("ansys.mapdl.core._mapdl_grpc.input.os.path.isfile", isfile)
    monkeypatch.setattr(
        "ansys.mapdl.core._mapdl_grpc.input.os.remove",
        Mock(side_effect=PermissionError),
    )
    opened = MagicMock()
    monkeypatch.setattr("builtins.open", opened)

    grpc_client._flush_stored()

    assert opened.call_args.args[0].endswith("tmp_second.inp")
    grpc_client._log.warning.assert_called_once()


# Queries


def test_get_value_needs_an_initialized_stub(grpc_client):
    grpc_client._stub = None

    with pytest.raises(MapdlRuntimeError, match="stub not initialized"):
        grpc_client._get("NODE", 1, "U", "X")


def test_get_value_raises_when_fallback_returns_nothing(grpc_client):
    grpc_client._stub.Get.return_value = SimpleNamespace(type=0)
    grpc_client.run = Mock(return_value="")

    with pytest.raises(MapdlError, match="Error when processing"):
        grpc_client._get("NODE", 1, "U", "X")


def test_get_array_from_service_waits_for_the_lock(grpc_client, monkeypatch):
    grpc_client._vget_lock = True

    def _release(_):
        grpc_client._vget_lock = False

    monkeypatch.setattr(grpc_queries.time, "sleep", _release)
    monkeypatch.setattr(grpc_queries, "parse_chunks", Mock(return_value=np.ones(2)))

    out = grpc_client._get_array_from_service("NODE", "", "U", "X", "", "", "")

    assert np.array_equal(out, np.ones(2))
    assert grpc_client._vget_lock is False


def test_get_array_from_service_needs_an_initialized_stub(grpc_client):
    grpc_client._stub = None

    with pytest.raises(MapdlRuntimeError, match="stub not initialized"):
        grpc_client._get_array_from_service("NODE", "", "U", "X", "", "", "")

    assert grpc_client._vget_lock is False


def test_scalar_param_needs_an_initialized_stub(grpc_client):
    grpc_client._stub = None

    with pytest.raises(MapdlRuntimeError, match="stub not initialized"):
        grpc_client.scalar_param("ARG1")


def test_param_and_var_return_the_service_values(grpc_client):
    grpc_client._stub.GetParameter.return_value = SimpleNamespace(val=[1.0])
    grpc_client._stub.GetVariable.return_value = SimpleNamespace(val=[2.0])

    assert grpc_client.Param("ARG1") == [1.0]
    assert grpc_client.Var(2) == [2.0]


def test_db_is_created_once(grpc_client, monkeypatch):
    db = Mock()
    monkeypatch.setattr("ansys.mapdl.core.database.MapdlDb", Mock(return_value=db))

    assert grpc_client.db is db
    assert grpc_client.db is db
    db.start.assert_called_once_with()


def _matrix_info(mtype):
    return SimpleNamespace(stype=5, objtype=mtype, size1=2, size2=3)


def test_mat_data_dense(grpc_client, monkeypatch):
    pytest.importorskip("scipy")
    grpc_client._data_info = Mock(return_value=_matrix_info(2))
    values = np.arange(6, dtype=np.float64)
    monkeypatch.setattr(grpc_queries, "parse_chunks", Mock(return_value=values))

    out = grpc_client._mat_data("K")

    assert np.array_equal(out, np.transpose(np.reshape(values, (3, 2))))


@pytest.mark.parametrize("raw", [True, False])
def test_mat_data_sparse(grpc_client, raw):
    pytest.importorskip("scipy")
    grpc_client._data_info = Mock(return_value=_matrix_info(3))
    vectors = {
        "K::ROWS": np.array([0, 1, 2]),
        "K::COLS": np.array([0, 2]),
        "K::VALS": np.array([1.0, 2.0]),
    }
    grpc_client._vec_data = Mock(side_effect=vectors.get)

    out = grpc_client._mat_data("K", raw=raw)

    if raw:
        assert out[3] == (2, 3)
        assert np.array_equal(out[0], vectors["K::VALS"])
    else:
        assert out.shape == (2, 3)
        assert out[1, 2] == 2.0


def test_mat_data_rejects_unknown_matrix_type(grpc_client):
    pytest.importorskip("scipy")
    grpc_client._data_info = Mock(return_value=_matrix_info(9))

    with pytest.raises(ValueError, match='Invalid matrix type "9"'):
        grpc_client._mat_data("K")
