"""Optional Draco encoder for glTF triangle primitives."""

import numpy as np


def encode(triangles: np.ndarray, attributes: dict[str, np.ndarray]):
    try:
        import DracoPy
    except ImportError as error:
        raise ImportError("Install volumesh[draco] to enable mesh compression.") from error

    # Named generic attributes keep floats (including skin weights and RGBA) lossless.
    native = {0: "POSITION", 1: "NORMAL", 3: "TEXCOORD_0"}
    extra = {name: data for name, data in attributes.items() if name not in native.values()}
    options = dict(
        quantization_bits=14,
        compression_level=7,
        normals=attributes["NORMAL"].astype(float) if "NORMAL" in attributes else None,
        normal_quantization_bits=10,
        tex_coord=attributes["TEXCOORD_0"].astype(float) if "TEXCOORD_0" in attributes else None,
        tex_coord_quantization_bits=14,
        generic_attributes=extra or None,
    )
    # Sequential encoding keeps skin indices aligned and retains degenerate triangles.
    preserve = any(name.startswith("JOINTS_") for name in attributes)
    blob = DracoPy.encode(attributes["POSITION"], triangles, preserve_order=preserve, **options)
    decoded = DracoPy.decode(blob)
    if len(decoded.faces) != len(triangles) and not preserve:
        blob = DracoPy.encode(attributes["POSITION"], triangles, preserve_order=True, **options)
        decoded = DracoPy.decode(blob)
    if len(decoded.faces) != len(triangles):
        raise ValueError("Draco changed the triangle count.")

    # Draco assigns attribute IDs and can split or merge vertices. glTF accessors
    # must match the decoded mesh, including its quantized bounds.
    ids = {}
    arrays = {}
    for attr in decoded.attributes:
        name = attr["name"] or native[attr["attribute_type"]]
        ids[name] = attr["unique_id"]
        arrays[name] = attr["data"]
    if ids.keys() != attributes.keys():
        raise ValueError("Draco did not preserve all vertex attributes.")
    return blob, ids, decoded.faces, arrays
