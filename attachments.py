
import secrets
import warnings

from io import BytesIO
from pathlib import Path
from PIL import Image, ImageOps, UnidentifiedImageError

UPLOAD_FOLDER = Path(__file__).resolve().parent / "uploads"

MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}

UPLOAD_FOLDER.mkdir(exist_ok=True)


def save_attachment(file):

    if not file or not file.filename:
        return None

    data = file.stream.read(MAX_FILE_SIZE + 1)

    if len(data) > MAX_FILE_SIZE:
        raise ValueError("The image must not exceed 5 MB.")

    try:
        with warnings.catch_warnings():

            warnings.simplefilter(
                "error", Image.DecompressionBombWarning
            )

            with Image.open(BytesIO(data)) as image:

                if image.format not in ALLOWED_FORMATS:
                    raise ValueError(
                        "Only JPG, PNG and WEBP images are allowed."
                    )

                if image.width * image.height > MAX_PIXELS:
                    raise ValueError("Image dimensions are too large.")

                image.verify()

            with Image.open(BytesIO(data)) as image:

                image = ImageOps.exif_transpose(image)
                image = image.convert("RGB")

                image.thumbnail((1920, 1920))

                clean_image = Image.new("RGB", image.size)
                clean_image.paste(image)

                filename = secrets.token_hex(16) + ".jpg"

                destination = UPLOAD_FOLDER / filename

                try:
                    clean_image.save(
                        destination,
                        format="JPEG",
                        quality=90,
                        optimize=True
                    )
                except OSError:
                    destination.unlink(missing_ok=True)
                    raise

                return filename

    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError
    ):
        raise ValueError("Invalid or unsupported image.")
