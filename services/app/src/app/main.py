from fastapi import FastAPI

app = FastAPI(
    title="Py Online Shop",
    version="0.1.0",
)


@app.get("/health", tags=["Health"])
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
