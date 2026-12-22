"""Convert a flat, high-contrast logo to a solid STL in millimetres."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO

import cv2
import numpy as np
import shapely
import trimesh
from PIL import Image, ImageOps
from shapely.affinity import scale, translate
from shapely.geometry import Point, Polygon


class InvalidDrawing(ValueError):
    def __init__(self, code, message, field="file"):
        super().__init__(message)
        self.code = code
        self.field = field


@dataclass
class Conversion:
    stl: bytes
    width_mm: Decimal
    height_mm: Decimal
    thickness_mm: Decimal


def _foreground(data: bytes) -> np.ndarray:
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8")):
        raise InvalidDrawing("UNSUPPORTED_FORMAT", "PNG 또는 JPG 파일을 선택해 주세요.")
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if image.width * image.height > 16_000_000 or max(image.size) > 8192:
                raise InvalidDrawing("INVALID_IMAGE", "그림의 해상도를 줄여 주세요.")
            image = ImageOps.exif_transpose(image)
            if "A" in image.getbands() or "transparency" in image.info:
                alpha = np.asarray(image.convert("RGBA").getchannel("A"))
                if alpha.min() < 128:
                    return cv2.threshold(alpha, 127, 255, cv2.THRESH_BINARY)[1]
            gray = np.asarray(image.convert("L"))
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise InvalidDrawing("INVALID_IMAGE", "손상된 그림입니다. 다시 선택해 주세요.") from exc

    if gray.min() == gray.max():
        raise InvalidDrawing("NO_CONTOUR", "그림과 배경을 구분할 수 없습니다.")
    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]


def _outline(mask: np.ndarray):
    # Reject very noisy masks before allocating a contour for every speck.
    if np.count_nonzero(mask[:, 1:] != mask[:, :-1]) > 250_000:
        raise InvalidDrawing("INVALID_IMAGE", "그림이 너무 복잡합니다. 배경을 정리해 주세요.")
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise InvalidDrawing("NO_CONTOUR", "그림의 윤곽을 찾지 못했습니다.")
    if len(contours) > 512 or sum(map(len, contours)) > 30_000:
        raise InvalidDrawing("INVALID_IMAGE", "더 단순한 윤곽의 그림을 사용해 주세요.")

    polygons = []
    for index, contour in enumerate(contours):
        if hierarchy[0, index, 3] != -1 or len(contour) < 3:
            continue
        holes = []
        child = hierarchy[0, index, 2]
        while child != -1:
            holes.append(contours[child][:, 0, :])
            child = hierarchy[0, child, 0]
        polygon = Polygon(contour[:, 0, :], holes)
        polygons.append(polygon if polygon.is_valid else polygon.buffer(0))
    shape = shapely.union_all(polygons)
    if shape.is_empty or shape.area == 0:
        raise InvalidDrawing("NO_CONTOUR", "면적이 있는 그림을 사용해 주세요.")
    return shape


def convert_image(
    data: bytes,
    width_mm: Decimal,
    height_mm: Decimal | None,
    thickness_mm: Decimal,
    keyring_enabled: bool,
) -> Conversion:
    outline = _outline(_foreground(data))
    left, top, right, bottom = outline.bounds
    if height_mm is None:
        # OpenCV reports pixel centres. A run from x=0 to x=99 spans 100 pixels.
        pixel_width = Decimal(str(right - left + 1))
        pixel_height = Decimal(str(bottom - top + 1))
        height_mm = (width_mm * pixel_height / pixel_width).quantize(
            Decimal("0.001"), rounding=ROUND_HALF_UP
        )
        if not 0 < height_mm < 1_000_000:
            raise InvalidDrawing(
                "INVALID_INPUT", "자동 계산된 세로 길이가 범위를 벗어났습니다.", "width_mm"
            )

    sx = float(width_mm) / (right - left)
    sy = float(height_mm) / (bottom - top)
    # Remove padding in pixel space so it cannot affect floating-point triangulation.
    body = translate(outline, xoff=-left, yoff=-bottom)
    body = scale(body, xfact=sx, yfact=-sy, origin=(0, 0))
    if keyring_enabled:
        # Provisional placement: diameter 4 mm, 1 mm below the upper edge.
        hole = Point(float(width_mm) / 2, float(height_mm) - 3).buffer(2, quad_segs=24)
        if not body.contains_properly(hole):
            raise InvalidDrawing(
                "KEYRING_NOT_FIT", "키링 구멍을 넣을 공간이 부족합니다.", "keyring_enabled"
            )
        body = body.difference(hole)

    solids = [
        trimesh.creation.extrude_polygon(part, height=float(thickness_mm), engine="earcut")
        for part in shapely.get_parts(body)
    ]
    mesh = trimesh.util.concatenate(solids)
    if not mesh.is_volume:
        raise InvalidDrawing("INVALID_IMAGE", "윤곽이 겹칩니다. 더 선명한 그림을 사용해 주세요.")
    return Conversion(mesh.export(file_type="stl"), width_mm, height_mm, thickness_mm)
