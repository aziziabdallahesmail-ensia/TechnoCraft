"""Submission generation entry point; requires a validated model and official template."""

from pathlib import Path

from backend.app.config import OUTPUTS_DIR, RAW_DIR


def make_submission(
    template_path: Path,
    predictions_path: Path,
    output_path: Path | None = None,
) -> Path:
    if not template_path.is_file():
        raise FileNotFoundError(f"Submission template not found: {template_path}")
    if not predictions_path.is_file():
        raise FileNotFoundError(f"Validated predictions not found: {predictions_path}")

    raise NotImplementedError(
        "Map validated predictions to the official template schema before release."
    )


def main() -> None:
    template = RAW_DIR / "y_pred_anomalies_template.csv"
    predictions = OUTPUTS_DIR / "predictions.csv"
    make_submission(template, predictions)


if __name__ == "__main__":
    main()
