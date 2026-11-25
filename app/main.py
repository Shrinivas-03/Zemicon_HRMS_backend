from fastapi import FastAPI

app = FastAPI(title="Zemicon Workspace API")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
