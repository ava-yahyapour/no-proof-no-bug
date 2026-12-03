from main import main
from tests.fixtures.build_toy_cases import build


def test_demo_runs_one_case_with_fake_model(tmp_path, capsys) -> None:
    build()

    output = main(
        [
            "--case",
            "case_001",
            "--config",
            "configs/default.yaml",
            "--fake-model",
            "--no-color",
            "--results-dir",
            str(tmp_path),
        ]
    )

    text = capsys.readouterr().out
    assert output.is_dir()
    assert "=== CHANGE ===" in text
    assert "=== SUSPECTED BUGS ===" in text
    assert "=== VERIFICATION ===" in text
    assert "=== FINAL VERIFIED REPORT ===" in text
    assert "SUPPORTED:" in text
