import logging
import re
from decimal import Decimal
from typing import Annotated, Literal

import pymysql
from fastapi import APIRouter, Depends, Form, HTTPException, Path, Request, Response, UploadFile

from . import storage
from .conversion.outline import InvalidDrawing, convert_image

router = APIRouter(prefix="/api/conversions", tags=["STL"])
logger = logging.getLogger(__name__)
MAX_FILE_BYTES = 5 * 1024 * 1024
Flag = Literal["true", "false"]


def error(status: int, code: str, message: str, field: str | None = None):
    return HTTPException(status, {"code": code, "field": field, "message": message})


def dimension(name: str, value: str) -> Decimal:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,3})?", value):
        raise error(422, "INVALID_INPUT", "소수 셋째 자리까지 숫자로 입력해 주세요.", name)
    number = Decimal(value)
    if not 0 < number < 1_000_000:
        raise error(422, "INVALID_INPUT", "0.001~999999.999mm 범위로 입력해 주세요.", name)
    return number


async def check_form(request: Request):
    # Inspect the cached form before an empty option can be treated as its default.
    form = await request.form()
    for field in form:
        if field != "file" and not isinstance(form[field], str):
            raise error(422, "INVALID_INPUT", "그림은 file 항목에 한 장만 올려 주세요.", "file")
        if len(form.getlist(field)) != 1 or form[field] == "":
            raise error(422, "INVALID_INPUT", "빈 값이나 중복된 항목을 확인해 주세요.", field)


@router.post("", status_code=201, dependencies=[Depends(check_form)])
def create_conversion(
    file: UploadFile,
    width_mm: Annotated[str, Form(description="가로 길이 (mm)")],
    height_mm: Annotated[str | None, Form(description="비율 유지를 끌 때만 입력 (mm)")] = None,
    thickness_mm: Annotated[str, Form()] = "3",
    keep_aspect_ratio: Annotated[Flag, Form()] = "true",
    keyring_enabled: Annotated[Flag, Form()] = "false",
    auto_correct: Annotated[Flag, Form(description="손그림 자동 보정")] = "false",
):
    keep_ratio = keep_aspect_ratio == "true"
    keyring = keyring_enabled == "true"
    if keep_ratio and height_mm is not None:
        raise error(
            422, "INVALID_INPUT", "비율 유지가 켜져 있으면 세로를 생략해 주세요.", "height_mm"
        )
    if not keep_ratio and height_mm is None:
        raise error(422, "INVALID_INPUT", "비율 유지가 꺼져 있으면 세로가 필요합니다.", "height_mm")
    width = dimension("width_mm", width_mm)
    height = dimension("height_mm", height_mm) if height_mm is not None else None
    thickness = dimension("thickness_mm", thickness_mm)
    filename = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not filename or len(filename) > 255 or "\x00" in filename:
        raise error(422, "INVALID_INPUT", "파일명을 확인해 주세요.", "file")
    data = file.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise error(413, "FILE_TOO_LARGE", "5 MiB 이하의 그림을 선택해 주세요.", "file")
    if not data:
        raise error(422, "INVALID_IMAGE", "빈 파일입니다.", "file")

    try:
        result = convert_image(data, width, height, thickness, keyring, auto_correct == "true")
    except InvalidDrawing as exc:
        status = 415 if exc.code == "UNSUPPORTED_FORMAT" else 422
        raise error(status, exc.code, str(exc), exc.field) from exc
    except Exception as exc:
        logger.exception("STL conversion failed")
        raise error(500, "CONVERSION_FAILED", "그림을 변환하지 못했습니다.") from exc

    try:
        conversion_id = storage.save_conversion(filename, result, keep_ratio, keyring)
    except (OSError, pymysql.MySQLError) as exc:
        raise error(
            503, "STORAGE_UNAVAILABLE", "결과를 저장할 수 없습니다. 잠시 후 다시 시도해 주세요."
        ) from exc
    return {
        "id": conversion_id,
        "filename": f"pretty3-{conversion_id}.stl",
        "size_bytes": len(result.stl),
        "width_mm": float(result.width_mm),
        "height_mm": float(result.height_mm),
        "thickness_mm": float(result.thickness_mm),
        "download_url": f"/api/conversions/{conversion_id}/download",
        "warnings": result.warnings,
    }


@router.get(
    "/{id}/download",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def download(result_id: Annotated[str, Path(alias="id")]):
    if not re.fullmatch(r"[0-9]{1,20}", result_id) or not 0 < int(result_id) < 2**64:
        raise error(422, "INVALID_INPUT", "결과 번호를 확인해 주세요.", "id")
    conversion_id = int(result_id)
    try:
        data = storage.read_conversion(conversion_id)
    except (OSError, pymysql.MySQLError) as exc:
        raise error(503, "STORAGE_UNAVAILABLE", "저장소에 연결할 수 없습니다.") from exc
    if data is None:
        raise error(404, "RESULT_NOT_FOUND", "결과가 없거나 7일이 지났습니다. 다시 변환해 주세요.")
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="pretty3-{conversion_id}.stl"',
            "Cache-Control": "private, no-store",
        },
    )
