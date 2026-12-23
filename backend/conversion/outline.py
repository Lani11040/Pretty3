"""Convert a flat drawing (logo, hand drawing, keyring) to a solid STL in millimetres."""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO

import cv2
import numpy as np
import shapely
import trimesh
from PIL import Image, ImageOps
from shapely.affinity import scale, translate
from shapely.geometry import LineString, Point, Polygon

# Provisional values for development and tests. The printer, nozzle and material decide
# the real limits, so the team confirms them with test prints (docs/week5-test-report.md).
MIN_FEATURE_MM = 0.8  # thinnest line treated as printable
GAP_CLOSE_MM = 1.0  # largest hand-drawing gap joined by auto correction
STROKE_MM = 2.5  # lines thinner than this are hand-drawn strokes whose gaps may be joined
SMOOTH_MM = 0.08  # outline smoothing tolerance with auto correction
SIMPLIFY_MM = 0.02  # outline tolerance without auto correction
MAX_SIMPLIFY_MM = 0.1  # simplification never moves an outline further than this
NOISE_RATIO = 0.01  # specks under 1% of the drawing size ...
NOISE_MAX_MM = 0.5  # ... and under 0.5 mm when printed are removed
SIGNIFICANT_RATIO = 0.01  # components under 1% of the largest do not define the size
MIN_CONTRAST = 24  # grey levels between drawing and background
MIN_SEPARATION = 0.6  # Otsu between-class variance share; photos score lower
AMBIGUOUS_SEPARATION = 0.85  # required when the image corners disagree on the background
MAX_MIDTONES = 0.1  # share of pixels between the two tones; clean drawings stay near 0.01

WORK_KERNEL_PX = 31  # larger morphology kernels run on a reduced copy
# Auto correction pads the drawing by its largest reach and runs kernels sized in mm, so a
# tiny print of a large image needs huge arrays. Both limits are checked before allocating.
MAX_WORK_PIXELS = 32_000_000  # padded mask cells, twice the image limit
MAX_CORRECTION_PX = 1_000  # stroke detection kernel; caps the smoothing sigma near 32 px

MAX_TRANSITIONS = 250_000
MAX_CONTOURS = 512
MAX_RAW_POINTS = 600_000
MAX_POINTS = 30_000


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
    warnings: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)


def _foreground(data: bytes) -> tuple[np.ndarray, str]:
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8")):
        raise InvalidDrawing("UNSUPPORTED_FORMAT", "PNG 또는 JPG 파일을 선택해 주세요.")
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if image.width * image.height > 16_000_000 or max(image.size) > 8192:
                raise InvalidDrawing("INVALID_IMAGE", "그림의 해상도를 줄여 주세요.")
            image = ImageOps.exif_transpose(image)
            if "A" in image.getbands() or "transparency" in image.info:
                alpha = np.asarray(image.convert("RGBA").getchannel("A"))
                if alpha.max() < 128:
                    raise InvalidDrawing(
                        "NO_CONTOUR", "완전히 투명한 그림입니다. 그림이 보이는 파일을 선택해 주세요."
                    )
                if alpha.min() < 128:
                    return cv2.threshold(alpha, 127, 255, cv2.THRESH_BINARY)[1], "alpha"
            gray = np.asarray(image.convert("L"))
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise InvalidDrawing("INVALID_IMAGE", "손상된 그림입니다. 다시 선택해 주세요.") from exc
    return _separate(gray)


def _separate(gray: np.ndarray) -> tuple[np.ndarray, str]:
    if int(gray.max()) - int(gray.min()) < MIN_CONTRAST:
        raise InvalidDrawing(
            "NO_CONTOUR", "그림과 배경을 구분할 수 없습니다. 단색이거나 대비가 너무 낮은 그림입니다."
        )
    dark = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1] > 0
    values = gray.astype(np.float64)
    share = dark.mean()
    low, high = values[dark].mean(), values[~dark].mean()
    separation = share * (1 - share) * (high - low) ** 2 / values.var()
    # Drawings are two tones plus anti-aliased edges; photos and patterns fill the middle.
    margin = (high - low) / 4
    midtones = ((values > low + margin) & (values < high - margin)).mean()

    # Decide which side is the background from the image edge, not from brightness alone.
    band = max(1, round(min(gray.shape) * 0.02))
    edge = np.ones(gray.shape, bool)
    edge[band:-band, band:-band] = False
    edge_dark = dark[edge].mean()
    corners = (dark[:band, :band], dark[:band, -band:], dark[-band:, :band], dark[-band:, -band:])
    dark_corners = sum(corner.mean() > 0.5 for corner in corners)
    if dark_corners == 4 or (dark_corners == 3 and edge_dark >= 0.6):
        dark_background, certain = True, True
    elif dark_corners == 0 or (dark_corners == 1 and edge_dark <= 0.4):
        # Light corners: a drawing that touches the edges still sits on a light page.
        dark_background, certain = False, True
    else:
        dark_background, certain = False, False

    if (
        separation < MIN_SEPARATION
        or midtones > MAX_MIDTONES
        or (not certain and separation < AMBIGUOUS_SEPARATION)
    ):
        raise InvalidDrawing(
            "BACKGROUND_UNCLEAR",
            "배경과 그림을 구분하기 어렵습니다. 단색 배경 위의 그림이나 투명 PNG를 사용해 주세요.",
        )
    mask = ~dark if dark_background else dark
    return mask.astype(np.uint8) * 255, "light-on-dark" if dark_background else "dark-on-light"


def _mm_per_px(width_mm, height_mm, width_px, height_px) -> float:
    # The smaller scale is used so that thin lines are judged in their thinnest direction.
    per_px = float(width_mm) / width_px
    if height_mm is not None:
        per_px = min(per_px, float(height_mm) / height_px)
    return per_px


def _clean(mask: np.ndarray, width_mm, height_mm):
    """Remove specks and pinholes whose size is small relative to the drawing and the print."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count <= 1:
        raise InvalidDrawing("NO_CONTOUR", "그림의 윤곽을 찾지 못했습니다.")
    areas = stats[1:, cv2.CC_STAT_AREA]
    large = 1 + np.flatnonzero(areas >= areas.max() * SIGNIFICANT_RATIO)
    left = stats[large, cv2.CC_STAT_LEFT]
    top = stats[large, cv2.CC_STAT_TOP]
    width = (left + stats[large, cv2.CC_STAT_WIDTH]).max() - left.min()
    height = (top + stats[large, cv2.CC_STAT_HEIGHT]).max() - top.min()
    per_px = _mm_per_px(width_mm, height_mm, width, height)
    speck = min(NOISE_RATIO * max(width, height), NOISE_MAX_MM / per_px)
    speck_area = max(1.5, speck * speck)

    keep = np.ones(count, bool)
    keep[0] = False
    specks = 1 + np.flatnonzero(areas < speck_area)
    keep[specks] = False
    cleaned = keep[labels]

    # Background regions not connected to the image edge are holes; tiny ones are noise.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        (~cleaned).astype(np.uint8), connectivity=4
    )
    h, w = mask.shape
    x0, y0 = stats[:, cv2.CC_STAT_LEFT], stats[:, cv2.CC_STAT_TOP]
    x1, y1 = x0 + stats[:, cv2.CC_STAT_WIDTH], y0 + stats[:, cv2.CC_STAT_HEIGHT]
    inside = (x0 > 0) & (y0 > 0) & (x1 < w) & (y1 < h)
    pinholes = np.flatnonzero(inside & (stats[:, cv2.CC_STAT_AREA] < speck_area))
    pinholes = pinholes[pinholes > 0]
    if len(pinholes):
        cleaned |= np.isin(labels, pinholes)
    if not cleaned.any():
        raise InvalidDrawing(
            "NO_CONTOUR",
            "그림이 점처럼 작아 잡티로 정리되었습니다. 더 크고 진한 선으로 그린 그림을 사용해 주세요.",
        )
    return cleaned.astype(np.uint8) * 255, len(specks), len(pinholes)


def _crop(mask: np.ndarray, margin: int) -> np.ndarray:
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if not len(rows):
        raise InvalidDrawing("NO_CONTOUR", "그림의 윤곽을 찾지 못했습니다.")
    body = mask[rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1]
    return np.pad(body, margin)


def _extent(mask: np.ndarray) -> tuple[int, int]:
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    if not len(rows):
        raise InvalidDrawing("NO_CONTOUR", "그림의 윤곽을 찾지 못했습니다.")
    return int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1)


def _correction_margin(width_px: int, height_px: int, per_px: float) -> int:
    """Padding that auto correction may grow into, validated before the padded mask exists."""
    margin = int(np.ceil((GAP_CLOSE_MM + MIN_FEATURE_MM) / per_px)) + 2
    cells = (width_px + 2 * margin) * (height_px + 2 * margin)
    if STROKE_MM / per_px > MAX_CORRECTION_PX or cells > MAX_WORK_PIXELS:
        raise InvalidDrawing(
            "INVALID_INPUT",
            "출력 크기에 비해 그림 해상도가 너무 높아 손그림 자동 보정을 할 수 없습니다. "
            "가로 길이를 늘리거나 그림 해상도를 줄이거나 자동 보정을 꺼 주세요.",
            "auto_correct",
        )
    return margin


def _disk(diameter: float) -> np.ndarray:
    size = max(3, int(np.ceil(diameter)) | 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _morph(mask: np.ndarray, operation: int, diameter: float) -> np.ndarray:
    """Morphology whose large kernels run on a reduced copy; only the kernel work is
    reduced, the mask and the measured size keep the original resolution."""
    if diameter <= WORK_KERNEL_PX:
        return cv2.morphologyEx(mask, operation, _disk(diameter))
    factor = WORK_KERNEL_PX / diameter
    small = cv2.resize(mask, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    small = cv2.threshold(small, 127, 255, cv2.THRESH_BINARY)[1]
    small = cv2.morphologyEx(small, operation, _disk(WORK_KERNEL_PX))
    result = cv2.resize(small, mask.shape[::-1], interpolation=cv2.INTER_NEAREST)
    if operation == cv2.MORPH_OPEN:
        # Cover the coarse edge so solid shapes do not leave stroke-like slivers.
        result = cv2.dilate(result, _disk(2 / factor))
    return result


def _thin_ridge(mask: np.ndarray, min_px: float) -> tuple[np.ndarray, np.ndarray]:
    """Centre pixels of strokes narrower than min_px. Corners of thick shapes are not ridges."""
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    ridge = (distance > 0) & (distance >= cv2.dilate(distance, np.ones((3, 3), np.uint8)) - 1e-3)
    widths = 2 * distance - 0.5
    return ridge & (widths < min_px), widths


def _thin_width_mm(mask: np.ndarray, per_px: float) -> float | None:
    min_px = MIN_FEATURE_MM / per_px
    thin, widths = _thin_ridge(mask, min_px)
    # A thin line leaves a connected run of ridge pixels; isolated pixels are bends and joins.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(thin.astype(np.uint8), connectivity=8)
    runs = 1 + np.flatnonzero(stats[1:, cv2.CC_STAT_AREA] >= max(3, min_px / 2))
    if not len(runs):
        return None
    return float(np.percentile(widths[np.isin(labels, runs)], 10)) * per_px


def _correct(mask: np.ndarray, per_px: float) -> tuple[np.ndarray, dict]:
    """Hand-drawing correction: join small gaps, thicken thin strokes, smooth the outline."""
    min_px = MIN_FEATURE_MM / per_px
    gap_px = GAP_CLOSE_MM / per_px
    done = {}

    # Only stroke-like parts are closed, so neighbouring solid shapes are not merged.
    strokes = cv2.subtract(mask, _morph(mask, cv2.MORPH_OPEN, STROKE_MM / per_px))
    if strokes.any() and gap_px >= 2:
        joined = cv2.bitwise_or(mask, _morph(strokes, cv2.MORPH_CLOSE, gap_px))
        before = cv2.connectedComponents(cv2.bitwise_not(mask), connectivity=4)[0]
        after = cv2.connectedComponents(cv2.bitwise_not(joined), connectivity=4)[0]
        if after > before or cv2.connectedComponents(joined)[0] < cv2.connectedComponents(mask)[0]:
            done["gaps"] = True
        mask = joined

    thin, _ = _thin_ridge(mask, min_px)
    if thin.any():
        reach = cv2.distanceTransform(np.where(thin, 0, 255).astype(np.uint8), cv2.DIST_L2, 5)
        thick = cv2.bitwise_or(mask, ((reach <= (min_px + 1) / 2) * 255).astype(np.uint8))
        if np.count_nonzero(thick) > np.count_nonzero(mask):
            done["thickened"] = True
        mask = thick

    sigma = SMOOTH_MM / per_px
    if sigma >= 0.5:
        smooth = (cv2.GaussianBlur(mask, (0, 0), sigma) >= 128).astype(np.uint8) * 255
        changed = np.count_nonzero(smooth != mask)
        if changed > 0.005 * np.count_nonzero(mask):
            done["smoothed"] = True
        mask = smooth
    return mask, done


def _simplify(contour: np.ndarray, tolerance_px: float) -> np.ndarray:
    """approxPolyDP that keeps the leftmost, rightmost, top and bottom points, so
    simplification never changes the measured drawing size."""
    points = contour[:, 0, :]
    if len(points) < 4:
        return contour
    cuts = sorted({int(points[:, 0].argmin()), int(points[:, 0].argmax()),
                   int(points[:, 1].argmin()), int(points[:, 1].argmax())})
    chains = [contour[a : b + 1] for a, b in zip(cuts, cuts[1:])]
    chains.append(np.concatenate([contour[cuts[-1] :], contour[: cuts[0] + 1]]))
    kept = [cv2.approxPolyDP(chain, tolerance_px, False)[:-1] for chain in chains if len(chain) > 1]
    return np.concatenate(kept) if kept else contour


def _contours(mask: np.ndarray, per_px: float, tolerance_mm: float):
    # Reject very noisy masks before allocating a contour for every speck.
    if np.count_nonzero(mask[:, 1:] != mask[:, :-1]) > MAX_TRANSITIONS:
        raise InvalidDrawing("INVALID_IMAGE", "그림이 너무 복잡합니다. 배경을 정리해 주세요.")
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise InvalidDrawing("NO_CONTOUR", "그림의 윤곽을 찾지 못했습니다.")
    if len(contours) > MAX_CONTOURS or sum(map(len, contours)) > MAX_RAW_POINTS:
        raise InvalidDrawing("INVALID_IMAGE", "조각이 너무 많은 그림입니다. 더 단순한 그림을 사용해 주세요.")
    while True:
        simple = [_simplify(contour, tolerance_mm / per_px) for contour in contours]
        if sum(map(len, simple)) <= MAX_POINTS:
            return simple, hierarchy
        tolerance_mm *= 2
        if tolerance_mm > MAX_SIMPLIFY_MM:
            raise InvalidDrawing(
                "INVALID_IMAGE", "윤곽이 너무 복잡합니다. 더 단순하거나 작은 그림을 사용해 주세요."
            )


def _outline(contours, hierarchy, mask: np.ndarray):
    """Build the drawing in pixel-area coordinates.

    OpenCV traces pixel centres. A band of half a pixel around every traced boundary restores
    the pixel squares, so one-pixel lines keep an area and diagonal pixel contacts become a
    shared edge instead of a single touching point. The band of a diagonal edge reaches past
    the pixel squares, so the result is clipped to the pixel extent of the mask.
    """
    pieces = []
    for index, contour in enumerate(contours):
        points = contour[:, 0, :].astype(float)
        if hierarchy[0, index, 3] == -1 and len(points) >= 3:
            # Holes are subtracted separately: in a one-pixel ring the hole is traced through
            # the same pixel centres as the shell, which Polygon(shell, holes) cannot express.
            holes = []
            child = hierarchy[0, index, 2]
            while child != -1:
                if len(contours[child]) >= 3:
                    holes.append(shapely.make_valid(Polygon(contours[child][:, 0, :])))
                child = hierarchy[0, child, 0]
            body = shapely.make_valid(Polygon(points))
            pieces.append(body.difference(shapely.union_all(holes)) if holes else body)
        if len(points) == 1:
            pieces.append(Point(points[0]).buffer(0.5, cap_style="square"))
        elif len(points) == 2:
            pieces.append(LineString(points).buffer(0.5, cap_style="square"))
        else:
            ring = LineString(np.vstack([points, points[:1]]))
            pieces.append(ring.buffer(0.5, join_style="mitre", mitre_limit=2.0))
    rows = np.flatnonzero(mask.any(axis=1))
    cols = np.flatnonzero(mask.any(axis=0))
    extent = shapely.box(cols[0] - 0.5, rows[0] - 0.5, cols[-1] + 0.5, rows[-1] + 0.5)
    shape = shapely.union_all(pieces).intersection(extent)
    parts = [
        part
        for part in shapely.get_parts(shape)
        if part.geom_type == "Polygon" and part.area >= 0.5
    ]
    shape = shapely.MultiPolygon(parts) if len(parts) > 1 else (parts[0] if parts else None)
    if shape is None or shape.is_empty or shape.area == 0:
        raise InvalidDrawing("NO_CONTOUR", "면적이 있는 그림을 사용해 주세요.")
    if not shape.is_valid:
        raise InvalidDrawing(
            "INVALID_GEOMETRY", "윤곽이 스스로 교차해 입체로 만들 수 없습니다. 선이 겹친 부분을 정리해 주세요."
        )
    return shape


def _solid(part: Polygon, thickness: float) -> trimesh.Trimesh:
    """Extrude one polygon. When a hole touches another boundary at a single point, the
    polygon is closed or opened by at most 0.001 mm, the dimension resolution, and the
    result is checked again."""
    last = "triangulation"
    candidates = [part]
    for eps in (1e-4, 1e-3):
        candidates.append(part.buffer(eps, join_style="mitre").buffer(-eps, join_style="mitre"))
        candidates.append(part.buffer(-eps, join_style="mitre"))
    for candidate in candidates:
        try:
            solids = [
                trimesh.creation.extrude_polygon(piece, height=thickness, engine="earcut")
                for piece in shapely.get_parts(candidate)
                if not piece.is_empty and piece.area > 0
            ]
        except Exception:
            last = "triangulation"
            continue
        if not solids:
            continue
        mesh = trimesh.util.concatenate(solids)
        if not mesh.is_watertight:
            last = "watertight"
        elif not mesh.is_winding_consistent:
            last = "winding"
        elif not mesh.volume > 0:
            last = "volume"
        else:
            return mesh
    messages = {
        "triangulation": "윤곽 일부를 삼각형 면으로 나누지 못했습니다. 더 단순한 그림을 사용해 주세요.",
        "watertight": "선이나 구멍이 한 점에서 맞닿아 닫힌 입체를 만들 수 없습니다. "
        "맞닿은 선을 조금 떼거나 손그림 자동 보정을 켜 주세요.",
        "winding": "입체의 면 방향을 맞추지 못했습니다. 윤곽을 단순하게 정리해 주세요.",
        "volume": "부피가 있는 입체를 만들지 못했습니다. 두께와 그림을 확인해 주세요.",
    }
    raise InvalidDrawing("INVALID_GEOMETRY", messages[last])


def convert_image(
    data: bytes,
    width_mm: Decimal,
    height_mm: Decimal | None,
    thickness_mm: Decimal,
    keyring_enabled: bool,
    auto_correct: bool = False,
) -> Conversion:
    raw, background = _foreground(data)
    mask, specks, pinholes = _clean(raw, width_mm, height_mm)
    stats = {"background": background, "specks_removed": specks, "pinholes_filled": pinholes}

    width_px, height_px = _extent(mask)
    per_px = _mm_per_px(width_mm, height_mm, width_px, height_px)
    margin = _correction_margin(width_px, height_px, per_px) if auto_correct else 1
    # Cropping to the drawing makes every later step independent of the outer padding.
    mask = _crop(mask, margin)
    corrections = {}
    if auto_correct:
        mask, corrections = _correct(mask, per_px)
        if not mask.any():
            raise InvalidDrawing(
                "NO_CONTOUR", "자동 보정 후 남은 윤곽이 없습니다. 자동 보정을 끄거나 더 굵은 선을 사용해 주세요."
            )
        width_px, height_px = _extent(mask)
        per_px = _mm_per_px(width_mm, height_mm, width_px, height_px)
    thin_mm = _thin_width_mm(mask, per_px)

    contours, hierarchy = _contours(mask, per_px, SMOOTH_MM if auto_correct else SIMPLIFY_MM)
    outline = _outline(contours, hierarchy, mask)

    left, top, right, bottom = outline.bounds
    # Bounds are pixel edges, so the drawing spans exactly the measured number of pixels.
    span_x, span_y = right - left, bottom - top
    if height_mm is None:
        height_mm = (width_mm * Decimal(str(span_y)) / Decimal(str(span_x))).quantize(
            Decimal("0.001"), rounding=ROUND_HALF_UP
        )
        if not 0 < height_mm < 1_000_000:
            raise InvalidDrawing(
                "INVALID_INPUT", "자동 계산된 세로 길이가 범위를 벗어났습니다.", "width_mm"
            )

    sx = float(width_mm) / span_x
    sy = float(height_mm) / span_y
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

    parts = list(shapely.get_parts(body))
    mesh = trimesh.util.concatenate([_solid(part, float(thickness_mm)) for part in parts])
    if not mesh.is_volume:
        raise InvalidDrawing(
            "INVALID_GEOMETRY", "떨어진 조각을 하나의 STL로 합치지 못했습니다. 그림을 단순하게 정리해 주세요."
        )
    expected = [float(width_mm), float(height_mm), float(thickness_mm)]
    if not np.allclose(mesh.extents, expected, atol=1e-3):
        raise RuntimeError(f"STL extents {mesh.extents.tolist()} differ from {expected}")

    warnings = []
    if specks or pinholes:
        removed = [f"작은 잡티 {specks}개" if specks else "", f"작은 구멍 {pinholes}개" if pinholes else ""]
        warnings.append({
            "code": "NOISE_REMOVED",
            "message": f"{'와 '.join(filter(None, removed))}를 정리했습니다.",
        })
    if corrections:
        names = {"gaps": "끊긴 선 연결", "thickened": "얇은 선 보강", "smoothed": "윤곽 다듬기"}
        applied = ", ".join(names[key] for key in names if key in corrections)
        warnings.append({"code": "AUTO_CORRECTED", "message": f"손그림 자동 보정을 적용했습니다: {applied}."})
    if thin_mm is not None:
        warnings.append({
            "code": "THIN_FEATURE",
            "message": f"일부 선이 약 {thin_mm:.2f}mm로 얇아 출력 시 누락될 수 있습니다 "
            f"(시험 기준 {MIN_FEATURE_MM}mm).",
        })
    if len(parts) > 1:
        warnings.append({
            "code": "DISCONNECTED_PARTS",
            "message": f"서로 떨어진 조각 {len(parts)}개가 만들어집니다. 바닥판이 없어 출력 후 각각 분리됩니다.",
        })
    stats.update(
        corrections=sorted(corrections),
        parts=len(parts),
        holes=sum(len(part.interiors) for part in parts),
        thin_mm=thin_mm,
        points=sum(map(len, contours)),
        volume_mm3=float(mesh.volume),
    )
    return Conversion(
        mesh.export(file_type="stl"), width_mm, height_mm, thickness_mm, warnings, stats
    )
