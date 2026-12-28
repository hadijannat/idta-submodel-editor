"""Temporary artifacts passed from the conformance router to the engine."""

from pathlib import Path
from unittest.mock import patch

import pytest

from app.errors import APIError, ErrorCode
from app.routers import conformance
from app.services.conformance import ConformanceResult


@pytest.mark.parametrize(
    ("format_name", "suffix"), [("json", ".json"), ("aasx", ".aasx")]
)
def test_engine_sees_the_expected_artifact_during_the_call_only(format_name, suffix):
    payload = b"example content"

    def check(path, selected):
        assert selected == format_name
        assert path.suffix == suffix
        assert path.read_bytes() == payload
        return ConformanceResult(True, [], [], "test", 1, selected)

    with patch.object(
        conformance, "run_conformance_check", side_effect=check
    ) as engine:
        result = conformance._to_response(format_name, payload)

    assert result.passed and result.format == format_name
    assert not engine.call_args.args[0].exists()


def test_unknown_format_is_rejected_before_creating_a_file():
    with (
        patch.object(conformance, "tempfile") as files,
        patch.object(conformance, "run_conformance_check") as engine,
        pytest.raises(APIError) as error,
    ):
        files.NamedTemporaryFile.side_effect = AssertionError(
            "Unexpected temporary file"
        )
        conformance._to_response("xml", b"example content")  # type: ignore[arg-type]

    assert error.value.code == ErrorCode.INVALID_FILE_TYPE
    files.NamedTemporaryFile.assert_not_called()
    engine.assert_not_called()


def test_partial_write_is_removed(tmp_path: Path):
    artifact = tmp_path / "partial.json"
    with patch.object(conformance, "tempfile") as files:
        output = files.NamedTemporaryFile.return_value.__enter__.return_value
        output.name = str(artifact)
        artifact.write_bytes(b"{")
        output.write.side_effect = OSError("write failed")
        with pytest.raises(OSError, match="write failed"):
            conformance._to_response("json", b"{}")

    assert not artifact.exists()


def test_engine_failure_removes_artifact_and_preserves_api_error():
    failure = APIError(ErrorCode.INVALID_FILE_TYPE, "Invalid example")
    with (
        patch.object(
            conformance, "run_conformance_check", side_effect=failure
        ) as engine,
        pytest.raises(APIError) as error,
    ):
        conformance._to_response("aasx", b"example content")

    assert error.value is failure
    assert not engine.call_args.args[0].exists()
