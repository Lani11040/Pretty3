"""Image processing and STL regression tests (week 5, cases 01-32 and 49-52).

Every image is generated in memory with fixed coordinates or fixed random seeds.
"""

from decimal import Decimal
from io import BytesIO
import math
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

import cv2
import numpy as np
from PIL import Image
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.conversion import outline  # noqa: E402
from backend.conversion.outline import MIN_FEATURE_MM, InvalidDrawing, convert_image  # noqa: E402


def encode(pixels, kind="PNG", **options) -> bytes:
    image = pixels if isinstance(pixels, Image.Image) else Image.fromarray(pixels)
    stream = BytesIO()
    image.save(stream, kind, **options)
    return stream.getvalue()


def page(width=400, height=320, value=255) -> np.ndarray:
    return np.full((height, width), value, np.uint8)


def frame(width=400, height=320, pad=0, value=0, background=255) -> np.ndarray:
    """Rounded rectangle with an elliptical hole, same proportions as test_outline."""
    pixels = page(width + 2 * pad, height + 2 * pad, background)
    radius = round(width * 0.13)
    hole = background
    x0, y0, x1, y1 = pad, pad, pad + width - 1, pad + height - 1
    cv2.rectangle(pixels, (x0 + radius, y0), (x1 - radius, y1), value, -1)
    cv2.rectangle(pixels, (x0, y0 + radius), (x1, y1 - radius), value, -1)
    for cx, cy in ((x0 + radius, y0 + radius), (x1 - radius, y0 + radius),
                   (x0 + radius, y1 - radius), (x1 - radius, y1 - radius)):
        cv2.circle(pixels, (cx, cy), radius, value, -1)
    cv2.ellipse(pixels, (pad + width // 2, pad + height // 2),
                (round(width * 0.2), round(height * 0.2)), 0, 0, 360, hole, -1)
    return pixels


def transparent(gray: np.ndarray) -> Image.Image:
    """Dark pixels become an opaque black drawing on a transparent page."""
    alpha = np.where(gray < 128, 255, 0).astype(np.uint8)
    return Image.fromarray(np.dstack([np.zeros_like(gray)] * 3 + [alpha]), "RGBA")


def convert(data, width="50", height=None, thickness="3", keyring=False, auto=False):
    return convert_image(
        data, Decimal(width), None if height is None else Decimal(height), Decimal(thickness),
        keyring, auto,
    )


def codes(result) -> set:
    return {warning["code"] for warning in result.warnings}


class Checks(unittest.TestCase):
    def solid(self, result, width, height, thickness=3.0):
        """Case 32: every successful result must be a closed, positive-volume solid."""
        mesh = trimesh.load(BytesIO(result.stl), file_type="stl")
        self.assertTrue(mesh.is_watertight)
        self.assertTrue(mesh.is_winding_consistent)
        self.assertTrue(mesh.is_volume)
        self.assertGreater(mesh.volume, 0)
        np.testing.assert_allclose(mesh.extents, [width, height, thickness], atol=1e-3)
        self.assertEqual(float(result.width_mm), width)
        self.assertAlmostEqual(float(result.height_mm), height, places=3)
        return mesh

    def rejects(self, code, data, **options):
        with self.assertRaises(InvalidDrawing) as caught:
            convert(data, **options)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class Inputs(Checks):
    def test_01_transparent_png(self):
        result = convert(encode(transparent(frame(pad=30))))
        self.solid(result, 50, 40)
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (1, 1))
        self.assertEqual(result.warnings, [])

    def test_02_white_background_png(self):
        result = convert(encode(frame(pad=30)))
        self.solid(result, 50, 40)
        self.assertEqual(result.stats["background"], "dark-on-light")
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (1, 1))

    def test_03_jpg(self):
        result = convert(encode(frame(pad=30), "JPEG", quality=90))
        self.solid(result, 50, 40)
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (1, 1))

    def test_04_light_drawing_on_dark_background(self):
        pixels = page(400, 320, 0)
        cv2.circle(pixels, (200, 160), 100, 255, -1)
        result = convert(encode(pixels))
        # The circle, not the dark background plate, becomes the model.
        self.solid(result, 50, 50)
        self.assertEqual(result.stats["background"], "light-on-dark")
        self.assertEqual(result.stats["holes"], 0)

    def test_05_fully_transparent(self):
        image = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        self.rejects("NO_CONTOUR", encode(image))

    def test_06_single_colour_and_low_contrast(self):
        self.rejects("NO_CONTOUR", encode(page(200, 200, 255)))
        faint = page(200, 200, 240)
        cv2.circle(faint, (100, 100), 50, 230, -1)
        self.rejects("NO_CONTOUR", encode(faint))

    def test_07_invalid_files(self):
        self.rejects("UNSUPPORTED_FORMAT", encode(frame(), "GIF"))
        self.rejects("INVALID_IMAGE", encode(frame())[:200])
        self.rejects("UNSUPPORTED_FORMAT", b"not an image")

    def test_07b_photo_like_background_is_rejected(self):
        rng = np.random.default_rng(7)
        field = cv2.GaussianBlur(rng.random((320, 400)), (0, 0), 25)
        field = (field - field.min()) / (field.max() - field.min())
        photo = (40 + 170 * field + rng.normal(0, 18, field.shape)).clip(0, 255).astype(np.uint8)
        self.rejects("BACKGROUND_UNCLEAR", encode(photo, "JPEG", quality=85))

        pattern = page(300, 240, 128)  # overlapping grey patches, like a busy background
        for _ in range(400):
            centre = (int(rng.random() * 300), int(rng.random() * 240))
            cv2.circle(pattern, centre, int(10 + rng.random() * 40), int(40 + rng.random() * 170), -1)
        self.rejects("BACKGROUND_UNCLEAR", encode(pattern, "JPEG", quality=90))

        paper = np.full((300, 300), 215, np.uint8)  # grey pencil on slightly shaded paper
        cv2.circle(paper, (150, 150), 100, 90, 6)
        paper = (paper + np.linspace(-20, 20, 300)[None, :]).clip(0, 255).astype(np.uint8)
        self.assertEqual(convert(encode(paper)).stats["holes"], 1)


class Dimensions(Checks):
    def test_08_reference_50_40_3(self):
        self.solid(convert(encode(transparent(frame(pad=10)))), 50, 40, 3)

    def test_09_width_height_thickness(self):
        result = convert(encode(frame(pad=10)), width="50", height="30", thickness="4")
        self.solid(result, 50, 30, 4)

    def test_10_padding_does_not_change_size(self):
        heights = set()
        for pad in (0, 37, 200):
            result = convert(encode(transparent(frame(pad=pad))))
            self.solid(result, 50, 40)
            heights.add(result.height_mm)
        for pad in (20, 200):
            result = convert(encode(frame(pad=pad)))
            self.solid(result, 50, 40)
            heights.add(result.height_mm)
        self.assertEqual(heights, {Decimal("40.000")})

    def test_11_small_image_keeps_aspect_ratio(self):
        pixels = page(20, 16)
        pixels[2:14, 2:18] = 0  # 16 x 12 pixels
        result = convert(encode(pixels))
        mesh = self.solid(result, 50, 37.5)
        # Uniform scale: a solid rectangle keeps its exact 4:3 pixel area ratio.
        self.assertAlmostEqual(mesh.volume, 50 * 37.5 * 3, places=3)

        # Diagonal outlines: the height still follows the pixel extent exactly.
        for shape in ("diamond", "ellipse"):
            pixels = page(40, 30)
            if shape == "diamond":
                cv2.fillPoly(pixels, [np.array([(20, 3), (33, 14), (20, 25), (7, 14)], np.int32)], 0)
            else:
                cv2.ellipse(pixels, (20, 15), (15, 9), 20, 0, 360, 0, -1)
            rows = np.flatnonzero((pixels < 128).any(axis=1))
            cols = np.flatnonzero((pixels < 128).any(axis=0))
            expected = 50 * (rows[-1] - rows[0] + 1) / (cols[-1] - cols[0] + 1)
            result = convert(encode(pixels))
            self.solid(result, 50, round(expected, 3))

    def test_12_large_image(self):
        pixels = frame(4000, 3200, pad=100)
        started = time.perf_counter()
        result = convert(encode(pixels))
        elapsed = time.perf_counter() - started
        self.solid(result, 50, 40)
        self.assertLess(elapsed, 10)


class Noise(Checks):
    def test_13_margin_specks_removed(self):
        pixels = frame(pad=60)
        for index in range(20):
            x, y = 6 + 10 * (index % 5), 6 + 10 * (index // 5)
            pixels[y : y + 2, x : x + 2] = 0
        result = convert(encode(pixels))
        self.solid(result, 50, 40)
        self.assertEqual(result.stats["parts"], 1)
        self.assertEqual(result.stats["specks_removed"], 20)
        self.assertIn("NOISE_REMOVED", codes(result))

    def test_14_many_specks_and_extreme_noise(self):
        pixels = frame(pad=60)
        rng = np.random.default_rng(14)
        height, width = pixels.shape
        placed = 0
        for x, y in rng.integers(0, [width - 2, height - 2], size=(4000, 2)):
            if placed == 600:
                break
            if pixels[max(0, y - 2) : y + 4, max(0, x - 2) : x + 4].min() == 255:
                pixels[y : y + 2, x : x + 2] = 0
                placed += 1
        result = convert(encode(pixels))
        self.solid(result, 50, 40)
        self.assertEqual(result.stats["parts"], 1)
        self.assertEqual(result.stats["specks_removed"], 600)

        salt = np.where(rng.random((320, 400)) < 0.5, 0, 255).astype(np.uint8)
        self.rejects("INVALID_IMAGE", encode(salt))

    def test_15_noise_inside_shape_and_hole(self):
        pixels = frame(pad=40)
        rng = np.random.default_rng(15)
        for x, y in rng.integers([60, 60], [120, 120], size=(15, 2)):
            pixels[y : y + 2, x : x + 2] = 255  # pinholes in the solid part
        for x, y in rng.integers([215, 175], [265, 225], size=(15, 2)):
            pixels[y : y + 2, x : x + 2] = 0  # specks in the large hole
        result = convert(encode(pixels))
        self.solid(result, 50, 40)
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (1, 1))
        self.assertGreater(result.stats["pinholes_filled"], 0)
        self.assertIn("NOISE_REMOVED", codes(result))

    def test_16_gaussian_noise(self):
        pixels = page(400, 320)
        cv2.rectangle(pixels, (80, 40), (319, 279), 0, -1)
        rng = np.random.default_rng(16)
        noisy = (pixels + rng.normal(0, 25, pixels.shape)).clip(0, 255).astype(np.uint8)
        result = convert(encode(noisy))
        self.solid(result, 50, 50)
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (1, 0))

    def test_17_small_decoration_is_kept(self):
        pixels = frame(pad=40)
        cv2.circle(pixels, (40 + 400 + 30, 60), 8, 0, -1)  # i-dot size decoration
        result = convert(encode(pixels))
        self.assertEqual(result.stats["parts"], 2)
        self.assertEqual(result.stats["specks_removed"], 0)
        self.assertIn("DISCONNECTED_PARTS", codes(result))
        mesh = trimesh.load(BytesIO(result.stl), file_type="stl")
        self.assertTrue(mesh.is_volume)


def circle_line(width_px, radius=180, size=400):
    pixels = page(size, size)
    cv2.circle(pixels, (size // 2, size // 2), radius, 0, width_px, lineType=cv2.LINE_8)
    return pixels


def ring_width_mm(result):
    """Average ring width from area and size: area = pi * (R^2 - r^2)."""
    area = trimesh.load(BytesIO(result.stl), file_type="stl").volume / float(result.thickness_mm)
    outer = float(result.width_mm) / 2
    return outer - math.sqrt(max(outer * outer - area / math.pi, 0))


class ThinLines(Checks):
    def test_18_one_pixel_circle(self):
        data = encode(circle_line(1))
        plain = convert(data)
        self.solid(plain, 50, 50)
        self.assertIn("THIN_FEATURE", codes(plain))
        self.assertEqual(plain.stats["holes"], 1)  # still a ring, not a filled disc
        self.assertLess(ring_width_mm(plain), 0.2)  # one pixel is about 0.14 mm
        fixed = convert(data, auto=True)
        self.solid(fixed, 50, 50)
        self.assertIn("AUTO_CORRECTED", codes(fixed))
        self.assertNotIn("THIN_FEATURE", codes(fixed))
        self.assertGreaterEqual(ring_width_mm(fixed), MIN_FEATURE_MM)

    def test_19_one_pixel_diagonal(self):
        pixels = page(400, 400)
        cv2.line(pixels, (20, 380), (380, 20), 0, 1, lineType=cv2.LINE_8)
        plain = convert(pixels := encode(pixels))
        mesh = trimesh.load(BytesIO(plain.stl), file_type="stl")
        self.assertTrue(mesh.is_volume)
        self.assertIn("THIN_FEATURE", codes(plain))
        fixed = convert(pixels, auto=True)
        self.assertTrue(trimesh.load(BytesIO(fixed.stl), file_type="stl").is_volume)
        self.assertNotIn("THIN_FEATURE", codes(fixed))

    def test_20_two_pixel_circle(self):
        data = encode(circle_line(2))
        self.assertIn("THIN_FEATURE", codes(convert(data)))
        fixed = convert(data, auto=True)
        self.assertNotIn("THIN_FEATURE", codes(fixed))
        self.assertGreaterEqual(ring_width_mm(fixed), MIN_FEATURE_MM)


def arc_ring(gaps_px, width_px=8, radius=180, size=400, step_deg=360):
    """Circle line cut by straight wedges; each gap is about gaps_px wide on the line."""
    pixels = page(size, size)
    centre = np.array([size / 2, size / 2])
    cv2.circle(pixels, (size // 2, size // 2), radius, 0, width_px)
    half = gaps_px / 2 / radius
    for angle in np.radians(np.arange(0, 360, step_deg)) if gaps_px else ():
        far = 2 * radius
        wedge = [centre, centre + far * np.array([math.cos(angle - half), math.sin(angle - half)]),
                 centre + far * np.array([math.cos(angle + half), math.sin(angle + half)])]
        cv2.fillPoly(pixels, [np.array(wedge).round().astype(np.int32)], 255)
    return pixels


class Gaps(Checks):
    def test_21_small_gap_closed_only_with_auto_correct(self):
        # Exactly 6 blank rows on the right side: about 0.81 mm at 50 mm, below GAP_CLOSE_MM.
        pixels = arc_ring(0)
        pixels[197:203, 200:] = 255
        data = encode(pixels)
        plain = convert(data)
        self.assertEqual(plain.stats["holes"], 0)
        fixed = convert(data, auto=True)
        self.solid(fixed, 50, float(fixed.height_mm))
        self.assertEqual(fixed.stats["holes"], 1)
        self.assertIn("AUTO_CORRECTED", codes(fixed))

        wide = arc_ring(0)
        wide[195:205, 200:] = 255  # about 1.36 mm, above GAP_CLOSE_MM
        self.assertEqual(convert(encode(wide), auto=True).stats["holes"], 0)

    def test_22_intentional_c_shape_stays_open(self):
        fixed = convert(encode(arc_ring(180)), auto=True)
        self.assertEqual((fixed.stats["parts"], fixed.stats["holes"]), (1, 0))

    def test_23_dashed_line_stays_dashed(self):
        # 14 px gaps are about 1.75 mm, wider than GAP_CLOSE_MM.
        fixed = convert(encode(arc_ring(14, step_deg=30)), auto=True)
        self.assertEqual(fixed.stats["parts"], 12)
        self.assertIn("DISCONNECTED_PARTS", codes(fixed))


def scribble(seed, strokes=6, size=400):
    rng = np.random.default_rng(seed)
    pixels = page(size, size)
    for _ in range(strokes):
        point = rng.uniform(60, size - 60, 2)
        heading = rng.uniform(0, 2 * math.pi)
        width = int(rng.integers(1, 4))
        for _ in range(60):
            heading += rng.normal(0, 0.35)
            nxt = (point + 6 * np.array([math.cos(heading), math.sin(heading)])).clip(10, size - 10)
            cv2.line(pixels, tuple(map(int, point)), tuple(map(int, nxt)), 0, width)
            point = nxt
    return pixels


class Shapes(Checks):
    def test_24_irregular_hand_drawing(self):
        for seed in (24, 25, 26):
            for auto in (False, True):
                result = convert(encode(scribble(seed)), auto=auto)
                self.assertTrue(trimesh.load(BytesIO(result.stl), file_type="stl").is_volume)
                # 1-3 px strokes are 0.13-0.4 mm at this size.
                self.assertEqual("THIN_FEATURE" in codes(result), not auto)

    def test_25_high_resolution_complex_curve(self):
        size = 3000
        pixels = page(size, size)
        t = np.linspace(0, 2 * math.pi, 6000)
        radius = 1200 + 60 * np.sin(t * 90)
        points = np.stack([size / 2 + radius * np.cos(t), size / 2 + radius * np.sin(t)], 1)
        cv2.polylines(pixels, [points.astype(np.int32)], True, 0, 12)
        for auto in (False, True):
            result = convert(encode(pixels), auto=auto)
            self.assertTrue(trimesh.load(BytesIO(result.stl), file_type="stl").is_volume)
            self.assertEqual(result.stats["holes"], 1)
            self.assertEqual("THIN_FEATURE" in codes(result), not auto)  # 12 px is about 0.25 mm

    def test_26_island_inside_hole(self):
        pixels = page(400, 400)
        cv2.circle(pixels, (200, 200), 180, 0, 30)
        cv2.circle(pixels, (200, 200), 60, 0, -1)
        result = convert(encode(pixels))
        self.solid(result, 50, 50)
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (2, 1))

    def test_27_multiple_shapes(self):
        pixels = page(400, 400)
        for x, y in ((20, 20), (220, 20), (20, 220), (220, 220)):
            cv2.rectangle(pixels, (x, y), (x + 159, y + 159), 0, 20)
        result = convert(encode(pixels))
        self.solid(result, 50, 50)
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (4, 4))

    def test_28_touching_outlines(self):
        star = page(400, 400)
        corners = [(200 + 170 * math.sin(i * 4 * math.pi / 5), 200 - 170 * math.cos(i * 4 * math.pi / 5))
                   for i in range(5)]
        cv2.polylines(star, [np.array(corners, np.int32)], True, 0, 4)
        result = convert(encode(star))
        self.assertTrue(trimesh.load(BytesIO(result.stl), file_type="stl").is_volume)
        self.assertEqual(result.stats["holes"], 6)

        circles = page(400, 220)
        cv2.circle(circles, (110, 110), 100, 0, 6)
        cv2.circle(circles, (290, 110), 80, 0, 6)
        cv2.line(circles, (205, 110), (215, 110), 0, 6)
        result = convert(encode(circles))
        self.assertTrue(trimesh.load(BytesIO(result.stl), file_type="stl").is_volume)

    def test_29_self_intersecting_lines(self):
        figure = page(400, 300)
        t = np.linspace(0, 2 * math.pi, 400)
        points = np.stack([200 + 170 * np.sin(t), 150 + 120 * np.sin(t) * np.cos(t)], 1)
        cv2.polylines(figure, [points.astype(np.int32)], True, 0, 3)
        result = convert(encode(figure))
        self.assertTrue(trimesh.load(BytesIO(result.stl), file_type="stl").is_volume)

        rng = np.random.default_rng(29)
        noise = cv2.resize(np.where(rng.random((60, 60)) < 0.5, 0, 255).astype(np.uint8),
                           (360, 360), interpolation=cv2.INTER_NEAREST)
        result = convert(encode(np.pad(noise, 20, constant_values=255)))
        self.assertTrue(trimesh.load(BytesIO(result.stl), file_type="stl").is_volume)


class Keyring(Checks):
    def test_30_keyring_hole(self):
        pixels = page(400, 400)
        cv2.circle(pixels, (200, 200), 180, 0, -1)
        plain = self.solid(convert(encode(pixels)), 50, 50)
        result = convert(encode(pixels), keyring=True)
        mesh = self.solid(result, 50, 50)
        # A 4 mm circle (24 segments per quarter) through 3 mm.
        self.assertAlmostEqual(plain.volume - mesh.volume, math.pi * 2 ** 2 * 3, delta=0.05)
        self.assertEqual((result.stats["parts"], result.stats["holes"]), (1, 1))
        # Hole wall vertices: centred 3 mm below the top edge, 4 mm across.
        top = mesh.vertices[:, 1].max()
        inner = mesh.vertices[np.hypot(mesh.vertices[:, 0] - 25, mesh.vertices[:, 1] - (top - 3)) < 2.5]
        self.assertAlmostEqual(np.ptp(inner[:, 0]), 4, delta=0.01)
        self.assertAlmostEqual(np.ptp(inner[:, 1]), 4, delta=0.01)

    def test_31_keyring_without_space(self):
        pixels = page(400, 400)
        cv2.circle(pixels, (200, 200), 180, 0, 10)
        error = self.rejects("KEYRING_NOT_FIT", encode(pixels), keyring=True)
        self.assertEqual(error.field, "keyring_enabled")


class Stability(Checks):
    """Cases 49-52: empty results and work limits (pre-merge check, 2026-12-24)."""

    def test_49_drawing_made_only_of_specks(self):
        dot = page(200, 200)
        dot[100, 100] = 0
        dots = page(200, 200)
        dots[20:180:20, 20:180:20] = 0  # 64 single pixels, all removed as specks
        for data in (encode(dot), encode(dots)):
            for auto in (False, True):
                with self.subTest(auto=auto):
                    error = self.rejects("NO_CONTOUR", data, auto=auto)
                    self.assertEqual(error.field, "file")
                    self.assertIn("잡티", str(error))

    def test_50_nothing_left_after_correction(self):
        with mock.patch.object(outline, "_correct", side_effect=lambda mask, per_px: (mask * 0, {})):
            self.rejects("NO_CONTOUR", encode(frame(pad=20)), auto=True)
        with self.assertRaises(InvalidDrawing):
            outline._extent(np.zeros((5, 5), np.uint8))

    def test_51_correction_limits_are_checked_before_allocation(self):
        # The values only; no array of the rejected size is created.
        too_big = [
            (200, 200, 0.001 / 200),  # 0.001 mm print: margin 360,002 px, about 519 GB
            (400, 320, 0.5 / 400),  # stroke kernel 2,000 px
            (8192, 1953, 0.0026),  # 32.03 million padded cells, kernel 962 px
        ]
        for width_px, height_px, per_px in too_big:
            with self.subTest(per_px=per_px), self.assertRaises(InvalidDrawing) as caught:
                outline._correction_margin(width_px, height_px, per_px)
            self.assertEqual((caught.exception.code, caught.exception.field), ("INVALID_INPUT", "auto_correct"))
        # Largest images allowed by the 16 million pixel limit, printed 50 mm wide.
        for width_px, height_px in ((8192, 1953), (4000, 4000), (1953, 8192)):
            margin = outline._correction_margin(width_px, height_px, 50 / width_px)
            self.assertLessEqual((width_px + 2 * margin) * (height_px + 2 * margin), outline.MAX_WORK_PIXELS)

        with mock.patch.object(outline.np, "pad", side_effect=AssertionError("allocated")) as pad:
            error = self.rejects("INVALID_INPUT", encode(frame(pad=20)), width="0.001", auto=True)
            self.assertEqual(error.field, "auto_correct")
            self.rejects("INVALID_INPUT", encode(frame(pad=20)), width="0.5", auto=True)
        pad.assert_not_called()

    def test_52_tiny_print_without_auto_correct_still_converts(self):
        # Without correction no margin is added, so the work stays at the image size.
        result = convert(encode(frame(pad=20)), width="0.001")
        self.assertEqual(result.stats["parts"], 1)
        self.assertEqual(result.width_mm, Decimal("0.001"))


if __name__ == "__main__":
    unittest.main()
