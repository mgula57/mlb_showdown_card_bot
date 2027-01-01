from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps


class ProfileImageError(Exception):
    """An image that can't be read as a JPG or PNG."""


@dataclass
class ProfileImage:
    """An avatar or logo, shrunk to the size the app shows it at. They're never drawn larger than 80px,
    so `MAX_SIZE` stays sharp at 3x. Metadata (camera, location) is dropped."""

    MAX_SIZE = 256
    JPEG_QUALITY = 88

    content: bytes
    content_type: str
    extension: str
    original_size: tuple[int, int]

    @property
    def was_oversized(self) -> bool:
        return max(self.original_size) > self.MAX_SIZE

    @classmethod
    def from_bytes(cls, raw: bytes) -> 'ProfileImage':
        try:
            with Image.open(BytesIO(raw), formats=('JPEG', 'PNG')) as image:
                is_png = image.format == 'PNG'
                original_size = image.size
                # THUMBNAIL BEFORE ANYTHING ELSE, SO A JPEG PHOTO IS NEVER DECODED AT FULL SIZE
                if image.mode not in ('L', 'RGB', 'RGBA', 'CMYK'):
                    image = image.convert('RGBA' if is_png else 'RGB')
                image.thumbnail((cls.MAX_SIZE, cls.MAX_SIZE), Image.Resampling.LANCZOS)
                image = ImageOps.exif_transpose(image)
                image.info = {}
                output = BytesIO()
                if is_png:
                    image.save(output, 'PNG', optimize=True)
                else:
                    image.convert('RGB').save(output, 'JPEG', quality=cls.JPEG_QUALITY, optimize=True)
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
            raise ProfileImageError('Not a readable JPG or PNG image') from exc
        return cls(
            content=output.getvalue(),
            content_type='image/png' if is_png else 'image/jpeg',
            extension='png' if is_png else 'jpg',
            original_size=original_size,
        )
