import argparse
from pathlib import Path
import csv
import random
import struct
import tempfile
import time
import tkinter as tk
import zlib

from PIL import Image

from chat_gui import ChatWindow, filedialog
from image_transfer import UPLOAD_LIMIT, PREVIEW_LIMIT, prepare_image
from server import ChatServer

parser = argparse.ArgumentParser(description='Measure image compression and GUI display on localhost')
parser.add_argument('--output', type=Path, default=Path('image_benchmark.csv'))
options = parser.parse_args()

server = ChatServer('127.0.0.1', 0)
server.start()
root = tk.Tk()
root.withdraw()
alice = ChatWindow(tk.Toplevel(root))
bob = ChatWindow(tk.Toplevel(root))


def wait_for(predicate, timeout=20):
    deadline = time.perf_counter() + timeout
    while not predicate():
        root.update()
        if time.perf_counter() > deadline:
            raise AssertionError('GUI state did not update')
        time.sleep(.005)


try:
    for window, name in ((alice, '앨리스'), (bob, '밥')):
        window.nickname.delete(0, 'end')
        window.nickname.insert(0, name)
        window.port.delete(0, 'end')
        window.port.insert(0, str(server.address[1]))
        window.toggle_connection()
        wait_for(lambda: window.client and window.client.connected)
    wait_for(lambda: alice.peers and bob.peers)
    alice.recipient.current(1)
    rows = []
    with tempfile.TemporaryDirectory() as directory:
        paths = []
        directory = Path(directory)
        png = directory / '30MB.png'
        pixels = random.Random(17).randbytes(3000 * 3200 * 3)
        Image.frombytes('RGB', (3000, 3200), pixels).save(png)
        # An unknown ancillary chunk pads this valid PNG to exactly 30,000,000 bytes.
        raw = png.read_bytes()
        ancillary = b'paDd' + bytes(UPLOAD_LIMIT - len(raw) - 12)
        png.write_bytes(raw[:-12] + struct.pack('>I', len(ancillary)-4) + ancillary
                        + struct.pack('>I', zlib.crc32(ancillary)) + raw[-12:])
        assert png.stat().st_size == UPLOAD_LIMIT
        paths.append(png)
        too_large = directory / 'large.png'
        too_large.write_bytes(png.read_bytes() + b'x')
        fake = directory / 'fake.png'
        fake.write_bytes(b'not an image')
        non_image = directory / 'test.txt'
        non_image.write_text('not an image')
        for invalid in (too_large, fake, non_image):
            try:
                prepare_image(invalid)
            except (ValueError, OSError):
                pass
            else:
                raise AssertionError(f'accepted {invalid.name}')
        for ext in ('jpg', 'gif', 'webp'):
            path = directory / ('sample.' + ext)
            img = Image.effect_noise((640, 420), 35).convert('RGB')
            img.save(path, save_all=True, append_images=[Image.new('RGB', img.size, 'red')], duration=100) if ext in ('gif', 'webp') else img.save(path)
            paths.append(path)
        for path in paths:
            for repeat in range(3):
                before = len(bob.received)
                photo_count = len(alice.photos)
                filedialog.askopenfilename = lambda **kwargs: str(path)
                wall = time.perf_counter()
                cpu = time.process_time()
                alice.attach()
                wait_for(lambda: len(alice.photos) > photo_count)
                local = time.perf_counter()
                wait_for(lambda: len(bob.received) > before and len(bob.photos) > before)
                end = time.perf_counter()
                item = bob.received[-1]
                name, preview = item.name, item.data
                assert item.transfer_seconds >= 0
                original = path.stat().st_size
                assert name == path.name and len(preview) <= PREVIEW_LIMIT
                rows.append(dict(format=path.suffix[1:], repeat=repeat + 1, original_bytes=original,
                                 preview_bytes=len(preview), reduction_pct=round(100*(1-len(preview)/original),2),
                                 local_preview_s=round(local-wall,4), recipient_display_s=round(end-wall,4),
                                 transport_s=round(item.transfer_seconds,4),
                                 process_cpu_s=round(time.process_time()-cpu,4)))
                wait_for(lambda: not alice.uploading)
                if path.suffix in ('.gif', '.webp'):
                    for chat in (alice, bob):
                        photo = str(chat.photos[-1][0][0])
                        names = [name for name in chat.transcript.image_names()
                                 if str(name).startswith(photo)]
                        assert len(names) == 1 and len(chat.photos[-1]) > 1
                        name = names[0]
                        first = str(chat.transcript.image_cget(name, 'image'))
                        wait_for(lambda: str(chat.transcript.image_cget(name, 'image')) != first)
        bob.show_files()
        library = bob.image_window
        assert library is not None
        for ext in ('gif', 'webp'):
            selected = next(key for key, item in library.items.items() if item.name.endswith('.' + ext))
            library.listing.selection_set(selected)
            library.select()
            assert len(library.frames) > 1
            assert library.listing.item(selected)['values'][2].endswith('초')
            first = str(library.preview.cget('image'))
            wait_for(lambda: str(library.preview.cget('image')) != first)
        destination = directory / 'saved.webp'
        filedialog.asksaveasfilename = lambda **kwargs: str(destination)
        library.save_button.invoke()
        assert destination.read_bytes() == library.current.data
        library.close()
    with options.output.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print('GUI OK: 30 MB PNG and images wider than 2048, JPEG, GIF, WebP; animated inline and side-by-side previews, transfer time and WebP save')
    print('Rejected: >30 MB, non-image extension, fake image content')
finally:
    alice.close()
    bob.close()
    wait_for(lambda: not alice.root.winfo_exists() and not bob.root.winfo_exists())
    root.destroy()
    server.shutdown()

