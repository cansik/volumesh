import os
from typing import Optional

import numpy as np
import pygltflib as pygltflib
from PIL import Image
from tqdm import tqdm
import open3d as o3d

from volumesh.GLTFMeshSequence import GLTFMeshSequence


class BinaryLengthOverflowException(Exception):
    pass


def create_volumesh(
    meshes: [o3d.geometry.TriangleMesh],
    names: [str] = None,
    compressed: bool = False,
    jpeg_textures: bool = False,
    jpeg_quality: int = 95,
    texture_size: Optional[int] = None,
    animate: bool = False,
    frame_rate: int = 24,
) -> pygltflib.GLTF2:
    sequence = GLTFMeshSequence(animate=animate, frame_rate=frame_rate)

    if names is None:
        names = [str(i) for i in range(len(meshes))]

    with tqdm(desc="volumesh", total=len(meshes)) as prog:
        for i, mesh in enumerate(meshes):
            name = os.path.basename(names[i])

            # default arguments
            points = np.float32(np.asarray(mesh.vertices))
            triangles = np.uint32(np.asarray(mesh.triangles))

            # optional arguments
            colors = np.float32(np.asarray(mesh.vertex_colors))

            # necessary to be GLTF compliant
            mesh = mesh.normalize_normals()
            normals = np.float32(np.asarray(mesh.vertex_normals))

            # convert triangle_uvs into vertex_uvs
            triangle_uvs = np.float32(np.asarray(mesh.triangle_uvs))
            vertex_uvs = None
            if len(triangle_uvs):
                # A UV seam needs a distinct vertex for each (vertex, UV) pair.
                corners = np.column_stack((triangles.ravel(), triangle_uvs))
                unique, indices = np.unique(corners, axis=0, return_inverse=True)
                triangles = indices.reshape(-1, 3).astype(np.uint32)
                vertex_uvs = unique[:, 1:].astype(np.float32)
                source = unique[:, 0].astype(np.intp)
                points = points[source]
                if len(colors):
                    colors = colors[source]
                if len(normals):
                    normals = normals[source]

            textures = [np.asarray(tex) for tex in mesh.textures if not tex.is_empty()]
            texture = textures[0] if len(textures) > 0 else None

            if texture_size is not None and texture is not None:
                h, w = texture.shape[:2]
                if w > texture_size:
                    size = (texture_size, max(1, round(h * texture_size / w)))
                    texture = np.asarray(Image.fromarray(texture).resize(size, Image.Resampling.BILINEAR))

            sequence.append_mesh(
                points,
                triangles,
                colors,
                normals,
                vertex_uvs,
                texture,
                name=name,
                compressed=compressed,
                jpeg_textures=jpeg_textures,
                jpeg_quality=jpeg_quality,
            )
            prog.update()

    if len(sequence.data) >= pow(2, 32) - 1:
        raise BinaryLengthOverflowException(f"Data size is too large for GLB standard ({len(sequence.data)} bytes).")

    gltf = sequence.pack()
    return gltf
