from datetime import datetime
import tkinter as tk

from theme import ACCENT, BORDER, FG, INPUT, MUTED


class Chart(tk.Canvas):
    def __init__(self, parent, **options):
        super().__init__(parent, background=INPUT, highlightthickness=0, **options)
        self.points = []
        self.label = ''
        self.axis_time = False
        self.bind('<Configure>', lambda _: self.draw())

    def update_series(self, points, label, axis_time=False):
        self.points, self.label, self.axis_time = points, label, axis_time
        self.draw()

    def draw(self):
        self.delete('all')
        width, height = self.winfo_width(), self.winfo_height()
        if width < 100 or height < 85:
            return
        self.create_text(12, 13, text=self.label, anchor='w', fill=FG)
        active = [y for _, y in self.points if y is not None]
        if not active:
            self.create_text(width/2, height/2, text='표시할 측정값 없음', fill=MUTED)
            return
        left, top, right, base = 60, 28, width-20, height-32
        low, high = self.points[0][0], self.points[-1][0]
        maximum = max(active) or 1
        for step in range(5):
            y = base-(base-top)*step/4
            self.create_line(left, y, right, y, fill=BORDER)
            self.create_text(left-7, y, text=f'{maximum*step/4:.1f}', anchor='e', fill=MUTED)
        last = None
        for x, value in self.points:
            if value is None:
                last = None
                continue
            px = left+(right-left)*(x-low)/max(high-low, 1)
            py = base-(base-top)*value/maximum
            if last is not None:
                self.create_line(*last, px, py, fill=ACCENT, width=2)
            if len(self.points) < 160:
                self.create_oval(px-2, py-2, px+2, py+2, fill=ACCENT, outline='')
            last = px, py
        for position, value, anchor in ((left,low,'w'), (right,high,'e')):
            text = datetime.fromtimestamp(value).strftime('%H:%M:%S') if self.axis_time and 0 <= value <= 253402300799 else f'{value:g}'
            self.create_text(position, base+13, text=text, anchor=anchor, fill=MUTED)
