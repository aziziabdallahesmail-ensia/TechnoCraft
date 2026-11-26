"""FastAPI application entry point."""

from fastapi import FastAPI

app = FastAPI(title="SATIM Platform", version="0.1.0")


@app.get("/health", tags=["overview"])
def health() -> dict[str, str]:
    return {"status": "ok"}
