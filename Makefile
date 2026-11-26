.PHONY: setup pipeline run test

PYTHON ?= python

setup:
	$(PYTHON) -m pip install -r backend/requirements.txt

pipeline:
	$(PYTHON) -m backend.pipeline.run_pipeline

run:
	$(PYTHON) -m uvicorn backend.app.main:app --reload

test:
	$(PYTHON) -m pytest backend/tests
