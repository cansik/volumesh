import base64
from io import BytesIO
from unittest import TestCase

import numpy as np
import open3d as o3d
from PIL import Image

from volumesh.Volumesh import create_volumesh
from volumesh.utils import create_data_uri


def decode(uri):
    return Image.open(BytesIO(base64.b64decode(uri.split(",", 1)[1])))


class TextureTest(TestCase):
    def test_png_preserves_rgba(self):
        texture = np.array([[[255, 0, 30, 128], [1, 2, 240, 255]]], dtype=np.uint8)
        uri = create_data_uri(texture)
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        np.testing.assert_array_equal(np.asarray(decode(uri)), texture)

    def test_jpeg_quality_and_color(self):
        texture = np.full((16, 16, 4), [245, 30, 10, 255], dtype=np.uint8)
        uri = create_data_uri(texture, "JPEG", jpeg_quality=95)
        self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
        np.testing.assert_allclose(decode(uri).getpixel((0, 0)), [245, 30, 10], atol=3)
        self.assertNotEqual(uri, create_data_uri(texture, "JPEG", jpeg_quality=20))

    def test_texture_width_limit(self):
        mesh = o3d.geometry.TriangleMesh.create_box()
        mesh.textures = [o3d.geometry.Image(np.zeros((12, 8, 3), dtype=np.uint8))]
        for limit, size in [(4, (4, 6)), (10, (8, 12))]:
            gltf = create_volumesh([mesh], texture_size=limit)
            self.assertEqual(decode(gltf.images[0].uri).size, size)
