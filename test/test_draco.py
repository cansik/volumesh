import sys
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np
import open3d as o3d
import pygltflib as gltf

from volumesh.GLTFMeshSequence import DRACO_EXTENSION, GLTFMeshSequence
from volumesh.Volumesh import create_volumesh

try:
    import DracoPy
except ImportError:
    DracoPy = None

POINTS = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=np.float32)
FACES = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)
NORMALS = np.tile([0.0, 0.0, 1.0], (4, 1))
UV = POINTS[:, :2]
TEXTURE = np.full((8, 8, 3), 125, dtype=np.uint8)


def decode(model, primitive):
    ext = primitive.extensions[DRACO_EXTENSION]
    view = model.bufferViews[ext["bufferView"]]
    start = view.byteOffset or 0
    mesh = DracoPy.decode(bytes(model.binary_blob()[start : start + view.byteLength]))
    data = {item["unique_id"]: item["data"] for item in mesh.attributes}
    return mesh.faces, {name: data[index] for name, index in ext["attributes"].items()}


class OptionalDracoTest(TestCase):
    def test_plain_and_missing_dependency(self):
        sequence = GLTFMeshSequence()
        with patch.dict(sys.modules, {"DracoPy": None}):
            sequence.append_mesh(POINTS, FACES, vertex_uvs=UV, texture=TEXTURE)
            with self.assertRaisesRegex(ImportError, r"volumesh\[draco\]"):
                sequence.append_mesh(POINTS, FACES, compressed=True)
        model = sequence.pack()
        self.assertEqual(len(model.meshes), 1)
        self.assertFalse(model.extensionsRequired)
        self.assertEqual(model.accessors[2].type, gltf.VEC2)
        self.assertEqual(model.materials[0].pbrMetallicRoughness.baseColorTexture.index, 0)

    def test_invalid_data(self):
        for args in [dict(normals=NORMALS[:2]), dict(joints=np.ones((4, 4))), dict(vertex_uvs=POINTS)]:
            with self.assertRaises(ValueError):
                GLTFMeshSequence().append_mesh(POINTS, FACES, **args)


@skipUnless(DracoPy, "requires volumesh[draco]")
class DracoTest(TestCase):
    def test_rigged_attributes(self):
        for dtype, code in [(np.uint8, gltf.UNSIGNED_BYTE), (np.uint16, gltf.UNSIGNED_SHORT)]:
            joints = np.arange(16, dtype=dtype).reshape(4, 4)
            if dtype == np.uint16:
                joints += 300
            weights = np.tile([0.55, 0.25, 0.15, 0.05], (4, 1)).astype(np.float32)
            colors = np.eye(4, dtype=np.float32)
            tangents = np.tile([1.0, 0.0, 0.0, -1.0], (4, 1))
            sequence = GLTFMeshSequence()
            sequence.append_mesh(
                POINTS,
                FACES,
                colors,
                NORMALS,
                UV,
                TEXTURE,
                compressed=True,
                joints=joints,
                weights=weights,
                tangents=tangents,
            )
            model = gltf.GLTF2.load_from_bytes(b"".join(sequence.pack().save_to_bytes()))
            primitive = model.meshes[0].primitives[0]
            faces, data = decode(model, primitive)
            np.testing.assert_array_equal(faces, FACES)
            for name, expected in {
                "JOINTS_0": joints,
                "WEIGHTS_0": weights,
                "TANGENT": tangents,
                "COLOR_0": colors,
            }.items():
                np.testing.assert_array_equal(data[name], expected)
            for name, expected in {"POSITION": POINTS, "TEXCOORD_0": UV, "NORMAL": NORMALS}.items():
                np.testing.assert_allclose(data[name], expected, atol=0.004)
            self.assertEqual(model.accessors[primitive.attributes.JOINTS_0].componentType, code)
            self.assertEqual(model.accessors[primitive.indices].count, FACES.size)
            for accessor in model.accessors:
                self.assertIsNone(accessor.bufferView)
            self.assertTrue(model.images[0].uri.startswith("data:image/png;"))

    def test_primitive_with_additional_attributes(self):
        sequence = GLTFMeshSequence()
        attributes = {"POSITION": POINTS, "TEXCOORD_1": UV, "_HEIGHT": POINTS[:, 1]}
        primitive = sequence.add_primitive(FACES, attributes, compressed=True)
        _, data = decode(sequence.pack(), primitive)
        np.testing.assert_allclose(data["TEXCOORD_1"], data["POSITION"][:, :2], atol=1e-4)
        np.testing.assert_allclose(data["_HEIGHT"][:, 0], data["POSITION"][:, 1], atol=1e-4)

    def test_sequence(self):
        sequence = GLTFMeshSequence(animate=True)
        for _ in range(2):
            sequence.append_mesh(POINTS, FACES, vertex_uvs=UV, texture=TEXTURE, jpeg_textures=True, compressed=True)
        model = sequence.pack()
        self.assertEqual(model.extensionsRequired, [DRACO_EXTENSION])
        self.assertEqual(model.extensionsUsed, [DRACO_EXTENSION])
        self.assertEqual(model.accessors[model.animations[0].samplers[0].input].count, 2)
        for view in model.bufferViews:
            self.assertEqual(view.byteOffset % 4, 0)
        for i, mesh in enumerate(model.meshes):
            primitive = mesh.primitives[0]
            faces, data = decode(model, primitive)
            positions = data["POSITION"]
            self.assertEqual(len(faces), len(FACES))
            accessor = model.accessors[primitive.attributes.POSITION]
            self.assertEqual(accessor.count, len(positions))
            np.testing.assert_allclose(accessor.max, positions.max(axis=0))
            np.testing.assert_allclose(data["TEXCOORD_0"], positions[:, :2], atol=1e-4)
            self.assertEqual(model.materials[i].pbrMetallicRoughness.baseColorTexture.index, i)
            self.assertTrue(model.images[i].uri.startswith("data:image/jpeg;"))

    def test_uv_seam(self):
        mesh = o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(POINTS), o3d.utility.Vector3iVector(FACES))
        mesh.vertex_colors = o3d.utility.Vector3dVector(POINTS)
        mesh.vertex_normals = o3d.utility.Vector3dVector(NORMALS)
        corners = UV[FACES.ravel()]
        corners[3] = [0.25, 0.5]
        mesh.triangle_uvs = o3d.utility.Vector2dVector(corners)
        model = create_volumesh([mesh], compressed=True)
        faces, data = decode(model, model.meshes[0].primitives[0])
        np.testing.assert_allclose(data["COLOR_0"], data["POSITION"], atol=1e-4)
        actual = np.column_stack((data["POSITION"], data["TEXCOORD_0"]))[faces.ravel()]
        expected = np.column_stack((POINTS[FACES.ravel()], corners))
        np.testing.assert_allclose(sorted(actual.round(3).tolist()), sorted(expected.tolist()))
