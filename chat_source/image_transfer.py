"""Validate uploads and create bounded WebP previews before UDP transmission."""
import base64
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, ImageSequence

from chat_frames import CHUNK, pack

UPLOAD_LIMIT = 30_000_000
PREVIEW_LIMIT = 512 * 1024
ANIMATION_FRAMES = 30
ANIMATION_EDGE = 480
IMAGE_EXTENSIONS = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.gif': 'GIF', '.webp': 'WEBP'}


def prepare_image(path: Path) -> tuple[bytes, int]:
    expected_format = IMAGE_EXTENSIONS.get(path.suffix.lower())
    if expected_format is None:
        raise ValueError('PNG, JPEG, GIF, WebP 이미지만 첨부할 수 있습니다.')
    with path.open('rb') as source:
        original = source.read(UPLOAD_LIMIT + 1)
    if not 0 < len(original) <= UPLOAD_LIMIT:
        raise ValueError('원본 이미지 한도는 30MB입니다.')
    target_bytes = min(PREVIEW_LIMIT, max(1024, len(original)))
    with Image.open(BytesIO(original), formats=(expected_format,)) as image:
        if getattr(image, 'is_animated', False):
            return encode_animation(image), len(original)
        image = ImageOps.exif_transpose(image)
        image.thumbnail((1440, 1440))
        image = image.convert('RGBA' if image.has_transparency_data else 'RGB')
        while True:
            for quality in (82, 66, 48):
                stream = BytesIO()
                image.save(stream, 'WEBP', quality=quality, method=3)
                if stream.tell() <= target_bytes:
                    return stream.getvalue(), len(original)
            image = image.resize((max(1, image.width * 3 // 4), max(1, image.height * 3 // 4)),
                                 Image.Resampling.LANCZOS)


def encode_animation(image: Image.Image) -> bytes:
    # Sample the entire timeline and keep the summed duration of skipped frames.
    stride = max(1, (image.n_frames + ANIMATION_FRAMES - 1) // ANIMATION_FRAMES)
    frames, durations = [], []
    for index, frame in enumerate(ImageSequence.Iterator(image)):
        frame.load()
        duration = min(60_000, max(40, frame.info.get('duration', 100) or 100))
        if index % stride == 0:
            resized = frame.convert('RGBA')
            resized.thumbnail((ANIMATION_EDGE, ANIMATION_EDGE))
            frames.append(resized)
            durations.append(duration)
        else:
            durations[-1] = min(60_000, durations[-1] + duration)
    while True:
        for quality in (76, 58, 40):
            output = BytesIO()
            frames[0].save(output, 'WEBP', save_all=True, append_images=frames[1:],
                           duration=durations, loop=0, quality=quality, method=3)
            if output.tell() <= PREVIEW_LIMIT:
                return output.getvalue()
        frames = [frame.resize((max(1, frame.width * 3 // 4), max(1, frame.height * 3 // 4)),
                               Image.Resampling.LANCZOS) for frame in frames]


def verify_preview(data: bytes) -> None:
    if not 0 < len(data) <= PREVIEW_LIMIT:
        raise ValueError('잘못된 미리보기 크기')
    with Image.open(BytesIO(data), formats=('WEBP',)) as image:
        edge = ANIMATION_EDGE if image.is_animated else 1440
        if max(image.size) > edge or image.n_frames > ANIMATION_FRAMES:
            raise ValueError('잘못된 미리보기 규격')
        for frame in ImageSequence.Iterator(image):
            frame.load()


def image_frames(name: str, data: bytes, **route):
    fields = dict(id=uuid4().hex, size=len(data), **route)
    yield pack('file_start', **fields, name=name, index=0, chunk='')
    for index, offset in enumerate(range(0, len(data), CHUNK)):
        chunk = base64.b64encode(data[offset:offset + CHUNK]).decode('ascii')
        yield pack('file', **fields, index=index, chunk=chunk)


