"""Reading, identifying and normalising a contact photo.

Moved from app/app.py unchanged, apart from the thumbnail helper at the end,
which the contact list needs and the old single-page UI did not.
"""

import io
import logging
import threading
from collections import OrderedDict
from typing import Optional, Tuple

from PIL import Image, ImageOps

logger = logging.getLogger('guivcard.photo')

IMAGE_SIGNATURES = (
    (b'\xff\xd8\xff', 'JPEG', 'image/jpeg'),
    (b'\x89PNG\r\n\x1a\n', 'PNG', 'image/png'),
    (b'GIF87a', 'GIF', 'image/gif'),
    (b'GIF89a', 'GIF', 'image/gif'),
)


def detect_image(data: bytes) -> Optional[Tuple[str, str]]:
    """Return (vCard TYPE, MIME type) for a supported image, else None.

    Read from the bytes themselves: an uploaded PNG used to be labelled
    TYPE=JPEG and served as image/jpeg regardless of what it actually was.
    """
    if not data:
        return None
    for signature, vcard_type, mime in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return vcard_type, mime
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'WEBP', 'image/webp'
    return None


# A photo is bounded on both axes: 1024 px is past what any client displays
# (Android keeps 720), and half a megabyte keeps the card under the size a
# stock server accepts — an nginx in front of a CardDAV server commonly stops
# at 1 MB, and base64 inflates the bytes by a third.
PHOTO_MAX_DIMENSION = 1024
PHOTO_MAX_BYTES = 512 * 1024

#: What a list row needs. Small enough that a screenful costs little, large
#: enough for a retina avatar.
THUMBNAIL_DIMENSION = 96

# Decoding is bounded too: an 8 MB PNG can expand into gigabytes of bitmap.
# Pillow warns at this count and refuses at twice it; 40 MP is past any phone.
Image.MAX_IMAGE_PIXELS = 40_000_000


def _decode(data: bytes):
    """Decode, straighten and strip one image. Raises ValueError if unreadable.

    An uploaded photo carries EXIF: the GPS coordinates of where it was taken,
    the camera model, the timestamp, sometimes XMP. All of that used to be
    written into the contact card and synced to every device and the server.
    Decoding and re-encoding here drops it, because nothing is carried over.
    """
    try:
        with Image.open(io.BytesIO(data)) as opened:
            # Apply the orientation flag, then drop it with everything else.
            image = ImageOps.exif_transpose(opened)
            # A palette image may carry transparency; expand it to find out.
            if image.mode == 'P':
                image = image.convert('RGBA' if 'transparency' in image.info else 'RGB')
            keeps_alpha = image.mode in ('RGBA', 'LA')
            image = image.convert('RGBA' if keeps_alpha else 'RGB')
            image.load()
            # The JPEG encoder writes only what save() is given, but the PNG
            # one falls back to im.info, so a transparent photo could carry
            # its EXIF through. Drop it here rather than rely on the encoder.
            for key in ('exif', 'xmp', 'XML:com.adobe.xmp', 'icc_profile', 'photoshop'):
                image.info.pop(key, None)
    except Exception as error:
        logger.warning("Could not decode uploaded photo: %s", type(error).__name__)
        raise ValueError(
            "That image could not be read. Use a JPEG, PNG, GIF or WebP file."
        )
    return image, keeps_alpha


def normalize_photo(data: bytes) -> Tuple[bytes, str, str]:
    """Straighten, shrink and strip an uploaded photo.

    Returns (bytes, vCard TYPE, MIME type).

    It also applies the EXIF orientation, which Google Contacts ignores — a
    photo taken in portrait showed up lying on its side — and bounds the
    result, since a phone photo becomes several megabytes of base64 that a
    stock server refuses and every client re-downloads on each sync.
    """
    image, keeps_alpha = _decode(data)

    # Transparency needs PNG; anything else is smaller as JPEG.
    fmt, vcard_type, mime = (
        ('PNG', 'PNG', 'image/png') if keeps_alpha else ('JPEG', 'JPEG', 'image/jpeg')
    )

    smallest = None
    for dimension in (PHOTO_MAX_DIMENSION, 800, 640, 512, 400):
        candidate = image.copy()
        candidate.thumbnail((dimension, dimension), Image.Resampling.LANCZOS)
        qualities = (90, 80, 70) if fmt == 'JPEG' else (None,)
        for quality in qualities:
            buf = io.BytesIO()
            if quality is None:
                candidate.save(buf, format=fmt, optimize=True)
            else:
                candidate.save(buf, format=fmt, quality=quality, optimize=True)
            encoded = buf.getvalue()
            if len(encoded) <= PHOTO_MAX_BYTES:
                return encoded, vcard_type, mime
            if smallest is None or len(encoded) < len(smallest):
                smallest = encoded

    # Nothing fitted the budget. The smallest attempt still beats the original,
    # and the server's own limit will report it if it is still too large.
    logger.warning("Photo still %d bytes after scaling down.", len(smallest))
    return smallest, vcard_type, mime


class ThumbnailCache:
    """Recently scaled avatars, keyed by the card's identity and version.

    Bounded by count rather than bytes: a 96 pixel avatar is a few kilobytes,
    so a few hundred of them is small, and the key carries the ETag, so an
    entry can never be stale — a changed card simply has a different key.
    """

    def __init__(self, limit: int = 512):
        self._limit = limit
        self._lock = threading.Lock()
        self._items: 'OrderedDict[tuple, Tuple[bytes, str]]' = OrderedDict()

    def get(self, key: tuple):
        with self._lock:
            found = self._items.get(key)
            if found is not None:
                self._items.move_to_end(key)
            return found

    def put(self, key: tuple, value: Tuple[bytes, str]) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self._limit:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


THUMBNAILS = ThumbnailCache()


def thumbnail(data: bytes) -> Tuple[bytes, str]:
    """A small square-ish avatar for a list row. Returns (bytes, MIME type).

    Transparency is kept, because an avatar cut out of its background looks
    wrong on a dark surface once it is flattened onto white.
    """
    image, keeps_alpha = _decode(data)
    fmt, mime = ('PNG', 'image/png') if keeps_alpha else ('JPEG', 'image/jpeg')
    image.thumbnail((THUMBNAIL_DIMENSION, THUMBNAIL_DIMENSION), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if fmt == 'JPEG':
        image.save(buf, format=fmt, quality=82, optimize=True)
    else:
        image.save(buf, format=fmt, optimize=True)
    return buf.getvalue(), mime
