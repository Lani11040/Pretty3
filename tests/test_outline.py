from decimal import Decimal
from io import BytesIO
from unittest import TestCase

import trimesh
from PIL import Image, ImageDraw

from backend.conversion.outline import convert_image


def render(padding):
    image = Image.new("RGBA", (400 + 2 * padding, 320 + 2 * padding))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (padding, padding, padding + 399, padding + 319), radius=52, fill="black"
    )
    draw.ellipse((padding + 130, padding + 90, padding + 270, padding + 230), fill=(0, 0, 0, 0))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return convert_image(buffer.getvalue(), Decimal(50), None, Decimal(3), False)


class OutlineTests(TestCase):
    def test_extra_padding_does_not_change_stl(self):
        bare = render(0)
        padded = render(127)
        self.assertEqual(bare.stl, padded.stl)
        self.assertEqual(padded.height_mm, Decimal(40))
        mesh = trimesh.load(BytesIO(padded.stl), file_type="stl")
        self.assertEqual(mesh.extents.tolist(), [50, 40, 3])
        self.assertTrue(mesh.is_volume)
        self.assertEqual(mesh.euler_number, 0)  # One closed body with a through-hole.
