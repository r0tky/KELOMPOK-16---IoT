from fastapi import FastAPI, Request, Response

app = FastAPI(title="Lab 5 IoT HTTP Benchmark Server")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/sensor/water", status_code=201)
async def ingest_water(request: Request) -> dict[str, object]:
    body = await request.body()
    return {"ok": True, "bytes": len(body)}


@app.post("/sensor/water/close", status_code=201)
async def ingest_water_close(request: Request, response: Response) -> dict[str, object]:
    body = await request.body()
    response.headers["Connection"] = "close"
    return {"ok": True, "bytes": len(body)}
