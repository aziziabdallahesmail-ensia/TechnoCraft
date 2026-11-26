<<<<<<< HEAD
# TechnoCraft
=======
# SATIM Platform

Local-first scaffold for reproducible transaction monitoring. Raw source files are
kept unchanged; derived tables belong in `data/processed/`. The supplied training
CSVs are copied into `data/raw/` and are excluded from version control.

## Quick start

From this directory:

```powershell
make setup
make pipeline
make run
make test
```

On Windows without `make`, run the equivalent commands:

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt
.\.venv\Scripts\python -m backend.pipeline.run_pipeline
.\.venv\Scripts\python -m uvicorn backend.app.main:app --reload
.\.venv\Scripts\python -m pytest backend\tests
```

The pipeline currently ingests, cleans, and stores the supplied training data and
merchant features in DuckDB and Parquet. It does **not** invent or emit anomaly
predictions: a validated detector and the official submission template are needed
before `outputs/y_pred_anomalies.csv` can be generated. `make_submission.py` checks
for those inputs and fails explicitly when they are absent.

The API health endpoint is available at `http://127.0.0.1:8000/health`. Raw CSVs
must remain unmodified. `masked_pan` is removed during ingestion and never written
to processed artifacts. The EDA notebook remains outside the application import
path; move or copy notebooks into `notebooks/` for project-specific analysis.

See `docs/` for architecture and pending decision records. A real decision log
needs the repository's commit history; this workspace did not contain Git metadata
when the scaffold was created.
>>>>>>> master
