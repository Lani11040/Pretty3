from pathlib import Path

import pymysql
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import storage
from .conversions import router

app = FastAPI(title="Pretty3")
app.include_router(router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if not request.url.path.startswith("/api/conversions"):
        return await request_validation_exception_handler(request, exc)
    field = exc.errors()[0]["loc"][-1]
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "INVALID_INPUT",
                "field": field,
                "message": "필수 항목과 입력 형식을 확인해 주세요.",
            }
        },
    )


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/health/db")
def database_health():
    try:
        with storage.connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT id FROM conversions LIMIT 0")
    except (OSError, pymysql.MySQLError) as exc:
        raise HTTPException(503, "MySQL 설정 및 conversions 테이블을 확인하세요.") from exc
    return {"status": "ok"}


frontend = Path(__file__).resolve().parents[1] / "frontend"
app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
