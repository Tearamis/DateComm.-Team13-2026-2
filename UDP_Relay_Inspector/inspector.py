"""UDP Chat relay controls, packet history, decoder, and charts."""
from dataclasses import asdict
from datetime import datetime
import tkinter as tk
from tkinter import ttk

from chart import Chart
from packet_map import PacketMap
from theme import FG, INPUT, SELECT, apply_theme
from chat_frames import unpack
from protocol import ProtocolError, calculate_checksum, decode_packet
from relay import Impairments, Relay, resolve_seed


def decode(data):
    if data is None:
        return None
    result = {'UDP 페이로드 바이트': len(data)}
    try:
        packet = decode_packet(data)
        crc = calculate_checksum(packet)
        result.update(asdict(packet))
        result['자체 CRC32 재계산'] = f'0x{crc:08x}'
        result['CRC32 일치'] = crc == packet.checksum
        if packet.data_length is not None:
            result['UTF-8 데이터 길이 일치'] = len(packet.message.encode('utf-8')) == packet.data_length
        app = unpack(packet.message)
        if app is not None:
            result['채팅 응용 데이터'] = app
    except (ProtocolError, UnicodeError, RecursionError, ValueError):
        result['판정'] = 'UDP Chat 형식 해석 실패'
    return result


class RelayInspector:
    def __init__(self, root):
        self.root = root
        self.relay = None
        self.records = {}
        self.last_id = 0
        self.entries = {}
        self.last_log = None
        root.title('UDP Chat 중계 검사기')
        root.geometry(f'{min(1380,root.winfo_screenwidth()-65)}x{min(900,root.winfo_screenheight()-85)}')
        root.minsize(850, 570)
        root.protocol('WM_DELETE_WINDOW', self.close)

        controls = ttk.Labelframe(root, text='중계 연결 및 장애 설정', padding=10)
        controls.pack(fill='x', padx=12, pady=8)
        for fields in (
            [('listen_host','중계 수신 IP','127.0.0.1'),('listen_port','중계 포트','6001'),
             ('target_host','실제 서버 IP','127.0.0.1'),('target_port','서버 포트','6000')],
            [('loss','손실 %','0'),('delay','지연 ms','0'),('jitter','지터 ±ms','0'),
             ('duplicate','중복 %','0'),('reorder','추가 지연 %','0'),('corrupt','손상 %','0')],
        ):
            row = ttk.Frame(controls)
            row.pack(fill='x', pady=(0,5))
            for index,(key,label,value) in enumerate(fields):
                ttk.Label(row,text=label).grid(row=0,column=index,padx=(0,10),sticky='w')
                entry=ttk.Entry(row,width=17 if 'host' in key else 11)
                entry.insert(0,value)
                entry.grid(row=1,column=index,padx=(0,10),sticky='w')
                self.entries[key]=entry
        bar=ttk.Frame(controls)
        bar.pack(fill='x',pady=(3,0))
        self.direction=self.choose(bar, '방향', ('양방향','클라이언트 → 서버','서버 → 클라이언트'), 18)
        self.kind=self.choose(bar, '패킷', ('전체','CHAT','ACK'), 7)
        self.seed_mode=self.choose(bar, '시드', ('직접 입력','현재 컴퓨터 시간'), 15)
        self.seed_mode.bind('<<ComboboxSelected>>', lambda _: self.controls_running(self.relay is not None))
        self.seed_entry=ttk.Entry(bar,width=12)
        self.seed_entry.insert(0,'17')
        self.seed_entry.pack(side='left',padx=(0,8))
        self.action=ttk.Button(bar,text='중계 시작',command=self.toggle)
        self.action.pack(side='left')
        self.apply_button=ttk.Button(bar,text='장애 설정 적용',command=self.apply_settings,state='disabled')
        self.apply_button.pack(side='left',padx=(8,0))
        active=ttk.Frame(controls)
        active.pack(fill='x',pady=(6,0))
        self.seed_label=ttk.Label(active,text='적용 시드 —')
        self.seed_label.pack(side='left')
        self.current_settings=ttk.Label(active)
        self.current_settings.pack(side='left',padx=10)
        self.applied_seed_mode=None
        self.status=ttk.Label(root,text='실제 UDP Chat 서버를 켠 뒤 중계를 시작하세요.',padding=(12,2))
        self.status.pack(fill='x')
        self.summary=ttk.Label(root,padding=(12,2))
        self.summary.pack(fill='x')

        self.tabs=ttk.Notebook(root)
        self.tabs.pack(fill='both',expand=True,padx=12,pady=(6,10))
        history=ttk.Frame(self.tabs,padding=8)
        self.tabs.add(history,text='패킷 기록')
        ttk.Label(history,text='최근 500건 · 최신순 · 행을 선택한 뒤 Enter 또는 더블클릭으로 패킷 구조를 엽니다.').pack(anchor='w',pady=(0,6))
        table_area=ttk.Frame(history)
        table_area.pack(fill='both',expand=True)
        fields=[('id','#',48),('time','수신 시각',102),('route','출발지 → 목적지',272),('kind','종류',78),
                ('seq','SEQ',60),('ack','ACK',60),('size','수신 → 송신 B',110),('state','처리 결과',180)]
        self.table=ttk.Treeview(table_area,columns=[field[0] for field in fields],show='headings',selectmode='browse')
        for name,title,width in fields:
            self.table.heading(name,text=title)
            self.table.column(name,width=width,anchor='w',stretch=name in ('route','state'))
        scroll=ttk.Scrollbar(table_area,command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.table.pack(fill='both',expand=True)
        self.table.bind('<<TreeviewSelect>>',self.select_packet)
        self.table.bind('<Double-1>',self.open_details)
        self.table.bind('<Return>',self.open_details)

        self.analysis=ttk.Frame(self.tabs,padding=8)
        self.tabs.add(self.analysis,text='패킷 구조 분석')
        self.pick=ttk.Label(self.analysis,text='패킷 기록에서 행을 선택하세요.')
        self.pick.pack(anchor='w',pady=(0,6))
        self.packet_map=PacketMap(self.analysis)
        self.packet_map.pack(fill='both',expand=True)

        graph=ttk.Frame(self.tabs,padding=8)
        self.tabs.add(graph,text='시각화')
        graph_controls=ttk.Frame(graph)
        graph_controls.pack(fill='x')
        self.metrics={'관측':'observed','전달':'forwarded','폐기':'dropped','지연':'delayed','복제':'duplicated',
                      '손상':'corrupted','같은 SEQ':'repeated','서버 응답 방향':'from_server'}
        self.metric=self.choose(graph_controls,'그래프',tuple(self.metrics),16)
        self.metric.bind('<<ComboboxSelected>>',lambda _: self.refresh_graph())
        ttk.Label(graph_controls,text='최근 120초 · 초당 이벤트 수').pack(side='left')
        graph_split=ttk.Panedwindow(graph,orient='horizontal')
        graph_split.pack(fill='both',expand=True,pady=(8,0))
        graph_area=ttk.Frame(graph_split)
        graph_split.add(graph_area,weight=3)
        self.chart=Chart(graph_area)
        self.chart.pack(fill='both',expand=True)
        self.log=self.text_panel(graph_split,'연결·장애 이벤트')
        root.after(250,self.refresh)

    @staticmethod
    def choose(parent,label,values,width):
        ttk.Label(parent,text=label).pack(side='left',padx=(0,4))
        box=ttk.Combobox(parent,values=values,width=width,state='readonly')
        box.current(0)
        box.pack(side='left',padx=(0,8))
        return box

    @staticmethod
    def text_panel(parent,title):
        panel=ttk.Frame(parent,padding=(3,0,3,0))
        parent.add(panel,weight=1)
        ttk.Label(panel,text=title).pack(anchor='w',pady=(0,6))
        content=tk.Text(panel,wrap='word',state='disabled',font=('Consolas',10),padx=8,pady=6,
                        background=INPUT,foreground=FG,selectbackground=SELECT,relief='flat')
        scroll=ttk.Scrollbar(panel,command=content.yview)
        content.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        content.pack(fill='both',expand=True)
        return content

    @staticmethod
    def write(widget,value):
        widget.configure(state='normal')
        widget.delete('1.0','end')
        widget.insert('1.0',value.encode('utf-8','backslashreplace').decode('utf-8'))
        widget.configure(state='disabled')

    def controls_running(self,running):
        for key in ('listen_host','listen_port','target_host','target_port'):
            self.entries[key].configure(state='disabled' if running else 'normal')
        self.seed_entry.configure(state='normal' if self.seed_mode.get()=='직접 입력' else 'disabled')
        self.action.configure(text='중계 종료' if running else '중계 시작')
        self.apply_button.configure(state='normal' if running else 'disabled')

    def impairment_settings(self):
        mode=self.seed_mode.get()
        if self.relay is not None and mode=='현재 컴퓨터 시간' and mode==self.applied_seed_mode:
            seed=self.relay.config.seed
        else:
            seed=resolve_seed(mode,self.seed_entry.get())
        keys=('loss','delay','jitter','duplicate','reorder','corrupt')
        options={key:float(self.entries[key].get().strip()) for key in keys}
        return Impairments(**options,seed=seed,direction=self.direction.get(),kind=self.kind.get())

    def show_applied(self,config):
        self.applied_seed_mode=self.seed_mode.get()
        self.seed_label.configure(text=f'적용 시드 {config.seed}')
        self.current_settings.configure(text=f'현재 적용 · 손실 {config.loss:g}% · 지연 {config.delay:g} ms'
                                              f' · {config.direction} · {config.kind}')

    def apply_settings(self):
        if self.relay is None:
            return
        try:
            config=self.impairment_settings()
            self.relay.update_config(config)
        except ValueError as error:
            self.status.configure(text=f'장애 설정 적용 실패 · {error}')
            return
        self.show_applied(config)
        self.status.configure(text='장애 설정을 적용했습니다. 다음 수신 패킷부터 적용됩니다.')

    def toggle(self):
        if self.relay is not None:
            self.relay.close()
            self.refresh_packets()
            self.refresh_graph()
            self.relay=None
            self.controls_running(False)
            self.status.configure(text='중계를 종료했습니다. 기록은 다음 시작까지 볼 수 있습니다.')
            return
        v={key:entry.get().strip() for key,entry in self.entries.items()}
        try:
            listen,target=int(v['listen_port']),int(v['target_port'])
            if not all(1 <= port <= 65535 for port in (listen,target)):
                raise ValueError('포트는 1~65535 범위입니다.')
            if not v['listen_host'] or not v['target_host']:
                raise ValueError('중계 수신 IP와 실제 서버 IP를 입력하세요.')
            config=self.impairment_settings()
            self.relay=Relay((v['listen_host'],listen),(v['target_host'],target),config)
        except (ValueError,OSError) as error:
            self.status.configure(text=f'중계 시작 실패 · {error}')
            return
        self.records.clear()
        self.last_id=0
        self.last_log=None
        self.table.delete(*self.table.get_children())
        self.select_packet()
        self.controls_running(True)
        self.show_applied(config)
        self.status.configure(text=f'채팅 앱 연결 주소 {self.relay.address[0]}:{listen}  ·  실제 서버 {self.relay.target[0]}:{target}')
        self.refresh_graph()

    def refresh(self):
        if self.relay:
            self.refresh_packets()
            self.refresh_graph()
        self.root.after(250,self.refresh)

    def refresh_packets(self):
        packets=self.relay.packet_snapshot()
        if not packets or packets[-1].id == self.last_id:
            return
        was_at_top = self.table.yview()[0] == 0
        oldest=packets[0].id
        for key in [key for key in self.records if key < oldest]:
            self.table.delete(str(key))
            del self.records[key]
        for packet in packets:
            if packet.id <= self.last_id:
                continue
            raw=decode(packet.before)
            da=datetime.fromtimestamp(packet.timestamp).strftime('%H:%M:%S.%f')[:-3]
            source,dest=packet.source,packet.destination
            route=f'{source[0]}:{source[1]} → {dest[0]}:{dest[1]}'
            state=' / '.join(packet.actions) or '전달'
            size=f'{len(packet.before)} → '+(str(len(packet.after)) if packet.after is not None else '—')
            self.table.insert('',0,iid=str(packet.id),values=(
                packet.id,da,route,raw.get('kind','UDP'),raw.get('seq'),raw.get('ack'),size,state))
            self.records[packet.id]=packet
        self.last_id=packets[-1].id
        if was_at_top:
            self.table.yview_moveto(0)

    def refresh_graph(self):
        if not self.relay:
            return
        label=self.metric.get()
        counts,history,points=self.relay.snapshot(self.metrics[label])
        labels=[('toward_server','서버 방향'),('from_server','응답 방향'),('forwarded','전달'),('dropped','폐기'),
                ('duplicated','복제'),('corrupted','손상'),('repeated','SEQ 재관측'),('expired','연결 정리'),('socket_error','소켓 오류')]
        self.summary.configure(text=' · '.join(f'{name} {counts.get(key,0):,}' for key,name in labels))
        self.chart.update_series(points,f'{label} / 초',axis_time=True)
        if history != self.last_log:
            self.last_log=history
            self.write(self.log,'\n'.join(f'{datetime.fromtimestamp(at):%H:%M:%S}  {line}' for at,line in history))
            self.log.see('end')

    def open_details(self,event=None):
        if self.table.selection():
            self.select_packet()
            self.tabs.select(self.analysis)

    def select_packet(self,event=None):
        selection=self.table.selection()
        packet=self.records.get(int(selection[0])) if selection else None
        if not packet:
            self.pick.configure(text='패킷 기록에서 행을 선택하세요.')
            self.packet_map.set_packet(None,None)
            return
        def verdict(data):
            if data is None:
                return '전송 없음'
            state=decode(data).get('CRC32 일치')
            return '정상' if state is True else '불일치' if state is False else '해석 불가'
        self.pick.configure(text=f'패킷 #{packet.id} · 중계 내부 처리 {packet.elapsed_ms:.2f} ms'
                                 f'  |  CRC32 수신 {verdict(packet.before)} · 송신 {verdict(packet.after)}')
        self.packet_map.set_packet(packet.before,packet.after,packet.actions)

    def close(self):
        if self.relay:
            self.relay.close()
        self.root.destroy()


def main():
    root=tk.Tk()
    apply_theme(root)
    RelayInspector(root)
    root.mainloop()


if __name__=='__main__':
    main()

