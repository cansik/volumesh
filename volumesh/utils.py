import base64
import glob
import os
from io import BytesIO

import numpy as np
from PIL import Image


def get_files_in_path(path: str, extensions: [str] = ["*.*"]):
    return sorted([f for ext in extensions for f in glob.glob(os.path.join(path, ext))])


def get_meshes_in_path(path: str, format: str = "*.obj") -> [str]:
    files = list(sorted(get_files_in_path(path, extensions=[format])))
    return [os.path.abspath(p) for p in files]


def create_data_uri(image: np.ndarray, image_format: str = "PNG", jpeg_quality: int = 75):
    image_format = image_format.upper()
    texture = Image.fromarray(image)
    buffer = BytesIO()
    if image_format == "JPEG":
        texture.convert("RGB").save(buffer, format="JPEG", quality=jpeg_quality)
    else:
        texture.save(buffer, format=image_format)

    data64 = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/{image_format.lower()};base64,{data64}"
