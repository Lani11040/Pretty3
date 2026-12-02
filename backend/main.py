import os
from pathlib import Path

import pymysql
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="Pretty3")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/health/db")
def database_health():
    try:
        with pymysql.connect(
            host=os.getenv("PRETTY3_DB_HOST", "127.0.0.1"),
            port=int(os.getenv("PRETTY3_DB_PORT", "3306")),
            user=os.environ["PRETTY3_DB_USER"],
            password=os.environ["PRETTY3_DB_PASSWORD"],
            database=os.getenv("PRETTY3_DB_NAME", "pretty3_dev"),
            connect_timeout=3,
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT id FROM conversions LIMIT 0")
    except (KeyError, ValueError, pymysql.MySQLError) as exc:
        raise HTTPException(503, "MySQL 설정 및 conversions 테이블을 확인하세요.") from exc
    return {"status": "ok"}


frontend = Path(__file__).resolve().parents[1] / "frontend"
app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
