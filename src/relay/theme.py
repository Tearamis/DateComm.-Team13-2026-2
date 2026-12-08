"""Shared dark palette for Tk and ttk."""
from tkinter import ttk

BG='#101722'
PANEL='#182334'
INPUT='#111b2b'
BORDER='#2c3a50'
FG='#e5edf7'
MUTED='#a8b9cf'
ACCENT='#5ed9ca'
SELECT='#2a4966'


def apply_theme(root):
    root.configure(bg=BG)
    root.option_add('*TCombobox*Listbox.background',INPUT)
    root.option_add('*TCombobox*Listbox.foreground',FG)
    root.option_add('*TCombobox*Listbox.selectBackground',SELECT)
    root.option_add('*TCombobox*Listbox.selectForeground',FG)
    style=ttk.Style(root)
    style.theme_use('clam')
    style.configure('.',background=BG,foreground=FG,bordercolor=BORDER,lightcolor=BORDER,
                    darkcolor=BORDER,troughcolor=INPUT,fieldbackground=INPUT,font=('Malgun Gothic',10))
    style.configure('TLabelframe',background=BG,bordercolor=BORDER)
    style.configure('TLabelframe.Label',background=BG,foreground=ACCENT)
    style.configure('TButton',background=PANEL,foreground=FG,padding=(8,4))
    style.map('TButton',background=[('active',SELECT)],foreground=[('disabled',MUTED)])
    style.configure('TEntry',insertcolor=FG)
    style.map('TEntry',fieldbackground=[('disabled',PANEL)],foreground=[('disabled',MUTED)])
    style.map('TCombobox',fieldbackground=[('readonly',INPUT),('disabled',PANEL)],
              foreground=[('readonly',FG),('disabled',MUTED)],
              selectbackground=[('readonly',INPUT)],selectforeground=[('readonly',FG)])
    style.configure('Treeview',background=INPUT,fieldbackground=INPUT,foreground=FG,rowheight=28)
    style.configure('Treeview.Heading',background=PANEL,foreground=FG)
    style.map('Treeview',background=[('selected',SELECT)],foreground=[('selected',FG)])
    style.map('Treeview.Heading',background=[('active',SELECT)])
    style.configure('TNotebook',background=BG)
    style.configure('TNotebook.Tab',background=INPUT,foreground=MUTED,padding=(14,6))
    style.map('TNotebook.Tab',background=[('selected',PANEL)],foreground=[('selected',ACCENT)])

