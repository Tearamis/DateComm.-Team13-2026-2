"""Aligned byte bars for incoming and forwarded packet payloads."""
import json
import tkinter as tk
from tkinter import ttk

from packet_layout import FIELD_INFO, wire_spans
from packet_explanation import interpret, outcome
from theme import ACCENT, BORDER, FG, INPUT, MUTED, SELECT


class PacketMap(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent,padding=(2,0,2,0))
        self.inputs=(None,None)
        self.parts=([],[])
        self.actions=()
        self.selected=None
        self.items={}
        self.canvas=tk.Canvas(self,height=148,bg=INPUT,highlightthickness=0)
        self.canvas.pack(fill='x',pady=(0,8))
        self.canvas.bind('<Configure>',lambda _:self.draw())
        self.canvas.bind('<Button-1>',self.click)
        ttk.Label(self,text='막대 또는 필드 목록을 선택하면 바이트 범위와 역할을 확인할 수 있습니다.').pack(anchor='w',pady=(0,5))
        split=ttk.Panedwindow(self,orient='horizontal')
        split.pack(fill='both',expand=True)
        left,right=ttk.Frame(split),ttk.Frame(split,padding=(8,0,0,0))
        split.add(left,weight=5)
        split.add(right,weight=4)
        self.table=ttk.Treeview(left,columns=('side','key','size','share'),show='headings',height=6,selectmode='browse')
        for col,caption,width in [('side','단계',56),('key','필드',140),('size','크기',70),('share','비율',62)]:
            self.table.heading(col,text=caption)
            self.table.column(col,width=width,anchor='w',stretch=col=='key')
        scroll=ttk.Scrollbar(left,command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.table.pack(fill='both',expand=True)
        self.table.bind('<<TreeviewSelect>>',self.select_table)
        self.detail=tk.Text(right,wrap='word',background=INPUT,foreground=FG,insertbackground=ACCENT,
                            selectbackground=SELECT,relief='flat',padx=12,pady=10,height=6,state='disabled')
        detail_scroll=ttk.Scrollbar(right,command=self.detail.yview)
        self.detail.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side='right',fill='y')
        self.detail.tag_configure('context', foreground=ACCENT, font=('Malgun Gothic', 11, 'bold'))
        self.detail.pack(fill='both',expand=True)
        self.set_detail('패킷 기록에서 분석할 패킷을 선택하세요.')

    def set_detail(self,text,context=None):
        self.detail.configure(state='normal')
        self.detail.delete('1.0','end')
        text=text.encode('utf-8','backslashreplace').decode('utf-8')
        self.detail.insert('1.0',text)
        if context:
            start=text.find(context)
            if start >= 0:
                self.detail.tag_add('context',f'1.0+{start}c',f'1.0+{start+len(context)}c')
        self.detail.configure(state='disabled')

    def set_packet(self,before,after,actions=()):
        self.inputs=(before,after)
        self.actions=actions
        self.parts=tuple(wire_spans(data) for data in self.inputs)
        self.selected=None
        self.table.delete(*self.table.get_children())
        for side,parts in enumerate(self.parts):
            total=len(self.inputs[side] or b'')
            syntax=sum(span.width for span in parts if span.key=='syntax')
            for index,span in enumerate(parts):
                if span.key=='syntax':
                    continue
                label=FIELD_INFO.get(span.key,(span.key,'#8ba6c2',''))[0]
                self.table.insert('','end',iid=f'{side}:{index}',values=(
                    ('수신','송신')[side],f'{label} · {span.key}',f'{span.width} B',f'{100*span.width/total:.1f}%'))
            if syntax:
                self.table.insert('','end',iid=f'{side}:syntax',values=(
                    ('수신','송신')[side],'JSON 구분자',f'{syntax} B',f'{100*syntax/total:.1f}%'))
        self.set_detail('막대에서 필드를 클릭하거나 아래 목록에서 선택하세요.' if before is not None
                        else '패킷 기록에서 분석할 패킷을 선택하세요.')
        self.draw()

    def draw(self):
        self.canvas.delete('all')
        self.items.clear()
        width=self.canvas.winfo_width()
        if width<130:
            return
        left,right=19,width-19
        maximum=max((len(value) for value in self.inputs if value is not None),default=0)
        for side,data in enumerate(self.inputs):
            y=20+side*68
            title=('수신','송신')[side]
            status='데이터 없음' if data is None else f'{len(data):,} B'
            if side==1 and data is None and self.inputs[0] is not None:
                status='전송 없음'
            self.canvas.create_text(left,y,anchor='w',fill=FG,text=f'{title}  ·  {status}')
            self.canvas.create_rectangle(left,y+12,right,y+40,fill=INPUT,outline=BORDER)
            for index,span in enumerate(self.parts[side]):
                label,color,_=FIELD_INFO.get(span.key,(span.key,'#8ba6c2',''))
                x1=left+(right-left)*span.start/max(maximum,1)
                x2=left+(right-left)*span.stop/max(maximum,1)
                selected=self.selected in ((side,index),(side,span.key))
                box=self.canvas.create_rectangle(x1,y+12,x2,y+40,fill=color,
                                                 outline=FG if selected else INPUT,width=2 if selected else 1)
                self.items[box]=(side,index)
                name=f'{label} {span.width}B'
                if x2-x1>len(name)*8+10:
                    marker=self.canvas.create_text((x1+x2)/2,y+26,text=name,fill='#112033' if span.key!='syntax' else FG)
                    self.items[marker]=(side,index)

    def click(self,event):
        for item in reversed(self.canvas.find_overlapping(event.x,event.y,event.x+1,event.y+1)):
            if item in self.items:
                side,index=self.items[item]
                span=self.parts[side][index]
                key=f'{side}:syntax' if span.key=='syntax' else f'{side}:{index}'
                if self.table.exists(key):
                    self.table.selection_set(key)
                    self.table.see(key)
                self.show(side,index)
                return

    def select_table(self,event=None):
        selected=self.table.selection()
        if not selected:
            return
        side,index=selected[0].split(':')
        self.show(int(side),int(index) if index!='syntax' else index)

    def show(self,side,index):
        self.selected=(side,index)
        parts=self.parts[side]
        total=len(self.inputs[side])
        if index=='syntax':
            spans=[span for span in parts if span.key=='syntax']
            key='syntax'
        else:
            spans=[parts[index]]
            key=spans[0].key
        label,_,role=FIELD_INFO.get(key,(key,'#8ba6c2','프로토콜에 별도 설명이 정의되지 않은 JSON 필드입니다.'))
        size=sum(span.width for span in spans)
        ranges=', '.join(f'{span.start}–{span.stop-1}' for span in spans)
        description=f'{label}  ·  {size:,} / {total:,} B ({100*size/total:.1f}%)\n위치 {ranges} (0부터)'
        value=spans[0].value
        if key not in ('syntax','opaque'):
            shown=json.dumps(value,ensure_ascii=False,indent=2)
            if key=='checksum' and type(value) is int:
                shown+=f' (0x{value:08x})'
            if key=='data_length' and type(value) is int:
                shown+=' B'
            description+='\n\n값\n'+shown
        context=interpret(key,value,self.inputs[side])
        packet_result=outcome(*self.inputs,self.actions)
        description+='\n\n이 패킷에서의 의미\n'+context
        if packet_result:
            description+='\n\n중계 결과\n'+packet_result
        description+='\n\n필드의 일반 역할\n'+role
        self.set_detail(description,context)
        self.draw()

