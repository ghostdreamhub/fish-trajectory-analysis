"""Native Windows frontend and bundled command-line verification entry point."""
from __future__ import annotations
import argparse, copy, json, math, os, pathlib, queue, sys, threading, traceback, ctypes
from datetime import datetime

# Source runs preload the app's Tk before _tkinter binds to the system copy.
if sys.platform == 'win32' and not getattr(sys, 'frozen', False):
    ctypes.WinDLL(str(pathlib.Path(__file__).with_name('runtime') / 'tk86t.dll'))

import tkinter as tk
from tkinter import ttk, filedialog, font as tkfont, messagebox
import customtkinter as ctk
import numpy as np
from analysis import ASSETS,CATALOG,MAP,VERSION,default_config,validate_config,analyze,rescore,finite,metric_block,upgrade_config
from exporter import export_all,fmt
from events import event_rules
import scoring as sc
from stability import METHOD

BG = '#101113'
PANEL = '#1b1c1f'
FIELD = '#151618'
INK = '#E5E5E5'
MUTED = '#b8babf'
ACCENT = '#93BBE4'
ACCENT_HOVER = '#B6D2EF'
BORDER = '#45474d'
SOFT = '#393b40'
STRIPE = '#222327'
GRID = '#313237'
AXIS = '#707278'
NOTICE = '#91CFB4'
POOL_BORDER = '#94969b'
FONT = 'Microsoft YaHei UI'
TRACK_COLORS = ('#93BBE4', '#359A6E', '#E5E5E5', '#52A5BC', '#ACA9BF', '#8CD2B0')
ctk.set_appearance_mode('dark')
ctk.set_default_color_theme('green')
ctk.ThemeManager.theme['CTkFont'].update(family=FONT, size=14)

class RoundButton(ctk.CTkButton):
    def __init__(self,parent,text,command,primary=False,height=32,**kw):
        fg, hov, txt, brd, bc = ((ACCENT, ACCENT_HOVER, BG, 1, ACCENT)
                                  if primary else (PANEL, SOFT, INK, 1, BORDER))
        super().__init__(parent,text=text,command=command,corner_radius=12,height=height,
          font=(FONT,15,'bold' if primary else 'normal'),fg_color=fg,hover_color=hov,text_color=txt,
          text_color_disabled=MUTED,border_width=brd,border_color=bc,**kw)
    def state(self,spec):
        self.configure(state='disabled' if 'disabled' in spec else 'normal')

class RoundTabs(ctk.CTkFrame):
    def __init__(self,parent):
        super().__init__(parent,fg_color='transparent',corner_radius=0)
        self.page_names=[];self.pages={};self.buttons={};self.current=None
        self.bar=ctk.CTkFrame(self,fg_color='transparent');self.bar.pack(anchor='w',pady=(0,9))
        self.host=ctk.CTkFrame(self,corner_radius=5,border_width=1,border_color=BORDER,fg_color=PANEL)
        self.host.pack(fill='both',expand=True)
    def add(self,name):
        frame=ctk.CTkFrame(self.host,fg_color=PANEL,corner_radius=0)
        self.pages[name]=frame;self.page_names.append(name)
        btn=ctk.CTkButton(self.bar,text=name,width=84,height=34,corner_radius=4,command=lambda n=name:self.select(n),
          fg_color='transparent',hover_color=SOFT,text_color=MUTED,font=(FONT,15,'bold'),
          border_width=1,border_color=BG)
        btn.pack(side='left',padx=(0,3));self.buttons[name]=btn
        if len(self.page_names)==1:self.select(name)
        else:self._style()
        return frame
    def _style(self):
        for name,b in self.buttons.items():
            if name==self.current:
                b.configure(fg_color=SOFT,hover_color=SOFT,text_color=ACCENT_HOVER,border_width=1,border_color=BORDER)
            else:
                b.configure(fg_color='transparent',hover_color=SOFT,text_color=MUTED,border_width=1,border_color=BG)
    def select(self,name):
        for page in self.pages.values():page.pack_forget()
        self.pages[name].pack(fill='both',expand=True,padx=9,pady=9)
        self.current=name;self._style()
    def tabs(self):return tuple(self.page_names)

class StripeTree(ttk.Treeview):
    def insert(self,parent,index,**kwargs):
        tags=tuple(kwargs.get('tags',()))
        if len(self.get_children(parent))%2:tags+=('stripe',)
        kwargs['tags']=tags
        return super().insert(parent,index,**kwargs)

class App(ctk.CTk):
    # The window is styled once below. CTk's default title-bar hook hides and remaps it.
    _deactivate_windows_window_header_manipulation = True

    def __init__(self):
        super().__init__(fg_color=BG)
        self.withdraw()
        self.title('鱼类三维轨迹行为分析 · Fish Behavior 58 深灰版')
        self.geometry('1360x800');self.minsize(1000,660);self.configure(fg_color=BG)
        self.cfg=default_config();self.paths=[];self.supplement=None;self.result=None
        self.events=None;self.reference=None;self.repeat=None
        self.bus=queue.Queue();self.busy=False;self.last_export=None;self.after_job=None
        for name in tkfont.names(self):
            tkfont.nametofont(name, root=self).configure(family=FONT)
        self.option_add('*Font',(FONT,12))
        self.dpi=max(1.,self.winfo_fpixels('1i')/96.)
        st=ttk.Style(self);st.theme_use('clam')
        st.configure('.',font=(FONT,12),background=PANEL,foreground=INK)
        st.configure('TButton',padding=(12,9),background=SOFT,borderwidth=0)
        st.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=INK,
          bordercolor=BORDER,lightcolor=BORDER,darkcolor=BORDER,
          rowheight=round(32*self.dpi),font=(FONT,10),borderwidth=0,relief='flat')
        st.configure('Treeview.Heading',background=STRIPE,foreground=MUTED,
          padding=(6,8),font=(FONT,10,'bold'),borderwidth=0,relief='flat')
        st.map('Treeview',background=[('selected',SOFT)],foreground=[('selected',INK)])
        st.map('Treeview.Heading',background=[('active',FIELD)])
        st.configure('TProgressbar',background=ACCENT,troughcolor=FIELD,borderwidth=0)
        self._build();self._center();self.protocol('WM_DELETE_WINDOW',self.close);self.after(150,self.poll)
        self.after_idle(self._show_window)

    def _center(self):
        self.update_idletasks()
        sw,sh=self.winfo_screenwidth(),self.winfo_screenheight()
        width, height = min(1360, sw - 28), min(800, sh - 100)
        self.geometry(f'{width}x{height}+{max(0,(sw-width)//2)}+{max(0,(sh-height)//2-24)}')

    def _show_window(self):
        if sys.platform == 'win32':
            self.attributes('-alpha',0.0)
        self.deiconify()
        if sys.platform == 'win32':
            # Let Windows paint the mapped children before making the window opaque.
            self.after(280,self._reveal_window)

    def _reveal_window(self):
        try:
            get_parent=ctypes.windll.user32.GetParent
            get_parent.argtypes=(ctypes.c_void_p,)
            get_parent.restype=ctypes.c_void_p
            hwnd=ctypes.c_void_p(get_parent(self.winfo_id()) or self.winfo_id())
            for attr,val in [(20,1),(35,0x00181615),(36,0x00f2f1f1),(34,0x004d4745)]:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,attr,ctypes.byref(ctypes.c_int(val)),4)
            self.update()
            ctypes.windll.dwmapi.DwmFlush()
        except OSError:
            pass
        finally:
            self.attributes('-alpha',1.0)

    def label(self,parent,text,size=15,color=INK,bold=False,**kw):
        return ctk.CTkLabel(parent,text=text,height=23,text_color=color,font=(FONT,size,'bold' if bold else 'normal'),**kw)

    def combo(self,parent,variable,values,command,width=120):
        return ctk.CTkComboBox(parent,variable=variable,values=values,command=command,state='readonly',
                               width=width,height=31,corner_radius=4,border_width=1,border_color=BORDER,
                               fg_color=FIELD,button_color=BORDER,button_hover_color=SOFT,
                               text_color=INK,font=(FONT,14),dropdown_fg_color=PANEL,
                               dropdown_text_color=INK,dropdown_hover_color=SOFT)

    def wrapped_label(self,parent,text,size,color):
        background=parent.cget('fg_color')
        label=tk.Label(parent,text=text,font=(FONT,-size),fg=color,
                       bg=PANEL if background=='transparent' else background,
                       anchor='w',justify='left',wraplength=335,pady=4)
        def resize(event):
            width=max(80,event.width-4)
            if label.cget('wraplength') != width:
                label.configure(wraplength=width)
        label.bind('<Configure>',resize)
        return label

    def _build(self):
        self.grid_rowconfigure(1,weight=1);self.grid_columnconfigure(1,weight=1)
        header=ctk.CTkFrame(self,fg_color=FIELD,corner_radius=0,border_width=1,border_color=BORDER)
        header.grid(row=0,column=0,columnspan=2,sticky='ew')
        mark=tk.Canvas(header,width=36,height=38,bg=FIELD,highlightthickness=0)
        mark.pack(side='left',padx=(14,5),pady=7)
        for radius,stroke in [(14,AXIS),(10,ACCENT),(5,AXIS)]:
            mark.create_oval(18-radius,19-radius,18+radius,19+radius,outline=stroke)
        mark.create_oval(16,17,20,21,fill=ACCENT,outline='')
        ctk.CTkLabel(header,text='鱼类三维轨迹行为分析台',text_color=INK,
                     font=(FONT,24,'bold')).pack(side='left')
        self.label(header,f'{VERSION} 深灰版',14,MUTED).pack(side='right',padx=18)

        nav=ctk.CTkFrame(self,width=238,corner_radius=5,fg_color=PANEL,border_width=1,border_color=BORDER)
        nav.grid(row=1,column=0,sticky='nsew',padx=(12,0),pady=(12,10));nav.grid_propagate(False)
        nav.grid_columnconfigure(0,weight=1);nav.grid_rowconfigure(1,weight=1)
        brand=ctk.CTkFrame(nav,fg_color='transparent');brand.grid(row=0,column=0,sticky='ew',padx=15,pady=(10,7))
        self.label(brand,'实验设置',18,INK,True).pack(anchor='w')
        scroll=ctk.CTkScrollableFrame(nav,fg_color=PANEL,corner_radius=0,scrollbar_button_color=BORDER)
        scroll.grid(row=1,column=0,sticky='nsew',padx=(5,7))
        self.contextvar=tk.StringVar(value='自动')
        self.label(scroll,'实验情境',14,MUTED).pack(anchor='w',padx=12)
        self.context_box=self.combo(scroll,self.contextvar,['自动','独处','群体'],lambda _: self.module_changed())
        self.context_box.pack(fill='x',padx=10,pady=(0,7))
        self.module_vars={}
        self.module_switches={}
        for key,name in sc.MODULES.items():
            var=tk.BooleanVar(value=True)
            switch=ctk.CTkSwitch(scroll,text=name,variable=var,command=self.module_changed,
                                 font=(FONT,15),text_color=INK,fg_color=BORDER,
                                 progress_color='#1B6B82',button_color=ACCENT,button_hover_color=ACCENT_HOVER)
            switch.pack(anchor='w',padx=12,pady=2)
            self.module_vars[key]=var
            self.module_switches[key]=switch
        self.module_note=self.label(scroll,'开启的模块仅用于群体',13,MUTED,anchor='w')
        self.module_note.pack(fill='x',padx=12,pady=(2,9))
        self.label(scroll,'数据导入',16,INK,True).pack(anchor='w',padx=10,pady=(0,5))
        for label, command in [
            ('导入轨迹 CSV', self.choose), ('固定参考样本', self.choose_reference),
            ('风险 / 攻击实验指标', self.choose_supp), ('投喂 / 惊扰 / 追逐事件', self.choose_events),
            ('跨日复测记录', self.choose_repeat), ('保存 CSV 模板', self.templates),
        ]:
            RoundButton(scroll,label,command,height=30).pack(fill='x',padx=10,pady=(0,4))
        self.file_label=self.label(scroll,'尚未选择轨迹文件',11,MUTED,anchor='w',justify='left',wraplength=185)
        self.file_label.pack(fill='x',padx=12,pady=(4,10))
        self.label(scroll,'实验参数',16,INK,True).pack(anchor='w',padx=10,pady=(4,6))
        self.formatvar=tk.StringVar(value='自动识别')
        for label, var, options in (
            ('坐标格式', self.formatvar, ['自动识别','标准三维坐标','仿真原始坐标']),
        ):
            self.label(scroll,label,14,MUTED).pack(anchor='w',padx=12,pady=(2,0))
            ctk.CTkComboBox(scroll,variable=var,values=options,state='readonly',height=28,corner_radius=4,
                           border_width=1,border_color=BORDER,fg_color=BG,button_color=BORDER,
                           button_hover_color=SOFT,text_color=INK,font=(FONT,14),
                           dropdown_fg_color=PANEL,dropdown_text_color=INK,dropdown_hover_color=SOFT).pack(fill='x',padx=10,pady=(0,4))
        self.form={}
        for key,label,value in [('radius','水槽半径 / m',1),('depth','水深 / m',.9),('body','体长 / m，可留空',''),('move','运动阈值 / m/s',.0175),('fast','快速阈值 / m/s',.2)]:
            self.label(scroll,label,14,MUTED).pack(anchor='w',padx=12)
            v=tk.StringVar(value=str(value))
            ctk.CTkEntry(scroll,textvariable=v,height=27,corner_radius=4,border_width=1,border_color=BORDER,
                         fg_color=BG,text_color=INK,font=(FONT,14)).pack(fill='x',padx=10,pady=(0,3))
            self.form[key]=v
        actions=ctk.CTkFrame(nav,fg_color=PANEL,corner_radius=0);actions.grid(row=2,column=0,sticky='ew',padx=24,pady=(12,16))
        self.analyze_btn=RoundButton(actions,'开始分析',self.start,primary=True);self.analyze_btn.pack(fill='x',pady=(0,6))
        self.export_btn=RoundButton(actions,'导出报告与 Excel',self.export);self.export_btn.pack(fill='x',pady=(0,6))
        ctk.CTkButton(actions,text='高级参数与质量门槛',command=self.advanced,height=27,
                      fg_color='transparent',hover_color=SOFT,text_color=MUTED,font=(FONT,14)).pack(fill='x')
        main=ctk.CTkFrame(self,fg_color='transparent');main.grid(row=1,column=1,sticky='nsew',padx=12,pady=(12,10))
        cards=ctk.CTkFrame(main,fg_color=PANEL,corner_radius=5,border_width=1,border_color=BORDER)
        cards.pack(fill='x',pady=(0,8))
        self.cards={}
        for i,(label,key) in enumerate([('分析个体','fish'),('独处个体','solo'),('群体个体','group'),('有可用维度','scorable')]):
            column=i*2
            cards.grid_columnconfigure(column,weight=1,uniform='cards')
            card=ctk.CTkFrame(cards,corner_radius=0,fg_color='transparent')
            card.grid(row=0,column=column,sticky='nsew',padx=13,pady=5)
            self.label(card,label,14,MUTED).pack(anchor='w')
            v=ctk.CTkLabel(card,text='—',height=34,text_color=INK,font=(FONT,26,'bold'))
            v.pack(anchor='w');self.cards[key]=v
            if i<3:
                divider=tk.Frame(cards,width=1,height=1,bg=BORDER)
                divider.grid(row=0,column=column+1,sticky='ns',pady=12)
        banner=ctk.CTkFrame(main,fg_color=FIELD,corner_radius=4,border_width=1,border_color=BORDER)
        banner.pack(fill='x',pady=(0,10))
        self.note_accent=tk.Frame(banner,width=3,height=1,bg=NOTICE)
        self.note_accent.pack(side='left',fill='y',padx=(1,0),pady=1)
        self.note=self.label(banner,'导入轨迹 CSV 后，点击「开始分析」。',14,INK,anchor='w')
        self.note.pack(side='left',fill='x',expand=True,padx=10,pady=3)
        nb=RoundTabs(main);nb.pack(fill='both',expand=True);self.nb=nb
        self.tabs={name:nb.add(name) for name in ['维度画像','结果总览','指标明细','权重与评分','跨日稳定性','轨迹预览','方法与说明']}
        profile=self.tabs['维度画像']
        vtab=ctk.CTkFrame(profile,fg_color='transparent')
        vtab.pack(side='left',fill='both',expand=True)
        plot_panel=ctk.CTkFrame(profile,width=290,fg_color=FIELD,corner_radius=5,border_width=1,border_color=BORDER)
        plot_panel.pack(side='right',fill='y',padx=(3,0))
        plot_panel.pack_propagate(False)
        plot_header=ctk.CTkFrame(plot_panel,fg_color='transparent')
        plot_header.pack(fill='x',padx=12,pady=(7,2))
        self.label(plot_header,'轨迹态势',18,INK,True).pack(side='left')
        self.label(plot_header,'XY 俯视',14,MUTED).pack(side='right')
        RoundButton(plot_panel,'查看 XY / XZ 投影',lambda: nb.select('轨迹预览')).pack(
            side='bottom',fill='x',padx=12,pady=(0,12))
        self.profile_position=ctk.CTkLabel(plot_panel,text='X  —    Y  —    Z  —',height=21,
                                          text_color=ACCENT,font=(FONT,15),anchor='w')
        self.profile_position.pack(side='bottom',fill='x',padx=12,pady=(0,6))
        self.profile_map_note=self.label(plot_panel,'末次位置 / m',14,MUTED,anchor='w')
        self.profile_map_note.pack(side='bottom',fill='x',padx=12,pady=(0,6))
        self.profile_map=tk.Canvas(plot_panel,bg=FIELD,height=95,highlightthickness=0)
        self.profile_map.pack(fill='both',expand=True,padx=9)
        self.profile_map.bind('<Configure>',lambda _: self.draw_profile_map())
        vhead=ctk.CTkFrame(vtab,fg_color='transparent');vhead.pack(fill='x',padx=12,pady=(5,7))
        self.label(vhead,'鱼编号',15,INK,True).pack(side='left')
        self.profile_var=tk.StringVar()
        self.profile_box=ctk.CTkComboBox(vhead,variable=self.profile_var,state='readonly',values=[],width=145,font=(FONT,15),
                                        command=lambda _:self.draw_profile(), dropdown_fg_color=PANEL,
                                        dropdown_text_color=INK,dropdown_hover_color=SOFT)
        self.profile_box.configure(border_width=1,border_color=BORDER,fg_color=BG,button_color=BORDER,
                                   button_hover_color=SOFT,text_color=INK)
        self.profile_box.pack(side='left',padx=9)
        RoundButton(vhead,'板块指标',self.open_profile_metrics,width=92).pack(side='right')
        self.dimtree=self.tree(vtab,[('dim','板块',120),('score','得分',55),('level','等级',49),('items','可用项',64),
                                     ('evidence','证据状态',83),('block','方案权重',77)],expand=False)
        self.dimtree.configure(height=7)
        for key in self.dimtree['columns']:
            self.dimtree.column(key,stretch=True)
        self.dimtree.bind('<<TreeviewSelect>>',self.describe_profile_block)
        self.dimtree.bind('<Double-1>',lambda _: self.open_profile_metrics())
        self.profile_empty=tk.Label(self.dimtree,text='暂无维度数据',font=(FONT,13),fg=MUTED,bg=PANEL)
        self.profile_empty.place(relx=.5,rely=.48,anchor='center')
        evidence_panel=ctk.CTkFrame(vtab,fg_color=FIELD,corner_radius=4,border_width=1,border_color=BORDER)
        evidence_panel.pack(fill='both',expand=True,padx=12,pady=(0,7))
        self.profile_reason=self.wrapped_label(evidence_panel,'选中板块查看证据',14,INK)
        self.profile_reason.pack(fill='x',padx=10,pady=(5,0))
        self.profile_metrics=self.wrapped_label(evidence_panel,'',13,ACCENT)
        self.profile_quality=self.wrapped_label(evidence_panel,'轨迹质量 · 待分析',13,MUTED)
        self.profile_quality.pack(side='bottom',fill='x',padx=10,pady=(2,6))
        scheme=ctk.CTkFrame(vtab,fg_color='transparent')
        scheme.pack(fill='x',padx=12,pady=(0,3))
        RoundButton(scheme,'设置方案',self.edit_blocks,width=84,height=29).pack(side='right',padx=(8,0))
        self.profile_comp=self.wrapped_label(scheme,'',14,INK)
        self.profile_comp.pack(side='left',fill='x',expand=True)
        overview=self.tabs['结果总览']
        self.label(overview,'个体数据与质量',17,INK,True).pack(anchor='w',padx=12,pady=(3,9))
        self.scoretree=self.tree(overview,[('fish','鱼编号',141),('time','有效时长/s',85),('steps','有效步数',72),
            ('coverage','覆盖率/%',75),('breaks','断点',52),('interp','插值/%',68),('error','定位误差/mm',99),
            ('score','综合分',65),('quality','综合证据',170)])
        self.scoretree.bind('<<TreeviewSelect>>',self.select_fish)
        stab=self.tabs['跨日稳定性']
        self.label(stab,METHOD,11,MUTED,anchor='w',justify='left',wraplength=850).pack(fill='x',padx=12,pady=(4,7))
        self.stabilitytree=self.tree(stab,[('dim','维度',120),('context','情境',55),('protocol','方案',100),
            ('n','配对/总鱼数',88),('days','天数',56),('icc','ICC(C,1)',76),('between','鱼间方差',80),
            ('within','鱼内方差',80),('shift','跨日均值差',100),('status','状态',180),('reason','实验条件范围',330)])
        dtab=self.tabs['指标明细'];bar=ctk.CTkFrame(dtab,fg_color='transparent');bar.pack(fill='x',padx=16,pady=(12,10))
        self.fishvar=tk.StringVar();self.fishbox=ctk.CTkComboBox(bar,variable=self.fishvar,state='readonly',values=[],width=155,height=34,corner_radius=4,
          border_width=1,border_color=BORDER,fg_color=FIELD,button_color=BORDER,button_hover_color=SOFT,text_color=INK,
          dropdown_fg_color=PANEL,dropdown_text_color=INK,dropdown_hover_color=STRIPE,font=(FONT,14),command=lambda _:self.refresh_details())
        self.fishbox.pack(side='left')
        self.detail_block=tk.StringVar(value='全部板块')
        self.combo(bar,self.detail_block,['全部板块',*sc.DIMENSIONS],lambda _:self.refresh_details(),width=142).pack(
            side='left',padx=(9,0))
        self.filtervar=tk.StringVar(value='全部指标');ctk.CTkComboBox(bar,variable=self.filtervar,state='readonly',values=['全部指标','有数值','缺少条件','参与评分'],width=140,height=38,corner_radius=4,
          border_width=1,border_color=BORDER,fg_color=FIELD,button_color=BORDER,button_hover_color=SOFT,text_color=INK,
          dropdown_fg_color=PANEL,dropdown_text_color=INK,dropdown_hover_color=STRIPE,font=(FONT,14),command=lambda _:self.refresh_details()).pack(side='left',padx=10)
        self.label(bar,'双击查看指标定义',13,MUTED).pack(side='right',padx=4)
        self.detailtree=self.tree(dtab,[('id','编号',58),('name','指标名称',225),('val','数值',75),('unit','单位',60),('status','状态',90),('w','板块内/%',68),('score','单项分',70),('reason','说明',245)])
        self.detailtree.bind('<Double-1>',self.show_metric)
        wtab=self.tabs['权重与评分'];bar=ctk.CTkFrame(wtab,fg_color='transparent');bar.pack(fill='x',padx=16,pady=(12,10))
        for text,cmd in [('设置综合方案',self.edit_blocks),('编辑指标权重',self.edit_weight),('恢复默认评分',self.reset_weights),('导入方案',self.load_scheme),('保存方案',self.save_scheme)]:RoundButton(bar,text,cmd,width=108).pack(side='left',padx=(0,8))
        filter_bar=ctk.CTkFrame(wtab,fg_color='transparent')
        filter_bar.pack(fill='x',padx=16,pady=(0,8))
        self.weight_block=tk.StringVar(value='全部板块')
        self.combo(filter_bar,self.weight_block,['全部板块',*sc.DIMENSIONS,'展示项'],
                   lambda _:self.refresh_weights(),width=144).pack(side='left',padx=(0,12))
        self.weight_summary=self.wrapped_label(filter_bar,'',14,MUTED)
        self.weight_summary.pack(side='left',fill='x',expand=True)
        self.weighttree=self.tree(wtab,[('id','编号',55),('name','指标',218),('dim','所属板块',115),
            ('block','板块/%',70),('local','板块内/%',74),('final','最终/%',69),('reason','设置依据',290)])
        self.weighttree.bind('<Double-1>',lambda e:self.edit_weight());self.refresh_weights()
        plot=self.tabs['轨迹预览'];self.label(plot,'坐标单位 m  ·  按轨迹片段绘制，圆点为各鱼最后一条轨迹记录。',11,MUTED,anchor='w').pack(fill='x',padx=16,pady=(10,8))
        plotcard=ctk.CTkFrame(plot,corner_radius=5,fg_color=FIELD,border_width=1,border_color=BORDER);plotcard.pack(fill='both',expand=True,padx=16,pady=(0,14))
        self.plot=tk.Canvas(plotcard,bg=FIELD,highlightthickness=0);self.plot.pack(fill='both',expand=True,padx=8,pady=8);self.plot.bind('<Configure>',lambda e:self.draw_plot())
        txt=ctk.CTkTextbox(self.tabs['方法与说明'],wrap='word',corner_radius=5,fg_color=FIELD,text_color=INK,border_width=1,border_color=BORDER,font=(FONT,16),spacing1=4,spacing3=8)
        txt.pack(fill='both',expand=True,padx=16,pady=14);txt.insert('1.0',HELP);txt.configure(state='disabled')
        ctk.CTkFrame(main,height=1,fg_color=BORDER).pack(fill='x',pady=(8,0))
        bottom=ctk.CTkFrame(main,fg_color='transparent');bottom.pack(fill='x',pady=(7,0))
        self.status=tk.StringVar(value='就绪');ctk.CTkLabel(bottom,textvariable=self.status,text_color=MUTED,font=(FONT,13),anchor='w').pack(side='left')
        self.progress=ttk.Progressbar(bottom,mode='indeterminate',length=150)
        self.sync_module_controls()

    def sync_module_controls(self):
        solo=self.contextvar.get()=='独处'
        for switch in self.module_switches.values():
            switch.configure(state='disabled' if solo or self.busy else 'normal')
        self.module_note.configure(text='独处 · 两项均不适用' if solo else '开启的模块仅用于群体')

    def module_changed(self):
        self.sync_module_controls()
        if self.result and not self.busy:
            self.clear_results('实验情境或模块已更改，请重新分析。')

    def tree(self,parent,cols,expand=True):
        shell=ctk.CTkFrame(parent,corner_radius=5,fg_color=BORDER);shell.pack(fill='both',expand=expand,padx=12,pady=(0,10))
        frame=tk.Frame(shell,bg=PANEL);frame.pack(fill='both',expand=True,padx=1,pady=1)
        t=StripeTree(frame,columns=[c[0] for c in cols],show='headings',selectmode='browse')
        for key,label,width in cols:
            anchor = 'w' if key in {'dim','fish','name','reason','quality','status','evidence','protocol','refs'} else 'center'
            t.heading(key,text=label,anchor=anchor)
            t.column(key,width=round(width*self.dpi),minwidth=round(46*self.dpi),anchor=anchor,
                     stretch=key in {'name','reason','quality','refs'})
        y=ctk.CTkScrollbar(frame,orientation='vertical',command=t.yview,fg_color=PANEL,button_color=BORDER,button_hover_color=AXIS,width=14,corner_radius=4)
        x=ctk.CTkScrollbar(frame,orientation='horizontal',command=t.xview,fg_color=PANEL,button_color=BORDER,button_hover_color=AXIS,height=14,corner_radius=4)
        t.configure(yscrollcommand=y.set,xscrollcommand=x.set);t.grid(row=0,column=0,sticky='nsew');y.grid(row=0,column=1,sticky='ns');x.grid(row=1,column=0,sticky='ew');frame.rowconfigure(0,weight=1);frame.columnconfigure(0,weight=1)
        t.tag_configure('missing',foreground=MUTED);t.tag_configure('warning',foreground=NOTICE);t.tag_configure('stripe',background=STRIPE);return t

    def choose(self):
        paths=filedialog.askopenfilenames(title='选择轨迹 CSV（可多选同一实验的分时文件）',filetypes=[('CSV 文件','*.csv')])
        if paths:self.paths=list(paths);self.file_label.configure(text=f'已选择 {len(paths)} 个轨迹文件\n'+pathlib.Path(paths[0]).name)

    def choose_supp(self):
        p=filedialog.askopenfilename(title='选择补充实验指标 CSV',filetypes=[('CSV 文件','*.csv')])
        if p:self.supplement=p;self.file_label.configure(text=f'轨迹 {len(self.paths)} 个文件\n补充实验：{pathlib.Path(p).name}')

    def choose_events(self):
        p=filedialog.askopenfilename(title='选择投喂、惊扰及追逐事件时间表 CSV',filetypes=[('CSV 文件','*.csv')])
        if p:self.events=p;self.status.set('已选择事件时间表：'+pathlib.Path(p).name)

    def choose_reference(self):
        p=filedialog.askopenfilename(title='选择参考样本 CSV（≥5 尾历史个体）',filetypes=[('CSV 文件','*.csv')])
        if p:self.reference=p;self.status.set('已选择参考样本：'+pathlib.Path(p).name)

    def choose_repeat(self):
        p=filedialog.askopenfilename(title='选择跨日复测记录（CSV）',filetypes=[('CSV 文件','*.csv')])
        if p:self.repeat=p;self.status.set('已选择跨日复测记录：'+pathlib.Path(p).name)

    def templates(self):
        folder=filedialog.askdirectory(title='保存 CSV 模板与示例')
        if folder:
            import shutil
            for p in (ASSETS/'examples').glob('*'):shutil.copy2(p,pathlib.Path(folder)/p.name)
            messagebox.showinfo('模板已保存','已保存标准轨迹模板、补充实验模板与标记为合成的示例数据。')

    def get_config(self):
        c=copy.deepcopy(self.cfg);e=c['engine']
        e['tank']={'radius_m':float(self.form['radius'].get()),'water_depth_m':float(self.form['depth'].get())}
        e['body_length_m']=float(self.form['body'].get()) if self.form['body'].get().strip() else None
        oldmove=e['v_move_m_s'];e['v_move_m_s']=float(self.form['move'].get())
        if e['v_freeze_m_s']==oldmove:e['v_freeze_m_s']=e['v_move_m_s']
        e['v_fast_m_s']=float(self.form['fast'].get())
        c['input']['format']=self.formatvar.get()
        if self.contextvar.get() != '自动' or 'context' in c['input']: c['input']['context']=self.contextvar.get()
        c['input']['modules']={key:var.get() for key,var in self.module_vars.items()}
        validate_config(c);return c

    def set_config(self,c):
        c=upgrade_config(c);validate_config(c);self.cfg=c;e=c['engine']
        for k,v in [('radius',e['tank']['radius_m']),('depth',e['tank']['water_depth_m']),('body',e.get('body_length_m') or ''),('move',e['v_move_m_s']),('fast',e['v_fast_m_s'])]:self.form[k].set(str(v))
        self.formatvar.set(c['input']['format'])
        self.contextvar.set(c['input'].get('context','自动'))
        for key,value in c['input']['modules'].items():
            self.module_vars[key].set(value)
        self.sync_module_controls()
        self.clear_results('参数方案已更新，请重新开始分析。')
        self.refresh_weights()

    def clear_results(self,message):
        self.result=None
        for tree in (self.scoretree, self.detailtree, self.dimtree, self.stabilitytree):
            tree.delete(*tree.get_children())
        for box, var in ((self.profile_box,self.profile_var),(self.fishbox,self.fishvar)):
            box.configure(values=[]);var.set('')
        for card in self.cards.values():
            card.configure(text='—')
        self.profile_comp.configure(text='')
        self.profile_empty.place(relx=.5,rely=.48,anchor='center')
        self.profile_reason.configure(text='选中板块查看证据')
        self.profile_metrics.pack_forget()
        self.profile_quality.configure(text='轨迹质量 · 待分析')
        self.profile_map_note.configure(text='末次位置 / m')
        self.profile_position.configure(text='X  —    Y  —    Z  —')
        self.note.configure(text=message)
        self.note_accent.configure(bg=NOTICE)
        self.draw_profile_map()
        self.draw_plot()

    def task(self,fn):
        if self.busy:return
        self.busy=True;self.analyze_btn.state(['disabled']);self.export_btn.state(['disabled']);self.progress.pack(side='right');self.progress.start(12)
        self.context_box.configure(state='disabled')
        self.sync_module_controls()
        def worker():
            try:self.bus.put(('done',fn()))
            except BaseException as exc:self.bus.put(('error',(str(exc),traceback.format_exc())))
        threading.Thread(target=worker,daemon=True).start()

    def start(self):
        if self.busy:return
        if not self.paths:messagebox.showinfo('导入数据','请先导入轨迹 CSV。');return
        try:c=self.get_config()
        except Exception as e:messagebox.showerror('参数错误',str(e));return
        self.cfg=c;paths=list(self.paths);supp=self.supplement;events=self.events;reference=self.reference;repeat=self.repeat
        self.task(lambda:('analysis',analyze(paths,c,supp,lambda s:self.bus.put(('status',s)),events_path=events,reference_path=reference,repeat_path=repeat)))

    def poll(self):
        try:
            while True:
                kind,value=self.bus.get_nowait()
                if kind=='status':self.status.set(value)
                elif kind=='error':
                    self.endtask();self.status.set('处理失败：'+value[0]);messagebox.showerror('处理失败',value[0])
                    log=pathlib.Path(os.environ.get('LOCALAPPDATA',str(pathlib.Path.home())))/'FishBehavior58';log.mkdir(parents=True,exist_ok=True);(log/'last_error.log').write_text(value[1],encoding='utf-8')
                else:
                    self.endtask();op,data=value
                    if op=='analysis':self.result=data;self.cfg=copy.deepcopy(data['config']);self.refresh_weights();self.refresh();self.status.set('分析完成 · 可查看指标或导出报告')
                    else:
                        self.last_export=data;self.status.set('导出完成：'+str(data))
                        if not self.after_job:messagebox.showinfo('导出完成',f'报告、Excel、CSV 和参数已保存到：\n{data}')
                    if self.after_job:self.after_job(op,data)
        except queue.Empty:pass
        self.after(120,self.poll)

    def endtask(self):
        self.busy=False;self.analyze_btn.state(['!disabled']);self.export_btn.state(['!disabled']);self.progress.stop();self.progress.pack_forget()
        self.context_box.configure(state='readonly')
        self.sync_module_controls()

    def refresh(self):
        r=self.result
        scores=r['scores']
        self.cards['fish'].configure(text=len(scores))
        self.cards['solo'].configure(text=len(r['solo_fish']))
        self.cards['group'].configure(text=len(scores)-len(r['solo_fish']))
        dims=r['dimensions']
        self.cards['scorable'].configure(text=f"{dims.loc[dims.score.notna(),'fish_id'].nunique()} / {len(scores)}")
        self.scoretree.delete(*self.scoretree.get_children())
        for row in scores.itertuples():
            self.scoretree.insert('','end',iid=str(row.fish_id),values=(
                row.fish_id,fmt(row.valid_step_time_s),row.valid_steps,fmt(row.coverage_pct),row.track_breaks,
                fmt(row.interpolated_pct),fmt(row.pos_sd_mm_median) if row.position_error_points else '未提供',
                fmt(row.score),row.score_status))
        selected = self.profile_var.get()
        self.profile_box.configure(values=r['fish_ids'])
        self.profile_var.set(selected if selected in r['fish_ids'] else r['fish_ids'][0])
        self.fishbox.configure(values=r['fish_ids'])
        self.fishvar.set(self.profile_var.get())
        method = ('固定参考样本 ' + r['reference_sha256'][:10]
                  if r['standardization']=='reference' else '固定上下限 · 演示')
        self.file_label.configure(text=f'已分析 {len(r["input_files"])} 个轨迹文件')
        self.note.configure(text=f"{method}  /  采样 {1/r['frame_dt_s']:.2f} Hz")
        self.note_accent.configure(bg=ACCENT)
        self.stabilitytree.delete(*self.stabilitytree.get_children())
        for row in r['stability'].itertuples():
            self.stabilitytree.insert('','end',values=(
                row.dimension,fmt(row.context),fmt(row.protocol),
                f'{fmt(row.fish)} / {fmt(row.input_fish)}' if finite(row.fish) else '—',
                fmt(row.days),fmt(row.icc),fmt(row.between_variance),fmt(row.within_variance),
                fmt(row.day_shift),row.status,fmt(row.conditions)))
        self.draw_profile()
        self.refresh_details()
        self.draw_plot()

    def draw_profile(self):
        selection=self.dimtree.selection()
        self.dimtree.delete(*self.dimtree.get_children())
        if not self.result:
            return
        self.profile_empty.place_forget()
        f=self.profile_var.get()
        scores=self.result['scores']
        fish=scores[scores.fish_id.eq(f)].iloc[0]
        dims=self.result['dimensions']
        blocks=self.result['composite_blocks']
        for row in dims[dims.fish_id.eq(f)].itertuples():
            tags=() if finite(row.score) else (('warning',) if row.evidence in {'缺少实验','质量不足','证据不足'} else ('missing',))
            self.dimtree.insert('','end',iid=row.dimension,values=(
                row.dimension,fmt(row.score),row.grade,f'{row.slots_used}/{row.slots_total}',
                row.evidence,f"{fmt(blocks.get(row.dimension,0))}%"),tags=tags)
        self.dimtree.selection_set(selection[0] if selection else next(iter(sc.DIMENSIONS)))
        error=f"{fmt(fish.pos_sd_mm_median)} mm（{fish.position_error_points} 个点）" if fish.position_error_points else '未提供'
        self.profile_quality.configure(text=(
            f"有效时长 {fmt(fish.valid_step_time_s)} s   ·   覆盖率 {fmt(fish.coverage_pct)}%   ·   "
            f"断点 {fish.track_breaks}   ·   插值 {fmt(fish.interpolated_pct)}%   ·   定位误差 {error}"
        ))
        title=self.result['score_title']
        text=(f"{title}  {fmt(fish.score)}  ·  {fish.score_status}" if blocks else '仅报告维度分')
        self.profile_comp.configure(text=text)
        self.describe_profile_block()
        self.draw_profile_map()

    def describe_profile_block(self,event=None):
        selected=self.dimtree.selection()
        if self.result and selected:
            dims=self.result['dimensions']
            fish=self.profile_var.get()
            row=dims[dims.fish_id.eq(fish) & dims.dimension.eq(selected[0])].iloc[0]
            detail=row.reason or f'可用指标权重 {fmt(row.available_pct)}%'
            self.profile_reason.configure(text=f'{row.dimension} · {row.evidence}  /  {detail}')
            values=''
            if row.dimension=='攻击性':
                details=self.result['details']
                chase=details[details.fish_id.eq(fish) & details.metric_id.isin(['A05N','A06','A05'])]
                values='  /  '.join(f'{v.name} {fmt(v.value)} {v.unit}' for v in chase.itertuples() if finite(v.value))
            if values:
                self.profile_metrics.configure(text=values)
                if not self.profile_metrics.winfo_manager():
                    self.profile_metrics.pack(fill='x',padx=10)
            elif self.profile_metrics.winfo_manager():
                self.profile_metrics.pack_forget()

    def open_profile_metrics(self):
        selected=self.dimtree.selection()
        if self.result and selected:
            self.detail_block.set(selected[0])
            self.fishvar.set(self.profile_var.get())
            self.filtervar.set('全部指标')
            self.refresh_details()
            self.nb.select('指标明细')

    def refresh_details(self):
        self.detailtree.delete(*self.detailtree.get_children())
        if not self.result:return
        d=self.result['details'];d=d[d.fish_id==self.fishvar.get()]
        weights=self.result['weights'].set_index('metric_id')
        block=self.detail_block.get()
        if block!='全部板块':
            d=d[d.metric_id.isin(weights.index[weights.dimension.eq(block)])]
            d=d.sort_values('value',key=lambda values: values.notna(),ascending=False,kind='stable')
        for row in d.itertuples():
            mode=self.filtervar.get()
            weight=weights.loc[row.metric_id]
            if mode=='有数值' and not finite(row.value):continue
            if mode=='缺少条件' and finite(row.value):continue
            if mode=='参与评分' and weight.local_weight_pct<=0:continue
            self.detailtree.insert('','end',iid=str(row.metric_id),values=(str(row.metric_id) if not str(row.metric_id).isdigit() else f'{int(row.metric_id):02d}',row.name,fmt(row.value),row.unit,row.status,fmt(weight.local_weight_pct),fmt(row.subscore),row.reason or row.notes),tags=('missing',) if not finite(row.value) else ('warning',) if row.status!='已计算' else ())

    def select_fish(self,event=None):
        sel=self.scoretree.selection()
        if sel:self.fishvar.set(sel[0]);self.refresh_details()

    def show_metric(self,event=None):
        sel=self.detailtree.selection()
        if not sel:return
        key=str(sel[0]);m=next((x for x in CATALOG['metrics'] if str(x['id'])==key),None)
        er=next((x for x in self.cfg['scoring'].get('event_rules',[]) if str(x['id'])==key),None)
        title=(m or er or {}).get('name',key);win=ctk.CTkToplevel(self);win.title(f'{key} {title}');win.geometry('820x650');win.configure(fg_color=BG)
        text=ctk.CTkTextbox(win,wrap='word',corner_radius=5,fg_color=PANEL,text_color=INK,font=(FONT,15),spacing1=4,spacing3=8);text.pack(fill='both',expand=True,padx=18,pady=18)
        if m:
            for label,k in [('指标','name'),('维度','dimension'),('实验情境','assay'),('操作定义','definition'),('解释方向','interpretation'),('参考文献','references'),('注意事项','notes')]:text.insert('end',f'{label}\n{m[k] or "—"}\n\n')
        else:
            for label,val in [('指标',er.get('name')),('维度',er.get('dimension')),('方向',er.get('direction')),('单位',er.get('unit')),('计算说明',er.get('note')),('参考文献',er.get('references'))]:text.insert('end',f'{label}\n{val or "—"}\n\n')
            if key.startswith('A'):
                text.insert('end','追逐观察行填写起止秒和鱼编号。追逐行另填目标鱼编号，时间须落在该发起鱼的观察区间内。\n\n')
            else:
                text.insert('end','事件时间表字段：event,start_s,end_s；投喂事件可填写 x_m,y_m,radius_m（缺省为水槽中心与 0.30 m）。\n\n')
        if self.result:
            rows=self.result['details'];rows=rows[(rows.metric_id.astype(str)==key) & rows.fish_id.eq(self.fishvar.get())]
            if len(rows):
                row=rows.iloc[0]
                text.insert('end',f'本次计算\n{row.status}：{fmt(row.value)} {row.unit}\n{row.reason}\n{row.notes}\n来源：{row.source}')
        text.configure(state='disabled')

    def refresh_weights(self):
        self.weighttree.delete(*self.weighttree.get_children())
        settings=self.cfg['scoring']
        events={r['id']: r for r in event_rules(self.cfg)}
        rules={r['id']: r for r in settings['rules']}
        plan=sc.weight_plan(settings,{**rules, **events})
        names={m['id']: m['name'] for m in CATALOG['metrics']}
        names.update({mid: r['name'] for mid,r in events.items()})
        blocks={name: dim['weight'] for name,dim in settings['dimensions'].items()}
        summary='  /  '.join(f'{name} {fmt(weight)}%' for name,weight in blocks.items() if weight)
        self.weight_summary.configure(text=summary or '仅报告维度分')
        for mid in [*plan, *(mid for mid in names if mid not in plan)]:
            owner=metric_block(mid,plan)
            if self.weight_block.get() not in {'全部板块',owner}:
                continue
            dim,block,local,final=plan.get(mid,(owner,blocks.get(owner,0)/100,0,0))
            self.weighttree.insert('','end',iid=str(mid),values=(
                mid,names[mid],dim,fmt(block*100),fmt(local*100),fmt(final*100),sc.BASIS.get(mid,'用于展示与质量检查')))

    def edit_blocks(self):
        if self.busy:return
        win=ctk.CTkToplevel(self);win.title('综合评分方案');win.geometry('520x512');win.configure(fg_color=BG);win.transient(self);win.grab_set()
        self.label(win,'板块权重 / %',19,INK,True).pack(anchor='w',padx=22,pady=(14,3))
        self.label(win,'合计 100% 生成综合分，全部填 0 则仅报告维度分。',14,MUTED).pack(anchor='w',padx=22)
        fields={}
        total=self.label(win,'',14,ACCENT)
        def show_total(*_):
            try:
                value=sum(float(var.get()) for var in fields.values())
                total.configure(text=f'合计  {fmt(value)}%',text_color=ACCENT if value in (0,100) else NOTICE)
            except ValueError:
                total.configure(text='请填写各板块权重',text_color=NOTICE)
        for name in sc.DIMENSIONS:
            row=ctk.CTkFrame(win,fg_color='transparent');row.pack(fill='x',padx=22,pady=5)
            self.label(row,name).pack(side='left')
            var=tk.StringVar(value=str(self.cfg['scoring']['dimensions'][name]['weight']))
            ctk.CTkEntry(row,width=100,textvariable=var,fg_color=FIELD,border_color=BORDER,text_color=INK).pack(side='right')
            fields[name]=var
            var.trace_add('write',show_total)
        basis_row=ctk.CTkFrame(win,fg_color='transparent');basis_row.pack(fill='x',padx=22,pady=(8,0))
        self.label(basis_row,'攻击性计分依据',15,INK,True).pack(side='left')
        basis_options={'明确攻击频率 #28':'all_attacks','人工标注追逐频率':'chase'}
        selected=next(label for label,key in basis_options.items() if key==self.cfg['scoring']['attack_basis'])
        basis=tk.StringVar(value=selected)
        self.combo(basis_row,basis,list(basis_options),None,width=178).pack(side='right')
        total.pack(anchor='e',padx=22,pady=(4,0))
        show_total()
        def save():
            try:
                cfg=copy.deepcopy(self.cfg)
                for name, field in fields.items():
                    cfg['scoring']['dimensions'][name]['weight']=float(field.get())
                cfg['scoring']['attack_basis']=basis_options[basis.get()]
                self.apply_weights(cfg)
                win.destroy()
            except Exception as e:
                messagebox.showerror('板块权重错误',str(e),parent=win)
        RoundButton(win,'保存方案',save,primary=True).pack(pady=(3,10))

    def apply_weights(self,cfg):
        validate_config(cfg)
        if self.result:
            rescore(self.result,cfg)
        self.cfg=cfg
        self.refresh_weights()
        if self.result:
            self.refresh()

    def edit_weight(self):
        if self.busy:return
        sel=self.weighttree.selection()
        if not sel:messagebox.showinfo('选择指标','请先选择一条指标。');return
        key=str(sel[0])
        rules=self.cfg['scoring']['rules']+event_rules(self.cfg)
        r=next((x for x in rules if str(x['id'])==key),None)
        if r is None or r['id'] not in sc.BASIS:
            messagebox.showinfo('展示项','该项用于展示。')
            return
        name=r.get('name') or CATALOG['metrics'][int(key)-1]['name']
        win=ctk.CTkToplevel(self);win.title(f'编辑 {key} 权重');win.geometry('580x500');win.configure(fg_color=BG);win.transient(self);win.grab_set()
        self.label(win,name,18,INK,True,wraplength=530).pack(anchor='w',padx=24,pady=(22,12))
        if self.cfg['scoring'].get('mode','hierarchy')=='hierarchy':
            self.label(win,'当前为维度分层等权；保存后改为自定义指标权重。',12,NOTICE,wraplength=530,justify='left').pack(anchor='w',padx=24,pady=(0,8))
        panel=ctk.CTkFrame(win,corner_radius=5,fg_color=PANEL);panel.pack(fill='x',padx=20,pady=0)
        fields={}
        for k,label in [('weight','原始权重（0 为不参与评分）'),('low','数值下限'),('high','数值上限')]:
            f=ctk.CTkFrame(panel,fg_color='transparent');f.pack(fill='x',padx=18,pady=8);self.label(f,label,13).pack(side='left');v=tk.StringVar(value='' if r.get(k) is None else str(r.get(k)));ctk.CTkEntry(f,textvariable=v,width=170,height=36,corner_radius=4,border_color=BORDER,fg_color=FIELD,text_color=INK,font=(FONT,14)).pack(side='right');fields[k]=v
        direction=tk.StringVar(value=r['direction']);ctk.CTkComboBox(panel,variable=direction,values=['正向','反向'],state='readonly',height=36,corner_radius=4,font=(FONT,14),fg_color=FIELD,
            border_color=BORDER,button_color=BORDER,button_hover_color=SOFT,text_color=INK,
            dropdown_fg_color=PANEL,dropdown_text_color=INK,dropdown_hover_color=SOFT).pack(fill='x',padx=18,pady=(6,18))
        self.label(win,'上下限与指标使用相同单位；固定参考样本模式只用参考基准。',13,MUTED,wraplength=530,justify='left').pack(anchor='w',padx=24,pady=12)
        def save():
            try:
                c=copy.deepcopy(self.cfg);c['scoring']['mode']='custom'
                if isinstance(r['id'],int):
                    rr=next(x for x in c['scoring']['rules'] if x['id']==r['id'])
                else:
                    rr=copy.deepcopy(r)
                    overrides=c['scoring']['event_rules']
                    c['scoring']['event_rules']=[x for x in overrides if x['id']!=r['id']]+[rr]
                for k,v in fields.items():rr[k]=float(v.get()) if v.get().strip() else None
                rr['direction']=direction.get();self.apply_weights(c)
                win.destroy()
            except Exception as e:messagebox.showerror('权重错误',str(e),parent=win)
        RoundButton(win,'保存并重新评分',save,primary=True).pack(fill='x',padx=24,pady=(4,18))

    def reset_weights(self):
        if self.busy:return
        new=default_config()['scoring']
        cfg=copy.deepcopy(self.cfg);cfg['scoring']=new
        self.apply_weights(cfg)

    def load_scheme(self):
        if self.busy:return
        p=filedialog.askopenfilename(title='导入分析参数与权重 JSON',filetypes=[('JSON','*.json')])
        if not p:return
        try:self.set_config(json.loads(pathlib.Path(p).read_text(encoding='utf-8-sig')));self.status.set('方案已导入，请重新点击开始分析。')
        except Exception as e:messagebox.showerror('方案无效',str(e))

    def save_scheme(self):
        try:c=self.get_config()
        except Exception as e:messagebox.showerror('参数错误',str(e));return
        p=filedialog.asksaveasfilename(title='保存方案',defaultextension='.json',initialfile='分析参数与权重.json')
        if p:pathlib.Path(p).write_text(json.dumps(c,ensure_ascii=False,indent=2),encoding='utf-8')

    def advanced(self):
        if self.busy:return
        win=ctk.CTkToplevel(self);win.title('高级参数 · 质量门槛 · 输入单位');win.geometry('900x720');win.configure(fg_color=BG)
        self.label(win,'修改输入单位、计算参数或质量门槛后，请重新分析轨迹。',14,MUTED,wraplength=850).pack(anchor='w',padx=22,pady=18)
        txt=ctk.CTkTextbox(win,wrap='none',font=(FONT,15),corner_radius=5,fg_color=PANEL,text_color=INK);txt.pack(fill='both',expand=True,padx=20)
        data={k:v for k,v in self.get_config().items() if k!='scoring'};txt.insert('1.0',json.dumps(data,ensure_ascii=False,indent=2))
        def save():
            try:
                c=json.loads(txt.get('1.0','end'));c['scoring']=self.cfg['scoring'];self.set_config(c);win.destroy();self.status.set('参数已保存，请重新点击开始分析。')
            except Exception as e:messagebox.showerror('参数错误',str(e),parent=win)
        RoundButton(win,'保存参数',save,primary=True).pack(pady=16)

    def export(self):
        if self.busy:return
        if not self.result:messagebox.showinfo('尚无结果','请先完成一次分析。');return
        try:
            current=self.get_config()
            if any(current[k]!=self.result['config'][k] for k in ['engine','input','quality','events']):
                messagebox.showinfo('参数已改变','分析参数或质量门槛已改变，请重新点击“开始分析”再导出。');return
            if self.paths!=self.result['input_files'] and [str(pathlib.Path(p).resolve()) for p in self.paths]!=self.result['input_files']:
                messagebox.showinfo('文件已改变','已选择其他轨迹文件，请重新分析后导出。');return
            if (str(self.supplement) if self.supplement else None)!=self.result['supplement_file']:
                messagebox.showinfo('实验数据已改变','补充实验文件已改变，请重新分析后导出。');return
            ev_path=str(pathlib.Path(self.events).resolve()) if self.events else None
            if ev_path!=self.result.get('events_file'):
                messagebox.showinfo('事件表已改变','事件时间表已改变，请重新分析后导出。');return
            ref_path=str(pathlib.Path(self.reference).resolve()) if self.reference else None
            repeat_path=str(pathlib.Path(self.repeat).resolve()) if self.repeat else None
            if repeat_path!=self.result.get('repeat_file'):
                messagebox.showinfo('复测表已改变','请重新分析后导出。');return
            if ref_path!=self.result.get('reference_file'):
                messagebox.showinfo('参考样本已改变','参考样本已改变，请重新分析后导出。');return
        except Exception as e:messagebox.showerror('参数错误',str(e));return
        base=filedialog.askdirectory(title='选择报告保存位置（自动新建本次报告文件夹）')
        if not base:return
        folder=pathlib.Path(base)/('鱼类分析_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
        self.task(lambda:('export',export_all(self.result,folder,lambda s:self.bus.put(('status',s)))))

    def draw_profile_map(self):
        canvas = self.profile_map
        canvas.delete('all')
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 90 or height < 90:
            return
        tank = self.cfg['engine']['tank']
        tracks = None
        if self.result:
            tank = self.result['config']['engine']['tank']
            data = self.result['trajectories']
            tracks = data[data.fish_id.eq(self.profile_var.get())]
            self.profile_map_note.configure(text=f'末次位置 / m  ·  {len(tracks):,} 点')
            if not tracks.empty:
                last = tracks.loc[tracks.timestamp_ms.idxmax()]
                self.profile_position.configure(text=f'X {last.x_m:.3f}   Y {last.y_m:.3f}   Z {last.z_m:.3f}')
        self.draw_projection(canvas, (4, 4, width-4, height-4), tank, tracks, 'y_m')

    def draw_plot(self):
        canvas = self.plot
        canvas.delete('all')
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 200 or height < 100:
            return
        tank = self.cfg['engine']['tank']
        tracks = None
        if self.result:
            tank = self.result['config']['engine']['tank']
            tracks = self.result['trajectories']
        for index, (axis, title) in enumerate((('y_m', 'XY 俯视'), ('z_m', 'XZ 侧视'))):
            left = index*width/2 + 9
            right = (index+1)*width/2 - 9
            canvas.create_text(left+8, 7, text=title, anchor='nw', fill=INK, font=(FONT,13,'bold'))
            self.draw_projection(canvas, (left, 30, right, height-10), tank, tracks, axis)

    @staticmethod
    def draw_projection(canvas, box, tank, tracks, axis):
        left, top, right, bottom = box
        radius = tank['radius_m']
        depth = tank['water_depth_m']
        overhead = axis == 'y_m'
        xmin, xmax = -radius, radius
        ymin, ymax = (-radius, radius) if overhead else (0, depth)
        if tracks is not None and not tracks.empty:
            xmin = min(xmin, float(tracks.x_m.min()))
            xmax = max(xmax, float(tracks.x_m.max()))
            ymin = min(ymin, float(tracks[axis].min()))
            ymax = max(ymax, float(tracks[axis].max()))

        # Both axes use the same scale so the tank remains circular in XY.
        canvas.create_rectangle(left,top,right,bottom,fill=BG,outline=BORDER)
        scale = min((right-left-39)/(xmax-xmin), (bottom-top-53)/(ymax-ymin))
        if scale <= 0:
            return
        xmid, ymid = (left+right)/2, (top+bottom+10)/2
        xcenter, ycenter = (xmax+xmin)/2, (ymax+ymin)/2

        def point(x, y):
            return xmid+(x-xcenter)*scale, ymid-(y-ycenter)*scale

        for x in range(round(left+12), round(right-6), 26):
            canvas.create_line(x,top+30,x,bottom-13,fill=GRID)
        for y in range(round(top+32), round(bottom-11), 26):
            canvas.create_line(left+9,y,right-9,y,fill=GRID)
        x0,y0 = point(0,0)
        canvas.create_line(left+9,y0,right-9,y0,fill=AXIS)
        canvas.create_line(x0,top+30,x0,bottom-13,fill=AXIS)
        if overhead:
            canvas.create_oval(*point(-radius,radius),*point(radius,-radius),outline=POOL_BORDER,width=1.5)
            half = radius/2
            canvas.create_oval(*point(-half,half),*point(half,-half),outline=AXIS,dash=(3,4))
            canvas.create_text(*point(0,radius),text=' +Y ',fill=MUTED,anchor='s',font=(FONT,11))
        else:
            canvas.create_rectangle(*point(-radius,depth),*point(radius,0),outline=POOL_BORDER,width=1.5)
            canvas.create_text(*point(0,depth),text=' +Z ',fill=MUTED,anchor='s',font=(FONT,11))
        canvas.create_text(right-9,y0-7,text='+X',fill=MUTED,anchor='e',font=(FONT,11))
        caption = f'半径 {radius:.2f} m' if overhead else f'水深 {depth:.2f} m'
        canvas.create_text(left+9,top+8,text=caption,anchor='nw',fill=MUTED,font=(FONT,11))
        if tracks is None or tracks.empty:
            canvas.create_text(xmid,ymid,text='暂无轨迹',fill=MUTED,font=(FONT,11))
            return

        for index, (_, fish) in enumerate(tracks.groupby('fish_id', sort=False)):
            if index >= 30:
                break
            color = TRACK_COLORS[index % len(TRACK_COLORS)]
            for _, segment in fish.groupby('segment_id', sort=False):
                if len(segment) > 500:
                    segment = segment.iloc[np.linspace(0,len(segment)-1,500).astype(int)]
                coords = [pixel for x,y in zip(segment.x_m,segment[axis]) for pixel in point(x,y)]
                if len(coords) >= 4:
                    canvas.create_line(*coords,fill=color,width=1.3)
                elif coords:
                    x,y = coords
                    canvas.create_oval(x-1.5,y-1.5,x+1.5,y+1.5,fill=color,outline='')
            last = fish.loc[fish.timestamp_ms.idxmax()]
            x,y = point(last.x_m,last[axis])
            canvas.create_oval(x-3,y-3,x+3,y+3,fill=color,outline=INK)

    def close(self):
        if self.busy and not messagebox.askyesno('正在处理','关闭窗口将中止当前操作，是否关闭？'):return
        self.destroy()

HELP=f'''鱼类三维轨迹行为分析 · {VERSION}

维度画像
活跃性和探索性由各自的轨迹指标估计。勇敢性需要风险实验 #1。群体实验可分别开关攻击性和社会性，独处时两项均显示“不适用”。摄食与惊扰恢复默认作为补充。选中画像表中的板块可查看证据，双击可打开该板块的指标。

攻击性与追逐
方案中选择 #28 明确攻击频率或 A05 追逐频率作为攻击性依据。使用追逐时间表时，逐鱼填写人工完成判读的观察区间，逐次追逐另填写起止秒、发起鱼和目标鱼。每次追逐必须完整落在一个观察区间内。只填观察区间表示观察期内未见追逐。追逐次数与时长单独展示。

综合方案
默认活跃性、探索性各占 50%。其他板块可按方案设置权重。合计须为 100%，全部填 0 时只展示画像。所选板块关闭、不适用或证据不足时综合分留空。

基准与权重
分数在 0–100 之间连续计算。低、中、高的展示分界为 30 与 70。正式比较时所有情境和批次使用同一固定参考样本。没有参考样本时使用固定上下限作演示。已导入固定参考样本时，缺少基准的指标留空。权重页列出板块、板块内、最终权重和依据。

轨迹质量
默认要求有效时长至少 30 秒、有效运动步至少 20、覆盖率至少 50%、跳点比例不超过 10%，且坐标在水体内。断点是片段切换数与段内长缺口数之和。插值比例按导入点统计。定位误差中位数来自有效点中的定位不确定度（pos_sd_m 或 covariance_m2）；缺少数据时留空。

跨日复测
分别分析每日数据并导出“跨日复测记录_待填.csv”。用同一评分设置和参考样本，合并记录并补齐日期、统一鱼编号、实验方案、体长、水温、投喂间隔、照度和测试顺序。从左栏导入后点击开始分析。相同情境、方案、基准且每天都有完整维度分的鱼用于估计 ICC(C,1)。程序报告鱼间方差、同一鱼的残差方差与跨日均值差。实验时安排条件控制和测试顺序。程序记录实验条件范围，统计模型仅控制日期共同效应。
'''


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--analyze',nargs='+');ap.add_argument('--out');ap.add_argument('--config');ap.add_argument('--supplement');ap.add_argument('--events');ap.add_argument('--reference');ap.add_argument('--repeat');ap.add_argument('--smoke-gui');a=ap.parse_args()
    if a.analyze:
        try:
            cfg=json.loads(pathlib.Path(a.config).read_text(encoding='utf-8-sig')) if a.config else default_config()
            r=analyze(a.analyze,cfg,a.supplement,events_path=a.events,reference_path=a.reference,repeat_path=a.repeat);export_all(r,a.out or 'fish58_report')
        except BaseException:
            if a.out:
                pathlib.Path(a.out).mkdir(parents=True,exist_ok=True);pathlib.Path(a.out,'error.log').write_text(traceback.format_exc(),encoding='utf-8')
            return 1
        return
    app=App()
    if a.smoke_gui:
        out=pathlib.Path(a.smoke_gui);out.mkdir(parents=True,exist_ok=True)
        app.paths=[str(ASSETS/'examples'/'合成示例_三条鱼.csv')]
        def done(op,data):
            if op=='analysis':
                app.task(lambda:('export',export_all(app.result,out)))
            else:
                app.update_idletasks()
                table_font=ttk.Style(app).lookup('Treeview','font')
                fonts={glyph:app.tk.call('font','actual',table_font,'-family','--',glyph)
                       for glyph in '鱼轨迹A9-%/'}
                smoke={'title':app.title(),'tabs':len(app.nb.tabs()),'fish':len(app.scoretree.get_children()),
                       'metrics':len(app.detailtree.get_children()),'weights':len(app.weighttree.get_children()),
                       'geometry':app.geometry(),'fonts':fonts}
                (out/'gui_smoke_ok.json').write_text(json.dumps(smoke,ensure_ascii=False),encoding='utf-8')
                app.after(1000,app.destroy)
        app.after_job=done;app.after(700,app.start)
    app.mainloop()

if __name__=='__main__':sys.exit(main() or 0)
