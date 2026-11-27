PORT ?= 8000
PY = .venv/bin/python

.PHONY: setup ui predict evaluate test run dev-api dev-ui notebooks

setup:            ## create venv + install backend and frontend dependencies
	python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
	cd frontend && npm install --no-audit --no-fund

ui:               ## build the web interface (served by the backend)
	cd frontend && npm run build

predict:          ## run the full pipeline -> outputs/y_pred_anomalies.csv
	cd backend && ../$(PY) -m app.pipeline.run

evaluate:         ## validation, alternatives, ablations + held-out TEST metrics -> docs/MODEL_REPORT.md, docs/TEST_METRICS.md
	cd backend && ../$(PY) -m app.pipeline.evaluation && ../$(PY) -m app.pipeline.holdout

notebooks:        ## benchmark every anomaly / forecasting model, select the winners -> artifacts/model_selection.json (~30 min)
	.venv/bin/pip install -q -r notebooks/requirements.txt
	cd notebooks && ../.venv/bin/jupyter-nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=3600 \
		01_anomaly_detection_benchmark.ipynb 02_forecasting_benchmark.ipynb

test:             ## automated guarantees (determinism, grounding, privacy, wording)
	cd backend && ../$(PY) -m pytest -q

run:              ## serve API + UI on http://127.0.0.1:$(PORT)
	cd backend && ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port $(PORT)

dev-api:          ## backend with auto-reload
	cd backend && ../.venv/bin/uvicorn app.main:app --reload --port $(PORT)

dev-ui:           ## frontend dev server (proxy to the API)
	cd frontend && SATIM_API_URL=http://127.0.0.1:$(PORT) npm run dev
