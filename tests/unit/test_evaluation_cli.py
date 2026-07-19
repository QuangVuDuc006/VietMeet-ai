from pathlib import Path

import pytest

from evaluation.cli import main


def test_manifest_validation_failure_returns_nonzero_without_loading_model(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("{}\n", encoding="utf-8")

    exit_code = main(
        [
            "--manifest",
            str(manifest),
            "--output-dir",
            str(tmp_path / "artifacts"),
        ]
    )

    assert exit_code == 2
    captured = capsys.readouterr()
    assert "Manifest validation failed" in captured.err
    assert "missing_field" in captured.err
    assert not (tmp_path / "artifacts").exists()
