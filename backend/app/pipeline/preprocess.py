from pathlib import Path

from PIL import Image, ImageOps

MIN_WIDTH = 1200


def preprocess(src: Path, dst: Path) -> tuple[int, int]:
    """Normalise to RGB PNG, apply EXIF rotation and upscale small (phone) screenshots.

    Returns the size of the processed image.
    """
    img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    if img.width < MIN_WIDTH:
        factor = 2 if img.width * 2 >= MIN_WIDTH else MIN_WIDTH / img.width
        img = img.resize((round(img.width * factor), round(img.height * factor)), Image.LANCZOS)
    img.save(dst, "PNG")
    return img.size
