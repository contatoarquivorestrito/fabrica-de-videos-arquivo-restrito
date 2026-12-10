# -*- coding: utf-8 -*-
"""Componentes de apresentação isolados do Estúdio."""
import re, unicodedata
from pathlib import Path
from PySide6.QtCore import Qt, QSize, QByteArray, QPropertyAnimation, QAbstractAnimation, QEasingCurve, QEvent, QObject
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton as QtButton, QScrollArea, QHBoxLayout, QLabel, QWidget, QSizePolicy

# Traços SVG próprios no padrão visual de ícones lineares de 24 px (offline).
PATHS={
'move':'<path d="M12 2v20M2 12h20M9 5l3-3 3 3M9 19l3 3 3-3M5 9l-3 3 3 3M19 9l3 3-3 3"/>',
'home':'<path d="M3 10l9-7 9 7v10h-6v-6H9v6H3z"/>',
'plus':'<path d="M12 5v14M5 12h14"/>','mic':'<rect x="9" y="3" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M8 22h8"/>',
'record':'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4" fill="currentColor"/>',
'play':'<path d="M7 4l14 8-14 8z"/>','pause':'<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>','stop':'<rect x="5" y="5" width="14" height="14" rx="2"/>',
'folder':'<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10H3z"/><path d="M3 19l3-8h15"/>',
'file':'<path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6"/>',
'list':'<path d="M9 5h12M9 12h12M9 19h12M3 4h2v4M3 11h3l-3 4h3M3 18h3l-2 2 2 1"/>',
'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
'calendar':'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4M17 3v4M3 10h18M8 14h2M14 14h2M8 17h2"/>',
'check':'<path d="M5 12l4 4 10-10"/>','checkcircle':'<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
'refresh':'<path d="M20 10a8 8 0 0 0-14-5L3 8m0-5v5h5M4 14a8 8 0 0 0 14 5l3-3m0 5v-5h-5"/>',
'pencil':'<path d="M4 20l1-5L16 4a2 2 0 0 1 3 3L8 18zM13 7l4 4"/>','x':'<path d="M6 6l12 12M18 6L6 18"/>',
'left':'<path d="M15 5l-7 7 7 7"/>','right':'<path d="M9 5l7 7-7 7"/>','back':'<path d="M19 12H5m7-7l-7 7 7 7"/>','down':'<path d="M5 9l7 7 7-7"/>','up':'<path d="M5 15l7-7 7 7"/>',
'search':'<circle cx="10" cy="10" r="6"/><path d="M15 15l5 5"/>','trash':'<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6"/>',
'save':'<path d="M4 4h13l3 3v13H4zM8 4v6h8V4M8 20v-6h8v6"/>',
'gear':'<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/><circle cx="12" cy="12" r="7"/>',
'spark':'<path d="M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z"/>',
'film':'<rect x="3" y="8" width="18" height="13" rx="2"/><path d="M3 8l18-5M7 3l3 4M14 2l3 3M3 13h18"/>',
'scissors':'<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M8 8l12 12M8 16L20 4"/>',
'user':'<circle cx="12" cy="7" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
'copy':'<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',
'upload':'<path d="M12 16V3M7 8l5-5 5 5M4 16v5h16v-5"/>','download':'<path d="M12 3v13M7 11l5 5 5-5M4 16v5h16v-5"/>',
'video':'<rect x="3" y="5" width="13" height="14" rx="2"/><path d="M16 10l5-3v10l-5-3"/>','flag':'<path d="M5 22V3h14l-3 5 3 5H5"/>',
'shield':'<path d="M12 3l8 3v6c0 5-4 8-8 10-4-2-8-5-8-10V6zM8 12l3 3 5-5"/>','more':'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
'mic-off':'<path d="M9 4a3 3 0 0 1 6 0v6M5 11v1a7 7 0 0 0 11 6M12 19v3M3 3l18 18"/>',
'headphones':'<path d="M3 13v-2a9 9 0 0 1 18 0v2M3 13h4v7H3zM17 13h4v7h-4z"/>'}
_CACHE={}
def icon(name,color='#E4EAF1',size=20):
    key=(name,color,size)
    if key not in _CACHE:
        path=PATHS.get(name,PATHS['more']).replace('currentColor',color)
        svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{path}</svg>'
        pix=QPixmap(size*2,size*2); pix.fill(Qt.GlobalColor.transparent)
        painter=QPainter(pix); QSvgRenderer(QByteArray(svg.encode())).render(painter); painter.end(); pix.setDevicePixelRatio(2)
        _CACHE[key]=QIcon(pix)
    return _CACHE[key]

def normal(t): return ''.join(c for c in unicodedata.normalize('NFD',t.lower()) if unicodedata.category(c)!='Mn')
GLYPHS={'↻':'refresh','↺':'refresh','✎':'pencil','×':'x','🎙':'mic','▶':'play','Ⅱ':'pause','■':'stop','◉':'record','▲':'up','▼':'down','＋':'plus','⌂':'home','⚙':'gear','✦':'spark','✓':'check','▤':'file','▰':'folder','←':'back','⚒':'film','⊕':'scissors','▣':'file','⚑':'flag','◷':'clock','♙':'user'}

def button_info(t):
    t=t.strip(); g=GLYPHS.get(t[:1]); rest=t[1:].strip() if g else t
    if not rest: return (g or 'more','')
    n=normal(rest)
    rules=[('alterar','refresh'),('resumo ok','checkcircle'),('terror ok','checkcircle'),('final ok','checkcircle'),('nomes aprovados','checkcircle'),('pausar','pause'),('continuar grav','record'),('iniciar grav','record'),('encerrar sess','stop'),('reiniciar','refresh'),('gravação','mic'),('gravacao','mic'),('recriar','refresh'),('harmonia','spark'),('harmonioso','checkcircle'),('aprovar','checkcircle'),('finaliz','checkcircle'),('salvar','save'),('excluir','trash'),('remover','trash'),('esquecer','trash'),('exportar','upload'),('importar','download'),('copiar','copy'),('configurar','gear'),('calibrar','gear'),('cancelar','x'),('fechar','x'),('voltar','back'),('carregar prompt','file'),('carregar','folder'),('abrir','folder'),('home','home'),('edicao automatica','film'),('cortes','scissors'),('prompts','file'),('criar novo','plus'),('novo prompt','plus'),('criar','spark'),('planejar','spark'),('escrever','file'),('feminino','plus'),('masculino','plus'),('retomar','play'),('reproduzir','play'),('parar','stop')]
    # State-specific glyphs win for studio pause/play and icon-only actions.
    name=g if g in ('record','play','pause','stop','refresh','pencil','x','mic','up','down') else next((v for k,v in rules if k in n),g or 'more')
    rest=rest.replace('  →','').replace(' →','')
    return name,rest

class IconButton(QtButton):
    def __init__(self,*args,**kwargs):
        if args and isinstance(args[0],str):
            text=args[0]; super().__init__(*args[1:],**kwargs); self.setText(text)
        else: super().__init__(*args,**kwargs)
    def setText(self,text):
        name,label=button_info(str(text)); super().setText(label)
        if text:
            self.setIcon(icon(name)); self.setIconSize(QSize(18,18)); self._refino_icon=name
    def icon_only(self,name):
        super().setText(''); self.setIcon(icon(name)); self.setIconSize(QSize(20,20)); self._refino_icon=name

def label_icon(name,color='#9BC8E7',size=18):
    l=QLabel(); l.setPixmap(icon(name,color,size).pixmap(QSize(size,size))); l.setFixedSize(size,size); return l

def metric(name,text):
    w=QWidget(); l=QHBoxLayout(w); l.setContentsMargins(0,0,0,0); l.setSpacing(5); l.addWidget(label_icon(name)); lab=QLabel(text); lab.setWordWrap(True); l.addWidget(lab,1); return w

class SmoothScroll(QScrollArea):
    """Apenas a rolagem da página, nunca o teleprompter."""
    def __init__(self,*a,**k):
        super().__init__(*a,**k); self.anim=QPropertyAnimation(self.verticalScrollBar(),b'value',self); self.anim.setEasingCurve(QEasingCurve.Type.OutCubic); self.anim.setDuration(125); self.target=None
        self.verticalScrollBar().sliderPressed.connect(self.anim.stop)
        self.verticalScrollBar().rangeChanged.connect(lambda *_:self.anim.stop())
    def wheelEvent(self,e):
        if e.pixelDelta().y() or not e.angleDelta().y() or e.modifiers()!=Qt.KeyboardModifier.NoModifier:
            self.anim.stop(); return super().wheelEvent(e)
        b=self.verticalScrollBar(); base=int(self.anim.endValue()) if self.anim.state()==QAbstractAnimation.State.Running else b.value()
        end=max(b.minimum(),min(b.maximum(),base-round(e.angleDelta().y()/120*65)))
        self.anim.stop(); self.anim.setStartValue(b.value()); self.anim.setEndValue(end); self.anim.start(); e.accept()

STYLES='''
QScrollBar:vertical {background:#0B1219;width:11px;margin:0;border:0;}
QScrollBar::handle:vertical {background:#E05252;min-height:27px;border-radius:5px;}
QScrollBar::handle:vertical:hover {background:#F47575;}
QScrollBar::handle:vertical:pressed {background:#C83B3B;}
QScrollBar:horizontal {background:#0B1219;height:11px;margin:0;border:0;}
QScrollBar::handle:horizontal {background:#E05252;min-width:27px;border-radius:5px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QComboBox {background:#0D1721;border:1px solid #405362;border-radius:8px;padding:7px 28px 7px 9px;}
#EpisodeCombo,#CompactCombo {padding:7px 28px 7px 9px;min-height:22px;}
QComboBox::drop-down {subcontrol-origin:padding;subcontrol-position:top right;width:23px;border:none;background:transparent;}
QComboBox::down-arrow {image:url(__SETA__);width:14px;height:14px;}
QComboBox QAbstractItemView {background:#101D28;border:1px solid #405362;selection-background-color:#354956;}
#ReportTextEdit {font-size:16px;padding:9px;}
#HarmonyButton {background:#145DB0;border:1px solid #347BC4;border-radius:8px;padding:7px 12px;font-weight:bold;color:white;}
#HarmonyButton[ok="true"] {background:#087B3B;border-color:#21B96B;}
#HarmonyButton:disabled {background:#26394F;}
#ProtagonistNameRow {background:#42391F;border:1px solid #9F8449;}
#ProtagonistNameRow #CharacterNameInput {color:#FFE6A1;}
#ProtagonistNameRow #MiniActionButton {color:#F0D59A;}
#MiniActionButton {min-width:25px;max-width:28px;min-height:26px;}
#CreateEpisodeButton {padding:9px 13px;font-size:14px;border-radius:9px;}
#NavButton[compact="true"],#ActiveNav[compact="true"] {padding:0;text-align:center;}
#ProjectCard {min-height:0;}
#ProjectProgress {border:none;background:#263541;border-radius:4px;min-height:8px;max-height:8px;}
#ProjectProgress::chunk {background:#60B9FF;border-radius:4px;}
#ProjectProgress[done="true"]::chunk {background:#22C55E;}
#ApproveNamesButton {background:#145DB0;color:white;border:1px solid #347BC4;border-radius:8px;padding:7px 12px;font-weight:bold;}
#ApproveNamesButton[ok="true"] {background:#087A37;color:white;border-color:#21B96B;}
#ApproveNamesButton:disabled[ok="true"] {background:#087A37;color:white;}
#FieldAlterButton {background:#34414D;color:white;border:1px solid #51616F;border-radius:7px;padding:5px 10px;font-weight:bold;}
#FieldAlterButton[dirty="true"],#MetaApplyButton:enabled {background:#145DB0;border-color:#347BC4;color:white;}
#MetaApplyButton:disabled {background:#273541;color:#82909D;}
#FieldAlterButton[ok="true"] {background:#087A37;border-color:#21B96B;}
#FieldAlterButton:disabled {background:#273541;color:#82909D;}
'''

def styles():
    return STYLES.replace('__SETA__', (Path(__file__).parent/'assets'/'refino_chevron.svg').as_posix())


from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QLayout
class CurrentStack(QWidget):
    """Somente a página ativa participa do layout. Páginas inativas ficam
    preservadas como filhas ocultas, mas não são itens do layout."""
    currentChanged = Signal(int)
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        self._widgets=[]; self._index=-1
        self._active_layout=QVBoxLayout(self)
        self._active_layout.setContentsMargins(0,0,0,0)
        self._active_layout.setSpacing(0)
        self._active_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
    def addWidget(self,w):
        w.setParent(self); w.hide(); self._widgets.append(w)
        idx=len(self._widgets)-1
        if self._index<0:self.setCurrentIndex(idx)
        return idx
    def count(self):return len(self._widgets)
    def widget(self,i):return self._widgets[i] if 0<=i<len(self._widgets) else None
    def currentIndex(self):return self._index
    def currentWidget(self):return self.widget(self._index)
    def setCurrentWidget(self,w):
        if w in self._widgets:self.setCurrentIndex(self._widgets.index(w))
    def setCurrentIndex(self,i):
        if i==self._index or not 0<=i<len(self._widgets):return
        old=self.currentWidget()
        if old is not None:
            self._active_layout.removeWidget(old);old.hide()
        self._index=i;w=self.currentWidget()
        self._active_layout.addWidget(w);w.show()
        self.refresh_size();self.currentChanged.emit(i)
    def sizeHint(self):
        w=self.currentWidget()
        if w is None:return QSize(0,0)
        lay=w.layout()
        return lay.sizeHint().expandedTo(lay.minimumSize()) if lay else w.sizeHint().expandedTo(w.minimumSize())
    def minimumSizeHint(self):return QSize(0,0)
    def hasHeightForWidth(self):return True
    def heightForWidth(self,width):
        w=self.currentWidget()
        if w is None:return 0
        lay=w.layout()
        hint=self.sizeHint().height()
        if lay and lay.hasHeightForWidth():hint=max(hint,lay.heightForWidth(max(1,width)))
        elif w.hasHeightForWidth():hint=max(hint,w.heightForWidth(max(1,width)))
        return max(0,hint,w.minimumHeight())
    def refresh_size(self):
        w=self.currentWidget()
        if w is not None and w.layout():w.layout().invalidate()
        self._active_layout.invalidate();self.updateGeometry()
    def fit_height(self,width):
        # Dimensão explícita somente para a página ativa, sem mínimo residual
        # de uma página anterior. O conteúdo interno conserva seus próprios limites.
        h=self.heightForWidth(width)
        if self.minimumHeight()!=h or self.maximumHeight()!=h:self.setFixedHeight(h)
        self._active_layout.activate()
        return h

def heading_icon(layout,label,name,size=20,stretch=0):
    row=QHBoxLayout(); row.setContentsMargins(0,0,0,0); row.setSpacing(8)
    row.addWidget(label_icon(name,size=size)); row.addWidget(label,1)
    layout.addLayout(row,stretch)
