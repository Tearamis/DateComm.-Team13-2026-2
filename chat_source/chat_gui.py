"""Tkinter desktop client for the reliable UDP chat transport."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
from pathlib import Path
from queue import Empty, SimpleQueue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image, ImageSequence, ImageTk

from chat_frames import CHUNK, TEXT_LIMIT, pack, unpack, valid_name
from client import ChatClient
from image_transfer import PREVIEW_LIMIT, image_frames, prepare_image


def load_preview_frames(data: bytes, size: tuple[int, int], master):
    frames = []
    with Image.open(BytesIO(data), formats=('WEBP',)) as image:
        for frame in ImageSequence.Iterator(image):
            frame.load()
            duration = max(40, frame.info.get('duration', 100) or 100)
            thumb = frame.copy()
            thumb.thumbnail(size)
            frames.append((ImageTk.PhotoImage(thumb, master=master), duration))
    return frames


@dataclass
class IncomingFile:
    name: str
    size: int
    started: float
    upload_ms: int
    data: bytearray = field(default_factory=bytearray)


@dataclass
class ReceivedImage:
    name: str
    data: bytes
    transfer_seconds: float


class ChatWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.client: ChatClient | None = None
        self.events: SimpleQueue = SimpleQueue()
        self.busy = False
        self.peers: dict[int, str] = {}
        self.incoming: dict[tuple[int, str], IncomingFile] = {}
        self.received: list[ReceivedImage] = []
        self.image_window: ImageLibrary | None = None
        self.photos: list[list[tuple[ImageTk.PhotoImage, int]]] = []
        self.uploading = False
        self.closing = False
        root.title('UDP 채팅')
        width = min(1280, root.winfo_screenwidth() - 64)
        height = min(850, root.winfo_screenheight() - 100)
        root.geometry(f'{width}x{height}')
        root.minsize(660, 470)
        root.configure(bg='#eef3f8')
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#eef3f8')
        style.configure('TLabel', background='#eef3f8', foreground='#203450', font=('Malgun Gothic', 10))
        style.configure('Title.TLabel', font=('Malgun Gothic', 23, 'bold'))
        style.configure('TButton', font=('Malgun Gothic', 10), padding=(10, 5))

        frame = ttk.Frame(root, padding=22)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(3, weight=1)
        ttk.Label(frame, text='UDP 채팅', style='Title.TLabel').grid(row=0, sticky='w')
        self.status = tk.StringVar(value='연결 대기')
        ttk.Label(frame, textvariable=self.status).grid(row=1, sticky='w', pady=(0, 14))
        self.stats = tk.StringVar()
        ttk.Label(frame, textvariable=self.stats).grid(row=1, sticky='e', pady=(0, 14))
        endpoint = ttk.Frame(frame)
        endpoint.grid(row=2, sticky='ew', pady=(0, 12))
        endpoint.columnconfigure(1, weight=1)
        ttk.Label(endpoint, text='서버').grid(row=0, column=0, padx=(0, 8))
        self.host = ttk.Entry(endpoint)
        self.host.insert(0, '127.0.0.1')
        self.host.grid(row=0, column=1, sticky='ew')
        self.port = ttk.Entry(endpoint, width=7)
        self.port.insert(0, '5000')
        self.port.grid(row=0, column=2, padx=8)
        self.connect_button = ttk.Button(endpoint, text='연결', command=self.toggle_connection)
        self.connect_button.grid(row=0, column=3)
        ttk.Label(endpoint, text='닉네임').grid(row=1, column=0, sticky='w', pady=(8, 0))
        self.nickname = ttk.Entry(endpoint)
        self.nickname.grid(row=1, column=1, columnspan=3, sticky='ew', pady=(8, 0))
        self.nickname.insert(0, '사용자')
        self.recipient = ttk.Combobox(endpoint, state='readonly', values=('전체 채팅',))
        self.recipient.current(0)
        self.recipient.grid(row=2, column=1, columnspan=3, sticky='ew', pady=(8, 0))
        ttk.Label(endpoint, text='받는 사람').grid(row=2, column=0, sticky='w', pady=(8, 0))

        transcript = ttk.Frame(frame)
        transcript.grid(row=3, sticky='nsew')
        self.transcript = tk.Text(transcript, state='disabled', wrap='word', bg='white', fg='#203450',
                                  relief='flat', padx=14, pady=12, font=('Malgun Gothic', 11))
        scrollbar = ttk.Scrollbar(transcript, command=self.transcript.yview)
        self.transcript.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self.transcript.pack(side='left', fill='both', expand=True)
        self.transcript.tag_config('system', foreground='#596e81')
        self.transcript.tag_config('mine', foreground='#126761')

        composer = ttk.Frame(frame)
        composer.grid(row=4, sticky='ew', pady=(12, 0))
        composer.columnconfigure(0, weight=1)
        self.message = ttk.Entry(composer, font=('Malgun Gothic', 11))
        self.message.grid(row=0, column=0, sticky='ew')
        self.message.bind('<Return>', self.send)
        self.send_button = ttk.Button(composer, text='전송', command=self.send)
        self.send_button.grid(row=0, column=1, padx=(8, 0))
        self.attach_button = ttk.Button(composer, text='이미지 첨부', command=self.attach)
        self.attach_button.grid(row=0, column=2, padx=(8, 0))
        ttk.Button(composer, text='받은 이미지', command=self.show_files).grid(row=0, column=3, padx=(8, 0))
        self.refresh()
        root.after(40, self.drain_events)

    def append(self, message: str, tag: str = 'system') -> None:
        self.transcript.configure(state='normal')
        self.transcript.insert('end', f'{datetime.now():%H:%M}  {message}\n', tag)
        self.transcript.configure(state='disabled')
        self.transcript.see('end')

    def refresh(self) -> None:
        connected = self.client is not None
        self.connect_button.configure(text='연결 해제' if connected else '연결',
                                      state='disabled' if self.busy else 'normal')
        for field in (self.host, self.port, self.nickname):
            field.configure(state='disabled' if connected or self.busy else 'normal')
        for field in (self.message, self.send_button):
            field.configure(state='normal' if connected and not self.busy else 'disabled')
        self.attach_button.configure(state='normal' if connected and not self.busy and not self.uploading else 'disabled')

    def toggle_connection(self) -> None:
        if self.client is not None:
            self.disconnect()
            return
        host = self.host.get().strip()
        try:
            port = int(self.port.get())
            if not host or not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            self.append('서버 주소와 1~65535 범위의 포트를 입력하세요.')
            return
        name = self.nickname.get().strip()
        if not valid_name(name, 16):
            self.append('닉네임을 1~16자의 표시 가능한 문자로 입력하세요.')
            return
        self.busy = True
        self.status.set('연결 중')
        self.refresh()
        threading.Thread(target=self.connect_worker, args=(host, port, name), daemon=True).start()

    def connect_worker(self, host: str, port: int, name: str) -> None:
        client = None
        ready = False
        try:
            client = ChatClient(host, port, notify=lambda text: self.events.put(('notice', text)),
                                on_message=lambda text: self.events.put(('message', (text, time.perf_counter()))))
            ready = client.connect() and client.send_message(pack('join', name=name))
            if ready:
                self.events.put(('connected', client))
                return
        except OSError as error:
            self.events.put(('notice', f'연결 오류 · {error}'))
        finally:
            if client is not None and not ready:
                client.shutdown()
        self.events.put(('disconnected', None))

    def disconnect(self) -> None:
        client, self.client = self.client, None
        self.busy = True
        self.status.set('연결 해제 중')
        self.refresh()

        def stop() -> None:
            try:
                client.shutdown()
            finally:
                self.events.put(('disconnected', None))

        threading.Thread(target=stop, daemon=True).start()

    def drain_events(self) -> None:
        while True:
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                break
            if kind == 'notice':
                self.append(value.strip())
            elif kind == 'message':
                self.handle_message(*value)
            elif kind == 'preview':
                client, name, data, original, label = value
                if self.client is client:
                    self.append_image(f'나 · {label}  {name} ({original:,} → {len(data):,}바이트)', data, 'mine')
            elif kind == 'upload_done':
                self.uploading = False
                self.refresh()
            elif kind == 'connected':
                self.client = value
                self.busy = False
                self.status.set(f'연결됨  ·  {value.server[0]}:{value.server[1]}')
                self.refresh()
                self.message.focus_set()
            elif kind == 'disconnected':
                self.busy = False
                self.status.set('연결 대기')
                self.peers.clear()
                self.incoming.clear()
                self.update_roster()
                self.refresh()
        if self.client is not None and (self.closing or not self.client.connected):
            self.disconnect()
        if self.client is not None:
            transport = self.client.transport
            with transport.lock:
                peer = transport.get_peer(self.client.server)
                self.stats.set(f'혼잡 윈도우 {peer.congestion_window:.1f}  ·  재전송 {peer.stats["retransmitted"]}회')
        else:
            self.stats.set('')
        if self.closing and not self.busy:
            self.root.destroy()
            return
        self.root.after(40, self.drain_events)

    def update_roster(self) -> None:
        selected = self.recipient.get()
        choices = ['전체 채팅', *(f'{peer} · {name}' for peer, name in sorted(self.peers.items()))]
        self.recipient.configure(values=choices)
        self.recipient.set(selected if selected in choices else '')

    def target(self) -> int | None:
        index = self.recipient.current()
        if index < 0:
            self.append('받는 사람을 선택하세요.')
            return None
        return int(self.recipient.get().split(' · ', 1)[0]) if index > 0 else 0

    def handle_message(self, message: str, received_at: float) -> None:
        frame = unpack(message)
        if frame is None:
            self.append(f'서버  {message}')
            return
        kind, peer = frame.get('kind'), frame.get('peer')
        if kind == 'join':
            self.peers[peer] = frame['name']
            self.update_roster()
        elif kind == 'leave':
            self.peers.pop(peer, None)
            self.incoming = {key: value for key, value in self.incoming.items() if key[0] != peer}
            self.update_roster()
        elif kind in ('text', 'error'):
            label = self.peers.get(peer, '서버')
            scope = ' · 귓속말' if frame.get('private') else ''
            self.append(f'{label}{scope}  {frame["text"]}')
        elif kind in ('file_start', 'file'):
            self.receive_file(frame, received_at)

    def send(self, event=None) -> None:
        text = self.message.get().strip()
        if not text or self.client is None:
            return
        target = self.target()
        if target is None:
            return
        frame = pack('text', to=target, text=text)
        if len(text.encode('utf-8')) > TEXT_LIMIT or len(frame.encode('utf-8')) > 980:
            self.append(f'메시지를 줄여 주세요. 텍스트 한도는 UTF-8 기준 {TEXT_LIMIT}바이트입니다.')
        elif self.client.send_message(frame):
            self.append(f'나 · {self.recipient.get()}  {text}', 'mine')
            self.message.delete(0, 'end')
        else:
            self.append('메시지를 전송 대기열에 추가하지 못했습니다.')

    def attach(self) -> None:
        client = self.client
        if client is None or self.uploading:
            return
        target = self.target()
        if target is None:
            return
        if not self.peers:
            self.append('이미지를 받을 사용자가 없습니다.')
            return
        filename = filedialog.askopenfilename(parent=self.root, filetypes=[
            ('이미지 (PNG, JPEG, GIF, WebP)', '*.png *.jpg *.jpeg *.gif *.webp')])
        if not filename:
            return
        path = Path(filename)
        if not valid_name(path.name, 64):
            self.append('이미지 이름은 64자 이내로 지정하세요.')
            return
        self.uploading = True
        self.refresh()
        threading.Thread(target=self.upload_image,
                         args=(client, path, target, self.recipient.get()), daemon=True).start()

    def upload_image(self, client: ChatClient, path: Path, target: int, label: str) -> None:
        try:
            data, original = prepare_image(path)
            if not client.connected:
                return
            self.events.put(('preview', (client, path.name, data, original, label)))
            for frame in image_frames(path.name, data, to=target):
                if not client.send_message(frame):
                    self.events.put(('notice', '이미지 전송이 중단됐습니다.'))
                    break
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            self.events.put(('notice', f'이미지 첨부 실패 · {error}'))
        finally:
            self.events.put(('upload_done', None))

    def append_image(self, caption: str, data: bytes, tag: str = 'system') -> None:
        try:
            frames = load_preview_frames(data, (480, 320), self.root)
        except (OSError, ValueError, Image.DecompressionBombError):
            self.append('압축 이미지를 표시할 수 없습니다.')
            return
        self.append(caption, tag)
        self.photos.append(frames)
        self.transcript.configure(state='normal')
        image_name = self.transcript.image_create('end-1c', image=frames[0][0], pady=5)
        self.transcript.insert('end-1c', '\n')
        self.transcript.configure(state='disabled')
        self.transcript.see('end')
        if len(frames) > 1:
            self.root.after(frames[0][1], self.animate_inline, image_name, frames, 1)

    def animate_inline(self, image_name, frames, index=0) -> None:
        if self.closing:
            return
        if self.transcript.bbox(image_name) is None:
            self.root.after(250, self.animate_inline, image_name, frames, index)
            return
        photo, duration = frames[index]
        self.transcript.image_configure(image_name, image=photo)
        self.root.after(duration, self.animate_inline, image_name, frames, (index + 1) % len(frames))

    def receive_file(self, frame: dict, received_at: float) -> None:
        key = frame['peer'], frame['id']
        if frame['kind'] == 'file_start':
            if len(self.incoming) >= 8 or not 0 < frame['size'] <= PREVIEW_LIMIT:
                return
            upload_ms = frame.get('upload_ms', 0)
            if type(upload_ms) is not int or upload_ms < 0:
                return
            self.incoming[key] = IncomingFile(frame['name'], frame['size'], received_at, upload_ms)
            return
        transfer = self.incoming.get(key)
        if transfer is None:
            return
        try:
            chunk = base64.b64decode(frame['chunk'], validate=True)
        except (ValueError, binascii.Error):
            self.incoming.pop(key)
            return
        offset = frame['index'] * CHUNK
        if offset != len(transfer.data) or len(chunk) != min(CHUNK, transfer.size - offset):
            self.incoming.pop(key)
            return
        transfer.data.extend(chunk)
        if len(transfer.data) == transfer.size:
            self.incoming.pop(key)
            if len(self.received) >= 20:
                self.received.pop(0)
            data = bytes(transfer.data)
            seconds = transfer.upload_ms / 1000 + received_at - transfer.started
            self.received.append(ReceivedImage(transfer.name, data, seconds))
            if self.image_window is not None:
                self.image_window.refresh()
            scope = ' · 귓속말' if frame.get('private') else ''
            self.append_image(f'{self.peers.get(key[0], key[0])}{scope}  {transfer.name} ({transfer.size:,}바이트)', data)

    def show_files(self) -> None:
        if self.image_window is None:
            self.image_window = ImageLibrary(self)
        else:
            self.image_window.window.lift()

    def close(self) -> None:
        self.closing = True


class ImageLibrary:
    def __init__(self, chat: ChatWindow):
        self.chat = chat
        self.window = tk.Toplevel(chat.root)
        self.window.title('받은 이미지')
        self.window.geometry(f'{min(1110, self.window.winfo_screenwidth() - 80)}x'
                             f'{min(710, self.window.winfo_screenheight() - 110)}')
        self.window.minsize(680, 420)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.items: dict[str, ReceivedImage] = {}
        self.frames: list[tuple[ImageTk.PhotoImage, int]] = []
        self.timer = None
        self.current = None

        layout = ttk.Panedwindow(self.window, orient='horizontal')
        layout.pack(fill='both', expand=True, padx=14, pady=14)
        left = ttk.Frame(layout, padding=(0, 0, 8, 0))
        right = ttk.Frame(layout, padding=(8, 0, 0, 0))
        layout.add(left, weight=2)
        layout.add(right, weight=3)
        self.listing = ttk.Treeview(left, columns=('name', 'size', 'time'), show='headings', selectmode='browse')
        for field, caption, width in [('name', '파일명', 200), ('size', '크기', 84), ('time', '전송시간', 88)]:
            self.listing.heading(field, text=caption)
            self.listing.column(field, width=width, stretch=field == 'name')
        scroll = ttk.Scrollbar(left, command=self.listing.yview)
        self.listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.listing.pack(fill='both', expand=True)
        self.listing.bind('<<TreeviewSelect>>', self.select)
        self.heading = ttk.Label(right, text='이미지를 선택하세요.')
        self.heading.pack(anchor='w', pady=(0, 8))
        self.preview = tk.Label(right, bg='white', text='미리보기', fg='#596e81')
        self.preview.pack(fill='both', expand=True)
        self.save_button = ttk.Button(right, text='압축 이미지 저장', command=self.save)
        self.save_button.pack(anchor='e', pady=(10, 0))
        self.refresh()

    def refresh(self) -> None:
        selected = self.listing.selection()
        for key in self.listing.get_children():
            self.listing.delete(key)
        self.items = {str(id(item)): item for item in reversed(self.chat.received)}
        for key, item in self.items.items():
            self.listing.insert('', 'end', iid=key,
                                values=(item.name, f'{len(item.data):,} B', f'{item.transfer_seconds:.3f}초'))
        if self.items:
            key = selected[0] if selected and selected[0] in self.items else next(iter(self.items))
            self.listing.selection_set(key)
        self.select()

    def select(self, event=None) -> None:
        selected = self.listing.selection()
        item = self.items.get(selected[0]) if selected else None
        if item is self.current and item is not None:
            return
        self.current = item
        self.stop_animation()
        self.frames.clear()
        self.preview.configure(image='', text='미리보기')
        self.save_button.configure(state='normal' if item else 'disabled')
        if item is None:
            self.heading.configure(text='받은 이미지가 없습니다.')
            return
        self.heading.configure(text=f'{item.name}  ·  전송 {item.transfer_seconds:.3f}초')
        try:
            self.frames = load_preview_frames(item.data, (510, 500), self.window)
        except (OSError, ValueError):
            self.frames.clear()
            self.preview.configure(text='미리보기 실패')
            return
        self.draw_frame(0)

    def draw_frame(self, index: int) -> None:
        photo, duration = self.frames[index]
        self.preview.configure(image=photo, text='')
        if len(self.frames) > 1:
            self.timer = self.window.after(duration, self.draw_frame, (index + 1) % len(self.frames))

    def stop_animation(self) -> None:
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.timer = None

    def save(self) -> None:
        if self.current is None:
            return
        item = self.current
        safe_name = item.name.replace(chr(92), '/').rsplit('/', 1)[-1]
        filename = filedialog.asksaveasfilename(
            parent=self.window, initialfile=Path(safe_name).stem + '.webp',
            defaultextension='.webp', filetypes=[('WebP 이미지', '*.webp')])
        if filename:
            try:
                Path(filename).write_bytes(item.data)
                self.chat.append(f'저장 완료 · {Path(filename).name}')
            except OSError as error:
                self.chat.append(f'저장 실패 · {error}')

    def close(self) -> None:
        self.stop_animation()
        self.chat.image_window = None
        self.window.destroy()


def main() -> None:
    root = tk.Tk()
    ChatWindow(root)
    root.mainloop()


if __name__ == '__main__':
    main()

