from typing import Optional

import numpy as np
import pygltflib

from volumesh.utils import create_data_uri

DRACO_EXTENSION = "KHR_draco_mesh_compression"


class GLTFMeshSequence:
    def __init__(
        self, scene_name: str = "scene", node_name: str = "sequence", animate: bool = False, frame_rate: int = 24
    ):
        self.sequence_node = pygltflib.Node(name=node_name)
        self.sequence_node.extras.update({"frameRate": frame_rate})

        self.frame_rate = frame_rate
        self.animate = animate

        self.buffer = pygltflib.Buffer(byteLength=0)
        self.gltf = pygltflib.GLTF2(
            scene=0,
            scenes=[pygltflib.Scene(name=scene_name, nodes=[0])],
            nodes=[self.sequence_node],
            buffers=[self.buffer],
        )

        self.animation = pygltflib.Animation(name="volumesh")
        if self.animate:
            self.gltf.animations.append(self.animation)

        self.data: bytearray = bytearray()

    def pack(self) -> pygltflib.GLTF2:
        # update byte length and set data
        self.buffer.byteLength = len(self.data)
        self.gltf.set_binary_blob(self.data)

        return self.gltf

    def append_mesh(
        self,
        points: np.ndarray,
        triangles: np.ndarray,
        colors: Optional[np.ndarray] = None,
        normals: Optional[np.ndarray] = None,
        vertex_uvs: Optional[np.ndarray] = None,
        texture: Optional[np.ndarray] = None,
        name: str = None,
        compressed: bool = False,
        jpeg_textures: bool = False,
        jpeg_quality: int = 75,
        *,
        joints: Optional[np.ndarray] = None,
        weights: Optional[np.ndarray] = None,
        tangents: Optional[np.ndarray] = None,
    ):
        """
        Adds a mesh to the GLTF Sequence.
        :param points: Float32 Numpy Array (n, 3)
        :param triangles: UInt32 Numpy Array (n, 3)
        :param colors: Optional RGB or RGBA array (n, 3) or (n, 4)
        :param normals: Optional Float32 Numpy Array (n, 3)
        :param vertex_uvs: Optional Float32 Numpy Array (n, 2)
        :param texture: Optional UInt8 Numpy Array (u, v, 3)
        :param name: Optional name for the mesh
        :param compressed: Compress the mesh data before adding to the buffer
        :param jpeg_textures: Use JPEG compression for textures, otherwise PNG
        :param jpeg_quality: Defines JPEG compression quality (higher = better)
        :param joints: Joint indices (n, 4), paired with weights
        :param weights: Skin weights (n, 4)
        :param tangents: Tangents with handedness (n, 4)
        :return: None
        """

        if name is None:
            name = f"mesh_{len(self.gltf.meshes):05d}"

        attributes = {"POSITION": points}
        for semantic, values in (
            ("COLOR_0", colors),
            ("NORMAL", normals),
            ("TEXCOORD_0", vertex_uvs),
            ("JOINTS_0", joints),
            ("WEIGHTS_0", weights),
            ("TANGENT", tangents),
        ):
            if values is not None and len(values):
                attributes[semantic] = values
        primitive = self.add_primitive(triangles, attributes, compressed=compressed)

        # create node
        mesh_index = len(self.gltf.meshes)
        node = pygltflib.Node(mesh=mesh_index, name=name)

        node_index = len(self.gltf.nodes)
        frame_index = len(self.sequence_node.children)
        self.gltf.nodes.append(node)
        self.sequence_node.children.append(node_index)

        # add animation
        if self.animate:
            self._add_frame_rate_animation(node_index, frame_index)

        mesh = pygltflib.Mesh(primitives=[primitive])
        self.gltf.meshes.append(mesh)

        pbr_material = pygltflib.PbrMetallicRoughness(roughnessFactor=0.9, metallicFactor=0.1)

        material_id = len(self.gltf.materials)
        self.gltf.materials.append(pygltflib.Material(pbrMetallicRoughness=pbr_material))

        primitive.material = material_id

        if texture is not None:
            texture_encoding = "JPEG" if jpeg_textures else "PNG"

            # add image data
            texture_id = len(self.gltf.textures)
            image = pygltflib.Image()
            image.uri = create_data_uri(texture, texture_encoding, jpeg_quality)
            image.name = f"tex_{texture_id:05d}.{texture_encoding.lower()}"
            self.gltf.images.append(image)

            # add sampler
            # todo: maybe only one sampler is needed for volumesh
            self.gltf.samplers.append(pygltflib.Sampler())

            # add texture
            self.gltf.textures.append(pygltflib.Texture(source=texture_id, sampler=texture_id))

            if "TEXCOORD_0" in attributes:
                pbr_material.baseColorTexture = pygltflib.TextureInfo(index=texture_id)

    def add_primitive(
        self, triangles: np.ndarray, attributes: dict[str, np.ndarray], *, compressed: bool = False
    ) -> pygltflib.Primitive:
        """Write a triangle primitive and its accessors. The caller assigns its mesh and material."""
        arrays = _vertex_arrays(attributes)
        triangles = np.asarray(triangles)
        if triangles.ndim != 2 or triangles.shape[1] != 3 or not triangles.size:
            raise ValueError("Expected a non-empty (n, 3) triangle array.")
        if triangles.dtype.kind not in "iu" or triangles.min() < 0 or triangles.max() >= len(arrays["POSITION"]):
            raise ValueError("Triangle index outside the vertex array.")

        triangles = np.ascontiguousarray(triangles, dtype=np.uint32)
        primitive = pygltflib.Primitive(indices=len(self.gltf.accessors), attributes=pygltflib.Attributes())
        decoded = arrays
        if compressed:
            from volumesh._draco import encode

            blob, ids, triangles, decoded = encode(triangles, arrays)
            for extensions in (self.gltf.extensionsUsed, self.gltf.extensionsRequired):
                if DRACO_EXTENSION not in extensions:
                    extensions.append(DRACO_EXTENSION)
            primitive.extensions[DRACO_EXTENSION] = {"bufferView": self._add_view(blob), "attributes": ids}

        self._add_triangle_indices(triangles, compressed=compressed)
        for name, values in arrays.items():
            setattr(primitive.attributes, name, len(self.gltf.accessors))
            component = {np.dtype("uint8"): pygltflib.UNSIGNED_BYTE, np.dtype("uint16"): pygltflib.UNSIGNED_SHORT}.get(
                values.dtype, pygltflib.FLOAT
            )
            kind = (pygltflib.SCALAR, pygltflib.VEC2, pygltflib.VEC3, pygltflib.VEC4)[values.shape[1] - 1]
            self._add_vector_data(decoded[name], component, kind, compressed=compressed)
        return primitive

    def _add_view(self, data: bytes, target=None):
        index = len(self.gltf.bufferViews)
        self.gltf.bufferViews.append(
            pygltflib.BufferView(buffer=0, byteOffset=len(self.data), byteLength=len(data), target=target)
        )
        self.data.extend(data)
        self.data.extend(bytes(-len(self.data) % 4))
        return index

    def _add_triangle_indices(self, triangles: np.ndarray, *, compressed=False):
        self.gltf.accessors.append(
            pygltflib.Accessor(
                bufferView=None if compressed else self._add_view(triangles.tobytes(), pygltflib.ELEMENT_ARRAY_BUFFER),
                byteOffset=None if compressed else 0,
                componentType=pygltflib.UNSIGNED_INT,
                count=triangles.size,
                type=pygltflib.SCALAR,
                max=[int(triangles.max())],
                min=[int(triangles.min())],
            )
        )

    def _add_vector_data(
        self, array: np.ndarray, component_type: int = pygltflib.FLOAT, type: str = pygltflib.VEC3, *, compressed=False
    ):
        self.gltf.accessors.append(
            pygltflib.Accessor(
                bufferView=None if compressed else self._add_view(array.tobytes(), pygltflib.ARRAY_BUFFER),
                byteOffset=None if compressed else 0,
                componentType=component_type,
                count=len(array),
                type=type,
                max=array.max(axis=0).tolist(),
                min=array.min(axis=0).tolist(),
            )
        )

    def _add_frame_rate_animation(self, node_index: int, frame_id: int):
        # calculate times
        frame_ms = 1000.0 / self.frame_rate
        frame_start = frame_ms * frame_id / 1000.0
        frame_end = frame_ms * (frame_id + 1) / 1000.0

        # create animation data for times (SCALAR) and scale (VEC3)
        animation_data = np.array(
            [
                [0.0, 0.0, 0.0, 0.0],
                [frame_start, 1.0, 1.0, 1.0],
                [frame_end, 0.0, 0.0, 0.0],
            ],
            dtype="float32",
        )

        # The first frame is already visible at zero. glTF requires strictly increasing times.
        if frame_id == 0:
            animation_data = animation_data[1:]
        time_key_points = animation_data[:, 0]
        scale_key_points = animation_data[:, 1:]

        times_blob = time_key_points.flatten().tobytes()
        scales_blob = scale_key_points.flatten().tobytes()
        blob = times_blob + scales_blob

        # create time accessor
        times_accessor_index = len(self.gltf.accessors)
        self.gltf.accessors.append(
            pygltflib.Accessor(
                bufferView=len(self.gltf.bufferViews),
                componentType=pygltflib.FLOAT,
                count=time_key_points.shape[0],
                type=pygltflib.SCALAR,
                max=[float(time_key_points.max())],
                min=[float(time_key_points.min())],
            )
        )

        # create scale accessor
        scales_accessor_index = len(self.gltf.accessors)
        self.gltf.accessors.append(
            pygltflib.Accessor(
                bufferView=len(self.gltf.bufferViews),
                componentType=pygltflib.FLOAT,
                count=len(scale_key_points),
                type=pygltflib.VEC3,
                max=scale_key_points.max(axis=0).tolist(),
                min=scale_key_points.min(axis=0).tolist(),
                byteOffset=len(times_blob),
            )
        )

        # add blob
        self.gltf.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=len(self.data), byteLength=len(blob)))

        self.data += blob

        # create animation object
        sampler_index = len(self.animation.samplers)
        self.animation.samplers.append(
            pygltflib.AnimationSampler(
                input=times_accessor_index, output=scales_accessor_index, interpolation=pygltflib.ANIM_STEP
            )
        )

        self.animation.channels.append(
            pygltflib.AnimationChannel(
                sampler=sampler_index, target=pygltflib.AnimationChannelTarget(node=node_index, path="scale")
            )
        )


_COMPONENT_COUNTS = {
    "POSITION": (3,),
    "NORMAL": (3,),
    "TANGENT": (4,),
    "COLOR": (3, 4),
    "TEXCOORD": (2,),
    "JOINTS": (4,),
    "WEIGHTS": (4,),
}


def _vertex_arrays(attributes: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    if "POSITION" not in attributes:
        raise ValueError("POSITION is required.")
    count = len(attributes["POSITION"])
    if not count:
        raise ValueError("Expected at least one vertex.")
    arrays = {}
    for name, values in attributes.items():
        data = np.asarray(values)
        if data.ndim == 1:
            data = data[:, None]
        semantic = name.split("_", 1)[0]
        if data.ndim != 2 or len(data) != count or data.shape[1] not in _COMPONENT_COUNTS.get(semantic, (1, 2, 3, 4)):
            raise ValueError(f"Invalid {name} shape {data.shape} for {count} vertices.")
        if semantic in ("JOINTS", "WEIGHTS"):
            other = "WEIGHTS" if semantic == "JOINTS" else "JOINTS"
            if name.replace(semantic, other, 1) not in attributes:
                raise ValueError("JOINTS and WEIGHTS must be supplied together.")
        if semantic == "JOINTS":
            if data.dtype.kind not in "iu" or data.min() < 0 or data.max() > 65535:
                raise ValueError("Joint indices must be integers from 0 to 65535.")
            dtype = np.uint8 if data.dtype == np.uint8 else np.uint16
        else:
            if semantic in ("COLOR", "WEIGHTS", "TEXCOORD") and data.dtype in (np.uint8, np.uint16):
                data = data / np.iinfo(data.dtype).max
            dtype = np.float32
        arrays[name] = np.ascontiguousarray(data, dtype=dtype)
        if not np.isfinite(arrays[name]).all():
            raise ValueError(f"{name} contains non-finite values.")
    return arrays
