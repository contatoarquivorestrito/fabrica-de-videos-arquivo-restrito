import csv
import html
import json
import math
import os
import random
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QStandardPaths, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QFrame,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QStackedWidget,
    QSizePolicy,
    QMessageBox,
    QLineEdit,
    QTextEdit,
    QTextBrowser,
    QScrollArea,
    QComboBox,
    QFileDialog,
    QDialog,
    QListWidget,
    QListWidgetItem,
    QSlider,
    QCheckBox,
    QProgressBar,
)

# Qt Multimedia é opcional nesta etapa. Se estiver instalado, o mini-player
# reproduz arquivos locais. A captura real de câmera/microfone será integrada
# em uma etapa posterior.
try:
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
    from PySide6.QtMultimediaWidgets import QVideoWidget
    MULTIMEDIA_AVAILABLE = True
except Exception:
    QMediaPlayer = None
    QAudioOutput = None
    QMediaDevices = None
    QVideoWidget = None
    MULTIMEDIA_AVAILABLE = False

# Captura real do microfone, reconhecimento em processo separado e
# acompanhamento da leitura do teleprompter.
import time
import servicos_voz
import alinhamento_leitura
import continuidade
import montagem_v2
import montagem_v3
import tempfile
from PySide6.QtCore import QTimer, QEvent, QPropertyAnimation, QEasingCurve, QAbstractAnimation, QPoint
from PySide6.QtGui import QColor, QFont, QTextCursor, QTextCharFormat, QTextBlockFormat, QPainter, QPen

# Central de IA (criação de conteúdo). Opcional: se o pacote falhar ao carregar,
# o programa e o Estúdio Inteligente continuam funcionando sem a IA.
try:
    from ia import interface as ia_interface, eventos as ia_eventos, roteirista as ia_roteirista
    from ia.servico_qt import ServicoIA
    IA_DISPONIVEL = True
except Exception as _erro_ia:  # noqa: BLE001
    IA_DISPONIVEL = False
    IA_ERRO = str(_erro_ia)

from refino_ui import IconButton as QPushButton, SmoothScroll, CurrentStack, heading_icon, icon as ui_icon, label_icon, metric, styles as refinement_styles
from PySide6.QtGui import QDrag, QCursor
from PySide6.QtCore import QMimeData
import projetos_refino2 as pr2
import refino_dados as rd
from PySide6.QtCore import QSettings, QSize
from PySide6.QtWidgets import QSpinBox, QFormLayout, QLayout

TP_COLORS = {
    "nao_lida": "#D6DEE6",    # ainda não lida
    "lida": "#FFF59D",        # reconhecida na leitura (amarelo-claro cinematográfico)
    "regravando": "#F0A12B",  # trecho sendo regravado
    "pulada": "#7D8894",      # trecho do roteiro que não foi lido
}
MANUAL_SCROLL_HOLD = 6.0  # segundos em que a posição manual é respeitada
# Atraso do buffer de captura Qt (~0,25 s): valor ESTIMADO, não medido.
LATENCIA_BUFFER_ESTIMADA = 0.25
FAST_MAX_AHEAD = 12        # máximo de palavras destacadas à frente da posição confirmada
VOICE_TOLERANCE = 0.3      # s de tolerância ao comparar palavras com trechos de voz
TELEPROMPTER_FATOR_ALTURA = 0.83  # altura do painel do teleprompter em relação ao espaço visível (0,92 -> 0,83 em 09/12/2026)
# Redimensionamento manual (alça no canto inferior direito). Valores padrão =
# tamanho atual; o tamanho escolhido é salvo em config_audio.json como fração
# do espaço disponível (vale para qualquer resolução).
TELEPROMPTER_FRACAO_LARGURA = 1.0
TELEPROMPTER_ALTURA_MINIMA = 230   # px (antes da escala) do painel inteiro
TELEPROMPTER_LARGURA_MINIMA = 640  # px (antes da escala)
QWIDGETSIZE_MAX = 16777215
LATENCIA_PALAVRA_COLUNAS = ["hora", "tentativa", "unidade", "palavra", "fonte", "fim_palavra_s",
                            "tempo_gravado_s", "atraso_medido_s", "atraso_buffer_estimado_s"]
LATENCIA_COLUNAS = [
    "hora", "tempo_gravacao_s", "confirmadas", "provisorias", "final", "dispositivo",
    "inferencia_s", "janela_s", "pendente_s", "fila_itens", "fila_s", "backlog_s",
    "atraso_ipc_s", "atraso_confirmacao_s", "atraso_provisorio_s",
    "fonte_destaque", "atraso_visual_medido_s", "atraso_buffer_estimado_s",
    "processamento_interface_s",
]


APP_NAME = "Arquivo Restrito"
REFERENCE_WIDTH = 1672
UI_SCALE = 1.0


def configure_ui_scale():
    global UI_SCALE
    screen = QApplication.primaryScreen()
    if screen is not None:
        width = screen.availableGeometry().width()
        UI_SCALE = max(0.88, min(1.30, width / REFERENCE_WIDTH))
    else:
        UI_SCALE = 1.0


def px(value):
    return max(1, int(round(value * UI_SCALE)))


def scaled_stylesheet(stylesheet):
    return re.sub(
        r"(\d+(?:\.\d+)?)px",
        lambda match: f"{px(float(match.group(1)))}px",
        stylesheet,
    )


def now_text():
    return datetime.now().strftime("%d/%m/%Y %H:%M")


def split_paragraphs(text):
    return [part.strip() for part in re.split(r"\n\s*\n", text or "") if part.strip()]


CATEGORIAS_EPISODIO = ("Histórias de Terror", "Relatos de Terror", "Compilados do Mês")
def titulo_projeto(p):
    return (p.get("title") or p.get("theme") or "Projeto Sem Título") + (f" [VOLUME {p['volume']}]" if p.get('volume') else "") + (f" [EP. {p['episode_number']}]" if p.get('episode_number') else "")

def numeric_meta(value):
    value=str(value or '').strip()
    if not value: return None
    if not value.isdecimal() or not 0<int(value)<=999999: raise ValueError('Informe um número inteiro entre 1 e 999999.')
    return int(value)

class ProjectStore:
    """Armazena episódios/projetos localmente, fora da pasta publicada no GitHub."""

    def __init__(self):
        base = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
        if not base:
            base = str(Path.home() / ".arquivo_restrito")
        self.directory = Path(base)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.file_path = self.directory / "projetos.json"

    def _normalize_section(self, section, index):
        section = dict(section or {})
        section.setdefault("id", str(uuid.uuid4()))
        section.setdefault("title", f"Relato {index}")
        # Migração segura: o texto antigo passa para o campo Resumo, sem perda.
        if not any(section.get(key) for key in ("summary", "terror", "ending", "narrative")):
            section["summary"] = section.get("text", "")
        section.setdefault("summary", "")
        section.setdefault("terror", "")
        section.setdefault("ending", "")
        section.setdefault("protagonist", "")
        section.setdefault("age", "")
        section.setdefault("protagonist_gender", "Feminino")
        section.setdefault("female_names", [])
        section.setdefault("male_names", [])
        section.setdefault("allow_compound", False)
        section.setdefault("harmony_status", "Aguardando verificação de harmonia")
        section.setdefault("versions", [])
        section.setdefault("saved_at", "")
        # Central de IA: história completa (narração) e metadados de geração
        section.setdefault("narrative", "")
        section.setdefault("characters", [])
        section.setdefault("ia_meta", {})
        section.setdefault("ia_geracoes", [])
        section["text"] = section_text(section)
        return section

    def _normalize_project(self, project):
        project = dict(project or {})
        project.setdefault("id", str(uuid.uuid4()))
        project.setdefault("title", project.get("theme", "Projeto sem título"))
        project.setdefault("theme", project.get("title", ""))
        project.setdefault("status", "Em desenvolvimento")
        project.setdefault("created_at", "")
        project.setdefault("updated_at", "")
        project.setdefault("duration", "1h30min")
        project.setdefault("duration_minutes", 90)
        project.setdefault("report_count", len(project.get("sections", [])) or 1)
        project.setdefault("prompt_id", "")
        project.setdefault("prompt_name", "Prompt Mestre")
        project.setdefault("master_prompt", "")
        project.setdefault("recordings", [])
        project.setdefault("opening", "")
        project.setdefault("closing", "")
        project["sections"] = [
            self._normalize_section(section, index)
            for index, section in enumerate(project.get("sections", []), start=1)
        ]
        if not project["sections"]:
            project["sections"] = [self._normalize_section({}, 1)]
        project["report_count"] = len(project["sections"])
        return project

    def all(self):
        if not self.file_path.exists():
            return []
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                return []
            return [self._normalize_project(item) for item in data if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError):
            return []

    def get(self, project_id):
        return next((p for p in self.all() if p.get("id") == project_id), None)

    def save(self, project):
        project = self._normalize_project(project)
        projects = self.all()
        existing_index = next(
            (i for i, item in enumerate(projects) if item.get("id") == project.get("id")),
            None,
        )
        anterior = projects[existing_index] if existing_index is not None else None
        rd.atualizar_datas(project, anterior, now_text())
        if existing_index is None:
            projects.insert(0, project)
        else:
            projects[existing_index] = project
        temp_path = self.file_path.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps(projects, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp_path.replace(self.file_path)
        return project

    def delete(self, project_id):
        projects = [p for p in self.all() if p.get("id") != project_id]
        temp_path = self.file_path.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps(projects, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp_path.replace(self.file_path)

    def new_project(self):
        stamp = now_text()
        return {
            "id": str(uuid.uuid4()),
            "title": "",
            "theme": "",
            "status": "Em criação",
            "created_at": stamp,
            "updated_at": stamp,
            "duration": "1h30min",
            "duration_minutes": 90,
            "report_count": 1,
            "prompt_id": "",
            "prompt_name": "Prompt Mestre",
            "master_prompt": "",
            "sections": [self._normalize_section({}, 1)],
            "recordings": [],
        }


def section_text(section):
    """Texto em ordem para o teleprompter, com compatibilidade ao formato antigo.
    Se o relato tem a HISTÓRIA COMPLETA (narração escrita), ela é o que se lê;
    sem ela, vale o formato anterior (resumo + terror + final)."""
    narrative = ((section or {}).get("narrative") or "").strip()
    if narrative:
        return narrative
    fields = [
        (section or {}).get("summary", ""),
        (section or {}).get("terror", ""),
        (section or {}).get("ending", ""),
    ]
    combined = "\n\n".join(value.strip() for value in fields if value and value.strip())
    return combined or (section or {}).get("text", "")


def duration_minutes(label):
    mapping = {
        "10 minutos": 10, "20 minutos": 20, "30 minutos": 30,
        "35 minutos": 35, "40 minutos": 40, "45 minutos": 45,
        "1 hora": 60, "1h20min": 80, "1h30min": 90,
        "1h40min": 100, "1h45min": 105, "1h50min": 110,
        "2 horas": 120, "2h30min": 150,
    }
    return mapping.get(label, 90)


class Panel(QFrame):
    def __init__(self, title="", parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.panel_layout = QVBoxLayout(self)
        self.panel_layout.setContentsMargins(px(12), px(10), px(12), px(10))
        self.panel_layout.setSpacing(px(8))
        if title:
            heading = QLabel(title)
            heading.setObjectName("PanelTitle")
            heading.setWordWrap(True)
            symbol={'TEMA DO EPISÓDIO':'film','QUANTIDADE DE RELATOS':'list','DURAÇÃO DO EPISÓDIO COMPLETO':'clock','PROMPT MESTRE':'file','Estrutura da Gravação':'file','Acompanhamento do Texto':'mic'}.get(title)
            if symbol: heading_icon(self.panel_layout,heading,symbol,px(18))
            else:self.panel_layout.addWidget(heading)


if IA_DISPONIVEL:
    ia_interface.configurar(px, Panel)  # mesma escala e painéis do restante do programa


class ResizeGrip(QWidget):
    """Alça discreta (três traços diagonais) para redimensionar SOMENTE um
    painel, como o canto de uma janela do Windows. Não redimensiona a janela:
    informa o deslocamento do mouse a quem a criou (callbacks)."""

    def __init__(self, on_start, on_drag, on_end, on_reset, parent=None):
        super().__init__(parent)
        self._callbacks = (on_start, on_drag, on_end, on_reset)
        self._origin = None
        self._hover = False
        self.setObjectName("TeleprompterResizeGrip")
        self.setFixedSize(px(14), px(14))
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.setToolTip("Arraste para ajustar a altura e a largura do teleprompter.\n"
                        "Duplo clique: volta ao tamanho padrão.")

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#C9D3DC" if (self._hover or self._origin is not None) else "#6F7B87"))
        pen.setWidthF(max(1.0, px(1.4)))
        painter.setPen(pen)
        w, h = self.width(), self.height()
        m = px(3)
        for k in (1, 2, 3):
            d = k * (w - m) / 3.4
            painter.drawLine(int(w - m - d), h - m, w - m, int(h - m - d))
        painter.end()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.globalPosition().toPoint()
            self._callbacks[0]()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._origin is not None:
            delta = event.globalPosition().toPoint() - self._origin
            self._callbacks[1](delta.x(), delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._origin is not None and event.button() == Qt.MouseButton.LeftButton:
            self._origin = None
            self._callbacks[2]()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = None
            self._callbacks[3]()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        child_layout = item.layout()
        if widget is not None:
            widget.deleteLater()
        elif child_layout is not None:
            clear_layout(child_layout)


def home_recording_status(project):
    """Somente leitura: consulta o estado persistido de cada roteiro atual."""
    sections=project.get("sections", [])
    records=[r for r in project.get("recordings",[]) if r.get("type")=="audio"]
    latest=max((r.get("transcript_saved_at") or r.get("added_at", "") for r in records),key=rd.data_ord,default="")
    if not sections or not records:
        return False, latest, False
    try:
        candidates=[]
        for rec in records:
            if rec.get("path"):
                f=Path(rec["path"]).parent.parent
                path=Path(continuidade.caminho_arquivo(f))
                if path.is_file() and path not in candidates: candidates.append(path)
        if not candidates: return False,latest,True
        path=max(candidates,key=lambda p:p.stat().st_mtime)
        state=continuidade.carregar(path)
        valid_wavs=set()
        for i,section in enumerate(sections):
            _text,_tokens,units=alinhamento_leitura.preparar_referencia(split_paragraphs(section_text(section)))
            if not units: return False,latest,True
            entry=continuidade.relato(state,section.get("id") or f"indice-{i}",continuidade.hash_roteiro([u["n"] for u in units]),len(units))
            if entry.get("estado")!="concluido" or entry.get("sessao_em_andamento"):
                return False,latest,True
            valid_wavs.update(str(Path(x["wav"])) for x in continuidade.sessoes_validas(entry) if x.get("wav"))
        # Último encerramento das sessões válidas do roteiro atual.
        concluded=max((r.get("transcript_saved_at", "") for r in records if r.get("path") and str(Path(r["path"])) in valid_wavs),key=rd.data_ord,default="")
        return True,concluded,True
    except Exception:
        return False,latest,bool(records)


class ProjectCard(QFrame):
    def __init__(self, project, on_open, compact=False, parent=None, on_delete=None, on_move=None):
        super().__init__(parent)
        self.project_id=project.get("id", ""); self.on_move=on_move; self._drag_origin=None
        self.setAcceptDrops(bool(on_move))
        self.setObjectName("ProjectCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        layout=QVBoxLayout(self); layout.setContentsMargins(px(13),px(12),px(13),px(12)); layout.setSpacing(px(8))
        sections=project.get("sections",[]); progress=rd.progresso(project)
        recorded, recording_date, partial=home_recording_status(project)
        heading=QHBoxLayout(); heading.setSpacing(px(5))
        heading.addWidget(label_icon("folder",size=px(18)))
        title=QLabel(titulo_projeto(project)); title.setObjectName("ProjectTitle"); title.setWordWrap(True); heading.addWidget(title,2)
        meta=QVBoxLayout(); meta.setSpacing(px(2))
        meta.addWidget(metric("calendar",rd.data_legivel(project.get("created_at"))))
        detail=QHBoxLayout(); detail.setSpacing(px(5)); detail.addWidget(metric("list",f"{len(sections)} Relato" + ("s" if len(sections)!=1 else ""))); detail.addWidget(metric("clock",str(project.get("duration") or "—").title())); meta.addLayout(detail)
        heading.addLayout(meta,2)
        if on_delete:
            trash=QPushButton(); trash.icon_only("trash"); trash.setIcon(ui_icon("trash","#F17676")); trash.setFixedSize(px(30),px(30)); trash.setToolTip("Excluir Projeto"); trash.clicked.connect(lambda checked=False: on_delete(self.project_id)); heading.addWidget(trash,0,Qt.AlignmentFlag.AlignTop)
        layout.addLayout(heading)
        if project.get('category'): layout.addWidget(metric('folder',project['category']))
        states=QHBoxLayout(); states.setSpacing(px(8))
        def status_cell(text,ok,when,caption,symbol):
            group=QWidget(); group.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred); col=QVBoxLayout(group); col.setContentsMargins(0,0,0,0); col.setSpacing(px(3))
            status=QLabel(text); status.setWordWrap(True); status.setAlignment(Qt.AlignmentFlag.AlignCenter); status.setFixedHeight(px(34)); status.setStyleSheet("QLabel{background:"+("#153C29;color:#62DF91" if ok else "#382B1E;color:#FFCA8D")+";border-radius:6px;font-weight:bold;font-size:11px;}")
            col.addWidget(status); lab=QLabel(caption); lab.setAlignment(Qt.AlignmentFlag.AlignCenter); lab.setObjectName("Muted"); col.addWidget(lab)
            date=QLabel(rd.data_legivel(when) if when else "—"); date.setAlignment(Qt.AlignmentFlag.AlignCenter); date.setWordWrap(True); date.setObjectName("Muted"); date.setMinimumHeight(px(28)); col.addWidget(date)
            states.addWidget(group,1)
        status_cell("Finalizado" if progress==100 else "Em Desenvolvimento",progress==100,project.get("creation_finalized_at") if progress==100 else project.get("last_edited_at") or project.get("updated_at"),"Criação Finalizada" if progress==100 else "Última Edição","check")
        divider=QFrame(); divider.setFixedWidth(1); divider.setStyleSheet("background:#34434F;border:none;"); states.addWidget(divider)
        status_cell("Gravado" if recorded else "Não Gravado",recorded,recording_date,"Gravação Finalizada" if recorded else "Última Sessão" if partial else "Aguardando Gravação","mic")
        layout.addLayout(states)
        layout.addWidget(metric("file","CONTEÚDO DOS RELATOS"))
        topics=" | ".join(f"{i:02d}. {rd.assunto_compacto(x)}" for i,x in enumerate(sections,1)) or "PLANEJAMENTO AINDA NÃO INICIADO"
        summary=QLabel(topics); summary.setWordWrap(True); summary.setObjectName("ProjectSummary"); summary.setToolTip(topics)
        summary.setMinimumHeight(px(36)); summary.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Preferred); summary.setAlignment(Qt.AlignmentFlag.AlignTop); layout.addWidget(summary)
        open_button=QPushButton("Abrir Projeto"); open_button.setObjectName("SmallRedButton"); open_button.clicked.connect(lambda: on_open(project.get("id"))); layout.addWidget(open_button)
        progress_row=QHBoxLayout(); value=QLabel(f"{progress}%"); value.setStyleSheet("font-weight:bold;color:"+("#22C55E" if progress==100 else "#60B9FF")); progress_row.addWidget(value)
        bar=QProgressBar(); bar.setObjectName("ProjectProgress"); bar.setProperty("done",progress==100); bar.setRange(0,100); bar.setValue(progress); bar.setTextVisible(False); progress_row.addWidget(bar,1); layout.addLayout(progress_row)
        for child in self.findChildren(QLabel): child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)

    def mousePressEvent(self,event):
        if self.on_move and event.button()==Qt.MouseButton.LeftButton:
            self._drag_origin=event.position().toPoint(); self.setCursor(Qt.CursorShape.SizeAllCursor); event.accept(); return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        self._drag_origin=None; self.unsetCursor(); super().mouseReleaseEvent(event)
    def mouseMoveEvent(self,event):
        if self._drag_origin is None or not event.buttons()&Qt.MouseButton.LeftButton:
            return super().mouseMoveEvent(event)
        if (event.position().toPoint()-self._drag_origin).manhattanLength()<QApplication.startDragDistance(): return
        origin=self._drag_origin; self._drag_origin=None; drag=QDrag(self); mime=QMimeData(); mime.setData('application/x-fabrica-projeto',self.project_id.encode()); drag.setMimeData(mime)
        drag.setPixmap(self.grab()); drag.setHotSpot(origin)
        cursor=ui_icon("move",size=24).pixmap(QSize(24,24))
        if not cursor.isNull(): drag.setDragCursor(cursor,Qt.DropAction.MoveAction)
        home=self.parentWidget().parentWidget()
        if hasattr(home,'begin_preview_move'): home.begin_preview_move(self.project_id)
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        effect=QGraphicsOpacityEffect(self);effect.setOpacity(0.20);self.setGraphicsEffect(effect)
        try: result=drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.unsetCursor(); self.setGraphicsEffect(None)
            if hasattr(home,'end_preview_move'): home.end_preview_move()
    def dragEnterEvent(self,event):
        if self.on_move and event.mimeData().hasFormat('application/x-fabrica-projeto') and isinstance(event.source(),ProjectCard): event.acceptProposedAction()
    def dragMoveEvent(self,event):
        if self.on_move and event.mimeData().hasFormat('application/x-fabrica-projeto'):
            event.acceptProposedAction()
            home=self.parentWidget().parentWidget()
            if hasattr(home,'preview_move'): home.preview_move(bytes(event.mimeData().data('application/x-fabrica-projeto')).decode(),self.project_id)
    def dropEvent(self,event):
        if self.on_move and isinstance(event.source(),ProjectCard) and event.mimeData().hasFormat('application/x-fabrica-projeto'):
            src=bytes(event.mimeData().data('application/x-fabrica-projeto')).decode(); dst=self.project_id
            after=event.position().x()>self.width()/2
            event.setDropAction(Qt.DropAction.MoveAction);event.accept()
            home=self.parentWidget().parentWidget()
            if hasattr(home,'commit_preview_move'): home.commit_preview_move(src,dst)
            else: QTimer.singleShot(0,lambda:self.on_move(src,dst,after))

class ProjectHomePage(QWidget):
    def __init__(self, store, on_open_project, on_new_project):
        super().__init__()
        self.store = store
        self.on_open_project = on_open_project
        self.on_new_project = on_new_project
        self.view_mode = "grid"
        self._order_path=self.store.directory/"ordem_projetos.json"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(24), px(20), px(24), px(20))
        outer.setSpacing(px(14))

        header = QHBoxLayout()
        heading_box = QVBoxLayout()
        title = QLabel("Meus Projetos")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Cada projeto representa um vídeo do seu canal.")
        subtitle.setObjectName("Muted")
        heading_icon(heading_box,title,"folder",px(24))
        heading_box.addWidget(subtitle)
        header.addLayout(heading_box)

        self.new_button = QPushButton("＋  Criar Novo Episódio")
        self.new_button.setObjectName("PrimaryButton")
        self.new_button.clicked.connect(self.on_new_project)
        header.addStretch()
        outer.addLayout(header)

        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setObjectName("SearchInput")
        self.search.setPlaceholderText("Buscar roteiro ou projeto...")
        self.search.textChanged.connect(self.refresh)
        self.search.setMaximumWidth(px(390))
        self.search.addAction(ui_icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        tools.addWidget(self.search,1)
        self.search.setFixedHeight(px(44)); self.new_button.setFixedHeight(px(44)); tools.addWidget(self.new_button)
        self.category_filter=QComboBox(); self.category_filter.setObjectName("HomeCategoryFilter")
        self.category_filter.addItems(["Todos",*CATEGORIAS_EPISODIO]); self.category_filter.setToolTip("Filtrar projetos por categoria")
        self.category_filter.setMinimumContentsLength(17); self.category_filter.setFixedHeight(px(44))
        category_label=QLabel("Categorias:"); category_label.setObjectName("Muted"); tools.addWidget(category_label); tools.addWidget(self.category_filter)
        self.category_filter.currentTextChanged.connect(self.refresh)
        tools.addStretch()
        outer.addLayout(tools)
        self.content=QWidget(); self.content_layout=QGridLayout(self.content)
        self.content_layout.setContentsMargins(0,px(4),0,px(4)); self.content_layout.setSpacing(px(14))
        self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        outer.addWidget(self.content,0); outer.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._last_columns=0
        self.refresh()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'content_layout') and not getattr(self,"_drag_src",None) and self._last_columns!=self.columns():
            self.refresh()

    def columns(self):
        width=max(1,self.width()-px(48))
        return 3 if width>=px(1500) else 2 if width>=px(830) else 1

    def set_view(self,mode):
        self.view_mode="grid"
        self.refresh()

    def refresh(self):
        clear_layout(self.content_layout)
        query = self.search.text().strip().lower()
        projects = self.ordered_projects()
        if self.category_filter.currentText() != 'Todos': projects=[p for p in projects if p.get('category')==self.category_filter.currentText()]
        if query:
            projects = [p for p in projects if query in titulo_projeto(p).lower()]

        if not projects:
            empty = QFrame()
            empty.setObjectName("EmptyState")
            empty_layout = QVBoxLayout(empty)
            empty_layout.setContentsMargins(px(24), px(34), px(24), px(34))
            empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_icon = label_icon("folder",size=px(36))
            empty_icon.setObjectName("EmptyIcon")
            empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            message = QLabel(
                "Nenhum projeto encontrado.\nCrie um roteiro e ele ficará salvo aqui para você continuar outro dia."
            )
            message.setObjectName("EmptyText")
            message.setAlignment(Qt.AlignmentFlag.AlignCenter)
            message.setWordWrap(True)
            create = QPushButton("＋  Criar primeiro episódio")
            create.setObjectName("PrimaryButton")
            create.clicked.connect(self.on_new_project)
            empty_layout.addWidget(empty_icon)
            empty_layout.addWidget(message)
            empty_layout.addWidget(create, 0, Qt.AlignmentFlag.AlignCenter)
            self._last_columns=self.columns()
            self.content_layout.addWidget(empty, 0, 0, 1, self._last_columns)
            self.content.updateGeometry(); self.updateGeometry()
            win=self.window()
            if hasattr(win,"pages"): win.pages.refresh_size()
            return

        if self.view_mode == "grid":
            width = max(1, self.width())
            columns = self.columns()
            self._last_columns=columns
            for col in range(3): self.content_layout.setColumnStretch(col,0)
            for index, project in enumerate(projects):
                card = ProjectCard(project, self.on_open_project, compact=False,on_delete=self.delete_project,on_move=self.move_project)
                self.content_layout.addWidget(card, index // columns, index % columns)
            for col in range(columns):
                self.content_layout.setColumnStretch(col, 1)
        else:
            for index, project in enumerate(projects):
                card = ProjectCard(project, self.on_open_project, compact=True,on_delete=self.delete_project,on_move=self.move_project)
                self.content_layout.addWidget(card, index, 0)
            self.content_layout.setColumnStretch(0, 1)
        self.content_layout.setRowStretch(self.content_layout.rowCount(), 0)
        self.content.updateGeometry(); self.updateGeometry()
        win=self.window()
        if hasattr(win,'pages'): win.pages.refresh_size()
    def begin_preview_move(self,src):
        self._drag_cards=[self.content_layout.itemAt(i).widget() for i in range(self.content_layout.count()) if isinstance(self.content_layout.itemAt(i).widget(),ProjectCard)]
        self._preview_ids=[c.project_id for c in self._drag_cards]; self._drag_src=src; self._last_hover=None
    def preview_move(self,src,dst):
        if src==dst or getattr(self,'_drag_src',None)!=src or getattr(self,'_last_hover',None)==dst: return
        ids=self._preview_ids
        if src not in ids or dst not in ids: return
        self._last_hover=dst
        self._preview_ids=pr2.reorder(ids,src,dst,ids.index(src)<ids.index(dst))
        from PySide6.QtCore import QPropertyAnimation
        for anim in getattr(self,'_move_animations',[]):anim.stop();anim.deleteLater()
        before={c.project_id:c.pos() for c in self._drag_cards}
        byid={c.project_id:c for c in self._drag_cards}; cols=self.columns()
        for c in self._drag_cards:self.content_layout.removeWidget(c)
        for i,pid in enumerate(self._preview_ids): self.content_layout.addWidget(byid[pid],i//cols,i%cols)
        self.content_layout.activate(); self._move_animations=[]
        for c in self._drag_cards:
            end=c.pos()
            if c.project_id!=src and end!=before[c.project_id]:
                anim=QPropertyAnimation(c,b'pos',c);anim.setDuration(100);anim.setStartValue(before[c.project_id]);anim.setEndValue(end);anim.start();self._move_animations.append(anim)
    def commit_preview_move(self,src,dst):
        self.preview_move(src,dst)
        visible=getattr(self,'_preview_ids',[]); ids=[p.get('id') for p in self.ordered_projects()]
        it=iter(visible); merged=[next(it) if x in visible else x for x in ids]
        try: pr2.atomic_json(self._order_path,merged)
        except OSError as e: QMessageBox.warning(self,'Ordem dos Projetos',str(e))
    def end_preview_move(self):
        self._drag_src=None
        for anim in getattr(self,'_move_animations',[]):anim.stop();anim.deleteLater()
        self._move_animations=[]
        QTimer.singleShot(20,self.refresh)
    def ordered_projects(self):
        ps=self.store.all()
        try: order=pr2.read_json(self._order_path)
        except (OSError,ValueError): order=[]
        if not isinstance(order,list): order=[]
        order=[x for x in order if isinstance(x,str)]
        rank={x:i for i,x in enumerate(order)}
        return sorted(ps,key=lambda p:rank.get(p.get('id'),-1))
    def move_project(self,src,dst,after):
        ids=[p.get('id') for p in self.ordered_projects()]
        if src not in ids or dst not in ids or src==dst: return
        try: pr2.atomic_json(self._order_path,pr2.reorder(ids,src,dst,ids.index(src)<ids.index(dst)))
        except OSError as e: QMessageBox.warning(self,'Ordem dos Projetos',str(e)); return
        self.refresh()
    def delete_project(self,pid):
        win=self.window()
        if hasattr(win,'delete_project_confirmed'): win.delete_project_confirmed(pid)


class PromptStore:
    """Biblioteca local de prompts. O Prompt Mestre é preenchido pelo usuário."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.file_path = self.directory / "prompts.json"

    def all(self):
        if not self.file_path.exists():
            return [{
                "id": "prompt-mestre-padrao",
                "name": "Prompt Mestre",
                "content": "",
                "is_default": True,
                "updated_at": "Ainda não configurado",
            }]
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return [{
            "id": "prompt-mestre-padrao",
            "name": "Prompt Mestre",
            "content": "",
            "is_default": True,
            "updated_at": "Ainda não configurado",
        }]

    def get(self, prompt_id):
        return next((p for p in self.all() if p.get("id") == prompt_id), None)

    def default(self):
        prompts = self.all()
        return next((p for p in prompts if p.get("is_default")), prompts[0])

    def save(self, prompt):
        prompts = self.all()
        prompt = dict(prompt)
        prompt["updated_at"] = now_text()
        if prompt.get("is_default"):
            for item in prompts:
                item["is_default"] = False
        index = next((i for i, item in enumerate(prompts) if item.get("id") == prompt.get("id")), None)
        if index is None:
            prompts.insert(0, prompt)
        else:
            prompts[index] = prompt
        self._write(prompts)
        return prompt

    def delete(self, prompt_id):
        prompts = [p for p in self.all() if p.get("id") != prompt_id]
        if not prompts:
            prompts = [{
                "id": "prompt-mestre-padrao", "name": "Prompt Mestre",
                "content": "", "is_default": True, "updated_at": "Ainda não configurado",
            }]
        elif not any(p.get("is_default") for p in prompts):
            prompts[0]["is_default"] = True
        self._write(prompts)

    def _write(self, prompts):
        temp = self.file_path.with_suffix(".tmp")
        temp.write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.file_path)


class PromptSelectDialog(QDialog):
    def __init__(self, prompt_store, selected_id="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Carregar Prompt")
        self.setMinimumSize(px(540), px(430))
        self.prompts = prompt_store.all()
        layout = QVBoxLayout(self)
        title = QLabel("Selecione o prompt que orientará a criação deste episódio.")
        title.setObjectName("Muted")
        title.setWordWrap(True)
        layout.addWidget(title)
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("ProjectPicker")
        for prompt in self.prompts:
            state = " • PRINCIPAL" if prompt.get("is_default") else ""
            content_state = "configurado" if prompt.get("content", "").strip() else "sem conteúdo cadastrado"
            item = QListWidgetItem(f"{prompt.get('name', 'Prompt')} — {content_state}{state}")
            item.setData(Qt.ItemDataRole.UserRole, prompt.get("id"))
            self.list_widget.addItem(item)
            if prompt.get("id") == selected_id:
                self.list_widget.setCurrentItem(item)
        if self.list_widget.currentRow() < 0 and self.list_widget.count():
            self.list_widget.setCurrentRow(0)
        layout.addWidget(self.list_widget, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancelar")
        cancel.setObjectName("SecondaryButton")
        cancel.clicked.connect(self.reject)
        choose = QPushButton("Carregar selecionado")
        choose.setObjectName("PrimaryButton")
        choose.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(choose)
        layout.addLayout(buttons)

    def selected_id(self):
        item = self.list_widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None


class PromptPreviewDialog(QDialog):
    def __init__(self, title, prompt_text, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(px(780), px(620))
        layout = QVBoxLayout(self)
        note = QLabel(
            "Este é o prompt preparado com as informações do episódio. "
            "A geração automática por IA ainda não está conectada nesta versão."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.text = QTextEdit()
        self.text.setObjectName("EditorText")
        self.text.setPlainText(prompt_text)
        layout.addWidget(self.text, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        close = QPushButton("Fechar")
        close.setObjectName("SecondaryButton")
        close.clicked.connect(self.reject)
        copy = QPushButton("Copiar prompt")
        copy.setObjectName("PrimaryButton")
        copy.clicked.connect(self.copy_prompt)
        buttons.addWidget(close)
        buttons.addWidget(copy)
        layout.addLayout(buttons)

    def copy_prompt(self):
        QApplication.clipboard().setText(self.text.toPlainText())
        QMessageBox.information(self, "Prompt copiado", "O prompt foi copiado para a área de transferência.")


class PromptLibraryPage(QWidget):
    def __init__(self, prompt_store):
        super().__init__()
        self.prompt_store = prompt_store
        self.current_prompt = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(24), px(20), px(24), px(20))
        outer.setSpacing(px(12))
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Prompts")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Gerencie o Prompt Mestre e outros modelos usados na criação dos episódios.")
        subtitle.setObjectName("Muted")
        heading_icon(title_box,title,"file",px(22))
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        new_button = QPushButton("＋  Novo Prompt")
        new_button.setObjectName("PrimaryButton")
        new_button.clicked.connect(self.new_prompt)
        header.addWidget(new_button)
        outer.addLayout(header)

        body = QHBoxLayout()
        left = Panel("BIBLIOTECA DE PROMPTS")
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("ProjectPicker")
        self.list_widget.currentRowChanged.connect(self.load_selected)
        left.panel_layout.addWidget(self.list_widget, 1)
        body.addWidget(left, 2)

        right = Panel("EDITOR DO PROMPT")
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("EditorInput")
        self.name_edit.setPlaceholderText("Nome do prompt")
        right.panel_layout.addWidget(QLabel("NOME"))
        right.panel_layout.addWidget(self.name_edit)
        right.panel_layout.addWidget(QLabel("CONTEÚDO / INSTRUÇÕES"))
        self.content_edit = QTextEdit()
        self.content_edit.setObjectName("EditorText")
        self.content_edit.setPlaceholderText("Cole aqui o conteúdo integral do seu Prompt Mestre...")
        right.panel_layout.addWidget(self.content_edit, 1)
        self.default_check = QCheckBox("Definir como Prompt Mestre principal")
        self.default_check.setObjectName("PromptCheck")
        right.panel_layout.addWidget(self.default_check)
        actions = QHBoxLayout()
        self.status = QLabel("As alterações serão salvas localmente.")
        self.status.setObjectName("Muted")
        actions.addWidget(self.status, 1)
        delete = QPushButton("Excluir")
        delete.setObjectName("DangerButton")
        delete.clicked.connect(self.delete_prompt)
        save = QPushButton("Salvar Prompt")
        save.setObjectName("PrimaryButton")
        save.clicked.connect(self.save_prompt)
        actions.addWidget(delete)
        actions.addWidget(save)
        right.panel_layout.addLayout(actions)
        body.addWidget(right, 5)
        outer.addLayout(body, 1)
        self.refresh()

    def refresh(self, select_id=None):
        prompts = self.prompt_store.all()
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        target = 0
        for index, prompt in enumerate(prompts):
            marker = " ★" if prompt.get("is_default") else ""
            configured = "Configurado" if prompt.get("content", "").strip() else "Pendente"
            item = QListWidgetItem(f"{prompt.get('name', 'Prompt')}  |  {configured}{marker}")
            item.setData(Qt.ItemDataRole.UserRole, prompt.get("id"))
            self.list_widget.addItem(item)
            if prompt.get("id") == select_id:
                target = index
        self.list_widget.setCurrentRow(target)
        self.list_widget.blockSignals(False)
        self.load_selected(target)

    def load_selected(self, row):
        prompts = self.prompt_store.all()
        if not (0 <= row < len(prompts)):
            self.current_prompt = None
            self.name_edit.clear()
            self.content_edit.clear()
            self.default_check.setChecked(False)
            return
        self.current_prompt = prompts[row]
        self.name_edit.setText(self.current_prompt.get("name", ""))
        self.content_edit.setPlainText(self.current_prompt.get("content", ""))
        self.default_check.setChecked(bool(self.current_prompt.get("is_default")))
        if not self.current_prompt.get("content", "").strip():
            self.status.setText("Prompt sem conteúdo: cole as instruções aprovadas para ativá-lo.")
        else:
            self.status.setText(f"Atualizado: {self.current_prompt.get('updated_at', '—')}")

    def new_prompt(self):
        self.current_prompt = {"id": str(uuid.uuid4()), "name": "Novo Prompt", "content": "", "is_default": False}
        self.name_edit.setText("Novo Prompt")
        self.content_edit.clear()
        self.default_check.setChecked(False)
        self.list_widget.clearSelection()
        self.status.setText("Novo prompt ainda não salvo.")

    def save_prompt(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Nome obrigatório", "Informe um nome para o prompt.")
            return
        prompt = dict(self.current_prompt or {"id": str(uuid.uuid4())})
        prompt.update({
            "name": name,
            "content": self.content_edit.toPlainText().strip(),
            "is_default": self.default_check.isChecked(),
        })
        saved = self.prompt_store.save(prompt)
        self.status.setText(f"Prompt salvo em {saved.get('updated_at')}.")
        self.refresh(saved.get("id"))

    def delete_prompt(self):
        if not self.current_prompt:
            return
        answer = QMessageBox.question(
            self, "Excluir prompt", "Deseja realmente excluir este prompt?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.prompt_store.delete(self.current_prompt.get("id"))
            self.refresh()


FEMALE_NAMES = ["Cláudia", "Renata", "Patrícia", "Helena", "Mariana", "Isabela", "Camila", "Beatriz", "Júlia", "Teresa", "Marta", "Luciana", "Aline", "Sônia", "Elisa"]
MALE_NAMES = ["Marcelo", "Paulo", "Roberto", "André", "Ricardo", "Eduardo", "Fábio", "Henrique", "Samuel", "Antônio", "Gustavo", "Rafael", "Vinícius", "Daniel", "Otávio"]


def make_random_name(gender, compound=False, exclude=None):
    pool = FEMALE_NAMES if gender == "Feminino" else MALE_NAMES
    available = [name for name in pool if name not in (exclude or [])] or pool
    name = random.choice(available)
    if compound and random.random() < 0.28:
        second_pool = [n for n in pool if n != name]
        name += " " + random.choice(second_pool)
    return name


class CharacterNameRow(QFrame):
    def __init__(self, name, on_refresh, on_remove, protagonist=False, parent=None):
        super().__init__(parent)
        self.setObjectName("ProtagonistNameRow" if protagonist else "CharacterNameRow")
        self.on_refresh = on_refresh
        self.on_remove = on_remove
        self.original_name = name
        self.name_edit = QLineEdit(name)
        self.name_edit.setObjectName("CharacterNameInput")
        self.name_edit.setReadOnly(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(6), px(3), px(5), px(3))
        layout.setSpacing(px(4))
        layout.addWidget(self.name_edit, 1)
        refresh = QPushButton("↻")
        refresh.setObjectName("MiniActionButton")
        refresh.setToolTip("Sortear outro nome")
        refresh.clicked.connect(self.on_refresh)
        edit = QPushButton("✎")
        edit.setObjectName("MiniActionButton")
        edit.setToolTip("Editar nome")
        edit.clicked.connect(self.toggle_edit)
        remove = QPushButton("×")
        remove.setObjectName("MiniActionButton")
        remove.setToolTip("Remover personagem")
        remove.clicked.connect(self.on_remove)
        layout.addWidget(refresh)
        layout.addWidget(edit)
        layout.addWidget(remove)

    def toggle_edit(self):
        self.name_edit.setReadOnly(not self.name_edit.isReadOnly())
        if not self.name_edit.isReadOnly():
            self.name_edit.setFocus()
            self.name_edit.selectAll()
        else:
            self.name_edit.setText(self.name_edit.text().strip())

    def value(self):
        return self.name_edit.text().strip()


class ReportEditor(QFrame):
    def __init__(self, section, index, theme, master_prompt, on_save, on_prompt, on_changed, parent=None, ai=None):
        super().__init__(parent)
        self.setObjectName("ReportCard")
        self.ai = ai  # controlador da Central de IA (None = comportamento anterior)
        self.section = dict(section or {})
        self.index = index
        self.theme = theme
        self.master_prompt = master_prompt
        self.on_save = on_save
        self.on_prompt = on_prompt
        self.on_changed = on_changed
        self.female_rows = []
        self.male_rows = []
        self.last_changed_field = "summary"
        self._loading = True
        self.voice_controls={}; self.alter_buttons={}; self._voz=None
        self._validated_voice=None; self._dirty_fields=set(self.section.get("pending_fields",[]))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(14), px(12), px(14), px(12))
        outer.setSpacing(px(8))

        header = QHBoxLayout()
        number = QLabel(f"RELATO {index:02d}"); self.number_label=number
        number.setObjectName("ReportNumber")
        header.addWidget(number)
        header.addStretch()
        recreate = QPushButton("↻  RECRIAR RELATO")
        recreate.setObjectName("SmallRedButton")
        recreate.setToolTip("Preparar a recriação completa somente deste relato, mantendo tema e Prompt Mestre")
        recreate.clicked.connect(self.prepare_recreate)
        header.addWidget(recreate)
        trash=QPushButton();trash.icon_only('trash');trash.setObjectName('MiniActionButton');trash.setToolTip('Excluir Relato');trash.clicked.connect(lambda: self.ai.pagina.delete_single_report(self) if self.ai else None);header.addWidget(trash)
        self.recreate_button = recreate
        outer.addLayout(header)

        title_row = QHBoxLayout()
        self.title_edit = QLineEdit(self.section.get("title", f"Relato {index}"))
        self.title_edit.setObjectName("ReportTitleInput")
        self.title_edit.setPlaceholderText("Título do relato")
        self.title_edit.textChanged.connect(lambda: self.changed("title"))
        title_row.addWidget(self.title_edit, 1)
        title_refresh = QPushButton("↻")
        title_refresh.setObjectName("MiniActionButton")
        title_refresh.setToolTip("Preparar sugestão de novo título")
        title_refresh.clicked.connect(self.prepare_title_prompt)
        title_row.addWidget(title_refresh)
        self.title_button = title_refresh
        outer.addLayout(title_row)

        columns=QHBoxLayout(); columns.setSpacing(px(9))
        cols=[QVBoxLayout() for _ in range(3)]
        for col in cols: columns.addLayout(col,1)
        self.summary_edit = self.add_text_field(cols[0], "RESUMO DO RELATO", "summary", self.section.get("summary", self.section.get("text", "")), 210)
        self.terror_edit = self.add_text_field(cols[1], "PARTES DE TERROR", "terror", self.section.get("terror", ""), 210)
        self.ending_edit = self.add_text_field(cols[2], "FINAL DO RELATO", "ending", self.section.get("ending", ""), 210)
        outer.addLayout(columns)
        protagonist_row = QHBoxLayout()
        protagonist_label = QLabel("PROTAGONISTA:")
        protagonist_label.setObjectName("ProtagonistCaption")
        protagonist_row.addWidget(protagonist_label)
        self.protagonist_edit = QLineEdit(self.section.get("protagonist", ""))
        self.protagonist_edit.setObjectName("InlineProtagonistInput")
        self.protagonist_edit.setPlaceholderText("Nome")
        self.protagonist_edit.textChanged.connect(lambda: self.changed("protagonist"))
        self.protagonist_edit.setMaximumWidth(px(235))
        protagonist_row.addWidget(self.protagonist_edit)
        age_label = QLabel("IDADE")
        age_label.setObjectName("Muted")
        protagonist_row.addWidget(age_label)
        self.age_edit = QLineEdit(str(self.section.get("age", "")))
        self.age_edit.setObjectName("InlineAgeInput")
        self.age_edit.setMaximumWidth(px(65))
        self.age_edit.setPlaceholderText("29")
        self.age_edit.textChanged.connect(lambda: self.changed("age"))
        protagonist_row.addWidget(self.age_edit)
        self.protagonist_gender = QComboBox()
        self.protagonist_gender.addItems(["Feminino", "Masculino"])
        self.protagonist_gender.setCurrentText(self.section.get("protagonist_gender", "Feminino"))
        self.protagonist_gender.setObjectName("CompactCombo")
        self.protagonist_gender.currentTextChanged.connect(lambda: self.changed("protagonist_gender"))
        self.protagonist_gender.setMaximumWidth(px(145))
        protagonist_row.addWidget(self.protagonist_gender)
        protagonist_row.addStretch()
        # Mantém os dados internos sem controles visíveis.
        hidden=QWidget(self);hidden.setLayout(protagonist_row);hidden.hide()
        self.update_protagonist_header()

        # HISTÓRIA COMPLETA (narração): é o texto lido no teleprompter quando existe
        story_header = QHBoxLayout()
        story_label = QLabel("HISTÓRIA COMPLETA — NARRAÇÃO (texto do teleprompter)")
        story_label.setObjectName("FieldLabel")
        story_header.addWidget(story_label)
        story_header.addStretch()
        self.story_button = QPushButton("✦  ESCREVER HISTÓRIA COMPLETA")
        self.story_button.setObjectName("SmallRedButton")
        self.story_button.setToolTip("A IA selecionada escreve a narrativa completa deste relato, em blocos, a partir da "
                                     "ficha (três blocos, nomes e duração), seguindo o Prompt Mestre")
        self.story_button.clicked.connect(self.prepare_story)
        self.story_change_badge=QFrame(); self.story_change_badge.setObjectName('StoryChangeBadge'); badge_layout=QVBoxLayout(self.story_change_badge); badge_layout.setContentsMargins(4,2,4,2);badge_layout.setSpacing(2)
        self.story_change_label=QLabel();self.story_change_label.setAlignment(Qt.AlignmentFlag.AlignCenter);badge_layout.addWidget(self.story_change_label)
        badge_date_row=QHBoxLayout();badge_date_row.addStretch();self.story_change_icon=label_icon('calendar',size=px(14));badge_date_row.addWidget(self.story_change_icon);self.story_change_date=QLabel();badge_date_row.addWidget(self.story_change_date);badge_date_row.addStretch();badge_layout.addLayout(badge_date_row)
        pair=QHBoxLayout();pair.addWidget(self.story_change_badge,1);pair.addWidget(self.story_button,1)
        self.story_change_badge.setFixedHeight(px(58));self.story_button.setFixedHeight(px(58));self.story_change_badge.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed);self.story_button.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        outer.addLayout(story_header)
        outer.addLayout(pair)
        self.narrative_edit = QTextEdit()
        self.narrative_edit.setObjectName("ReportTextEdit")
        self.narrative_edit.setMinimumHeight(px(230))
        self.narrative_edit.setPlaceholderText("A história completa aparece aqui. Sem ela, o teleprompter lê "
                                               "Resumo + Partes de terror + Final, como antes.")
        self.narrative_edit.setPlainText(self.section.get("narrative", "") or "")
        self.narrative_edit.textChanged.connect(lambda: self.changed("narrative"))
        outer.addWidget(self.narrative_edit)
        self.story_status = QLabel("")
        self.story_status.setObjectName("Muted")
        self.story_status.setWordWrap(True)
        outer.addWidget(self.story_status)
        self._refresh_story_status()

        harmony_row = QHBoxLayout()
        harmony = QPushButton("✓  CRIAR HARMONIA")
        harmony.setObjectName("HarmonyButton")
        harmony.clicked.connect(self.prepare_harmony_prompt)
        self.harmony_button = harmony
        self.harmony_status = QLabel(self.section.get("harmony_status", "Aguardando verificação de harmonia"))
        self.harmony_status.setObjectName("HarmonyWaiting")
        self.harmony_status.setWordWrap(True)
        harmony_row.addWidget(harmony)
        self.harmony_reload=QPushButton("↻"); self.harmony_reload.setObjectName("MiniActionButton"); self.harmony_reload.setToolTip("Verificar Harmonia Novamente"); self.harmony_reload.clicked.connect(self.prepare_harmony_prompt); harmony_row.addWidget(self.harmony_reload)
        harmony_row.addWidget(self.harmony_status, 1)
        outer.addLayout(harmony_row)

        characters_header = QHBoxLayout()
        characters_title = QLabel("PERSONAGENS DO RELATO")
        characters_title.setObjectName("SectionHeading")
        characters_header.addWidget(characters_title, 1)
        self.compound_check = QCheckBox("Permitir nomes compostos aleatórios")
        self.compound_check.setObjectName("PromptCheck")
        self.compound_check.setChecked(bool(self.section.get("allow_compound", False)))
        self.compound_check.stateChanged.connect(lambda: self.changed("characters"))
        characters_header.addWidget(self.compound_check)
        outer.addLayout(characters_header)

        character_columns = QHBoxLayout()
        female_panel = Panel("FEMININOS")
        male_panel = Panel("MASCULINOS")
        self.female_layout = QVBoxLayout()
        self.female_layout.setSpacing(px(4))
        self.male_layout = QVBoxLayout()
        self.male_layout.setSpacing(px(4))
        female_panel.panel_layout.addLayout(self.female_layout)
        male_panel.panel_layout.addLayout(self.male_layout)
        female_add = QPushButton("＋ Feminino")
        female_add.setObjectName("SecondaryButton")
        female_add.clicked.connect(lambda: self.add_character("Feminino"))
        male_add = QPushButton("＋ Masculino")
        male_add.setObjectName("SecondaryButton")
        male_add.clicked.connect(lambda: self.add_character("Masculino"))
        female_panel.panel_layout.addWidget(female_add)
        male_panel.panel_layout.addWidget(male_add)
        character_columns.addWidget(female_panel, 1)
        character_columns.addWidget(male_panel, 1)
        outer.addLayout(character_columns)

        footer = QHBoxLayout()
        footer.addStretch()
        recreate_names = QPushButton("↻  Recriar Nomes")
        recreate_names.setObjectName("SecondaryButton")
        recreate_names.clicked.connect(self.recreate_names)
        self.names_button = recreate_names
        self.approve_names_button=QPushButton("APROVAR NOMES")
        self.approve_names_button.setObjectName("ApproveNamesButton")
        self.approve_names_button.clicked.connect(self.approve_names)
        save = QPushButton("✓  Salvar Relato")
        save.setObjectName("SaveReportButton")
        save.clicked.connect(self.save_report)
        footer.addWidget(recreate_names)
        footer.addWidget(self.approve_names_button)
        footer.addWidget(save)
        outer.addLayout(footer)

        self._load_character_rows()
        self._loading = False
        self._approved_roster=self.section.get("approved_roster") or self.roster(); self.section["approved_roster"]=self._approved_roster
        self.refresh_name_approval()
        self.update_harmony()
        self.refresh_alter()

    def add_text_field(self, parent_layout, label_text, field_key, initial, height):
        header = QHBoxLayout()
        label = QLabel(label_text)
        label.setObjectName("FieldLabel")
        header.addWidget(label)
        mic = QPushButton("🎙")
        mic.setObjectName("MicrophoneButton")
        mic.setToolTip("Falar uma instrução de edição para a IA")
        if not hasattr(self,"edit_mics"): self.edit_mics=[]
        self.edit_mics.append(mic)
        mic.clicked.connect(lambda: self.microphone_not_connected(field_key))
        header.addWidget(mic)
        status=QLabel("Aguardando"); status.setObjectName("Muted"); header.addWidget(status)
        self.voice_controls[field_key]=(mic,status)
        header.addStretch()
        parent_layout.addLayout(header)
        editor = QTextEdit()
        editor.setObjectName("ReportTextEdit")
        editor.setMinimumHeight(px(height))
        editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        editor.setPlainText(initial or "")
        editor.textChanged.connect(lambda: self.changed(field_key))
        editor.document().documentLayout().documentSizeChanged.connect(lambda _size: QTimer.singleShot(0,self.fit_planning_fields))
        parent_layout.addWidget(editor)
        alter=QPushButton("ALTERAR"); alter.setObjectName("FieldAlterButton"); alter.setProperty("ok",False); alter.setFixedHeight(px(34)); alter.clicked.connect(lambda checked=False: self.alter_field(field_key)); self.alter_buttons[field_key]=alter
        parent_layout.addWidget(alter)
        return editor

    def fit_planning_fields(self):
        editors=[getattr(self,k,None) for k in ("summary_edit","terror_edit","ending_edit")]
        if any(e is None for e in editors): return
        height=max(px(210),max(int(e.document().size().height())+px(22) for e in editors))
        for editor in editors:
            if editor.minimumHeight()!=height: editor.setMinimumHeight(height)

    def _load_character_rows(self):
        female = list(self.section.get("female_names", []))
        male = list(self.section.get("male_names", []))
        protagonist = self.section.get("protagonist", "").strip()
        gender = self.section.get("protagonist_gender", "Feminino")
        if protagonist:
            target = female if gender == "Feminino" else male
            if protagonist not in target:
                target.insert(0, protagonist)
        self._render_character_rows("Feminino", female)
        self._render_character_rows("Masculino", male)

    def _render_character_rows(self, gender, names):
        layout = self.female_layout if gender == "Feminino" else self.male_layout
        rows = self.female_rows if gender == "Feminino" else self.male_rows
        clear_layout(layout)
        rows.clear()
        protagonist = self.protagonist_edit.text().strip()
        protagonist_gender = self.protagonist_gender.currentText()
        for index, name in enumerate(names):
            is_protagonist = bool(name == protagonist and gender == protagonist_gender)
            row = CharacterNameRow(
                name,
                lambda checked=False, i=index, g=gender: self.refresh_character_name(g, i),
                lambda checked=False, i=index, g=gender: self.remove_character(g, i),
                protagonist=is_protagonist,
            )
            row.name_edit.textEdited.connect(lambda _text, r=row: self.name_edited(r))
            rows.append(row)
            layout.addWidget(row)
        layout.addStretch()

    def _names(self,gender):
        rows=self.female_rows if gender=="Feminino" else self.male_rows
        return [row.original_name for row in rows if row.original_name]

    def add_character(self, gender):
        if any(row.original_name!=row.value() for row in self._all_name_rows()):
            QMessageBox.information(self,"Nomes Pendentes","Aprove os nomes antes de acrescentar personagens."); return
        names = self._names(gender)
        names.append(make_random_name(gender, self.compound_check.isChecked(), names))
        self._render_character_rows(gender, names)
        self.changed("characters")

    def refresh_character_name(self,gender,index):
        rows=self.female_rows if gender=="Feminino" else self.male_rows
        if index>=len(rows): return
        try:
            rows[index].name_edit.setText(self._name_pool(gender,self._excluded_names())); self.name_edited(rows[index])
        except ValueError as e: QMessageBox.warning(self,"Nomes",str(e))

    def remove_character(self, gender, index):
        if any(row.original_name!=row.value() for row in self._all_name_rows()):
            QMessageBox.information(self,"Nomes Pendentes","Aprove os nomes antes de remover personagens."); return
        names = self._names(gender)
        if index >= len(names):
            return
        if names[index] == self.protagonist_edit.text().strip():
            QMessageBox.information(self, "Protagonista", "Altere o protagonista antes de removê-lo da lista.")
            return
        names.pop(index)
        self._render_character_rows(gender, names)
        self.changed("characters")

    def _all_name_rows(self):
        return self.female_rows+self.male_rows

    def roster(self):
        return {'female':self._names('Feminino'),'male':self._names('Masculino'),'protagonist':self.protagonist_edit.text().strip(),'gender':self.protagonist_gender.currentText()}
    def has_pending_names(self):
        return self.roster()!=getattr(self,'_approved_roster',self.roster()) or any(r.original_name!=r.value() for r in self._all_name_rows())
    def refresh_name_approval(self):
        pending=self.has_pending_names()
        self.approve_names_button.setText('APROVAR NOMES' if pending else 'NOMES APROVADOS')
        self.approve_names_button.setProperty('ok',not pending); self.approve_names_button.style().unpolish(self.approve_names_button);self.approve_names_button.style().polish(self.approve_names_button)
        self.approve_names_button.setEnabled(pending and not (self.ai and self.ai.servico.ocupado))

    def name_edited(self,row):
        self.refresh_name_approval()

    def _name_pool(self,gender,exclude):
        pool=FEMALE_NAMES if gender=="Feminino" else MALE_NAMES
        extra=(["Alice","Sofia","Lorena","Laura","Cecília","Mirela","Natália","Ester","Ana","Maria","Lívia","Mônica","Paula","Raquel","Cíntia","Viviane","Letícia","Érica","Adriana","Nádia"] if gender=="Feminino" else ["João","Miguel","Pedro","Caio","Lucas","Matheus","Mateus","Bruno","Igor","Davi","Augusto","José","Carlos","Felipe","Leandro","Renato","Alexandre","Vítor","Lúcio","Mauro"])
        allnames=pool+extra
        available=[x for x in allnames if rd.chave_nome(x) not in exclude]
        if not available: raise ValueError("Nomes disponíveis esgotados. Edite manualmente.")
        first=random.choice(available)
        if self.compound_check.isChecked() and random.random()<0.30:
            second=random.choice([x for x in allnames if x!=first]); return first+" "+second
        return first

    def _excluded_names(self):
        names=[r.original_name for r in self._all_name_rows()]+[r.value() for r in self._all_name_rows()]
        if self.ai:
            for i,sec in enumerate(self.ai._projeto_atual()["sections"]):
                if i!=self.index-1: names.extend(sec.get("female_names",[])+sec.get("male_names",[]))
        return {rd.chave_nome(x) for x in names}

    def recreate_names(self):
        if not self._all_name_rows():
            QMessageBox.information(self,"Recriar Nomes","Não há personagens nomeados neste relato."); return
        try:
            exclude=self._excluded_names(); proposals=[]
            for gender,rows in (("Feminino",self.female_rows),("Masculino",self.male_rows)):
                for row in rows:
                    n=self._name_pool(gender,exclude); exclude.add(rd.chave_nome(n)); exclude.add(rd.chave_nome(n.split()[0])); proposals.append((row,n))
            for row,n in proposals: row.name_edit.setText(n)
            self.name_edited(None)
        except ValueError as e: QMessageBox.warning(self,"Nomes",str(e))

    def approve_names(self):
        try:
            pairs=[(r.original_name,r.value()) for r in self._all_name_rows()]
            mapping=rd.mapa_seguro(pairs)
            # section_data fornece nomes ORIGINAIS enquanto propostas não aprovadas.
            current=self.section_data()
            protagonist=current.get("protagonist","")
            if protagonist and protagonist not in mapping: mapping[protagonist]=protagonist
            if len({rd.chave_nome(x) for x in mapping.values()})!=len(mapping): raise ValueError("Há nomes duplicados.")
            if self.ai:
                for i,sec in enumerate(self.ai._projeto_atual()["sections"]):
                    if i==self.index-1: continue
                    other={rd.chave_nome(x) for x in sec.get("female_names",[])+sec.get("male_names",[])}
                    if any(rd.chave_nome(b) in other for a,b in mapping.items() if a!=b): raise ValueError("Um dos nomes já pertence a outro relato. Escolha outro.")
            data=rd.aplicar_nomes(current,mapping)
            structural=self.roster()!=self._approved_roster
            if structural:
                if not self.ai: raise ValueError('Central de IA indisponível para integrar personagens.')
                self.ai.aprovar_personagens(self,current,data,self._approved_roster)
                return
            data['approved_roster']={'female':data['female_names'],'male':data['male_names'],'protagonist':data['protagonist'],'gender':data['protagonist_gender']}
            self.apply_section(data)
            self.approve_names_button.setText("NOMES APROVADOS")
            self.approve_names_button.setEnabled(False)
            if self.ai: self.ai.pagina.persist_draft("Nomes aprovados e sincronizados com a história.",[self.index-1])
        except ValueError as e: QMessageBox.warning(self,"Aprovar Nomes",str(e))

    def changed(self, field_key):
        if self._loading:
            return
        if field_key == "narrative":
            self._refresh_story_status()
        self.last_changed_field = field_key
        if field_key in self.alter_buttons:self._dirty_fields.add(field_key);self.section['pending_fields']=sorted(self._dirty_fields)
        if field_key=='narrative' and self.section.get('narrative') and self.narrative_edit.toPlainText().strip()!=self.section.get('narrative',''):
            self.section['narrative_changed_at']=now_text();self._refresh_story_status()
        self._validated_voice=None; self.section.pop("fields_ok_signature",None)
        self.refresh_alter()
        if field_key in ("characters","protagonist","protagonist_gender"): self.refresh_name_approval()
        self.section["saved_at"] = ""
        self.harmony_status.setText("Aguardando verificação de harmonia")
        self.section.pop("originality_signature",None)
        self.update_harmony()
        self.on_changed()

    def section_data(self):
        summary = self.summary_edit.toPlainText().strip()
        terror = self.terror_edit.toPlainText().strip()
        ending = self.ending_edit.toPlainText().strip()
        data = {**self.section,
            "id": self.section.get("id") or str(uuid.uuid4()),
            "title": self.title_edit.text().strip() or f"Relato {self.index}",
            "summary": summary,
            "terror": terror,
            "ending": ending,
            "text": "\n\n".join(x for x in (summary, terror, ending) if x),
            "protagonist": self.protagonist_edit.text().strip(),
            "age": self.age_edit.text().strip(),
            "protagonist_gender": self.protagonist_gender.currentText(),
            "female_names": self._names("Feminino"),
            "male_names": self._names("Masculino"),
            "allow_compound": self.compound_check.isChecked(),
            "approved_roster": getattr(self,"_approved_roster",self.roster()),
            "harmony_status": self.harmony_status.text(),
            "last_changed_field": self.last_changed_field,
            "versions": list(self.section.get("versions", [])),
            "saved_at": self.section.get("saved_at", ""),
            "narrative": self.narrative_edit.toPlainText().strip(),
            "characters": self._characters_with_roles(),
            "target_minutes": self.section.get("target_minutes"),
            "ia_meta": dict(self.section.get("ia_meta", {}) or {}),
            "ia_geracoes": list(self.section.get("ia_geracoes", []) or []),
            "ia_revisao": list(self.section.get("ia_revisao", []) or []),
        }
        data["text"] = section_text(data)
        protagonist = data["protagonist"]
        if protagonist:
            target = data["female_names"] if data["protagonist_gender"] == "Feminino" else data["male_names"]
            other = data["male_names"] if data["protagonist_gender"] == "Feminino" else data["female_names"]
            if protagonist in other:
                other.remove(protagonist)
            if protagonist in target:
                target.remove(protagonist)
            target.insert(0, protagonist)
        return data

    def save_report(self):
        if self.ai is not None and self._dirty_fields:
            QMessageBox.information(self,'Alterações Pendentes','Clique em Alterar abaixo do campo modificado antes de salvar.');return
        if self.has_pending_names():
            QMessageBox.information(self,"Nomes Pendentes","Clique em Aprovar Nomes antes de salvar."); return
        if self.ai is not None and not self.ai.validar_salvamento(self): return
        self.save_report_confirmed()

    def save_report_confirmed(self):
        data = self.section_data()
        # histórico de versões: guarda o conteúdo aprovado anterior se mudou
        previous = [v for v in data.get("versions", []) if v.get("reason") == "Versão salva pelo usuário"]
        snapshot = {key: data.get(key, "") for key in ("title", "summary", "terror", "ending", "narrative", "protagonist")}
        if not previous or any(previous[-1].get(k, "") != v for k, v in snapshot.items()):
            data["versions"].append(dict(snapshot, saved_at=now_text(), reason="Versão salva pelo usuário"))
        data["saved_at"] = now_text()
        self.section = dict(data)
        self.on_save(self.index - 1, data)

    # ------------------------------------------------------------------
    # Central de IA
    # ------------------------------------------------------------------
    def _characters_with_roles(self):
        """Personagens com gênero e função (a função vem da ficha da IA)."""
        roles = {c.get("nome"): c.get("funcao", "") for c in (self.section.get("characters") or []) if c.get("nome")}
        result = [{"nome": n, "genero": "Feminino", "funcao": roles.get(n, "")} for n in self._names("Feminino")]
        result += [{"nome": n, "genero": "Masculino", "funcao": roles.get(n, "")} for n in self._names("Masculino")]
        protagonist = self.protagonist_edit.text().strip()
        if protagonist:
            gender=self.protagonist_gender.currentText()
            result=[c for c in result if c["nome"]!=protagonist]
            result.insert(0,{"nome":protagonist,"genero":gender,"funcao":roles.get(protagonist) or "protagonista"})
        return result

    def update_protagonist_header(self):
        name=self.protagonist_edit.text().strip();age=self.age_edit.text().strip()
        role=self.section.get('protagonist_profession','') or next((x.get('funcao','') for x in (self.section.get('characters') or []) if x.get('nome')==name),'')
        if role.lower()=='protagonista':role=''
        self.number_label.setText(f'RELATO {self.index:02d}'+(' — '+', '.join(x for x in (name,role) if x).upper() if name else '')+(f' — {age} ANOS' if age else ''))
    def _refresh_story_status(self):
        if hasattr(self,'story_change_badge'):
            stamp=self.section.get('narrative_changed_at');self.story_change_label.setText('HISTÓRIA ALTERADA' if stamp else 'TEXTO NÃO ALTERADO');self.story_change_date.setText(rd.data_legivel(stamp) if stamp else '');self.story_change_icon.setVisible(bool(stamp));self.story_change_date.setVisible(bool(stamp));self.story_change_badge.setStyleSheet('QFrame#StoryChangeBadge{background:'+('#087a37' if stamp else '#29343e')+';border-radius:8px;} QFrame#StoryChangeBadge QLabel{background:transparent;color:'+('white' if stamp else '#9baab7')+';font-weight:bold;}')
        words = len(re.findall(r"\w+", self.narrative_edit.toPlainText()))
        if not words:
            self.story_status.setText("Sem história completa: o teleprompter usará os três blocos da ficha.")
            return
        target = self.section.get("target_minutes")
        parts = [f"{words} palavras"]
        if target:
            parts.append(f"meta do relato: {target} min")
        issues = self.section.get("ia_revisao") or []
        if issues:
            parts.append(f"revisão da IA: {len(issues)} ponto(s) para conferir — "
                         + "; ".join(f"{i.get('tipo')}: {i.get('trecho', '')[:60]}" for i in issues[:4]))
        elif self.section.get("ia_geracoes"):
            parts.append("revisão da IA: nenhum problema apontado")
        self.story_status.setText("  ·  ".join(parts))

    def apply_section(self, data):
        """Preenche os campos com o resultado da IA (fica pendente de Salvar Relato)."""
        self._loading = True
        try:
            previous=self.narrative_edit.toPlainText().strip()
            self.section = dict(self.section, **data)
            if previous and previous!=(data.get('narrative') or '').strip():self.section['narrative_changed_at']=now_text()
            self.title_edit.setText(data.get("title", self.title_edit.text()))
            self.summary_edit.setPlainText(data.get("summary", ""))
            self.terror_edit.setPlainText(data.get("terror", ""))
            self.ending_edit.setPlainText(data.get("ending", ""))
            self.narrative_edit.setPlainText(data.get("narrative", "") or "")
            self.protagonist_edit.setText(data.get("protagonist", ""))
            self.age_edit.setText(str(data.get("age", "")))
            self.protagonist_gender.setCurrentText(data.get("protagonist_gender", "Feminino"))
            self.update_protagonist_header()
            self._render_character_rows("Feminino", list(data.get("female_names", [])))
            self._render_character_rows("Masculino", list(data.get("male_names", [])))
            self.harmony_status.setText(data.get("harmony_status", "Aguardando verificação de harmonia"))
        finally:
            self._loading = False
        self.section["saved_at"] = ""
        self._approved_roster=data.get("approved_roster") or self.roster(); self.section["approved_roster"]=self._approved_roster
        self._dirty_fields=set(self.section.get("pending_fields",[]))
        self.refresh_name_approval()
        self.refresh_alter()
        self._refresh_story_status()
        self.update_harmony()
        self.on_changed()

    def update_harmony(self):
        ok=self.harmony_status.text()=="O RELATO ESTÁ HARMONIOSO"
        checking=self.harmony_status.text().startswith("VERIFICANDO")
        self.harmony_button.setText("✓  RELATO HARMONIOSO" if ok else "VERIFICANDO..." if checking else "CRIAR HARMONIA")
        self.harmony_button.setProperty("ok",ok); self.harmony_button.style().unpolish(self.harmony_button); self.harmony_button.style().polish(self.harmony_button)
        self.harmony_status.setStyleSheet("color:"+("#4ADE80;font-weight:bold" if ok else "#93C5FD" if checking else "#E5C27B"))
        self.harmony_reload.setVisible(ok)

    def set_ai_busy(self,busy):
        for button in (self.recreate_button,self.title_button,self.harmony_button,self.names_button,self.story_button,self.harmony_reload,*self.edit_mics):
            button.setEnabled(not busy)
        if busy: self.approve_names_button.setEnabled(False)
        else: self.refresh_name_approval()
        for button in self.alter_buttons.values(): button.setEnabled(not busy)
        if not busy and self._voz and not self._voz.active():
            self._voz.idle(); self._voz.deleteLater(); self._voz=None

    def prepare_story(self):
        if self.ai is not None:
            self.ai.historia(self)
        else:
            QMessageBox.information(self, "IA indisponível", "A Central de IA não está disponível.")

    def voice_active(self):
        return bool(self._voz and self._voz.active())

    def stop_voice(self):
        if self._voz: self._voz.cancel(); self._voz.deleteLater(); self._voz=None

    def microphone_not_connected(self,field_key):
        if self._voz and self._voz.active():
            if self._voz.button is self.voice_controls[field_key][0] and self._voz.source is not None: self._voz.finish_capture()
            return
        if self.ai is None or self.ai.servico.ocupado or self.ai.servico.gravacao_ativa() or any(e.voice_active() for e in self.ai.pagina.report_editors if e is not self):
            QMessageBox.information(self,"Microfone Ocupado","Encerre a tarefa ou gravação antes de editar por voz."); return
        if self.has_pending_names():
            QMessageBox.information(self,'Nomes Pendentes','Aprove os personagens antes da edição.');return
        from voz_edicao_inline import VozInline
        mic,status=self.voice_controls[field_key]
        def send(text):
            if not self.ai._iniciar_revisao(self,'voz_campo',field_key,text):
                if self._voz: self._voz.idle(); self._voz=None
        if self._voz: self._voz.deleteLater()
        self._voz=VozInline(Path(__file__).resolve().parents[1],self,mic,status,send)
        self._voz.start_capture()

    def refresh_alter(self):
        from ia.revisao_editor import signature
        if not hasattr(self,'narrative_edit') or not hasattr(self,'harmony_status') or not hasattr(self,'compound_check'): return
        ok=self.section.get('fields_ok_signature')==signature(self.section_data())
        for key,b in self.alter_buttons.items():
            b.setText({'summary':'RESUMO OK','terror':'TERROR OK','ending':'FINAL OK'}[key] if ok else 'ALTERAR')
            b.setProperty('ok',ok);b.setProperty('dirty',key in self._dirty_fields); b.style().unpolish(b);b.style().polish(b)

    def alter_field(self,field):
        if self.ai is None: return
        if self.voice_active() or self.ai.servico.ocupado or field not in self._dirty_fields: return
        instruction='O texto atual deste campo foi editado pelo usuário e é prioritário. Preserve sua intenção; adapte os demais campos e a narrativa existente quando necessário. Verifique cronologia, causalidade, desfecho e personagens; se não houver narrativa completa, não a crie nesta etapa.'
        self.ai._iniciar_revisao(self,'manual',field,instruction)

    def prepare_recreate(self):
        if self.ai is not None:
            self.ai.recriar(self)
            return
        current = self.section_data()
        prompt = (
            f"{self.master_prompt.strip()}\n\n"
            "TAREFA: RECRIAR COMPLETAMENTE APENAS O RELATO INDICADO.\n"
            f"TEMA FIXO DO EPISÓDIO: {self.theme}\n"
            f"RELATO A RECRIAR: {self.index:02d}\n"
            "Crie acontecimentos, resumo, partes de terror, final, protagonista e personagens novos. "
            "Mantenha o tema geral do episódio e todas as regras do Prompt Mestre. "
            "Não altere nem recrie nenhum outro relato. Entregue título, resumo, partes de terror, final, "
            "protagonista com idade e personagens separados por gênero.\n\n"
            f"CONTEÚDO ATUAL DE REFERÊNCIA (não copiar literalmente):\n{json.dumps(current, ensure_ascii=False, indent=2)}"
        )
        self.on_prompt(f"Recriar somente o Relato {self.index:02d}", prompt)

    def prepare_title_prompt(self):
        if self.ai is not None:
            self.ai.titulos(self)
            return
        current = self.section_data()
        prompt = (
            f"{self.master_prompt.strip()}\n\n"
            f"Sugira 10 títulos curtos, fortes e altamente clicáveis para o Relato {self.index:02d}. "
            f"Mantenha o tema do episódio: {self.theme}. Baseie-se no conteúdo abaixo e não altere a história.\n\n"
            f"{current.get('summary', '')}\n{current.get('terror', '')}\n{current.get('ending', '')}"
        )
        self.on_prompt(f"Sugestões de título — Relato {self.index:02d}", prompt)

    def prepare_harmony_prompt(self):
        if self.ai is not None:
            self.ai.harmonia(self)
            return
        current = self.section_data()
        versions = list(current.get("versions", []))
        versions.append({
            "saved_at": now_text(),
            "summary": current.get("summary", ""),
            "terror": current.get("terror", ""),
            "ending": current.get("ending", ""),
            "reason": "Versão anterior preservada antes da harmonização",
        })
        current["versions"] = versions
        self.section = current
        prompt = (
            f"{self.master_prompt.strip()}\n\n"
            f"TEMA DO EPISÓDIO: {self.theme}\nRELATO: {self.index:02d}\n"
            f"CAMPO ALTERADO MAIS RECENTEMENTE: {self.last_changed_field}\n\n"
            "Verifique a coerência entre RESUMO, PARTES DE TERROR e FINAL. Use o campo alterado mais recentemente "
            "como referência principal. Altere somente o necessário, preservando intenção, acontecimentos centrais, "
            "personagens, idade, cenário, objetos e causalidade. Não descarte a versão anterior. Retorne os três campos completos.\n\n"
            f"RESUMO:\n{current.get('summary', '')}\n\nPARTES DE TERROR:\n{current.get('terror', '')}\n\nFINAL:\n{current.get('ending', '')}"
        )
        self.on_prompt(f"Criar Harmonia — Relato {self.index:02d}", prompt)


class EpisodePage(QWidget):
    DURATIONS = [
        "10 minutos", "20 minutos", "30 minutos", "35 minutos", "40 minutos", "45 minutos",
        "1 hora", "1h20min", "1h30min", "1h40min", "1h45min", "1h50min", "2 horas", "2h30min",
    ]

    def __init__(self, store, prompt_store, on_saved, on_back, ai_service=None):
        super().__init__()
        self.store = store
        self.prompt_store = prompt_store
        self.on_saved = on_saved
        self.on_back = on_back
        self.project = None
        self.selected_prompt_id = ""
        self.report_editors = []
        self.ai_buttons = []
        # Central de IA: controlador dos botões de criação (None = sem IA)
        self.ai = (ia_interface.EpisodioIA(self, ai_service, servicos_voz.PASTA_PROJETOS)
                   if (IA_DISPONIVEL and ai_service is not None) else None)

        self.stack = CurrentStack(); self.stack.currentChanged.connect(lambda _:self.stack.refresh_size())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.stack)
        self.setup_page = self._build_setup_page()
        self.stack.addWidget(self.setup_page)
        self.editor_page = self._build_editor_page()
        self.stack.addWidget(self.editor_page)
        self.stack.currentChanged.connect(self._stack_policy)
        self.show_setup()
        self._stack_policy(self.stack.currentIndex())

    def _stack_policy(self,index):
        self.stack.refresh_size()

    def _build_setup_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(px(24), px(20), px(24), px(18))
        layout.setSpacing(px(13))
        heading = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("CRIAR EPISÓDIO")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Configure o tema, a quantidade de relatos e a duração do vídeo completo.")
        subtitle.setObjectName("Muted")
        title_line=QHBoxLayout(); title_line.addWidget(label_icon('plus',size=px(22))); title_line.addWidget(title)
        badge = QLabel("NOVO EPISÓDIO"); badge.setObjectName("SelectedBadge"); title_line.addWidget(badge); title_line.addStretch()
        title_box.addLayout(title_line); title_box.addWidget(subtitle); heading.addLayout(title_box,1)
        layout.addLayout(heading)

        theme_panel = Panel("TEMA DO EPISÓDIO")
        self.theme_input = QLineEdit()
        self.theme_input.setObjectName("EpisodeThemeInput")
        self.theme_input.setPlaceholderText("Exemplo: Relatos de trabalhadores noturnos")
        theme_hint = QLabel("A IA utilizará este tema para desenvolver os relatos conforme o Prompt Mestre.")
        theme_hint.setObjectName("Muted")
        theme_panel.panel_layout.addWidget(self.theme_input)
        theme_panel.panel_layout.addWidget(theme_hint)
        theme_row=QHBoxLayout(); self.setup_theme_row=theme_row; theme_row.addWidget(theme_panel,2)
        self.setup_meta=self.build_metadata_controls({},theme_row)
        layout.addLayout(theme_row)

        options = QHBoxLayout()
        quantity_panel = Panel("QUANTIDADE DE RELATOS")
        self.quantity_combo = QComboBox()
        self.quantity_combo.setObjectName("EpisodeCombo")
        for count in range(1, 11):
            self.quantity_combo.addItem(f"{count} Relato" if count == 1 else f"{count} Relatos", count)
        self.quantity_combo.setCurrentIndex(3)
        quantity_panel.panel_layout.addWidget(self.quantity_combo)
        options.addWidget(quantity_panel, 1)

        duration_panel = Panel("DURAÇÃO DO EPISÓDIO COMPLETO")
        self.duration_combo = QComboBox()
        self.duration_combo.setObjectName("EpisodeCombo")
        self.duration_combo.addItems(self.DURATIONS)
        self.duration_combo.setCurrentText("1h30min")
        duration_panel.panel_layout.addWidget(self.duration_combo)
        options.addWidget(duration_panel, 1)

        prompt_panel = Panel("PROMPT MESTRE")
        prompt_header = QVBoxLayout()
        self.prompt_name_label = QLabel("Prompt Mestre")
        self.prompt_name_label.setObjectName("PromptSelectedName")
        self.prompt_name_label.setWordWrap(True)
        prompt_header.addWidget(self.prompt_name_label)
        self.prompt_status_label = QLabel("Pendente de configuração")
        self.prompt_status_label.setObjectName("PromptPending")
        prompt_header.addWidget(self.prompt_status_label)
        prompt_panel.panel_layout.addLayout(prompt_header)
        prompt_desc = QLabel("Instruções originais preservadas e aplicadas à criação dos resumos e histórias.")
        prompt_desc.setObjectName("Muted")
        prompt_desc.setWordWrap(True)
        prompt_panel.panel_layout.addWidget(prompt_desc)
        load_prompt = QPushButton("▤  Carregar Prompt")
        load_prompt.setObjectName("SmallRedButton")
        load_prompt.clicked.connect(self.load_prompt_dialog)
        prompt_panel.panel_layout.addWidget(load_prompt, 0, Qt.AlignmentFlag.AlignLeft)
        options.addWidget(prompt_panel,1)
        if self.ai is not None:
            options.addWidget(self.ai.criar_painel(),1)
        for i in range(options.count()):
            widget=options.itemAt(i).widget()
            if widget: widget.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred); widget.layout().setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addLayout(options)
        bottom = QHBoxLayout()
        back = QPushButton("←  Voltar para Home")
        back.setObjectName("SecondaryButton")
        back.clicked.connect(self.on_back)
        bottom.addWidget(back)
        create = QPushButton("✦  PLANEJAR RELATOS")
        create.setObjectName("CreateEpisodeButton")
        create.setMinimumHeight(px(36))
        back.setMinimumHeight(px(36))
        create.clicked.connect(self.create_episode)
        self._setup_create=create;self.ai_buttons.append(create)
        bottom.addWidget(create)
        bottom.addStretch()
        layout.addLayout(bottom)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        return page

    def build_metadata_controls(self,project,parent_layout):
        panel=Panel(); panel.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred); row=QHBoxLayout(); panel.panel_layout.addLayout(row); controls={}
        for key,caption,symbol in [('episode_number','EPISÓDIO','list'),('volume','VOLUME','file'),('category','CATEGORIA','folder')]:
            col=QVBoxLayout(); heading=QLabel(caption); heading.setWordWrap(True); heading_icon(col,heading,symbol,px(16))
            if key=='category':
                w=QComboBox(); w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon); w.setMinimumContentsLength(12); w.addItems(['Não Selecionada',*CATEGORIAS_EPISODIO]); w.setCurrentText(project.get(key) or 'Não Selecionada')
            else:
                w=QLineEdit(str(project.get(key) or ''));w.setPlaceholderText('Número');w.setMaxLength(6)
            w.setObjectName('EpisodeMeta_'+key); w.setFixedHeight(px(38)); col.addWidget(w);row.addLayout(col,1); controls[key]=w
        parent_layout.addWidget(panel,2)
        if not project:
            b=QPushButton('Aplicar'); b.setObjectName('MetaApplyButton');panel.panel_layout.addWidget(b)
            def validate():
                try:self.read_metadata(controls)
                except ValueError as e: QMessageBox.warning(self,'Dados do Episódio',str(e));return
                b.setEnabled(False)
            b.clicked.connect(validate);b.setEnabled(False)
            for w in controls.values(): (w.currentTextChanged if isinstance(w,QComboBox) else w.textChanged).connect(lambda *_:b.setEnabled(True))
        return controls
    def read_metadata(self,controls):
        cat=controls['category'].currentText()
        return dict(episode_number=numeric_meta(controls['episode_number'].text()),volume=numeric_meta(controls['volume'].text()),category=cat if cat in CATEGORIAS_EPISODIO else '')
    def _build_editor_page(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        self.editor_content = QWidget()
        self.editor_layout = QVBoxLayout(self.editor_content)
        self.editor_layout.setContentsMargins(px(22), px(16), px(22), px(18))
        self.editor_layout.setSpacing(px(12))
        outer.addWidget(self.editor_content)
        return page

    def show_setup(self):
        self.project = None
        self.selected_prompt_id = self.prompt_store.default().get("id", "")
        self.theme_input.clear()
        for key,w in self.setup_meta.items():
            if key=='category':w.setCurrentIndex(0)
            else:w.clear()
        self.quantity_combo.setCurrentIndex(3)
        self.duration_combo.setCurrentText("1h30min")
        self.refresh_prompt_card()
        self.stack.setCurrentWidget(self.setup_page)

    def load_prompt_dialog(self):
        dialog = PromptSelectDialog(self.prompt_store, self.selected_prompt_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.selected_prompt_id = dialog.selected_id() or self.selected_prompt_id
            self.refresh_prompt_card()

    def refresh_prompt_card(self):
        prompt = self.prompt_store.get(self.selected_prompt_id) or self.prompt_store.default()
        self.selected_prompt_id = prompt.get("id", "")
        self.prompt_name_label.setText(prompt.get("name", "Prompt Mestre"))
        if prompt.get("content", "").strip():
            self.prompt_status_label.setText("Selecionado")
            self.prompt_status_label.setObjectName("PromptReady")
        else:
            self.prompt_status_label.setText("Pendente — cadastre o conteúdo em Prompts")
            self.prompt_status_label.setObjectName("PromptPending")
        self.prompt_status_label.style().unpolish(self.prompt_status_label)
        self.prompt_status_label.style().polish(self.prompt_status_label)

    def create_episode(self):
        theme = self.theme_input.text().strip()
        if not theme:
            QMessageBox.warning(self, "Tema obrigatório", "Digite o tema do episódio antes de criar o roteiro.")
            self.theme_input.setFocus()
            return
        prompt = self.prompt_store.get(self.selected_prompt_id) or self.prompt_store.default()
        count = int(self.quantity_combo.currentData())
        duration = self.duration_combo.currentText()
        project = self.store.new_project()
        try: project.update(self.read_metadata(self.setup_meta))
        except ValueError as e: QMessageBox.warning(self,'Dados do Episódio',str(e));return
        project.update({
            "title": theme,
            "theme": theme,
            "status": "Em criação",
            "duration": duration,
            "duration_minutes": duration_minutes(duration),
            "report_count": count,
            "prompt_id": prompt.get("id", ""),
            "prompt_name": prompt.get("name", "Prompt Mestre"),
            "master_prompt": prompt.get("content", ""),
            "sections": [
                {
                    "id": str(uuid.uuid4()), "title": f"Relato {i}",
                    "summary": "", "terror": "", "ending": "", "text": "",
                    "protagonist": "", "age": "", "protagonist_gender": "Feminino",
                    "female_names": [], "male_names": [], "allow_compound": False,
                    "harmony_status": "Aguardando verificação de harmonia", "versions": [],
                }
                for i in range(1, count + 1)
            ],
        })
        project = self.store.save(project)
        self.load_project(project)
        self.on_saved(project)
        initial_prompt = self.build_initial_prompt(project)
        if self.ai is not None and project.get("master_prompt", "").strip():
            ok, msg = self.ai.servico.disponibilidade()
            if ok or self.ai.servico.online:
                self.ai.criar_relatos()
                return
            QMessageBox.warning(self, "IA indisponível", f"{msg}\n\nO episódio foi salvo; o prompt será exibido.")
        if not project.get("master_prompt", "").strip():
            QMessageBox.information(
                self, "Episódio criado — Prompt Mestre pendente",
                "O episódio foi salvo e os relatos foram preparados.\n\n"
                "Antes de gerar o conteúdo, cadastre o texto integral do Prompt Mestre na opção Prompts. "
                "A geração automática por IA ainda não está conectada nesta versão.",
            )
        else:
            self.show_prompt_preview("Prompt para gerar o roteiro", initial_prompt)

    def build_initial_prompt(self, project):
        return (
            f"{project.get('master_prompt', '').strip()}\n\n"
            "CONFIGURAÇÃO DO EPISÓDIO\n"
            f"TEMA: {project.get('theme', '')}\n"
            f"QUANTIDADE: {project.get('report_count', 1)} relatos\n"
            f"DURAÇÃO DO EPISÓDIO COMPLETO: {project.get('duration', '')}\n\n"
            "Gere exatamente a quantidade solicitada de relatos, mantendo o tema e todas as regras do Prompt Mestre. "
            "Para cada relato, entregue: título, resumo completo, protagonista e idade, partes de terror, final, "
            "personagens femininos e masculinos. Os relatos devem ser independentes, mas pertencer ao tema geral."
        )

    def show_prompt_preview(self, title, prompt):
        dialog = PromptPreviewDialog(title, prompt, self)
        dialog.exec()

    def open_prompt_action(self, title, prompt):
        self.show_prompt_preview(title, prompt)

    def load_project(self, project):
        self.project = self.store._normalize_project(project)
        self._render_editor()
        self.stack.setCurrentWidget(self.editor_page)

    def _render_editor(self):
        for editor in self.report_editors: editor.stop_voice()
        clear_layout(self.editor_layout)
        self.ai_buttons=[self._setup_create] if hasattr(self,"_setup_create") else []
        self.report_editors = []
        project = self.project
        top = QHBoxLayout()
        heading_box = QVBoxLayout()
        title = QLabel("EPISÓDIO CRIADO")
        title.setObjectName("PageTitle")
        subtitle = QLabel(project.get("theme", project.get("title", "")))
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)
        heading_box.addWidget(title)
        heading_box.addWidget(subtitle)
        top.addLayout(heading_box, 1)
        back = QPushButton("←  Voltar para Home")
        back.setObjectName("SecondaryButton")
        back.clicked.connect(self.on_back)
        top.addWidget(back)
        self.editor_layout.addLayout(top)
        panels=QHBoxLayout(); panels.setSpacing(px(10))
        summary_panel = Panel("TEMA DO EPISÓDIO")
        self.edit_theme=QLineEdit(project.get('title','')); self.edit_theme.setObjectName('EpisodeThemeInput'); summary_panel.panel_layout.addWidget(self.edit_theme)
        meta=QHBoxLayout(); self.edit_count=QComboBox(); self.edit_duration=QComboBox(); self.edit_prompt=QComboBox()
        for i in range(1,11):self.edit_count.addItem(f'{i} Relatos',i)
        self.edit_count.setCurrentIndex(len(project.get('sections',[]))-1)
        self.edit_duration.addItems(self.DURATIONS);self.edit_duration.setCurrentText(project.get('duration','1h30min'))
        self.edit_prompt.addItem(project.get('prompt_name','Prompt Mestre'),project.get('prompt_id',''))
        for prompt in self.prompt_store.all():
            if prompt.get('id')!=project.get('prompt_id'):self.edit_prompt.addItem(prompt.get('name','Prompt Mestre'),prompt.get('id'))
        for symbol,label,w in [('list','QUANTIDADE DE RELATOS',self.edit_count),('clock','DURAÇÃO COMPLETA',self.edit_duration),('file','PROMPT MESTRE',self.edit_prompt)]:
            col=QVBoxLayout();heading_icon(col,QLabel(label),symbol,px(16));col.addWidget(w);meta.addLayout(col,1)
        summary_panel.panel_layout.addLayout(meta)
        mdrow=QHBoxLayout();self.edit_meta=self.build_metadata_controls(project,mdrow);summary_panel.panel_layout.addLayout(mdrow)
        self.apply_meta_button=QPushButton('Aplicar');self.apply_meta_button.setObjectName('MetaApplyButton');self.apply_meta_button.setEnabled(False); self.apply_meta_button.clicked.connect(self.edit_episode_details);summary_panel.panel_layout.addWidget(self.apply_meta_button)
        for w in [self.edit_theme,self.edit_count,self.edit_duration,self.edit_prompt,*self.edit_meta.values()]:
            (w.currentTextChanged if isinstance(w,QComboBox) else w.textChanged).connect(lambda *_:self.apply_meta_button.setEnabled(True))
        panels.addWidget(summary_panel,1)
        if self.ai is not None: panels.addWidget(self.ai.criar_painel(),1)
        self.editor_layout.addLayout(panels)

        reports_title = QHBoxLayout()
        label = QLabel("RELATOS DO EPISÓDIO")
        label.setObjectName("SectionHeading")
        reports_title.addWidget(label, 1)
        self.reports_count_label = QLabel(f"{len(project.get('sections', []))} de {len(project.get('sections', []))}")
        self.reports_count_label.setObjectName("PromptReady")
        reports_title.addWidget(self.reports_count_label)
        self.editor_layout.addLayout(reports_title)

        for index, section in enumerate(project.get("sections", []), start=1):
            editor = ReportEditor(
                section, index, project.get("theme", ""), project.get("master_prompt", ""),
                self.save_report, self.open_prompt_action, self.refresh_planning, ai=self.ai,
            )
            self.report_editors.append(editor)
            self.editor_layout.addWidget(editor)

        # ABERTURA E ENCERRAMENTO do episódio completo
        opening_panel = Panel("ABERTURA E ENCERRAMENTO DO EPISÓDIO")
        opening_head = QHBoxLayout()
        opening_hint = QLabel("Textos do episódio inteiro (antes do primeiro relato e depois do último).")
        opening_hint.setObjectName("Muted")
        opening_head.addWidget(opening_hint, 1)
        if self.ai is not None:
            opening_ai = QPushButton("✦  Criar abertura e encerramento")
            opening_ai.setObjectName("SmallRedButton")
            opening_ai.clicked.connect(self.ai.abertura)
            self.ai_buttons.append(opening_ai)
            opening_head.addWidget(opening_ai)
        opening_save = QPushButton("Salvar")
        opening_save.setObjectName("SecondaryButton")
        opening_save.clicked.connect(self.save_opening)
        opening_head.addWidget(opening_save)
        opening_panel.panel_layout.addLayout(opening_head)
        opening_label = QLabel("ABERTURA")
        opening_label.setObjectName("FieldLabel")
        opening_panel.panel_layout.addWidget(opening_label)
        self.opening_edit = QTextEdit()
        self.opening_edit.setObjectName("ReportTextEdit")
        self.opening_edit.setMinimumHeight(px(90))
        self.opening_edit.setPlainText(project.get("opening", ""))
        opening_panel.panel_layout.addWidget(self.opening_edit)
        closing_label = QLabel("ENCERRAMENTO")
        closing_label.setObjectName("FieldLabel")
        opening_panel.panel_layout.addWidget(closing_label)
        self.closing_edit = QTextEdit()
        self.closing_edit.setObjectName("ReportTextEdit")
        self.closing_edit.setMinimumHeight(px(80))
        self.closing_edit.setPlainText(project.get("closing", ""))
        opening_panel.panel_layout.addWidget(self.closing_edit)
        self.editor_layout.addWidget(opening_panel)

        planning = Panel("PLANEJAMENTO DO EPISÓDIO")
        cards = QHBoxLayout()
        self.plan_reports = self._planning_card("▤", "RELATOS", "0", "No episódio")
        self.plan_characters = self._planning_card("♙", "PERSONAGENS", "0", "Planejados")
        self.plan_duration = self._planning_card("◷", "DURAÇÃO", "0", "Minutos")
        cards.addWidget(self.plan_reports[0], 1)
        cards.addWidget(self.plan_characters[0], 1)
        cards.addWidget(self.plan_duration[0], 1)
        planning.panel_layout.addLayout(cards)
        progress_head = QHBoxLayout()
        progress_title = QLabel("PROGRESSO DO PLANEJAMENTO")
        progress_title.setObjectName("Muted")
        progress_head.addWidget(progress_title, 1)
        self.progress_label = QLabel("0/0 relatos")
        self.progress_label.setObjectName("PromptReady")
        progress_head.addWidget(self.progress_label)
        planning.panel_layout.addLayout(progress_head)
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("PlanningProgress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        planning.panel_layout.addWidget(self.progress_bar)
        self.progress_description = QLabel("Preencha e salve cada relato para avançar no planejamento.")
        self.progress_description.setObjectName("Muted")
        planning.panel_layout.addWidget(self.progress_description)
        # Etapa 3 do Prompt Mestre: relação de nomes necessários (+ velocidade de narração usada)
        self.names_count_label = QLabel("")
        self.names_count_label.setObjectName("Muted")
        self.names_count_label.setWordWrap(True)
        planning.panel_layout.addWidget(self.names_count_label)
        self.editor_layout.addWidget(planning)

        footer = QHBoxLayout()
        self.episode_save_status = QLabel("Projeto salvo localmente. Salve cada relato e o episódio.")
        self.episode_save_status.setObjectName("Muted")
        footer.addWidget(self.episode_save_status, 1)
        delete = QPushButton("Excluir Episódio")
        delete.setObjectName("DangerButton")
        delete.clicked.connect(self.delete_episode)
        create_episode = QPushButton("✓  Criar Episódio")
        create_episode.setObjectName("CreateEpisodeButton")
        create_episode.clicked.connect(self.finalize_episode)
        footer.addWidget(delete)
        footer.addWidget(create_episode)
        self.editor_layout.addLayout(footer)
        self.refresh_planning()
        if self.ai is not None:
            self.ai.verificar_pendentes()
            self.ai._atualizar_bloqueio()

    def _planning_card(self, icon_text, title_text, value_text, caption_text):
        card = QFrame()
        card.setObjectName("PlanningCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(px(12), px(10), px(12), px(10))
        icon = QLabel(icon_text)
        icon.setObjectName("PlanningIcon")
        title = QLabel(title_text)
        title.setObjectName("Muted")
        value = QLabel(value_text)
        value.setObjectName("PlanningValue")
        caption = QLabel(caption_text)
        caption.setObjectName("Muted")
        layout.addWidget(icon)
        layout.addWidget(title)
        layout.addWidget(value)
        layout.addWidget(caption)
        return card, value, caption

    def refresh_planning(self):
        if not self.project or not hasattr(self, "plan_reports"):
            return
        data = [editor.section_data() for editor in self.report_editors]
        total = len(data)
        characters = sum(len(item.get("female_names", [])) + len(item.get("male_names", [])) for item in data)
        completed = sum(1 for item in data if item.get("saved_at"))
        self.plan_reports[1].setText(str(total))
        self.plan_characters[1].setText(str(characters))
        self.plan_duration[1].setText(str(self.project.get("duration_minutes", 90)))
        self.progress_label.setText(f"{completed}/{total} relatos")
        self.progress_bar.setValue(int((completed / total) * 100) if total else 0)
        self.progress_description.setText(
            "Todos os relatos estão incluídos no planejamento." if completed == total
            else "Preencha e salve cada relato para avançar no planejamento."
        )
        if hasattr(self, "names_count_label"):
            male = sum(len(item.get("male_names", [])) for item in data)
            female = sum(len(item.get("female_names", [])) for item in data)
            words = sum(len(re.findall(r"\w+", item.get("narrative", "") or "")) for item in data)
            speed = self.ai.descricao_ppm() if self.ai is not None else ""
            self.names_count_label.setText(
                f"RELAÇÃO DE NOMES: {male} masculino(s), {female} feminino(s), total {male + female}"
                + (f"  ·  Histórias completas: {words} palavras" if words else "")
                + (f"  ·  Velocidade de narração: {speed}" if speed else ""))

    def _editor_busy(self):
        return (self.ai and (self.ai.servico.ocupado or self.ai.servico.gravacao_ativa())) or any(e.voice_active() for e in self.report_editors)
    def edit_episode_details(self):
        if not self.project or self._editor_busy(): return
        try: metadata=self.read_metadata(self.edit_meta)
        except ValueError as e: QMessageBox.warning(self,'Dados do Episódio',str(e)); return
        title=self.edit_theme.text().strip();total=self.edit_count.currentData();duration=self.edit_duration.currentText();pid=self.edit_prompt.currentData()
        if not title:return
        sections=[e.section_data() for e in self.report_editors]; old=len(sections)
        changed_prompt=pid!=self.project.get('prompt_id'); changed_theme=title!=self.project.get('title'); changed_duration=duration!=self.project.get('duration')
        if any(e.has_pending_names() for e in self.report_editors): QMessageBox.information(self,'Nomes Pendentes','Aprove os nomes primeiro.');return
        removed=[]
        if total<old:
            names='\n'.join(x['title'] for x in sections[total:])
            if QMessageBox.question(self,'Reduzir Relatos','Retirar os últimos relatos abaixo? Os textos serão arquivados e as mídias preservadas.\n'+names,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            removed=sections[total:];sections=sections[:total]
        if changed_prompt or changed_theme:
            if QMessageBox.question(self,'Alterar Episódio','Alterar tema ou Prompt Mestre e gerar novo planejamento para os relatos? As versões anteriores e gravações serão preservadas.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        while len(sections)<total: sections.append(self.store._normalize_section({},len(sections)+1))
        if removed:self.project.setdefault('archived_sections',[]).extend(removed)
        self.project.update(metadata,title=title,theme=title,sections=sections,duration=duration,duration_minutes=duration_minutes(duration),report_count=total,opening=self.opening_edit.toPlainText(),closing=self.closing_edit.toPlainText())
        if changed_prompt:
            prompt=self.prompt_store.get(pid) or {};self.project.update(prompt_id=pid,prompt_name=prompt.get('name','Prompt Mestre'),master_prompt=prompt.get('content',''))
        structural=old!=total or changed_prompt or changed_theme or changed_duration
        if structural:self.project['status']='Em desenvolvimento'
        if structural and self.ai:
            for sec,m in zip(sections,ia_roteirista.distribuir_minutos(self.project['duration_minutes'],total)):sec['target_minutes']=m
        self._merge_recordings();self.project=self.store.save(self.project);self._render_editor();self.on_saved(self.project)
        if self.ai and (changed_prompt or changed_theme):self.ai.criar_relatos()
        elif self.ai and total>old:self.ai.criar_relatos(list(range(old,total)))
    def delete_single_report(self,editor):
        if self._editor_busy() or len(self.report_editors)<=1:
            QMessageBox.information(self,'Excluir Relato','Encerre as tarefas e mantenha pelo menos um relato.');return
        sections=[e.section_data() for e in self.report_editors];idx=editor.index-1
        if QMessageBox.question(self,'Excluir Relato',f"Retirar {sections[idx]['title']}? O relato será arquivado e as gravações serão preservadas.",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.project.setdefault('archived_sections',[]).append(sections.pop(idx));self.project.update(sections=sections,report_count=len(sections),status='Em desenvolvimento',opening=self.opening_edit.toPlainText(),closing=self.closing_edit.toPlainText())
        if self.ai:
            for sec,m in zip(sections,ia_roteirista.distribuir_minutos(self.project['duration_minutes'],len(sections))):sec['target_minutes']=m
        self._merge_recordings();self.project=self.store.save(self.project);self._render_editor();self.on_saved(self.project)

    def _merge_recordings(self):
        if self.project:
            current=self.store.get(self.project.get("id"))
            if current: self.project["recordings"]=current.get("recordings",[])

    def persist_on_leave(self):
        for editor in self.report_editors: editor.stop_voice()
        if not self.project or not self.report_editors or (self.ai and (self.ai.servico.ocupado or self.ai.servico.gravacao_ativa())): return
        previous=self.store.get(self.project.get("id"))
        if not previous: return
        data=[e.section_data() for e in self.report_editors]
        candidate=dict(self.project,sections=data,opening=self.opening_edit.toPlainText(),closing=self.closing_edit.toPlainText())
        if rd.dados_editoriais(candidate)!=rd.dados_editoriais(previous) or any(x.get("approved_roster")!=y.get("approved_roster") for x,y in zip(data,previous.get("sections",[]))):
            candidate["status"]="Em desenvolvimento"; candidate["updated_at"]=now_text(); candidate["recordings"]=previous.get("recordings",[])
            self.project=self.store.save(candidate)

    def save_report(self, index, data):
        if not self.project or not (0 <= index < len(self.project.get("sections", []))):
            return
        self._merge_recordings()
        self.project["sections"][index] = data
        self.project["updated_at"] = now_text()
        self.project["status"] = "Em desenvolvimento"
        self.project = self.store.save(self.project)
        self.on_saved(self.project)
        if IA_DISPONIVEL:
            # gancho da próxima etapa (IA visual): pedido pendente de 3+ imagens 16:9 deste relato
            ia_eventos.registrar_pedido_visual(self.store.directory, self.project, data)
            ia_eventos.emitir("relato_salvo", projeto=self.project, secao=data)
        self.episode_save_status.setText(f"Relato {index + 1} salvo em {data.get('saved_at', now_text())}.")
        self.refresh_planning()
        QMessageBox.information(self, "Relato salvo", f"Relato {index + 1} salvo com sucesso.")

    def persist_draft(self, message, indices=None):
        """Grava o que a IA acabou de produzir nos relatos indicados (rascunho: o
        relato volta a "não salvo" até você revisar e clicar em Salvar Relato; o
        conteúdo anterior fica no histórico de versões). Os demais relatos não mudam."""
        if not self.project:
            return
        for index, editor in enumerate(self.report_editors):
            if indices is not None and index not in indices:
                continue
            self.project["sections"][index] = editor.section_data()
        self.project["updated_at"] = now_text()
        self.project["status"]="Em desenvolvimento"
        self._merge_recordings()
        self.project = self.store.save(self.project)
        self.on_saved(self.project)
        self.episode_save_status.setText(message)
        self.refresh_planning()

    def show_names_count(self, count):
        self.refresh_planning()

    def apply_opening(self, opening, closing):
        if self.opening_edit.toPlainText().strip() or self.closing_edit.toPlainText().strip():
            answer = QMessageBox.question(
                self, "Abertura e encerramento", "Substituir a abertura e o encerramento atuais pelos novos?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.opening_edit.setPlainText(opening)
        self.closing_edit.setPlainText(closing)
        self.episode_save_status.setText("Abertura e encerramento criados — clique em Salvar para guardar.")

    def save_opening(self):
        if not self.project:
            return
        old_opening=(self.project.get("opening",""),self.project.get("closing",""))
        self.project["opening"] = self.opening_edit.toPlainText().strip()
        self.project["closing"] = self.closing_edit.toPlainText().strip()
        if old_opening!=(self.project["opening"],self.project["closing"]): self.project["status"]="Em desenvolvimento"
        self._merge_recordings()
        self.project["updated_at"] = now_text()
        self.project = self.store.save(self.project)
        self.on_saved(self.project)
        self.episode_save_status.setText(f"Abertura e encerramento salvos em {self.project['updated_at']}.")

    def save_episode(self):
        if not self.project:
            return
        for index, editor in enumerate(self.report_editors):
            self.project["sections"][index] = editor.section_data()
        self.project["updated_at"] = now_text()
        self.project["status"] = "Em desenvolvimento"
        self._merge_recordings()
        self.project = self.store.save(self.project)
        self.on_saved(self.project)
        self.episode_save_status.setText(f"Episódio salvo em {self.project['updated_at']}.")
        QMessageBox.information(self, "Episódio salvo", "Todas as alterações do episódio foram salvas localmente.")
        self.refresh_planning()

    def finalize_episode(self):
        if not self.project:
            return
        missing = []
        for index, editor in enumerate(self.report_editors, start=1):
            if editor._dirty_fields: missing.append(f"Relato {index}: aplique as alterações pendentes.")
            if editor.has_pending_names():
                missing.append(f"Relato {index}: aprove os nomes antes de finalizar.")
            data = editor.section_data()
            required = [data.get("title"), data.get("summary"), data.get("terror"), data.get("ending")]
            if not all(value and value.strip() for value in required):
                missing.append(f"Relato {index}: complete título, resumo, partes de terror e final.")
            elif not data.get("saved_at"):
                missing.append(f"Relato {index}: clique em Salvar Relato antes de criar o episódio.")
        if missing:
            QMessageBox.warning(
                self, "Planejamento incompleto",
                "Para criar o episódio, finalize e salve cada relato:\n\n" + "\n".join(missing),
            )
            return
        without_story = [f"Relato {i}" for i, e in enumerate(self.report_editors, start=1)
                         if not e.section_data().get("narrative")]
        if without_story and self.ai is not None:
            answer = QMessageBox.question(
                self, "Relatos sem história completa",
                "Estes relatos ainda não têm a HISTÓRIA COMPLETA: " + ", ".join(without_story) + ".\n\n"
                "Se continuar, o teleprompter lerá a ficha (Resumo + Partes de terror + Final) desses relatos. "
                "Continuar mesmo assim?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.project["opening"] = self.opening_edit.toPlainText().strip()
        self.project["closing"] = self.closing_edit.toPlainText().strip()
        for index, editor in enumerate(self.report_editors):
            self.project["sections"][index] = editor.section_data()
        self.project["status"] = "Pronto para gravar"
        self.project["updated_at"] = now_text()
        self._merge_recordings()
        self.project = self.store.save(self.project)
        self.on_saved(self.project)
        self.episode_save_status.setText(f"Episódio criado em {self.project['updated_at']} — pronto para gravar.")
        self.refresh_planning()
        win=self.window();rec=getattr(win,'recording_page',None)
        if rec is not None and not getattr(rec,'session',None):
            win.navigate('Gravação');rec.set_project(self.project)
            if hasattr(rec,'select_non_story_stage'):rec.select_non_story_stage(0)
        else: QMessageBox.information(self,'Episódio Criado','Episódio salvo. Encerre a gravação atual para carregar este projeto.')

    def delete_episode(self):
        if self.project and hasattr(self.window(),'delete_project_confirmed'):
            self.window().delete_project_confirmed(self.project.get('id'))



class StorySelectButton(QPushButton):
    def __init__(self, title, count, parent=None):
        super().__init__(parent)
        self.setObjectName("StorySelectButton")
        self.setCheckable(True)
        self.setMinimumHeight(px(62))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(10), px(7), px(10), px(7))
        layout.setSpacing(px(9))
        layout.addWidget(label_icon("file",size=px(22)))
        texts = QVBoxLayout()
        texts.setSpacing(px(2))
        name = QLabel(title)
        name.setObjectName("StoryName")
        count_label = QLabel(f"{count} parágrafo(s)")
        count_label.setObjectName("Muted")
        texts.addWidget(name)
        texts.addWidget(count_label)
        layout.addLayout(texts, 1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)


class MicrophoneDialog(QDialog):
    def __init__(self, selected_name="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configurar microfone")
        self.setMinimumWidth(px(430))
        layout = QVBoxLayout(self)
        info = QLabel(
            "Selecione o microfone usado nas gravações.\n"
            "Formato de gravação: WAV, 48 kHz, mono, PCM 16 bits. A escolha fica salva."
        )
        info.setWordWrap(True)
        info.setObjectName("Muted")
        layout.addWidget(info)
        self.combo = QComboBox()
        self.combo.setObjectName("EditorInput")
        devices = servicos_voz.listar_microfones()
        if devices:
            for device in devices:
                name = device.description()
                self.combo.addItem(name, name)
        elif servicos_voz.AUDIO_CAPTURE_AVAILABLE:
            self.combo.addItem("Nenhum microfone detectado")
        else:
            self.combo.addItem("Enumeração de dispositivos indisponível")
        preferred = servicos_voz.encontrar_microfone(selected_name)
        if preferred is not None:
            index = self.combo.findText(preferred.description())
            if index >= 0:
                self.combo.setCurrentIndex(index)
        layout.addWidget(self.combo)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancelar")
        cancel.setObjectName("SecondaryButton")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Salvar seleção")
        save.setObjectName("PrimaryButton")
        save.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

    def selected_name(self):
        return self.combo.currentText()


class LoadProjectDialog(QDialog):
    def __init__(self, projects, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Carregar projeto para gravação")
        self.setMinimumSize(px(500), px(400))
        self.projects = projects
        layout = QVBoxLayout(self)
        label = QLabel("Escolha um roteiro salvo para carregar seus relatos no Estúdio de Gravação.")
        label.setWordWrap(True)
        label.setObjectName("Muted")
        layout.addWidget(label)
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("ProjectPicker")
        for project in projects:
            title = project.get("title") or "Projeto sem título"
            status = project.get("status", "Rascunho")
            item = QListWidgetItem(f"{title}   —   {status}")
            item.setData(Qt.ItemDataRole.UserRole, project.get("id"))
            self.list_widget.addItem(item)
        if projects:
            self.list_widget.setCurrentRow(0)
        layout.addWidget(self.list_widget, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancelar")
        cancel.setObjectName("SecondaryButton")
        cancel.clicked.connect(self.reject)
        load = QPushButton("Carregar selecionado")
        load.setObjectName("PrimaryButton")
        load.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(load)
        layout.addLayout(buttons)

    def selected_project_id(self):
        item = self.list_widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None


def camera_caption():
    q=QSettings()
    return f"{q.value('camera/aspect','16:9')} | {q.value('camera/resolution','1080p')} | {q.value('camera/fps','60')} FPS • Captura real ainda não conectada"

class RecordingPage(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.current_project = None
        self.selected_section_index = 0
        self.visible_paragraph_start = 0
        self.selected_microphone = ""
        self.story_buttons = []
        self.stage_buttons = []
        self.recording_rows_layout = None
        self.player = None
        self.audio_output = None
        # Captura real: um único motor alimenta medidor, gravação e reconhecimento
        self.audio_config = servicos_voz.carregar_config_audio(self.store.directory)
        self._tp_target_h = None   # espaço vertical disponível (fit_to_viewport)
        self._tp_drag = None       # estado do arraste da alça
        self._tp_anchor = None     # posição de leitura a preservar ao redimensionar
        self.tp_height_frac, self.tp_width_frac = self._tp_saved_fractions()
        self.selected_microphone = self.audio_config.get("microphone", "")
        self.engine = servicos_voz.AudioEngine(self)
        self.engine.levels.connect(self._store_audio_level)
        self.engine.state_changed.connect(self._engine_state_changed)
        self.engine.voice_changed.connect(self._voice_changed)
        self.engine.time_changed.connect(self._update_recording_time)
        self.engine.recorded_pcm.connect(self._forward_audio)
        self.engine.error_occurred.connect(self._engine_error)
        self.engine.set_device(servicos_voz.encontrar_microfone(self.selected_microphone))
        if servicos_voz.AUDIO_CAPTURE_AVAILABLE:
            self.media_devices = QMediaDevices(self)
            self.media_devices.audioInputsChanged.connect(self._audio_inputs_changed)
        self.meter_columns = []
        self._meter_rms = -120.0      # maior nível recebido desde o último quadro
        self._meter_floor = -60.0
        self._meter_display = [-120.0, -120.0]
        self._meter_hold_until = 0.0
        self._meter_lit = [-1, -1]
        self.meter_timer = QTimer(self)
        self.meter_timer.setInterval(40)  # 25 quadros por segundo
        self.meter_timer.timeout.connect(self._refresh_meter)
        # Reconhecimento (processo separado, modelo mantido carregado)
        self.recognizer = servicos_voz.RecognizerClient(self)
        self.recognizer.state_changed.connect(self._recognizer_state)
        self.recognizer.live_metrics.connect(self._live_metrics_received)
        self.recognizer.words_received.connect(self._words_received)
        self.recognizer.stream_closed.connect(self._stream_closed)
        self.recognizer.file_result.connect(self._file_result)
        # montagem V2 em segundo plano (segunda passagem + refino das emendas)
        self._v2_jobs = {}
        self.recognizer.file_result.connect(self._v2_file_result)
        self.recognizer.windows_result.connect(self._v2_windows_result)
        self.recognizer.error_occurred.connect(self._recognizer_error)
        # Motor C: análise definitiva depois de "Encerrar Sessão" (montagem V3)
        self._v3_jobs = {}
        # Motor A (somente visual): Vosk restrito ao roteiro, CPU, blocos de 100 ms.
        # Reserva automática: Whisper base na GPU (acompanhador anterior).
        if self.audio_config.get("motor_visual", "vosk") == "vosk" and servicos_voz.motor_vosk_disponivel():
            self.fast_tracker = servicos_voz.VoskTrackerClient(self)
        else:
            self.fast_tracker = servicos_voz.FastTrackerClient(self)
        self.fast_tracker.fast_words.connect(self._fast_words_received)
        self.fast_tracker.error_occurred.connect(self._fast_tracker_error)
        self.fast_tracking_enabled = bool(self.audio_config.get("acompanhamento_rapido", True))
        # Modo de detecção de voz (Fase F): só a detecção e a escala do medidor
        self.engine.set_detection_mode(self.audio_config.get("modo_voz", "normal"))
        # Teleprompter / acompanhamento da leitura
        self.tp_tokens = []
        self.tp_units = []
        self.tp_states = {}
        self.tp_current_token = None
        # Posição VISUAL antecipada (hipóteses provisórias); a posição
        # confirmada continua sendo aligner.cursor. Nunca entra na montagem.
        self.tp_preview_unit = None
        self.tp_fast_unit = None       # posição do acompanhamento rápido (só visual)
        self._unit_times = {}          # unidade -> fim da palavra no áudio (medição)
        self._visual_last = 0          # última posição visual medida
        self._tentativa = 1            # tentativa de leitura (medição por tentativa)
        self.tp_visual_retake = None   # retomada vista pelo acompanhamento rápido (só visual)
        self._tentativa_inicio = 0.0
        self._voice_spans = []         # [início, fim] com voz detectada (tempo da gravação)
        self._fast_frases = {}         # frase do Motor A -> posição visual no início dela
        # Continuidade persistente (04_PROJETOS/<projeto>/continuidade.json)
        self.continuity = None
        self.continuity_file = None
        self.tp_prior_units = set()    # unidades lidas em sessões anteriores (confirmadas)
        self.tp_resume_unit = None     # próxima palavra a narrar ao continuar
        self.continuity_timer = QTimer(self)
        self.continuity_timer.setInterval(10000)
        self.continuity_timer.timeout.connect(self._continuity_autosave)
        self._live_msg = {}
        self._backlog_growth = 0
        self.aligners = {}             # índice do relato -> ReadingAligner
        self.manual_scroll_until = 0.0
        self.scroll_animation = None
        # Sessão de gravação
        self.session = None
        self.recording_project_id = None

        # Sem rolagem própria: a página rola na área principal da janela
        # (MainWindow.main_scroll), junto com o cabeçalho. O menu fica fixo.
        self.outer_scroll = None
        content_layout = QVBoxLayout(self)
        content_layout.setContentsMargins(px(22), px(14), px(22), px(16))
        content_layout.setSpacing(px(12))
        content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.content = self

        title = QLabel("Estúdio de Gravação")
        title.setObjectName("PageTitle")
        heading_icon(content_layout,title,"mic",px(24))

        top = QHBoxLayout()
        top.setSpacing(px(12))

        # CÂMERA / MINI-PLAYER
        camera = Panel()
        camera.setMinimumHeight(px(440))
        self.studio_camera_panel = camera
        # largura proporcional (sem mínimo imposto pelo conteúdo): evita
        # barra de rolagem horizontal em monitores menores
        camera.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        camera_footer = QHBoxLayout()
        self.studio_camera_footer = camera_footer
        self.camera_status = QLabel("AGUARDANDO CÂMERA")
        self.camera_status.setObjectName("WaitingBadge")
        self.camera_status.setWordWrap(True)
        # Estado fica em linha própria para não comprimir a prévia. 
        camera_config=QPushButton();camera_config.icon_only('gear');camera_config.setToolTip('Configurar Câmera');camera_config.setFixedSize(px(32),px(32))
        def camera_options():
            settings=QSettings(); dialog=QDialog(self);dialog.setWindowTitle('Configurar Câmera');form=QFormLayout(dialog)
            fields=[]
            for key,label,values,default in [('aspect','Proporção',['16:9','4:3','9:16'],'16:9'),('resolution','Resolução',['1080p','720p','2160p'],'1080p'),('fps','Quadros por segundo',['30','60'],'60')]:
                combo=QComboBox();combo.addItems(values);combo.setCurrentText(settings.value('camera/'+key,default));form.addRow(label,combo);fields.append((key,combo))
            ok=QPushButton('Aplicar');ok.clicked.connect(dialog.accept);form.addRow(ok)
            if dialog.exec()==QDialog.DialogCode.Accepted:
                for key,combo in fields:settings.setValue('camera/'+key,combo.currentText())
                self.camera_bottom_label.setText(' | '.join(c.currentText() for _,c in fields)+' FPS • Captura real ainda não conectada')
        camera_config.clicked.connect(camera_options);camera_footer.addWidget(camera_config)
        self.back_to_camera_button = QPushButton("←  Voltar para Câmera")
        self.back_to_camera_button.setObjectName("SecondaryButton")
        self.back_to_camera_button.setVisible(False)
        self.back_to_camera_button.clicked.connect(self.return_to_camera)
        self.camera_config_button = camera_config

        self.camera_stack = QStackedWidget()
        self.camera_stack.setMinimumHeight(px(350))
        self.camera_stack.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
        self.camera_preview = QFrame()
        self.camera_preview.setObjectName("CameraPreview")
        preview_layout = QVBoxLayout(self.camera_preview)
        preview_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_icon = label_icon("video",size=px(48))
        preview_icon.setObjectName("PreviewIcon")
        preview_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_text = QLabel("CÂMERA — AGUARDANDO CONEXÃO")
        preview_text.setObjectName("PreviewText")
        preview_text.setWordWrap(True)
        preview_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_layout.addWidget(preview_icon,0,Qt.AlignmentFlag.AlignHCenter)
        preview_layout.addWidget(preview_text)
        self.camera_stack.addWidget(self.camera_preview)

        if MULTIMEDIA_AVAILABLE and QVideoWidget is not None:
            self.video_widget = QVideoWidget()
            self.video_widget.setObjectName("VideoPreview")
            self.video_widget.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
            self.camera_stack.addWidget(self.video_widget)
            self.player = QMediaPlayer(self)
            self.audio_output = QAudioOutput(self)
            self.player.setAudioOutput(self.audio_output)
            self.player.setVideoOutput(self.video_widget)
            self.player.positionChanged.connect(self.update_player_position)
            self.player.durationChanged.connect(self.update_player_duration)
        else:
            self.video_widget = None

        camera.panel_layout.addWidget(self.camera_stack, 1)
        camera_bottom = QHBoxLayout()
        self.camera_bottom_label = QLabel(camera_caption())
        self.camera_bottom_label.setObjectName("Muted");self.camera_bottom_label.setWordWrap(True);self.camera_bottom_label.setMinimumHeight(px(35));self.camera_bottom_label.setStyleSheet("background:#26333e;padding:5px;border-radius:4px;")
        camera_footer.insertWidget(0, self.camera_bottom_label, 1)
        camera_footer.insertWidget(1, self.camera_status)
        camera_footer.addWidget(self.back_to_camera_button)
        self.player_controls = QWidget()
        player_controls_layout = QHBoxLayout(self.player_controls)
        player_controls_layout.setContentsMargins(0, 0, 0, 0)
        player_controls_layout.setSpacing(px(7))
        self.player_play_button = QPushButton("Ⅱ")
        self.player_play_button.setObjectName("PlayButton")
        self.player_play_button.setToolTip("Reproduzir / pausar")
        self.player_play_button.clicked.connect(self.toggle_player)
        self.player_stop_button = QPushButton("■")
        self.player_stop_button.setObjectName("PlayButton")
        self.player_stop_button.setToolTip("Parar vídeo")
        self.player_stop_button.clicked.connect(self.stop_player)
        self.player_slider = QSlider(Qt.Orientation.Horizontal)
        self.player_slider.setObjectName("PlayerSlider")
        self.player_slider.setRange(0, 0)
        self.player_slider.sliderMoved.connect(self.seek_player)
        self.player_time_label = QLabel("00:00 / 00:00")
        self.player_time_label.setObjectName("Muted")
        player_controls_layout.addWidget(self.player_play_button)
        player_controls_layout.addWidget(self.player_stop_button)
        player_controls_layout.addWidget(self.player_slider, 1)
        player_controls_layout.addWidget(self.player_time_label)
        self.player_controls.setVisible(False)
        camera_bottom.addWidget(self.player_controls, 2)
        camera.panel_layout.addLayout(camera_footer)
        camera.panel_layout.addLayout(camera_bottom)

        # ÁUDIO
        audio = Panel()
        audio_title=QLabel("Áudio"); audio_title.setObjectName("PanelTitle"); audio_header=QHBoxLayout();audio_header.addWidget(label_icon('headphones'));audio_header.addWidget(audio_title,1);audio.panel_layout.addLayout(audio_header)
        audio.setMinimumWidth(px(235))
        self.studio_audio_panel = audio
        audio.setMinimumHeight(0)
        self.audio_device_label = QLabel("Aguardando dispositivo")
        self.audio_device_label.setObjectName("Muted")
        self.audio_device_label.setWordWrap(True)
        self.audio_device_label.setFixedHeight(px(24))
        self.audio_device_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        audio.panel_layout.addWidget(self.audio_device_label)

        meter = QWidget()
        meter_layout = QVBoxLayout(meter)
        meter_layout.setContentsMargins(0, px(4), 0, px(4))
        meter_layout.setSpacing(px(5))
        meter.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for _ in range(2):
            column = QWidget()
            col_layout = QHBoxLayout(column)
            col_layout.setContentsMargins(0, 0, 0, 0)
            col_layout.setSpacing(px(4))
            segments = []
            for _ in range(9):
                segment = QFrame()
                segment.setObjectName("MeterInactive")
                segment.setFixedHeight(px(8))
                col_layout.addWidget(segment)
                segments.insert(0, segment)
            self.meter_columns.append(segments)
            meter_layout.addWidget(column, 1)
        audio.panel_layout.addWidget(meter, 0)
        self.audio_status_label = QLabel("●  Sem sinal de áudio")
        self.audio_status_label.setObjectName("Muted")
        self.audio_status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.audio_status_label.setWordWrap(True)
        # alturas fixas: mudanças de texto nunca movem as caixas
        self.audio_status_label.setFixedHeight(px(34))
        self._audio_status_style = None
        audio.panel_layout.addWidget(self.audio_status_label)
        self.audio_level_label = QLabel("— dBFS")
        self.audio_level_label.setObjectName("Muted")
        self.audio_level_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.audio_level_label.setWordWrap(True)
        self.audio_level_label.setFixedHeight(px(36))
        self.audio_level_label.hide()
        # Modo de detecção de voz + calibração do ruído (Fase F)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(px(5))
        self.voice_mode_combo = QComboBox()
        self.voice_mode_combo.setToolTip(
            "Sensibilidade da detecção de voz (indicadores e acompanhamento visual).\n"
            "Não altera o áudio gravado nem o reconhecimento usado na montagem.")
        for key, cfg in servicos_voz.AudioEngine.MODOS_DETECCAO.items():
            if key in ("normal", "sussurro") or key == self.engine.detection_mode:
                self.voice_mode_combo.addItem({"normal": "Voz Normal", "sussurro": "Sussurro"}.get(key, cfg["rotulo"]), key)
        self.voice_mode_combo.setMinimumHeight(px(34))
        self.voice_mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.voice_mode_combo.ensurePolished()
        self.voice_mode_combo.setMinimumWidth(self.voice_mode_combo.sizeHint().width() + px(8))
        index = self.voice_mode_combo.findData(self.engine.detection_mode)
        self.voice_mode_combo.setCurrentIndex(max(0, index))
        self.voice_mode_combo.currentIndexChanged.connect(self.change_voice_mode)
        mode_row.addWidget(self.voice_mode_combo, 1)
        self.calibrate_button = QPushButton("Calibrar")
        self.calibrate_button.setObjectName("SmallRedButton")
        self.calibrate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.calibrate_button.setToolTip("Mede o ruído de fundo: fique em silêncio por 3 segundos.")
        self.calibrate_button.clicked.connect(self.calibrate_noise)
        mode_row.addWidget(self.calibrate_button)
        audio.panel_layout.addLayout(mode_row)
        configure_mic = QPushButton("⚙  Configurar Microfone")
        configure_mic.setObjectName("SmallRedButton")
        configure_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        configure_mic.clicked.connect(self.configure_microphone)
        configure_mic.icon_only("gear");configure_mic.setToolTip("Configurar Microfone");configure_mic.setFixedSize(px(32),px(32));audio_header.addWidget(configure_mic)

        audio.ensurePolished()
        audio.panel_layout.activate()
        audio.setMinimumWidth(max(px(285), audio.panel_layout.sizeHint().width() + px(24)))

        # HISTÓRIAS DO PROJETO
        stories = Panel()
        stories.setMinimumWidth(px(285))
        stories.setMinimumHeight(px(270))
        self.studio_stories_panel = stories
        stories_header = QHBoxLayout()
        stories_title = QLabel("Histórias da Sessão")
        stories_header.addWidget(label_icon("file",size=px(18)))
        stories_title.setObjectName("PanelTitle")
        stories_header.addWidget(stories_title, 1)
        load_project = QPushButton("▰  Carregar Projeto")
        load_project.setObjectName("SmallRedButton")
        load_project.clicked.connect(self.load_project_dialog)
        stories.panel_layout.addLayout(stories_header)
        stories.panel_layout.addWidget(load_project)
        self.project_name_label = QLabel("Nenhum projeto carregado")
        self.project_name_label.setObjectName("Muted")
        stories.panel_layout.addWidget(self.project_name_label)
        self.story_list_widget = QWidget()
        self.story_list_layout = QVBoxLayout(self.story_list_widget)
        self.story_list_layout.setContentsMargins(0, 0, 0, 0)
        self.story_list_layout.setSpacing(px(7))
        self.story_list_layout.addStretch()
        self.story_scroll = QScrollArea()
        self.story_scroll.setObjectName("SessionStoryScroll")
        self.story_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.story_scroll.setWidgetResizable(True)
        self.story_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.story_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.story_scroll.setStyleSheet("QScrollArea#SessionStoryScroll{background:transparent;border:none;} QScrollArea#SessionStoryScroll QScrollBar:vertical{width:6px;background:#26343e;margin:0;} QScrollArea#SessionStoryScroll QScrollBar::handle:vertical{background:#ce4a51;min-height:22px;border-radius:3px;} QScrollArea#SessionStoryScroll QScrollBar::add-line:vertical,QScrollArea#SessionStoryScroll QScrollBar::sub-line:vertical{height:0px;}")
        self.story_scroll.setWidget(self.story_list_widget)
        stories.panel_layout.addWidget(self.story_scroll, 1)
        camera.setMinimumHeight(px(500))
        audio.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        stories.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(px(12))
        side_layout.addWidget(audio, 0)
        side_layout.addWidget(stories, 1)
        self.studio_side_panel = side
        top.addWidget(camera, 7)
        top.addWidget(side, 3)
        content_layout.addLayout(top, 0)

        # ESTRUTURA DA GRAVAÇÃO
        stages_panel = Panel("Estrutura da Gravação")
        stages_panel.setMinimumHeight(px(112))
        self.stages_layout = QHBoxLayout()
        self.stages_layout.setSpacing(px(10))
        stages_panel.panel_layout.addLayout(self.stages_layout)
        content_layout.addWidget(stages_panel)

        # ACOMPANHAMENTO DO TEXTO (horizontal, acima) + TELEPROMPTER (largura total)
        reading = Panel()
        reading.setMinimumHeight(px(TELEPROMPTER_ALTURA_MINIMA))  # altura: fit_to_viewport / alça manual
        reading_header = QHBoxLayout()
        reading_title = QLabel("Teleprompter — aguardando projeto")
        reading_header.addWidget(label_icon("file",size=px(18)))
        reading_title.setObjectName("PanelTitle")
        self.reading_title = reading_title
        self.paragraph_counter = QLabel("Parágrafo 0 de 0")
        self.paragraph_counter.setObjectName("AccentText")
        reading_header.addWidget(reading_title, 1)
        self.fast_tracking_check = QCheckBox("Acompanhamento rápido")
        self.fast_tracking_check.setToolTip(
            "Destaque palavra por palavra com um reconhecedor leve restrito ao texto do roteiro "
            "(processador, sem placa de vídeo). Somente visual: a montagem final é feita "
            "depois, pela análise definitiva da gravação completa.")
        self.fast_tracking_check.setChecked(self.fast_tracking_enabled)
        self.fast_tracking_check.toggled.connect(self.toggle_fast_tracking)
        reading_header.addWidget(self.fast_tracking_check)
        reading_header.addSpacing(px(14))
        reading_header.addWidget(self.paragraph_counter)
        reading.panel_layout.addLayout(reading_header)

        self.teleprompter = QTextBrowser()
        self.teleprompter.setObjectName("Teleprompter")
        self.teleprompter.setOpenExternalLinks(False)
        self.teleprompter.setMinimumHeight(px(110))  # permite reduzir pela alça (painel mínimo limita)
        self.teleprompter.setHtml(
            "<div style='color:#AAB5C0;text-align:center;padding:35px;'>"
            "Carregue um projeto para visualizar os relatos aqui."
            "</div>"
        )
        # Movimentação manual (roda do mouse / barra) suspende a rolagem automática
        self.teleprompter.viewport().installEventFilter(self)
        self.teleprompter.verticalScrollBar().actionTriggered.connect(lambda _action: self._manual_scroll_started())
        teleprompter_row = QHBoxLayout()
        teleprompter_row.addWidget(self.teleprompter, 1)
        paragraph_controls = QVBoxLayout()
        paragraph_controls.setSpacing(px(7))
        previous_paragraph = QPushButton("▲")
        previous_paragraph.setObjectName("ArrowButton")
        previous_paragraph.setToolTip("Rolar o texto para cima (segure para rolar continuamente)")
        previous_paragraph.setAutoRepeat(True)
        previous_paragraph.setAutoRepeatDelay(350)
        previous_paragraph.setAutoRepeatInterval(140)
        previous_paragraph.clicked.connect(lambda: self.move_teleprompter(-1))
        next_paragraph = QPushButton("▼")
        next_paragraph.setObjectName("ArrowButton")
        next_paragraph.setToolTip("Rolar o texto para baixo (segure para rolar continuamente)")
        next_paragraph.setAutoRepeat(True)
        next_paragraph.setAutoRepeatDelay(350)
        next_paragraph.setAutoRepeatInterval(140)
        next_paragraph.clicked.connect(lambda: self.move_teleprompter(1))
        self.scroll_up_button = previous_paragraph
        self.scroll_down_button = next_paragraph
        paragraph_controls.addWidget(previous_paragraph)
        paragraph_controls.addWidget(next_paragraph)
        paragraph_controls.addStretch()
        teleprompter_row.addLayout(paragraph_controls)
        reading.panel_layout.addLayout(teleprompter_row, 1)
        self.voice_scroll_label = QLabel(
            "◌  Rolagem automática pela voz: ativa durante a gravação. Setas e roda do mouse rolam o texto manualmente."
        )
        self.voice_scroll_label.setObjectName("Muted")
        self.voice_scroll_label.setWordWrap(True)
        # Linha inferior: aviso de rolagem + alça de redimensionamento (canto
        # inferior direito). A alça muda só as dimensões do painel.
        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(px(6))
        bottom_row.addWidget(self.voice_scroll_label, 1)
        self.tp_resize_grip = ResizeGrip(self._tp_resize_start, self._tp_resize_drag,
                                         self._tp_resize_end, self._tp_resize_reset, reading)
        bottom_row.addWidget(self.tp_resize_grip, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        reading.panel_layout.addLayout(bottom_row)
        self.reading_panel = reading

        # Os mesmos widgets do painel vertical aprovado, em três blocos lado a
        # lado. Larguras proporcionais fixas (não dependem do texto) e alturas
        # fixas: mensagens novas nunca movem o teleprompter.
        narration = Panel("Acompanhamento do Texto")
        narration.setFixedHeight(px(246))

        def block(stretch):
            widget = QWidget()
            widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            layout = QVBoxLayout(widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(px(6))
            blocks.addWidget(widget, stretch)
            return layout

        blocks = QHBoxLayout()
        blocks.setSpacing(px(18))
        left, center, right = block(4), block(5), block(3)

        # BLOCO ESQUERDO: status, reconhecimento, progresso, contador, "Ouvindo"
        self.narration_indicator = QLabel("●  Aguardando gravação")
        self.narration_indicator.setObjectName("NarrationWaiting")
        self.narration_indicator.setWordWrap(True)
        self.narration_indicator.setFixedHeight(px(46))
        left.addWidget(self.narration_indicator)
        self.recognizer_status_label = QLabel("Reconhecimento: inativo")
        self.recognizer_status_label.setObjectName("Muted")
        self.recognizer_status_label.setWordWrap(True)
        self.recognizer_status_label.setFixedHeight(px(36))
        self.recognizer_status_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        left.addWidget(self.recognizer_status_label)
        self.reading_progress = QProgressBar()
        self.reading_progress.setObjectName("PlanningProgress")
        self.reading_progress.setRange(0, 100)
        self.reading_progress.setTextVisible(False)
        left.addWidget(self.reading_progress)
        self.reading_progress_label = QLabel("Leitura: 0 de 0 palavras")
        self.reading_progress_label.setObjectName("Muted")
        self.reading_progress_label.setFixedHeight(px(20))
        left.addWidget(self.reading_progress_label)
        self.heard_label = QLabel("")
        self.heard_label.setObjectName("Muted")
        self.heard_label.setWordWrap(True)
        self.heard_label.setFixedHeight(px(40))
        self.heard_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        left.addWidget(self.heard_label)
        left.addStretch()

        # BLOCO CENTRAL: histórico completo das ocorrências (rolagem própria)
        events_title = QLabel("Ocorrências da sessão")
        events_title.setObjectName("PanelTitle")
        center.addWidget(events_title)
        self.events_list = QListWidget()
        self.events_list.setObjectName("ProjectPicker")
        self.events_list.setWordWrap(True)
        self.events_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.events_list.viewport().installEventFilter(self)
        center.addWidget(self.events_list, 1)

        # BLOCO DIREITO: revisão e legendas
        self.review_label = QLabel("")
        self.review_label.setObjectName("Muted")
        self.review_label.setWordWrap(True)
        self.review_label.setFixedHeight(px(58))
        self.review_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        right.addWidget(self.review_label)
        self.add_status_legend(right, "#21D45A", "Prosseguindo normalmente")
        self.add_status_legend(right, "#F0A12B", "Regravando uma frase")
        self.add_status_legend(right, "#36A8FF", "Retomando após interrupção")
        right.addStretch()

        narration.panel_layout.addLayout(blocks, 1)
        self.narration_panel = narration
        narration.installEventFilter(self)  # largura disponível p/ o teleprompter
        content_layout.addWidget(narration)
        content_layout.addWidget(reading)

        # "Últimas Gravações" e "Transcrição da Gravação" foram removidos da
        # tela a pedido do usuário. Os dados (WAV, transcrições, sessões e o
        # histórico 'recordings' do projeto) continuam sendo salvos.
        self.recording_rows_layout = None

        # CONTROLES INFERIORES
        controls = QHBoxLayout()
        self.session_status_label = QLabel("")
        self.session_status_label.setObjectName("Muted")
        self.session_status_label.setWordWrap(True)
        content_layout.addWidget(self.session_status_label)
        controls.addStretch(1)
        start = QPushButton("◉  Iniciar Gravação")
        start.setObjectName("PrimaryButton")
        start.setMinimumHeight(px(58))
        start.clicked.connect(self.start_recording)
        pause = QPushButton("Ⅱ  Pausar")
        pause.setObjectName("SecondaryButton")
        pause.setMinimumHeight(px(58))
        pause.clicked.connect(self.toggle_pause_recording)
        pause.setEnabled(False)
        finish = QPushButton("■  Encerrar Sessão")
        finish.setObjectName("SecondaryButton")
        finish.setMinimumHeight(px(58))
        finish.clicked.connect(self.finish_recording)
        finish.setEnabled(False)
        reset = QPushButton("↺  Reiniciar do Zero")
        reset.setObjectName("SecondaryButton")
        reset.setMinimumHeight(px(58))
        reset.setToolTip("Volta o progresso deste relato ao início (pede confirmação; nenhuma gravação é apagada)")
        reset.clicked.connect(self.reset_story_progress)
        reset.setEnabled(False)
        self.start_button = start
        self.pause_button = pause
        self.finish_button = finish
        self.reset_button = reset
        controls.addWidget(start, 6)
        controls.addWidget(pause, 4)
        controls.addWidget(finish, 4)
        controls.addWidget(reset, 3)
        controls.addStretch(1)
        content_layout.addLayout(controls)

        self.update_microphone_label()
        self.meter_timer.start()
        self.refresh_recordings()
        self.refresh_stories()
        self.refresh_stages()

    def add_status_legend(self, panel, color, text):
        row = QHBoxLayout()
        dot = QLabel("●")
        dot.setStyleSheet(f"color:{color};font-size:{px(17)}px;font-weight:bold;")
        label = QLabel(text)
        label.setObjectName("Muted")
        label.setWordWrap(True)
        row.addWidget(dot)
        row.addWidget(label, 1)
        layout = getattr(panel, "panel_layout", panel)  # Panel ou layout de destino
        layout.addLayout(row)

    def set_project(self, project):
        same = bool(self.current_project and project and self.current_project.get("id") == project.get("id"))
        if self.session is not None and not same:
            return  # durante a sessão o projeto não é trocado
        self.current_project = project
        if not same:
            self.selected_section_index = 0
        if self.session is None:
            self.aligners = {}  # o texto pode ter mudado: o acompanhamento recomeça
            self._continuity_load()
        self.visible_paragraph_start = 0
        self.refresh_stories()
        self.refresh_stages()
        self.refresh_teleprompter()
        self.refresh_recordings()

    def load_project_dialog(self):
        if self.session is not None:
            QMessageBox.information(self, "Gravação em andamento", "Encerre a sessão atual antes de carregar outro projeto.")
            return
        projects = self.store.all()
        if not projects:
            QMessageBox.information(
                self,
                "Nenhum projeto salvo",
                "Crie e salve um episódio na Home antes de carregá-lo para gravação.",
            )
            return
        dialog = LoadProjectDialog(projects, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            project = self.store.get(dialog.selected_project_id())
            if project:
                self.set_project(project)

    def refresh_stories(self):
        clear_layout(self.story_list_layout)
        self.story_buttons = []
        self.story_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.story_scroll.verticalScrollBar().setValue(0)
        if not self.current_project:
            self.story_scroll.setMinimumHeight(0)
            label = QLabel("Carregue um episódio para inserir seus relatos nesta sessão.")
            label.setObjectName("Muted")
            label.setWordWrap(True)
            self.story_list_layout.addWidget(label)
            self.project_name_label.setText("Nenhum projeto carregado")
            self.story_list_layout.addStretch()
            return

        self.project_name_label.setText(self.current_project.get("title", "Projeto"))
        sections = self.current_project.get("sections", [])
        for index, section in enumerate(sections):
            count = len(split_paragraphs(section_text(section)))
            button = StorySelectButton(section.get("title", f"Relato {index + 1}"), count)
            button.setChecked(index == self.selected_section_index)
            button.clicked.connect(lambda checked=False, i=index: self.select_section(i))
            self.story_list_layout.addWidget(button)
            self.story_buttons.append(button)
        self.story_list_layout.addStretch()
        if sections:
            # A lista tem altura minima limitada a quatro cartoes, nunca a todos.
            visible = self.story_buttons[:4]
            height = sum(max(b.minimumHeight(), b.sizeHint().height()) for b in visible)
            height += max(0, len(visible)-1)*self.story_list_layout.spacing()
            self.story_scroll.setMinimumHeight(height)
            self.story_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if len(sections)>4 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.select_section(min(self.selected_section_index, len(sections) - 1))

    def refresh_stages(self):
        clear_layout(self.stages_layout)
        self.stage_buttons = []
        stage_specs = [("▶", "Início", "Tela cheia", None)]
        if self.current_project:
            for index, section in enumerate(self.current_project.get("sections", [])):
                count = len(split_paragraphs(section_text(section)))
                stage_specs.append(("▣", section.get("title", f"Relato {index + 1}"), f"{count} parágrafo(s)", index))
        stage_specs.append(("⚑", "Final", "Tela cheia", None))

        for position, (icon, name, detail, section_index) in enumerate(stage_specs):
            button = QPushButton()
            button.setProperty("edgeStage", section_index is None)
            button.setObjectName("EdgeStage" if section_index is None else "ActiveStage" if section_index == self.selected_section_index else "StageButton")
            button.setMinimumHeight(px(68))
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            button_layout = QVBoxLayout(button)
            button_layout.setContentsMargins(px(4), px(4), px(4), px(4))
            main_line = QLabel(name)
            main_line.setObjectName("StageMain")
            main_line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            main_line.setWordWrap(True)
            main_line.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            main_line.setToolTip(name)
            detail_line = QLabel(detail)
            detail_line.setObjectName("StageDetail")
            detail_line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            main_row=QHBoxLayout();main_row.setContentsMargins(0,0,0,0)
            main_row.setSpacing(px(3))
            symbol=label_icon("play" if icon=="▶" else "flag" if icon=="⚑" else "file",size=px(14))
            main_row.addWidget(symbol,0,Qt.AlignmentFlag.AlignVCenter)
            main_row.addWidget(main_line,1)
            main_row.addSpacing(px(14))  # contrapeso do icone: texto centralizado
            button_layout.addLayout(main_row,1)
            button_layout.addWidget(detail_line)
            if section_index is not None:
                button.clicked.connect(lambda checked=False, i=section_index: self.select_section(i))
            else:
                button.clicked.connect(lambda checked=False, p=position: self.select_non_story_stage(p))
            self.stages_layout.addWidget(button, 1)
            self.stage_buttons.append(button)

    def select_non_story_stage(self, position):
        for index, button in enumerate(self.stage_buttons):
            button.setObjectName(("ActiveEdgeStage" if index == position else "EdgeStage") if button.property("edgeStage") else ("ActiveStage" if index == position else "StageButton"))
            button.style().unpolish(button)
            button.style().polish(button)

    def select_section(self, index):
        if not self.current_project:
            return
        sections = self.current_project.get("sections", [])
        if not (0 <= index < len(sections)):
            return
        changed = index != self.selected_section_index
        self.selected_section_index = index
        self.visible_paragraph_start = 0
        for i, button in enumerate(self.story_buttons):
            button.setChecked(i == index)
        if self.session is not None and changed and not self.session.get("finalizing"):
            # trocar de relato durante a sessão: as palavras seguintes são
            # comparadas com o novo texto (roteamento pelo tempo da gravação)
            self._continuity_autosave()  # guarda o relato anterior antes de trocar
            self.session["sections"].append({"indice": index, "inicio": round(self.engine.seconds, 3)})
            self._log_event(f"Relato alterado para “{sections[index].get('title', 'Relato')}”", "#AAB5C0")
            self.recognizer.command("config", hotwords=self._hotwords())
            self._reset_visual_tracking()
            self._fast_tracker_script()
        self.refresh_teleprompter()
        self.refresh_stages()
        if self.session is None:
            self._set_recording_ui("parado")  # botão conforme o progresso do relato

    # ------------------------------------------------------------------
    # Teleprompter: texto completo, destaque por palavra e rolagem
    # ------------------------------------------------------------------
    def _section_reference(self, index):
        """(seção, texto, tokens, unidades) do relato indicado."""
        sections = self.current_project.get("sections", []) if self.current_project else []
        if not sections:
            return None, "", [], []
        index = min(max(0, index), len(sections) - 1)
        section = sections[index]
        text, tokens, units = alinhamento_leitura.preparar_referencia(split_paragraphs(section_text(section)))
        return section, text, tokens, units

    # ------------------------------------------------------------------
    # Continuidade persistente (somente posições CONFIRMADAS)
    # ------------------------------------------------------------------
    def _continuity_load(self):
        self.continuity = self.continuity_file = None
        if not self.current_project:
            return
        try:
            folder = servicos_voz.pasta_gravacoes(self.current_project).parent
            self.continuity_file = continuidade.caminho_arquivo(folder)
            self.continuity = continuidade.carregar(self.continuity_file)
        except OSError:
            servicos_voz.LOG.exception("Carregar continuidade")

    def _continuity_save(self):
        if self.continuity is None or self.continuity_file is None:
            return
        try:
            continuidade.salvar(self.continuity_file, self.continuity)
        except OSError:
            servicos_voz.LOG.exception("Salvar continuidade")

    def _continuity_entry(self, index=None):
        if self.continuity is None or not self.current_project:
            return None
        index = self.selected_section_index if index is None else index
        section, _text, _tokens, units = self._section_reference(index)
        if section is None or not units:
            return None
        reference = [u["n"] for u in units]
        return continuidade.relato(self.continuity, section.get("id") or f"indice-{index}",
                                   continuidade.hash_roteiro(reference), len(reference))

    def _load_resume_state(self):
        """Progresso de sessões anteriores do relato exibido (camada visual) e
        a próxima palavra a narrar. Nunca usa prévias."""
        self.tp_prior_units, self.tp_resume_unit = set(), None
        entry = self._continuity_entry()
        if entry is None or not self.tp_units:
            return
        reference = [u["n"] for u in self.tp_units]
        if continuidade.roteiro_alterado(entry, continuidade.hash_roteiro(reference)):
            return  # o texto mudou: a decisão é pedida ao iniciar a gravação
        self.tp_prior_units = {u for u in continuidade.unidades_lidas(entry) if u < len(self.tp_units)}
        if entry["estado"] == "em_andamento" and entry["proxima_unidade"] < len(self.tp_units):
            self.tp_resume_unit = entry["proxima_unidade"]

    def _confirmed_base(self, aligner):
        """Posição confirmada para o destaque: ao continuar um relato, a
        próxima palavra salva vale até a 1ª palavra desta sessão ser confirmada."""
        cursor = aligner.cursor if aligner is not None else 0
        if self.tp_resume_unit is not None and (aligner is None or not aligner.iniciou):
            return max(cursor, self.tp_resume_unit)
        return cursor

    def _continuity_autosave(self):
        """Durante a gravação: guarda o alcance CONFIRMADO ao vivo (proteção
        contra queda). O registro definitivo é feito ao encerrar a sessão."""
        session = self.session
        if session is None or self.continuity is None or session.get("project_id") != (
                self.current_project or {}).get("id"):
            return
        for index, aligner in self.aligners.items():
            if not aligner.iniciou:
                continue
            entry = self._continuity_entry(index)
            if entry is None:
                continue
            read = [u for u in range(aligner.n) if aligner.lidas[u]]
            continuidade.marcar_em_andamento(entry, session["id"], session["path"], aligner.max_cursor, read,
                                             self.teleprompter.verticalScrollBar().value())
        self._continuity_save()

    def _continuity_register(self, session, aligners, sections_data, montage):
        """Sessão encerrada: registra as unidades confirmadas pelo alinhamento
        final e gera a montagem consolidada quando há mais de uma sessão."""
        if self.continuity is None:
            return
        registered = set()
        for index, aligner in aligners.items():
            entry = self._continuity_entry(index)
            if entry is None:
                continue
            read = [u for u in range(aligner.n) if aligner.lidas[u]]
            if not read:
                continue
            continuidade.registrar_sessao(
                entry, session["id"], session["path"], str(servicos_voz.caminho_sessao_json(session["path"])),
                montage, read, session.get("duration", 0.0), session["started_at"].isoformat(timespec="seconds"))
            registered.add(entry["relato_id"])
            try:
                self._continuity_consolidate(index, entry, session, sections_data)
            except Exception:
                servicos_voz.LOG.exception("Montagem consolidada do relato %s", index)
                self._log_event("Montagem consolidada não gerada (ver log); montagens das sessões preservadas",
                                "#F0A12B")
            if entry["estado"] == "concluido":
                self._log_event("Relato concluído", "#21D45A")
        for entry in self.continuity["relatos"].values():
            pending = entry.get("sessao_em_andamento") or {}
            if pending.get("id") == session["id"] and entry["relato_id"] not in registered:
                entry["sessao_em_andamento"] = None  # sessão sem palavras confirmadas deste relato
                continuidade.recalcular(entry)
        self._continuity_save()

    def _continuity_consolidate(self, index, entry, session, sections_data):
        valid = [s for s in continuidade.sessoes_validas(entry)]
        if len(valid) < 2:
            return
        parts = []
        for item in valid:
            if item["id"] == session["id"]:
                relato = next((r for r in sections_data if r["indice"] == index), None)
            else:
                try:
                    data = json.loads(Path(item["sessao_json"]).read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                relato = next((r for r in data.get("relatos", []) if r.get("indice") == index), None)
            if relato and relato["composicao"]["segmentos"]:
                parts.append({"wav": item["wav"], "duracao_s": item.get("duracao_s"),
                              "composicao": relato["composicao"], "alinhamento": relato["alinhamento"]})
        if len(parts) < 2:
            return
        segments = continuidade.consolidar(json.loads(json.dumps(parts)))
        folder = Path(session["path"]).parent
        output = folder / f"relato_{index + 1}_consolidado_{datetime.now():%Y%m%d_%H%M%S}.wav"
        seconds = continuidade.renderizar_consolidado(segments, output)
        entry["consolidado"] = {"arquivo": str(output), "gerado_em": continuidade.agora(),
                                "sessoes": [i["id"] for i in valid], "duracao_s": round(seconds, 2),
                                "segmentos": segments}
        self._log_event(f"Montagem consolidada de {len(parts)} sessões: {output.name}", "#21D45A")

    # ------------------------------------------------------------------
    # Montagem V2 (segundo plano; não altera a V1 nem os originais)
    # ------------------------------------------------------------------
    V2_TIPOS = {"emenda_sem_pausa": "emenda sem pausa", "possivel_omissao": "possível omissão",
                "troca": "palavra trocada", "fala_fora_do_roteiro": "fala fora do roteiro",
                "tentativa_duvidosa": "tentativa duvidosa", "trecho_nao_lido": "trecho não lido",
                "corte_duvidoso": "corte duvidoso"}

    def _v2_start(self, session, sections_data):
        project = self.current_project
        if not sections_data or not project or session["project_id"] != project.get("id"):
            return
        sections = project.get("sections", [])
        relatos = [{"indice": d["indice"], "alinhamento": d["alinhamento"],
                    "paragrafos": split_paragraphs(section_text(sections[d["indice"]]))}
                   for d in sections_data if d["indice"] < len(sections)]
        if not relatos:
            return
        job = {"id": "v2:" + session["id"], "sessao_id": session["id"], "wav": session["path"],
               "relatos": relatos, "projeto_id": session["project_id"],
               "gravacao_id": session.get("recording_id"), "segunda": None, "lotes": None}
        self._v2_jobs[job["id"]] = job
        if self.recognizer.running:
            self._log_event("Montagem V2: segunda análise da gravação completa…", "#8FB3D9")
            self.recognizer.command("arquivo", id=job["id"], caminho=job["wav"])
            QTimer.singleShot(180000, lambda: self._v2_timeout(job["id"]))
        else:
            self._v2_finish(job, None, "reconhecedor indisponível: sem segunda passagem nem refino")

    def _v2_timeout(self, job_id):
        job = self._v2_jobs.get(job_id)
        if job is not None:
            self._v2_finish(job, None, "tempo esgotado na segunda análise")

    def _v2_file_result(self, message):
        job = self._v2_jobs.get(str(message.get("id")))
        if job is None:
            return
        if message.get("erro"):
            self._v2_finish(job, None, f"segunda passagem falhou: {message['erro']}")
            return
        job["segunda"] = message.get("palavras") or []
        # janelas das emendas: planejamento a seco (sem refino), mesmo algoritmo
        lotes = []

        def coletar(janelas):
            lotes.append([list(j) for j in janelas])
            return [[] for _ in janelas]
        try:
            montagem_v2.montar_sessao(job["wav"], job["relatos"], job["segunda"], gravar=False, refinador=coletar)
        except Exception:
            servicos_voz.LOG.exception("Montagem V2 (planejamento) %s", job["id"])
        job["lotes"] = lotes
        janelas = [j for lote in lotes for j in lote]
        if janelas and self.recognizer.running:
            self.recognizer.command("trechos", id=job["id"], caminho=job["wav"], janelas=janelas)
        else:
            self._v2_finish(job, None)

    def _v2_windows_result(self, message):
        job = self._v2_jobs.get(str(message.get("id")))
        if job is None:
            return
        if message.get("erro"):
            self._v2_finish(job, None, f"refino indisponível: {message['erro']}")
            return
        respostas, partes, k = message.get("janelas") or [], [], 0
        for lote in job["lotes"] or []:
            partes.append(respostas[k:k + len(lote)])
            k += len(lote)
        job["respostas"] = partes
        self._v2_finish(job, partes)

    @staticmethod
    def _v2_refinador_cache(janelas_salvas, respostas_salvas):
        """Refino a partir das respostas já guardadas (janelas iguais)."""
        mapa = {tuple(round(x, 3) for x in j): r for j, r in zip(janelas_salvas, respostas_salvas)}
        return lambda janelas: [mapa.get(tuple(round(x, 3) for x in j), []) for j in janelas]

    def _v2_finish(self, job, partes, nota=""):
        if self._v2_jobs.pop(job["id"], None) is None:
            return
        refinador = None
        if partes is not None:
            fila = iter(partes)
            refinador = lambda janelas: next(fila, [[] for _ in janelas])  # noqa: E731
        try:
            result = montagem_v2.montar_sessao(job["wav"], job["relatos"], job["segunda"], gravar=True,
                                               refinador=refinador)
            result.pop("_env", None)
            _w, _j, extra = montagem_v2.caminhos_sessao(job["wav"])
            janelas = [j for lote in job.get("lotes") or [] for j in lote]
            respostas = [r for parte in partes or [] for r in parte]
            servicos_voz.gravar_json(montagem_v2.caminho_livre(extra), {
                "arquivo": job["wav"], "gerado_em": datetime.now().isoformat(timespec="seconds"),
                "palavras": job["segunda"], "janelas": janelas, "respostas": respostas, "observacao": nota})
        except Exception:
            servicos_voz.LOG.exception("Montagem V2 %s", job["id"])
            self._log_event("Montagem V2 não gerada (ver log); a montagem anterior está preservada", "#F0A12B")
            return
        if not result.get("montagem"):
            self._log_event("Montagem V2: nenhum trecho do roteiro reconhecido", "#F0A12B")
            return
        revisar = [r for r in result["revisao"] if r.get("gravidade") != "info"]
        if job["gravacao_id"]:
            self._update_recording_entry(job["projeto_id"], job["gravacao_id"], montage_v2_path=result["montagem"],
                                         montage_v2_review=len(revisar))
        self._log_event(f"Montagem V2 pronta: {Path(result['montagem']).name}"
                        + (f" — {nota}" if nota else ""), "#21D45A")
        servicos_voz.LOG.info("Montagem V2 %s: %s (%s itens para revisar) %s", job["sessao_id"],
                              result["montagem"], len(revisar), nota)
        if revisar:
            listed = "; ".join(f"{self.V2_TIPOS.get(r['tipo'], r['tipo'])} em “{r.get('palavra', '')}” "
                               f"({servicos_voz.formatar_tempo(r.get('inicio') or 0)})" for r in revisar[:4])
            self.review_label.setText(f"⚠  Montagem V2 — revisar ({len(revisar)}): {listed}")
        else:
            self.review_label.setText("✓  Montagem V2 sem pendências de revisão.")
        for relato in job["relatos"]:
            try:
                self._v2_consolidate(relato["indice"], job)
            except Exception:
                servicos_voz.LOG.exception("Consolidado V2 do relato %s", relato["indice"])

    def _v2_consolidate(self, index, job):
        if self.continuity is None or not self.current_project or self.current_project.get("id") != job["projeto_id"]:
            return
        entry = self._continuity_entry(index)
        valid = continuidade.sessoes_validas(entry) if entry else []
        if len(valid) < 2:
            return
        paragrafos = next(r["paragrafos"] for r in job["relatos"] if r["indice"] == index)
        sessoes, refinadores = [], {}
        for item in valid:
            try:
                data = json.loads(Path(item["sessao_json"]).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            relato = next((r for r in data.get("relatos", []) if r.get("indice") == index), None)
            if not relato:
                continue
            extra = montagem_v2.caminhos_sessao(item["wav"])[2]
            cache = {}
            if extra.is_file():
                try:
                    cache = json.loads(extra.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    cache = {}
            sessoes.append({"wav": item["wav"], "alinhamento": relato["alinhamento"],
                            "paragrafos": paragrafos, "segunda": cache.get("palavras")})
            refinadores[str(item["wav"])] = self._v2_refinador_cache(cache.get("janelas") or [],
                                                                     cache.get("respostas") or [])
        if len(sessoes) < 2:
            return
        folder = Path(job["wav"]).parent
        output = folder / f"relato_{index + 1}_consolidado_v2_{datetime.now():%Y%m%d_%H%M%S}.wav"
        result = montagem_v2.consolidar(sessoes, index, output, refinadores)
        entry["consolidado_v2"] = {"arquivo": result["arquivo"], "gerado_em": continuidade.agora(),
                                   "sessoes": [i["id"] for i in valid], "duracao_s": result["duracao_s"],
                                   "segmentos": result["segmentos"],
                                   "revisao": [r for r in result["revisao"] if r.get("gravidade") != "info"]}
        self._continuity_save()
        self._log_event(f"Consolidado V2 de {len(sessoes)} sessões: {Path(result['arquivo']).name}", "#21D45A")

    # ------------------------------------------------------------------
    # Motor C — análise definitiva e montagem V3 (seleção positiva)
    # ------------------------------------------------------------------
    V3_TIPOS = dict(V2_TIPOS, som_sem_palavra="som sem palavra reconhecida", corte_com_som="corte com som",
                    palavra_duplicada="palavra duplicada")

    @staticmethod
    def _v3_definitive_file(wav):
        """Alinhamento definitivo mais recente de uma gravação (ou None)."""
        base = montagem_v3.caminhos_sessao(wav)[2]
        achados = sorted(base.parent.glob(base.stem + "*.json"), key=lambda p: p.stat().st_mtime)
        return achados[-1] if achados else None

    def _v3_start(self, session, sections_data):
        project = self.current_project
        if not sections_data or not project or session["project_id"] != project.get("id"):
            return
        sections = project.get("sections", [])
        wav = str(session["path"])
        duration = float(session.get("duration") or 0.0) or 1e9
        retomadas = [p["fim"] for p in session["pausas"] if p.get("fim") is not None]
        relatos, pedidos = [], []
        for data in sections_data:
            index = data["indice"]
            if index >= len(sections):
                continue
            paragrafos = split_paragraphs(section_text(sections[index]))
            relatos.append({"indice": index, "paragrafos": paragrafos, "alinhamento_vivo": data["alinhamento"],
                            "palavras_vivas": session["palavras"], "retomadas": retomadas})
            pedidos.append({"indice": index, "palavras": montagem_v3.preparar(paragrafos)[4],
                            "trechos": montagem_v3.trechos_do_relato(session["sections"], index, duration)})
        if not relatos:
            return
        itens = [{"wav": wav, "saida": str(montagem_v3.caminhos_sessao(wav)[2]), "relatos": pedidos}]
        itens += self._v3_previous_items(relatos, wav)
        job = {"id": "v3:" + session["id"], "sessao_id": session["id"], "wav": wav, "relatos": relatos,
               "projeto_id": session["project_id"], "gravacao_id": session.get("recording_id"),
               "destaques": list(session.get("_destaques") or []),
               "marca": session["started_at"].strftime("%Y%m%d_%H%M%S"),
               "session": session, "sections_data": sections_data}
        runner = servicos_voz.DefinitiveAlignJob({"itens": itens}, Path(tempfile.gettempdir()) / "FabricaVideos_motor_c",
                                                 self)
        runner.finished_ok.connect(lambda msg, j=job: self._v3_finished(j, msg))
        runner.failed.connect(lambda text, j=job: self._v3_failed(j, text))
        job["runner"] = runner
        self._v3_jobs[job["id"]] = job
        self._log_event("Análise definitiva: alinhando a gravação completa ao roteiro…", "#8FB3D9")
        runner.start()

    def _v3_previous_items(self, relatos, wav_atual):
        """Sessões anteriores do mesmo relato ainda sem alinhamento definitivo
        (necessário para a montagem consolidada V3)."""
        itens = []
        for relato in relatos:
            entry = self._continuity_entry(relato["indice"])
            for item in (continuidade.sessoes_validas(entry) if entry else []):
                if str(item["wav"]) == wav_atual or self._v3_definitive_file(item["wav"]) is not None:
                    continue
                try:
                    data = json.loads(Path(item["sessao_json"]).read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    continue
                itens.append({"wav": str(item["wav"]), "saida": str(montagem_v3.caminhos_sessao(item["wav"])[2]),
                              "relatos": [{"indice": relato["indice"],
                                           "palavras": montagem_v3.preparar(relato["paragrafos"])[4],
                                           "trechos": montagem_v3.trechos_do_relato(
                                               data.get("relatos_lidos"), relato["indice"],
                                               float(data.get("duracao_s") or 0.0) or 1e9)}]})
        return itens

    def _v3_failed(self, job, text):
        if self._v3_jobs.pop(job["id"], None) is None:
            return
        servicos_voz.LOG.warning("Motor C indisponível (%s): %s — usando a montagem V2", job["sessao_id"], text)
        self._log_event("Análise definitiva indisponível — gerando a montagem V2 (reserva)", "#F0A12B")
        try:
            self._v2_start(job["session"], job["sections_data"])
        except Exception:
            servicos_voz.LOG.exception("Montagem V2 (reserva) %s", job["sessao_id"])

    def _v3_finished(self, job, message):
        if self._v3_jobs.pop(job["id"], None) is None:
            return
        try:
            definitivo = json.loads(Path(message["saidas"][0]).read_text(encoding="utf-8"))
            result = montagem_v3.montar_sessao(job["wav"], job["relatos"], definitivo, gravar=True)
            result.pop("_env", None)
        except Exception:
            servicos_voz.LOG.exception("Montagem V3 %s", job["id"])
            self._log_event("Montagem final (V3) não gerada (ver log); as montagens anteriores estão preservadas",
                            "#F0A12B")
            return
        if not result.get("montagem"):
            self._log_event("Montagem final (V3): nenhum trecho do roteiro reconhecido", "#F0A12B")
            return
        revisar = [r for r in result["revisao"] if r.get("gravidade") != "info"]
        if job["gravacao_id"]:
            self._update_recording_entry(job["projeto_id"], job["gravacao_id"], montage_v3_path=result["montagem"],
                                         montage_v3_review=len(revisar))
        removidos = len(result.get("removidos") or [])
        self._log_event(f"Montagem final (V3) pronta: {Path(result['montagem']).name}"
                        + (f" — {removidos} som(ns) fora do roteiro retirado(s)" if removidos else ""), "#21D45A")
        servicos_voz.LOG.info("Montagem V3 %s: %s (%s itens para revisar, %s sons removidos; Motor C %.1f s)",
                              job["sessao_id"], result["montagem"], len(revisar), removidos,
                              float(message.get("tempo_s") or 0.0))
        if revisar:
            listed = "; ".join(f"{self.V3_TIPOS.get(r['tipo'], r['tipo'])} em “{r.get('palavra', '')}” "
                               f"({servicos_voz.formatar_tempo(r.get('inicio') or 0)})" for r in revisar[:4])
            self.review_label.setText(f"⚠  Montagem final — revisar ({len(revisar)}): {listed}")
        else:
            self.review_label.setText("✓  Montagem final sem pendências de revisão.")
        try:
            self._v3_latency(job, result)
        except Exception:
            servicos_voz.LOG.exception("Latência definitiva %s", job["sessao_id"])
        for relato in job["relatos"]:
            try:
                self._v3_consolidate(relato["indice"], job)
            except Exception:
                servicos_voz.LOG.exception("Consolidado V3 do relato %s", relato["indice"])

    def _v3_latency(self, job, result):
        """Latência REAL do destaque: instante do destaque (tempo gravado) − fim
        preciso da palavra (alinhamento definitivo), na tentativa em curso."""
        alinhamentos = result.get("alinhamento_definitivo") or {}
        linhas, atrasos = [], []
        for indice, unidade, momento, tentativa, inicio_tentativa in job["destaques"]:
            alinh = alinhamentos.get(str(indice))
            if not alinh or unidade >= len(alinh.get("lidas") or []):
                continue
            fins = [float(x[2]) for x in alinh["lidas"][unidade]
                    if inicio_tentativa - 0.5 <= float(x[2]) <= momento + 0.3]
            if not fins:
                continue
            atraso = round(momento - max(fins), 3)
            atrasos.append(atraso)
            linhas.append({"relato": indice, "tentativa": tentativa, "unidade": unidade,
                           "fim_palavra_definitivo_s": round(max(fins), 3), "destaque_tempo_gravado_s": momento,
                           "atraso_real_s": atraso})
        if not atrasos:
            return
        servicos_voz.PASTA_LOGS.mkdir(parents=True, exist_ok=True)
        caminho = servicos_voz.PASTA_LOGS / f"latencia_definitiva_{job['marca']}.csv"
        with open(caminho, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(linhas[0]), delimiter=";")
            writer.writeheader()
            writer.writerows(linhas)
        ordem = sorted(atrasos)

        def q(p):
            return ordem[min(len(ordem) - 1, int(round(p * (len(ordem) - 1))))]
        texto = (f"Latência real do destaque ({len(ordem)} palavras, contra o alinhamento definitivo): "
                 f"média {sum(ordem) / len(ordem):.2f} s · mediana {q(0.5):.2f} s · p90 {q(0.9):.2f} s · "
                 f"p95 {q(0.95):.2f} s · máx. {ordem[-1]:.2f} s (+ ~{LATENCIA_BUFFER_ESTIMADA:.2f} s estimados do buffer)")
        servicos_voz.LOG.info(texto)
        self._log_event(texto, "#D4DCE4")

    def _v3_consolidate(self, index, job):
        if self.continuity is None or not self.current_project or self.current_project.get("id") != job["projeto_id"]:
            return
        entry = self._continuity_entry(index)
        valid = continuidade.sessoes_validas(entry) if entry else []
        if len(valid) < 2:
            return
        paragrafos = next(r["paragrafos"] for r in job["relatos"] if r["indice"] == index)
        sessoes = []
        for item in valid:
            arquivo = self._v3_definitive_file(item["wav"])
            try:
                data = json.loads(Path(item["sessao_json"]).read_text(encoding="utf-8"))
                definitivo = json.loads(arquivo.read_text(encoding="utf-8")) if arquivo else None
            except (OSError, ValueError, TypeError):
                continue
            relato = next((r for r in data.get("relatos", []) if r.get("indice") == index), None)
            if not relato or not definitivo:
                continue
            sessoes.append({"wav": item["wav"], "paragrafos": paragrafos, "definitivo": definitivo,
                            "alinhamento_vivo": relato["alinhamento"],
                            "palavras_vivas": data.get("palavras_tempo_real"),
                            "retomadas": [p["fim"] for p in data.get("pausas") or [] if p.get("fim") is not None]})
        if len(sessoes) < 2:
            return
        output = Path(job["wav"]).parent / f"relato_{index + 1}_consolidado_v3_{datetime.now():%Y%m%d_%H%M%S}.wav"
        result = montagem_v3.consolidar(sessoes, index, output)
        entry["consolidado_v3"] = {"arquivo": result["arquivo"], "gerado_em": continuidade.agora(),
                                   "sessoes": [i["id"] for i in valid], "duracao_s": result["duracao_s"],
                                   "segmentos": result["segmentos"],
                                   "revisao": [r for r in result["revisao"] if r.get("gravidade") != "info"]}
        self._continuity_save()
        self._log_event(f"Montagem consolidada final (V3) de {len(sessoes)} sessões: {Path(result['arquivo']).name}",
                        "#21D45A")

    def reset_story_progress(self):
        """Reiniciar do zero: as sessões anteriores ficam marcadas como
        descartadas. Nenhum arquivo é apagado."""
        if self.session is not None:
            return
        entry = self._continuity_entry()
        if entry is None or not continuidade.sessoes_validas(entry):
            return
        answer = QMessageBox.question(
            self, "Reiniciar do zero",
            "O progresso deste relato voltará ao início.\n\n"
            "Nenhuma gravação será apagada: os arquivos originais e as montagens anteriores "
            "continuam na pasta do projeto (apenas deixam de contar para a continuidade).\n\n"
            "Deseja reiniciar do zero?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        continuidade.reiniciar(entry)
        self._continuity_save()
        self._log_event("Relato reiniciado do zero (gravações anteriores preservadas)", "#F0A12B")
        self.refresh_teleprompter()
        self._set_recording_ui("parado")

    def _aligner_for(self, index):
        if index not in self.aligners:
            _section, _text, _tokens, units = self._section_reference(index)
            self.aligners[index] = alinhamento_leitura.ReadingAligner(units)
        return self.aligners[index]

    def refresh_teleprompter(self):
        if not self.current_project:
            return
        section, text, tokens, units = self._section_reference(self.selected_section_index)
        self.tp_tokens, self.tp_units, self.tp_states = tokens, units, {}
        self.tp_current_token = None
        self.tp_preview_unit = None
        self._load_resume_state()
        if section is None:
            self.teleprompter.setPlainText("Este projeto ainda não possui relatos.")
            self.paragraph_counter.setText("Parágrafo 0 de 0")
            return
        self.reading_title.setText(f"Teleprompter — {section.get('title', 'Relato')}")
        if not tokens:
            self.teleprompter.setHtml(
                "<div style='color:#AAB5C0;text-align:center;padding:35px;'>"
                "Este relato ainda não possui texto. Volte ao projeto e adicione os parágrafos."
                "</div>"
            )
            self.paragraph_counter.setText("Parágrafo 0 de 0")
            self._update_reading_progress()
            return

        document = self.teleprompter.document()
        document.clear()
        document.setDocumentMargin(px(26))
        font = QFont("Segoe UI")
        font.setPixelSize(px(31))
        char_format = QTextCharFormat()
        char_format.setFont(font)
        char_format.setForeground(QColor(TP_COLORS["nao_lida"]))
        block_format = QTextBlockFormat()
        block_format.setLineHeight(150, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        block_format.setBottomMargin(px(26))
        cursor = QTextCursor(document)
        paragraphs = text.split("\n")
        for position, paragraph in enumerate(paragraphs):
            fmt = QTextBlockFormat(block_format)
            if position == len(paragraphs) - 1:
                fmt.setBottomMargin(px(380))  # permite levar a última linha à altura de leitura
            if position == 0:
                cursor.setBlockFormat(fmt)
                cursor.setBlockCharFormat(char_format)
            else:
                cursor.insertBlock(fmt, char_format)
            cursor.insertText(paragraph, char_format)
        self.teleprompter.verticalScrollBar().setValue(0)
        self._refresh_highlight(scroll=False)
        if self.tp_current_token is not None:
            QTimer.singleShot(0, lambda: self._auto_scroll(force=True))

    def _apply_token_format(self, token_index, state, current):
        token = self.tp_tokens[token_index]
        cursor = QTextCursor(self.teleprompter.document())
        cursor.setPosition(token["inicio"])
        cursor.setPosition(token["fim"], QTextCursor.MoveMode.KeepAnchor)
        # Somente a cor das letras muda: nenhum fundo, caixa ou marca-texto
        # (nem na palavra atual). O fundo transparente desfaz destaques antigos.
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(TP_COLORS[state]))
        fmt.setBackground(QColor(0, 0, 0, 0))
        fmt.setFontUnderline(state == "pulada")
        cursor.mergeCharFormat(fmt)

    def _refresh_highlight(self, scroll=True):
        if not self.tp_tokens:
            return
        aligner = self.aligners.get(self.selected_section_index)
        states = aligner.estados_tokens() if aligner else {}
        # trechos confirmados em sessões anteriores (continuidade) também em amarelo
        for unit in self.tp_prior_units:
            token = self.tp_units[unit]["token"]
            if states.get(token, "nao_lida") == "nao_lida":
                states[token] = "lida"
        current = aligner.token_atual() if (aligner and self.session is not None and aligner.max_cursor > 0) else None
        if aligner and aligner.cursor >= aligner.n:
            current = None
        # posição visual antecipada (somente exibição; não altera o alinhador):
        # a maior entre a prévia do reconhecedor e o acompanhamento rápido
        base = self._confirmed_base(aligner)
        retake = self.tp_visual_retake
        if retake is not None and (aligner is None or self.session is None or aligner.cursor <= retake["fim"]
                                   or self.engine.seconds - retake["t"] > 5.0):
            self.tp_visual_retake = retake = None  # confirmada pelo principal, ou alarme falso (5 s)
        if retake is not None:
            # até o reconhecedor principal confirmar: o trecho depois da retomada
            # aparece como "sendo regravado" e o destaque segue a nova leitura
            base = retake["fim"]
            for unit in range(retake["fim"], min(aligner.max_cursor, aligner.n)):
                token = aligner.token_de[unit]
                if states.get(token) == "lida":
                    states[token] = "regravando"
            current = aligner.token_de[min(base, aligner.n - 1)]
        preview = None
        if self.session is not None and aligner is not None:
            candidates = [u for u in ((self.tp_fast_unit,) if retake is not None
                                      else (self.tp_preview_unit, self.tp_fast_unit)) if u is not None]
            preview = max(candidates) if candidates else None
        if aligner and preview is not None and preview > base:
            for unit in range(base, min(preview, aligner.n)):
                token = aligner.token_de[unit]
                if states.get(token, "nao_lida") in ("nao_lida", "regravando"):
                    states[token] = "lida"
            current = aligner.token_de[preview] if preview < aligner.n else None
        for index in range(len(self.tp_tokens)):
            # a palavra atual não tem estilo próprio: só a cor do estado importa
            key = (states.get(index, "nao_lida"), False)
            if self.tp_states.get(index, ("nao_lida", False)) != key:
                self._apply_token_format(index, *key)
                self.tp_states[index] = key
        visual = max(base, preview) if (aligner and preview is not None) else base
        self.tp_current_token = current if current is not None else (
            aligner.token_de[min(visual, aligner.n - 1)] if aligner and aligner.max_cursor > 0 and aligner.n else None)
        if self.tp_current_token is None and self.tp_resume_unit is not None:
            # relato interrompido: o texto fica posicionado na próxima palavra a narrar
            self.tp_current_token = self.tp_units[min(self.tp_resume_unit, len(self.tp_units) - 1)]["token"]
        self._measure_visual_advance(aligner, visual)
        self._update_reading_progress()
        if scroll:
            self._auto_scroll()

    def _update_reading_progress(self):
        aligner = self.aligners.get(self.selected_section_index)
        total_tokens = len(self.tp_tokens)
        paragraphs = (self.tp_tokens[-1]["paragrafo"] + 1) if self.tp_tokens else 0
        if aligner and aligner.n:
            read, total = aligner.progresso()
            if self.tp_prior_units:  # soma o que foi confirmado em sessões anteriores
                read = len(self.tp_prior_units | {u for u in range(aligner.n)
                                                  if aligner.lidas[u] or u in aligner.implicitas})
            percent = int(100 * read / total)
            self.reading_progress.setValue(percent)
            self.reading_progress_label.setText(f"Leitura: {read} de {total} palavras ({percent}%)")
        elif self.tp_prior_units and self.tp_units:
            total = len(self.tp_units)
            read = len(self.tp_prior_units)
            percent = int(100 * read / total)
            self.reading_progress.setValue(percent)
            self.reading_progress_label.setText(f"Leitura: {read} de {total} palavras ({percent}%)")
        else:
            self.reading_progress.setValue(0)
            self.reading_progress_label.setText(f"Leitura: 0 de {total_tokens} palavras")
        if self.tp_current_token is not None and self.tp_tokens:
            paragraph = self.tp_tokens[self.tp_current_token]["paragrafo"] + 1
            self.paragraph_counter.setText(f"Parágrafo {paragraph} de {paragraphs}")
        else:
            self.paragraph_counter.setText(f"{paragraphs} parágrafo(s)")

    def _token_document_y(self, token_index):
        token = self.tp_tokens[token_index]
        cursor = QTextCursor(self.teleprompter.document())
        cursor.setPosition(token["inicio"])
        rect = self.teleprompter.cursorRect(cursor)
        return rect.top() + self.teleprompter.verticalScrollBar().value(), rect.height()

    def _auto_scroll(self, force=False):
        """Mantém a palavra atual a ~1/3 da altura do teleprompter."""
        if self.tp_current_token is None or not self.tp_tokens:
            return
        if not force and time.monotonic() < self.manual_scroll_until:
            return
        y, line_height = self._token_document_y(self.tp_current_token)
        bar = self.teleprompter.verticalScrollBar()
        target = int(max(bar.minimum(), min(bar.maximum(), y - self.teleprompter.viewport().height() * 0.33)))
        current = self._scroll_target() if self.scroll_animation else bar.value()
        if not force and abs(target - current) < max(8, line_height * 0.9):
            return  # mesma linha: não mexe (evita trepidação)
        self._animate_scroll(target, 520)

    def _scroll_target(self):
        animation = self.scroll_animation
        if animation is not None and animation.state() == QAbstractAnimation.State.Running:
            return int(animation.endValue())
        return self.teleprompter.verticalScrollBar().value()

    def _animate_scroll(self, target, duration):
        bar = self.teleprompter.verticalScrollBar()
        if self.scroll_animation is not None:
            self.scroll_animation.stop()
        animation = QPropertyAnimation(bar, b"value", self)
        animation.setDuration(duration)
        animation.setStartValue(bar.value())
        animation.setEndValue(int(target))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.start()
        self.scroll_animation = animation

    def move_teleprompter(self, direction):
        """Setas ▲/▼: rolam o conteúdo (não trocam de parágrafo)."""
        bar = self.teleprompter.verticalScrollBar()
        step = max(px(60), int(self.teleprompter.viewport().height() * 0.28))
        target = max(bar.minimum(), min(bar.maximum(), self._scroll_target() + direction * step))
        self._manual_scroll_started()
        self._animate_scroll(target, 220)

    def _manual_scroll_started(self):
        self.manual_scroll_until = time.monotonic() + MANUAL_SCROLL_HOLD
        if self.session is not None:
            self.voice_scroll_label.setText(
                f"◌  Posição manual respeitada: a rolagem pela voz volta em {int(MANUAL_SCROLL_HOLD)} s.")
            QTimer.singleShot(int(MANUAL_SCROLL_HOLD * 1000) + 50, self._manual_scroll_expired)

    def _manual_scroll_expired(self):
        if time.monotonic() >= self.manual_scroll_until and self.session is not None:
            self.voice_scroll_label.setText("●  Rolagem automática pela voz ativa.")
            self._auto_scroll()

    def eventFilter(self, watched, event):
        try:
            teleprompter = getattr(self, "teleprompter", None)
            events_list = getattr(self, "events_list", None)
            if event.type() == QEvent.Type.Resize:
                if watched is getattr(self, "narration_panel", None):
                    self._tp_apply_width()  # janela mudou: largura escolhida acompanha
                elif teleprompter is not None and watched is teleprompter.viewport() \
                        and self._tp_anchor is not None:
                    QTimer.singleShot(0, self._tp_restore_anchor)  # mantém a palavra no lugar
            if event.type() == QEvent.Type.Wheel:
                target = None
                if teleprompter is not None and watched is teleprompter.viewport():
                    self._manual_scroll_started()
                    target = teleprompter
                elif events_list is not None and watched is events_list.viewport():
                    target = events_list
                if target is not None:
                    # a roda rola SOMENTE este quadro (nunca a página inteira,
                    # mesmo no início ou no fim do texto)
                    bar = target.verticalScrollBar()
                    steps = event.angleDelta().y() / 120.0
                    bar.setValue(int(bar.value() - steps * 3 * max(1, bar.singleStep())))
                    return True
            return super().eventFilter(watched, event)
        except RuntimeError:
            return False  # widgets já destruídos ao fechar a janela

    # ------------------------------------------------------------------
    # Microfone: seleção aplicada à captura, monitor contínuo e medidor
    # ------------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        if self.engine.device is None:
            self.engine.set_device(servicos_voz.encontrar_microfone(self.selected_microphone))
        self.engine.start_monitor()
        self.update_microphone_label()
        if not self.recognizer.running:
            self.recognizer.start()  # carrega o modelo em segundo plano
        if self.fast_tracking_enabled and not self.fast_tracker.running:
            self.fast_tracker.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self.session is None:
            self.engine.stop_monitor()

    def configure_microphone(self):
        if self.session is not None:
            QMessageBox.information(
                self, "Gravação em andamento",
                "Encerre a sessão atual antes de trocar o microfone.")
            return
        dialog = MicrophoneDialog(self.selected_microphone, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.selected_name()
        device = next((d for d in servicos_voz.listar_microfones() if d.description() == name), None)
        if device is None:
            QMessageBox.warning(self, "Microfone indisponível", "O dispositivo escolhido não foi encontrado.")
            return
        self.selected_microphone = name
        self.audio_config["microphone"] = name
        try:
            servicos_voz.salvar_config_audio(self.store.directory, self.audio_config)
        except OSError:
            servicos_voz.LOG.exception("Salvar config_audio.json")
        self.engine.set_device(device)          # a captura passa a usar ESTE dispositivo
        if self.isVisible():
            self.engine.start_monitor()
        servicos_voz.LOG.info("Microfone aplicado à captura: %s", name)
        self.update_microphone_label()

    def _studio_microphone_name(self):
        if self.engine.device is None:
            return "Sem microfone"
        full = str(self.engine.device_name or "Microfone")
        if "fifine" in full.casefold():
            return "Fifine"
        if "realtek" in full.casefold():
            return "Realtek"
        short = re.sub(r"^(microfone|microphone|mic)\s*\(?", "", full, flags=re.I).strip(" ()") or full
        return short if len(short) <= 22 else short[:19] + "…"

    def _studio_refresh_device_label(self):
        name = self._studio_microphone_name()
        state = " ativo" if self.engine.device is not None and self.engine.monitoring else ""
        self.audio_device_label.setText(name + state)
        self.audio_device_label.setToolTip(str(self.engine.device_name or "Sem microfone") if self.engine.device is not None else "Sem microfone")

    def update_microphone_label(self):
        self._studio_refresh_device_label()
        self._engine_state_changed(*self.engine.state)

    def _audio_inputs_changed(self):
        if self.session is not None:
            return  # o monitor detecta a perda do dispositivo durante a gravação
        device = servicos_voz.encontrar_microfone(self.selected_microphone)
        current = self.engine.device_name
        new_name = device.description() if device is not None else ""
        if new_name != current or device is None:
            servicos_voz.LOG.info("Dispositivos de áudio alterados: %s -> %s", current, new_name)
            self.engine.set_device(device)
            if self.isVisible() and device is not None:
                self.engine.start_monitor()
            self.update_microphone_label()

    def _engine_state_changed(self, code, text):
        if not hasattr(self, "audio_status_label"):
            return  # sinal emitido durante a construção da página
        colors = {
            "desconectado": "#FF6B73", "selecionado": "#AAB5C0", "aguardando": "#AAB5C0",
            "voz": "#21D45A", "capturando": "#FF4B55", "erro": "#FF6B73",
        }
        if code == "capturando" and self.session is not None:
            self._update_recording_time(self.engine.seconds)
            return
        self._studio_refresh_device_label()
        prefix = {"voz": "●  ", "erro": "⚠  ", "desconectado": "⚠  "}.get(code, "●  ")
        short_status = {"aguardando": "Sem voz" if self.engine.monitoring else "Captura parada",
                        "selecionado": "Selecionado", "voz": "Voz detectada",
                        "desconectado": "Desconectado", "erro": "Erro de áudio"}
        self.audio_status_label.setText(prefix + short_status.get(code, text))
        self.audio_status_label.setToolTip(text)
        self._set_audio_status_style(f"color:{colors.get(code, '#AAB5C0')};font-weight:bold;")

    def _set_audio_status_style(self, style):
        """Reaplica o estilo só quando muda (evita repolimento a cada bloco de áudio)."""
        if style != self._audio_status_style:
            self._audio_status_style = style
            self.audio_status_label.setStyleSheet(style)

    def _voice_changed(self, active):
        if self.session is not None and not self.session.get("finalizing"):
            # linha do tempo de voz detectada: o acompanhamento rápido só
            # avança sobre palavras que caem em trechos com voz (nunca no silêncio)
            moment = self.engine.seconds
            if active:
                self._voice_spans.append([moment, None])
            elif self._voice_spans and self._voice_spans[-1][1] is None:
                self._voice_spans[-1][1] = moment
            self._update_recording_time(self.engine.seconds)

    def _update_recording_time(self, seconds):
        if self.session is None or self.session.get("finalizing"):
            return
        elapsed = servicos_voz.formatar_tempo(seconds)
        if self.engine.paused:
            self.audio_status_label.setText(f"Ⅱ  PAUSADO  {elapsed}")
            self._set_audio_status_style("color:#F0A12B;font-weight:bold;")
        else:
            voice = "voz detectada" if self.engine.voice else "silêncio"
            self.audio_status_label.setText(f"●  CAPTURANDO  {elapsed}\n{voice}")
            self._set_audio_status_style("color:#FF4B55;font-weight:bold;")

    def _store_audio_level(self, rms_db, floor_db):
        self._meter_rms = max(self._meter_rms, rms_db)
        self._meter_floor = floor_db

    def _refresh_meter(self):
        """25 quadros/s. A captura é MONO: as duas colunas mostram o mesmo
        sinal (nível RMS, ataque imediato e queda suave), sincronizadas, com o
        mesmo marcador de pico retido por 0,8 s (um único segmento aceso).
        Escala relativa ao ruído de fundo medido: o silêncio fica apagado."""
        level, self._meter_rms = self._meter_rms, -120.0
        now = time.monotonic()
        rms_display = level if level > self._meter_display[0] else max(level, self._meter_display[0] - 1.0)
        hold = self._meter_display[1]
        if level >= hold:
            hold = level
            self._meter_hold_until = now + 0.8
        elif now > self._meter_hold_until:
            hold = max(level, hold - 0.6)
        self._meter_display = [rms_display, hold]
        # escala: do ruído de fundo medido (+6 dB) até -12 dBFS; funciona
        # também com o ganho do microfone baixo (piso perto de -90 dBFS)
        margin, high, low_warning = self.METER_SCALE.get(self.engine.detection_mode, self.METER_SCALE["normal"])
        low = min(-40.0, max(-78.0, self._meter_floor + margin))
        self._recent_peak = max(level, getattr(self, "_recent_peak", -120.0) - 0.15)
        def segments_for(value):
            return int(round(9 * max(0.0, min(1.0, (value - low) / (high - low)))))
        lit = segments_for(rms_display)
        hold_lit = segments_for(hold)
        key = (lit, 0)  # sem marcador isolado de pico
        for column_index, column in enumerate(self.meter_columns):
            if key == self._meter_lit[column_index]:
                continue
            self._meter_lit[column_index] = key
            for position, segment in enumerate(column):
                from_bottom = len(column) - 1 - position
                if from_bottom >= lit:
                    name = "MeterInactive"
                elif from_bottom >= 8:
                    name = "MeterRed"
                elif from_bottom >= 6:
                    name = "MeterYellow"
                else:
                    name = "MeterGreen"
                if segment.objectName() != name:
                    segment.setObjectName(name)
                    segment.style().unpolish(segment)
                    segment.style().polish(segment)
        if self.engine.monitoring:
            shown = rms_display if rms_display > -100 else None
            text = f"{shown:.0f} dBFS  ·  ruído {self._meter_floor:.0f}" if shown is not None else "sem dados"
            # a 2ª linha tem espaço reservado (altura fixa); só o texto muda
            if self.engine.voice and self._recent_peak < low_warning:
                text += "\nsinal baixo: aumente o ganho do Fifine"
            if text != self.audio_level_label.text():
                self.audio_level_label.setText(text)
        else:
            self.audio_level_label.setText("captura parada")

    def refresh_recordings(self):
        if self.recording_rows_layout is None:
            return
        clear_layout(self.recording_rows_layout)
        recordings = self.current_project.get("recordings", []) if self.current_project else []
        if not recordings:
            empty = QLabel("As gravações deste projeto aparecerão aqui.\nUse a opção abaixo para testar o mini-player com um vídeo local.")
            empty.setObjectName("Muted")
            empty.setWordWrap(True)
            self.recording_rows_layout.addWidget(empty)
        else:
            for recording in recordings[:8]:
                row = QFrame()
                row.setObjectName("RecordingRow")
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(px(5), px(5), px(7), px(5))
                row_layout.setSpacing(px(7))
                play = QPushButton("▶")
                play.setObjectName("PlayButton")
                play.setToolTip("Assistir gravação")
                play.clicked.connect(lambda checked=False, r=recording: self.play_recording(r))
                label = QLabel(recording.get("name", "Vídeo"))
                label.setObjectName("RecordingName")
                label.setWordWrap(True)
                row_layout.addWidget(play)
                row_layout.addWidget(label, 1)
                if recording.get("type") == "audio":
                    play.setToolTip("Ouvir gravação")
                    status = recording.get("transcription_status", "")
                    if status:
                        label.setText(f"{recording.get('name', 'Áudio')}\n{status}")
                self.recording_rows_layout.addWidget(row)
            if len(recordings) > 8:
                older = QLabel(f"+ {len(recordings) - 8} gravação(ões) anterior(es) no histórico do projeto")
                older.setObjectName("Muted")
                older.setWordWrap(True)
                self.recording_rows_layout.addWidget(older)
        self.recording_rows_layout.addStretch()

    def import_video_for_review(self):
        if not self.current_project:
            QMessageBox.information(self, "Carregue um projeto", "Carregue um projeto antes de adicionar vídeos à revisão.")
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecionar vídeo para revisão",
            str(Path.home()),
            "Vídeos (*.mp4 *.mov *.mkv *.avi *.webm);;Todos os arquivos (*.*)",
        )
        if not path:
            return
        recording = {
            "id": str(uuid.uuid4()),
            "name": Path(path).name,
            "path": path,
            "added_at": now_text(),
        }
        self.current_project.setdefault("recordings", []).insert(0, recording)
        self.current_project["updated_at"] = now_text()
        self.store.save(self.current_project)
        self.refresh_recordings()
        self.play_recording(recording)

    def play_recording(self, recording):
        path = recording.get("path", "")
        if not path or not os.path.isfile(path):
            QMessageBox.warning(
                self,
                "Arquivo não encontrado",
                "O vídeo registrado neste projeto não está disponível neste computador.\n"
                "Selecione novamente um arquivo local para revisão.",
            )
            return
        if not MULTIMEDIA_AVAILABLE or self.player is None:
            QMessageBox.warning(
                self,
                "Mini-player indisponível",
                "O módulo Qt Multimedia não está disponível nesta instalação do PySide6.\n"
                "Instale/atualize o pacote PySide6 completo para habilitar a reprodução.",
            )
            return
        self.camera_stack.setCurrentIndex(1)
        self.camera_status.setText("REVISÃO DO VÍDEO")
        self.camera_status.setObjectName("ReviewBadge")
        self.camera_status.style().unpolish(self.camera_status)
        self.camera_status.style().polish(self.camera_status)
        self.back_to_camera_button.setVisible(True)
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player_controls.setVisible(True)
        self.camera_bottom_label.setText("Revisão de gravação local  •  Mini-player")
        self.player_play_button.setText("Ⅱ")
        self.player.play()

    def format_time(self, milliseconds):
        seconds = max(0, int(milliseconds // 1000))
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def update_player_position(self, position):
        self.player_slider.setValue(position)
        self.player_time_label.setText(
            f"{self.format_time(position)} / {self.format_time(self.player.duration())}"
        )

    def update_player_duration(self, duration):
        self.player_slider.setRange(0, max(0, duration))
        self.player_time_label.setText(
            f"{self.format_time(self.player.position())} / {self.format_time(duration)}"
        )

    def seek_player(self, position):
        if self.player is not None:
            self.player.setPosition(position)

    def toggle_player(self):
        if self.player is None:
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.player_play_button.setText("▶")
        else:
            self.player.play()
            self.player_play_button.setText("Ⅱ")

    def stop_player(self):
        if self.player is not None:
            self.player.stop()
            self.player_play_button.setText("▶")

    def return_to_camera(self):
        if self.player is not None:
            self.player.stop()
        self.camera_stack.setCurrentIndex(0)
        self.player_controls.setVisible(False)
        self.camera_bottom_label.setText(camera_caption())
        self.camera_status.setText("AGUARDANDO CÂMERA")
        self.camera_status.setObjectName("WaitingBadge")
        self.camera_status.style().unpolish(self.camera_status)
        self.camera_status.style().polish(self.camera_status)
        self.back_to_camera_button.setVisible(False)

    # ------------------------------------------------------------------
    # Sessão de gravação: captura + reconhecimento + acompanhamento
    # ------------------------------------------------------------------
    def _hotwords(self):
        sections = (self.current_project or {}).get("sections", [])
        section = sections[self.selected_section_index] if 0 <= self.selected_section_index < len(sections) else None
        words = alinhamento_leitura.extrair_hotwords(self.current_project, section)
        return words or "Itapecerica, Ubirajara"

    def _set_narration(self, text, color):
        styles = {
            "verde": ("#10331F", "#21D45A", "#C8F5D6"),
            "laranja": ("#3A2A0C", "#F0A12B", "#FFE2B0"),
            "azul": ("#0E2A40", "#36A8FF", "#CBE8FF"),
            "cinza": ("#202A34", "#44515E", "#D4DCE4"),
            "vermelho": ("#3A1216", "#E5222D", "#FFC2C5"),
        }
        background, border, foreground = styles[color]
        self.narration_indicator.setText("●  " + text)
        self.narration_indicator.setStyleSheet(
            f"background-color:{background};color:{foreground};border:1px solid {border};"
            f"border-radius:8px;padding:12px;font-weight:bold;")

    def _log_event(self, text, color="#D4DCE4"):
        stamp = servicos_voz.formatar_tempo(self.engine.seconds) if self.session else datetime.now().strftime("%H:%M")
        item = QListWidgetItem(f"{stamp}  {text}")
        item.setForeground(QColor(color))
        self.events_list.insertItem(0, item)
        if self.session is not None:
            self.session["ocorrencias"].append({"tempo": round(self.engine.seconds, 2), "texto": text})

    def _recognizer_state(self, code, text):
        prefix = {"carregando": "⏳", "pronto": "●", "erro": "⚠", "parado": "○"}.get(code, "●")
        self.recognizer_status_label.setText(f"{prefix}  Reconhecimento: {text}")

    def _recognizer_error(self, text, fatal):
        servicos_voz.LOG.error("Reconhecimento (%s): %s", "fatal" if fatal else "recuperável", text)
        if self.session is not None:
            self._log_event(f"Erro no reconhecimento: {text[:120]}", "#FF6B73")
            if fatal:
                self._set_narration("Reconhecimento interrompido — o áudio continua sendo gravado", "vermelho")
                if self.session.get("finalizing"):
                    self._finalize_session(None)

    def start_recording(self):
        if self.session is not None:
            return
        if not servicos_voz.AUDIO_CAPTURE_AVAILABLE:
            QMessageBox.warning(self, "Captura indisponível", "O módulo Qt Multimedia não está disponível nesta instalação do PySide6.")
            return
        if self.engine.device is None:
            QMessageBox.warning(self, "Sem microfone", "Nenhum microfone foi encontrado. Conecte o microfone e tente novamente.")
            return
        if not self.current_project:
            answer = QMessageBox.question(
                self,
                "Nenhum projeto carregado",
                "Nenhum projeto está carregado, então não haverá acompanhamento do texto.\n\n"
                "Deseja gravar mesmo assim? O áudio será salvo em 04_PROJETOS\\_sem_projeto.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if not self._confirm_continuity_before_start():
            return
        try:
            path = servicos_voz.novo_caminho_gravacao(self.current_project)
            self.engine.start_recording(path)
        except (RuntimeError, OSError) as error:
            servicos_voz.LOG.error("Falha ao iniciar gravação: %s", error)
            QMessageBox.critical(self, "Não foi possível gravar", str(error))
            return
        self.recording_project_id = self.current_project.get("id") if self.current_project else None
        self.session = {
            "id": str(uuid.uuid4()),
            "path": str(path),
            "project_id": self.recording_project_id,
            "started_at": datetime.now(),
            "sections": [{"indice": self.selected_section_index, "inicio": 0.0}],
            "pausas": [],
            "palavras": [],
            "ocorrencias": [],
            "finalizing": False,
        }
        # nova gravação = nova linha do tempo: novo acompanhamento
        self.aligners = {}
        if self.current_project:
            self._aligner_for(self.selected_section_index)
        self.tp_states = {}
        self.refresh_teleprompter()
        self.events_list.clear()
        self.review_label.setText("")
        self.heard_label.setText("")
        if not self.recognizer.running:
            self.recognizer.start()
        self.recognizer.command("config", hotwords=self._hotwords())
        self.recognizer.command("iniciar")
        self._reset_visual_tracking()
        self._voice_spans = [[0.0, None]] if self.engine.voice else []
        if self.fast_tracking_enabled and self.fast_tracker.running:
            self._fast_tracker_script()
            self.fast_tracker.command("iniciar")
        self._visual_last = self._confirmed_base(self.aligners.get(self.selected_section_index))
        self.manual_scroll_until = 0.0
        self.voice_scroll_label.setText("●  Rolagem automática pela voz ativa.")
        self._set_narration("Ouvindo — comece a ler", "verde")
        QTimer.singleShot(0, self._show_reading_area)
        self._log_event("Gravação iniciada", "#21D45A")
        if self.tp_resume_unit is not None and self.tp_units:
            word = self.tp_tokens[self.tp_units[self.tp_resume_unit]["token"]]["texto"]
            self._log_event(f"Continuando o relato a partir de “{word}” (sessões anteriores preservadas)",
                            "#36A8FF")
            QTimer.singleShot(50, lambda: self._auto_scroll(force=True))
        self.continuity_timer.start()
        self._set_recording_ui("gravando")

    def _confirm_continuity_before_start(self):
        """Roteiro alterado ou relato concluído: pergunta antes de gravar.
        Nada é descartado sem confirmação explícita."""
        entry = self._continuity_entry()
        if entry is None:
            return True
        reference = [u["n"] for u in self.tp_units]
        current_hash = continuidade.hash_roteiro(reference)
        if continuidade.roteiro_alterado(entry, current_hash):
            box = QMessageBox(self)
            box.setWindowTitle("O roteiro foi alterado")
            box.setText("O texto deste relato mudou desde a última gravação.\n\n"
                        "Continuar: mantém as sessões anteriores e continua a partir da posição salva.\n"
                        "Reiniciar do zero: o progresso volta ao início (nenhuma gravação é apagada).")
            keep = box.addButton("Continuar", QMessageBox.ButtonRole.AcceptRole)
            restart = box.addButton("Reiniciar do zero", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is keep:
                entry["hash_roteiro"] = current_hash
            elif box.clickedButton() is restart:
                continuidade.reiniciar(entry, "roteiro alterado")
                entry["hash_roteiro"] = current_hash
            else:
                return False
            self._continuity_save()
            self._load_resume_state()
        elif entry["estado"] == "concluido":
            answer = QMessageBox.question(
                self, "Relato concluído",
                "Este relato já foi gravado até o fim.\n\n"
                "Deseja fazer uma nova gravação? As gravações e montagens anteriores são preservadas; "
                "trechos regravados substituem os anteriores na montagem consolidada.")
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return True

    def toggle_pause_recording(self):
        if self.session is None or self.session.get("finalizing") or not self.engine.recording:
            return
        aligner = self.aligners.get(self.selected_section_index)
        if self.engine.paused:
            self.engine.resume()
            moment = self.engine.seconds
            self.session["pausas"][-1]["fim"] = round(moment, 3)
            self.recognizer.command("retomar")
            for item in self.aligners.values():
                item.marcar_retomada(moment)
            self._continuity_autosave()
            self._set_narration("Retomando após interrupção", "azul")
            self._log_event("Gravação retomada — continuando do ponto da leitura", "#36A8FF")
            self.voice_scroll_label.setText("●  Rolagem automática pela voz ativa.")
            self._set_recording_ui("gravando")
            if aligner is not None:
                self._auto_scroll(force=True)
        else:
            self.engine.pause()
            moment = self.engine.seconds
            self.session["pausas"].append({"inicio": round(moment, 3), "fim": None})
            self.recognizer.command("pausa")  # confirma as palavras já ditas
            if self.fast_tracker.running:
                self.fast_tracker.command("pausa")
            self.tp_fast_unit = None
            self.tp_preview_unit = None
            for item in self.aligners.values():
                item.marcar_pausa(moment)
            self._continuity_autosave()
            self._set_narration("Pausado — posição da leitura preservada", "cinza")
            self._log_event("Gravação pausada", "#F0A12B")
            self.voice_scroll_label.setText("Ⅱ  Acompanhamento suspenso durante a pausa.")
            self._set_recording_ui("pausado")

    def _forward_audio(self, pcm):
        if self.session is not None and not self.session.get("finalizing"):
            self.recognizer.send_audio(pcm)
            if self.fast_tracking_enabled and self.fast_tracker.running:
                self.fast_tracker.send_audio(pcm)  # cópia; o reconhecedor principal não muda

    def _section_at(self, moment):
        index = self.session["sections"][0]["indice"]
        for mark in self.session["sections"]:
            if mark["inicio"] <= moment + 0.05:
                index = mark["indice"]
        return index

    def _words_received(self, words, provisional, final):
        if self.session is None:
            return
        self.session["palavras"].extend(words)
        if self.current_project:
            groups = {}
            for word in words:
                groups.setdefault(self._section_at(word.get("s", 0.0)), []).append(word)
            if final:
                groups.setdefault(self.selected_section_index, [])
            for section_index, group in groups.items():
                aligner = self._aligner_for(section_index)
                for event in aligner.alimentar(group, final=final):
                    self._show_alignment_event(section_index, aligner, event)
                    if event["tipo"] in ("regravacao", "salto", "inicio_leitura"):
                        # a leitura mudou de ponto: a posição visual volta à confirmada
                        self.tp_fast_unit = None
                        self.tp_visual_retake = None
        recent = " ".join(w.get("w", "") for w in self.session["palavras"][-12:])
        heard = html.escape(recent)
        if provisional:
            heard += f" <i style='color:#7F8C99'>{html.escape(provisional)}</i>"
        self.heard_label.setText(f"<b>Ouvindo:</b> {heard}" if heard else "")
        if (words and not self.engine.paused and "Retomando" in self.narration_indicator.text()):
            self._set_narration("Prosseguindo normalmente", "verde")
        elif words and not self.engine.paused and "comece a ler" in self.narration_indicator.text():
            self._set_narration("Prosseguindo normalmente", "verde")
        # posição visual antecipada pelas hipóteses provisórias (não altera o alinhador)
        msg = self._live_msg
        aligner = self.aligners.get(self.selected_section_index)
        preview_end = None
        self.tp_preview_unit = None
        if aligner is not None and not final and not self.engine.paused:
            self.tp_preview_unit, preview_end = aligner.prever_detalhado(msg.get("provisorias") or [])
            if self.tp_preview_unit is not None and preview_end is not None:
                self._unit_times.setdefault(self.tp_preview_unit - 1, ("previa", preview_end))
        self._refresh_highlight()
        try:
            self._record_latency(msg, words, final, aligner, preview_end)
        except Exception:
            servicos_voz.LOG.exception("Registro de latência")

    def _live_metrics_received(self, msg):
        """Guarda o evento completo (provisórias + medições) que precede words_received."""
        self._live_msg = msg

    # -- acompanhamento rápido (somente visual) -------------------------------
    def _reset_visual_tracking(self):
        self._fast_frases = {}         # frase do Motor A -> posição visual no início dela
        self.tp_fast_unit = None
        self.tp_preview_unit = None
        self._unit_times = {}
        self._visual_last = 0
        self._tentativa = 1
        self._tentativa_inicio = 0.0
        self.tp_visual_retake = None

    def _in_voice(self, start, end):
        """A palavra [start, end] cai em trecho com voz detectada?"""
        for span_start, span_end in reversed(self._voice_spans):
            span_end = self.engine.seconds if span_end is None else span_end
            if start <= span_end + VOICE_TOLERANCE and end >= span_start - VOICE_TOLERANCE:
                return True
            if span_end + VOICE_TOLERANCE < start:
                return False
        return False

    def _fast_words_received(self, msg):
        session = self.session
        if session is None or session.get("finalizing") or self.engine.paused or not self.current_project:
            return
        aligner = self.aligners.get(self.selected_section_index)
        if aligner is None or aligner.n == 0:
            return
        # só palavras pronunciadas em trechos com voz detectada (nunca no silêncio)
        words = [w for w in msg.get("palavras") or [] if self._in_voice(w["s"], w["e"])]
        if self.tp_visual_retake is not None and self.tp_visual_retake.get("e_min") is not None                 and msg.get("motor") == "vosk":
            # depois de uma retomada, palavras da tentativa ANTERIOR (ainda na janela) não avançam
            words = [w for w in words if float(w["e"]) >= self.tp_visual_retake["e_min"] - 0.05]
        if not words:
            return
        if self.tp_visual_retake is not None:
            start = max(self.tp_visual_retake["fim"], self.tp_fast_unit or 0)
        else:
            start = max(u for u in (self._confirmed_base(aligner), self.tp_preview_unit, self.tp_fast_unit)
                        if u is not None)
        motor = msg.get("motor") or getattr(self.fast_tracker, "motor", "whisper")
        estimados = {round(float(w["e"]), 3) for w in words if w.get("est")}

        def fonte(end):
            if round(float(end), 3) in estimados:
                return "vosk_estimado"  # fim estimado: fora da estatística medida
            return "vosk" if motor == "vosk" else "rapido"
        # Motor A: posição visual quando a frase em curso começou (as palavras
        # parciais nunca se repetem entre frases, ao contrário das janelas do Whisper)
        base_frase = None
        if motor == "vosk" and msg.get("frase") is not None:
            base_frase = self._fast_frases.setdefault(msg["frase"], start)
        position, times = alinhamento_leitura.acompanhar_continuidade(aligner.ref, start, words)
        if position <= start:
            # retomada (o narrador voltou ao início da frase): o destaque volta
            # sem esperar a confirmação do reconhecedor principal
            # Motor A entrega só palavras inteiras: a retomada termina na palavra mais recente
            inteiras = motor == "vosk"
            back = alinhamento_leitura.detectar_retomada(aligner.ref, start, words, tolerar_final=not inteiras)
            novas = [w for w in words if w.get("est")]
            if back is None and base_frase is not None and len(novas) >= 3:
                # a frase em curso relê um trecho destacado ANTES dela: retomada,
                # mesmo que logo atrás da posição atual ("o imóvel era antigo")
                back = alinhamento_leitura.detectar_retomada(aligner.ref, base_frase + 2, novas, tolerar_final=False)
            if back is not None and base_frase is not None:
                # o resto desta frase segue pela continuidade a partir da retomada
                self._fast_frases[msg["frase"]] = back[0]
            if back is not None:
                inicio, fim, times = back
                self.tp_visual_retake = {"inicio": inicio, "fim": fim, "t": self.engine.seconds,
                                         "t0": min(times.values()) - 1.0, "e_min": min(times.values())}
                self.tp_fast_unit = fim
                for unit, end in times.items():
                    self._unit_times[unit] = (fonte(end), end)
                self._refresh_highlight()
                return
        # no máximo FAST_MAX_AHEAD palavras por atualização, a partir da posição visual
        # atual (antes: a partir da confirmada, o que congelava o destaque quando o
        # reconhecedor principal demorava 4-7 s)
        position = min(position, start + FAST_MAX_AHEAD)
        if position > start:
            for unit, end in times.items():
                self._unit_times.setdefault(unit, (fonte(end), end))
            self.tp_fast_unit = position
            self._refresh_highlight()

    def _fast_tracker_script(self):
        """Motor A: envia o roteiro do relato selecionado (gramática restrita)."""
        if getattr(self.fast_tracker, "motor", "") != "vosk" or not self.fast_tracker.running \
                or not self.current_project:
            return
        _section, _text, tokens, units = self._section_reference(self.selected_section_index)
        self.fast_tracker.command("roteiro", palavras=alinhamento_leitura.palavras_gramatica(tokens, units))

    def _fast_tracker_error(self, text, fatal):
        servicos_voz.LOG.warning("Acompanhamento rápido (%s): %s", "fatal" if fatal else "recuperável", text)
        if fatal and getattr(self.fast_tracker, "motor", "") == "vosk":
            # reserva: acompanhador anterior (Whisper base na GPU)
            antigo = self.fast_tracker
            self.fast_tracker = servicos_voz.FastTrackerClient(self)
            self.fast_tracker.fast_words.connect(self._fast_words_received)
            self.fast_tracker.error_occurred.connect(self._fast_tracker_error)
            QTimer.singleShot(0, antigo.stop)
            self._log_event("Acompanhamento rápido: Vosk indisponível — usando o Whisper base", "#F0A12B")
            if self.fast_tracking_enabled:
                self.fast_tracker.start()
                if self.session is not None and not self.session.get("finalizing"):
                    self.fast_tracker.command("iniciar")
            return
        if fatal:
            self.tp_fast_unit = None
            if self.session is not None and not self.session.get("_aviso_rapido"):
                self.session["_aviso_rapido"] = True
                self._log_event("Acompanhamento rápido indisponível — usando o reconhecimento principal", "#F0A12B")

    # Escala do medidor por modo: (folga acima do ruído, topo dBFS, aviso "sinal baixo")
    METER_SCALE = {"normal": (6.0, -12.0, -45.0), "suave": (4.0, -18.0, -52.0),
                   "sussurro": (3.0, -24.0, -60.0)}

    def change_voice_mode(self, _index=None):
        mode = self.voice_mode_combo.currentData() or "normal"
        self.engine.set_detection_mode(mode)
        self.audio_config["modo_voz"] = self.engine.detection_mode
        try:
            servicos_voz.salvar_config_audio(self.store.directory, self.audio_config)
        except OSError:
            servicos_voz.LOG.exception("Salvar config_audio.json")
        if self.session is not None:
            self._log_event(f"Detecção de voz: {self.voice_mode_combo.currentText()}", "#8FB3D9")

    def calibrate_noise(self):
        if not self.engine.calibrate_noise():
            QMessageBox.information(self, "Calibrar ruído",
                                    "Ligue o microfone (captura ativa) antes de calibrar.")
            return
        self.calibrate_button.setEnabled(False)
        self.calibrate_button.setText("Silêncio…")
        self._calibration_wait = 0
        self._check_calibration()

    def _check_calibration(self):
        if self.engine.calibrating and self._calibration_wait < 40:
            self._calibration_wait += 1
            QTimer.singleShot(200, self._check_calibration)
            return
        self.calibrate_button.setEnabled(True)
        self.calibrate_button.setText("Calibrar")
        result = self.engine.calibration_result
        if self.engine.calibrating or result is None:
            self.engine._calibration = None
            message = "Calibração não concluída (o microfone parou de enviar áudio)."
        else:
            message = f"Ruído de fundo calibrado: {result:.0f} dBFS"
        self._log_event(message, "#8FB3D9")
        servicos_voz.LOG.info(message)

    def toggle_fast_tracking(self, enabled):
        self.fast_tracking_enabled = bool(enabled)
        self.audio_config["acompanhamento_rapido"] = self.fast_tracking_enabled
        try:
            servicos_voz.salvar_config_audio(self.store.directory, self.audio_config)
        except OSError:
            servicos_voz.LOG.exception("Salvar config_audio.json")
        if self.fast_tracking_enabled:
            if not self.fast_tracker.running:
                self.fast_tracker.start()
        else:
            self.tp_fast_unit = None
            self.fast_tracker.stop()
            self._refresh_highlight(scroll=False)

    def _measure_visual_advance(self, aligner, visual):
        """Atraso MEDIDO por palavra recém-destacada: tempo já gravado no
        instante da atualização − fim da palavra no áudio. O buffer de captura
        do Qt não entra na medida (coluna separada, ESTIMADA)."""
        session = self.session
        if session is None or aligner is None:
            return
        if visual < self._visual_last:
            # retomada: nova tentativa; os tempos das palavras deste ponto em diante
            # passam a ser os da NOVA leitura (antes eram os da primeira, o que
            # gerava atrasos falsos de 8-19 s nas releituras)
            self._visual_last = visual
            self._unit_times = {u: v for u, v in self._unit_times.items() if u < visual}
            self._tentativa += 1
            # início desta tentativa: o momento da retomada (rápido ou principal)
            inicio = self.engine.seconds - 1.5
            if self.tp_visual_retake is not None:
                inicio = self.tp_visual_retake["t0"]
            else:
                voltas = [ev for ev in getattr(aligner, "eventos", []) if ev.get("tipo") == "regravacao"]
                if voltas and voltas[-1].get("tempo", 0.0) > self._tentativa_inicio:
                    inicio = voltas[-1]["tempo"] - 0.3
            self._tentativa_inicio = inicio
            session.setdefault("_retomadas_visuais", []).append(
                (round(self.engine.seconds, 2), "rapido" if self.tp_visual_retake else "principal"))
            return
        now_audio = self.engine.seconds
        rows = []
        destaques = session.setdefault("_destaques", [])
        for unit in range(self._visual_last, min(visual, aligner.n)):
            destaques.append((self.selected_section_index, unit, round(now_audio, 3), self._tentativa,
                              round(self._tentativa_inicio, 3)))
            source, end = self._unit_times.get(unit, (None, None))
            if end is None and aligner.lidas[unit]:
                # só a leitura DESTA tentativa (nunca a de uma tentativa anterior)
                recentes = [x for x in aligner.lidas[unit] if x[2] >= self._tentativa_inicio]
                if recentes:
                    source, end = "confirmada", recentes[-1][2]
            if end is None:
                continue  # sem tempo conhecido: não é estimado
            delay = round(now_audio - end, 3)
            if source == "vosk_estimado":
                delay = ""  # fim estimado: medido depois contra o alinhamento definitivo
            else:
                session.setdefault("_latencias", []).append(delay)
            token = self.tp_tokens[aligner.token_de[unit]]["texto"] if self.tp_tokens else ""
            rows.append({"hora": datetime.now().strftime("%H:%M:%S.%f")[:-3], "tentativa": self._tentativa,
                         "unidade": unit,
                         "palavra": token, "fonte": source, "fim_palavra_s": round(end, 3),
                         "tempo_gravado_s": round(now_audio, 3), "atraso_medido_s": delay,
                         "atraso_buffer_estimado_s": LATENCIA_BUFFER_ESTIMADA})
        self._visual_last = max(self._visual_last, visual)
        if not rows:
            return
        try:
            path = session.get("_latencia_palavras_csv")
            if path is None:
                servicos_voz.PASTA_LOGS.mkdir(parents=True, exist_ok=True)
                path = str(servicos_voz.PASTA_LOGS /
                           f"latencia_palavras_{session['started_at'].strftime('%Y%m%d_%H%M%S')}.csv")
                session["_latencia_palavras_csv"] = path
                with open(path, "w", newline="", encoding="utf-8") as handle:
                    csv.DictWriter(handle, fieldnames=LATENCIA_PALAVRA_COLUNAS, delimiter=";").writeheader()
            with open(path, "a", newline="", encoding="utf-8") as handle:
                csv.DictWriter(handle, fieldnames=LATENCIA_PALAVRA_COLUNAS, delimiter=";").writerows(rows)
        except OSError:
            servicos_voz.LOG.exception("Registro de latência por palavra")

    def _log_latency_summary(self, session):
        values = sorted(session.get("_latencias") or [])
        if not values:
            return

        def q(p):
            return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]
        text = (f"Latência visual medida ({len(values)} palavras): mediana {q(0.5):.2f} s · "
                f"p90 {q(0.9):.2f} s · p95 {q(0.95):.2f} s · máx. {values[-1]:.2f} s "
                f"(+ ~{LATENCIA_BUFFER_ESTIMADA:.2f} s estimados do buffer)")
        stats = getattr(self.engine, "read_stats", None)
        if stats and stats[0]:
            text += f" · bloco de captura medido: {1000 * stats[1] / stats[0] / servicos_voz.TAXA_AMOSTRAGEM:.0f} ms"
        servicos_voz.LOG.info(text)
        self._log_event(text, "#D4DCE4")

    def _record_latency(self, msg, words, final, aligner, preview_end):
        """Uma linha por evento em logs/latencia_*.csv (fora das gravações).

        atraso_visual_medido = tempo já gravado no instante da atualização
        visual − fim (no áudio) da palavra destacada. O atraso do buffer de
        captura Qt não está incluído nessa medida: é registrado à parte como
        ESTIMATIVA."""
        session = self.session
        if session is None or not msg:
            return
        now_audio = self.engine.seconds
        provisorias = msg.get("provisorias") or []
        if preview_end is not None:
            source, end = "provisoria", preview_end
        elif words and aligner is not None and aligner.cursor > 0 and aligner.lidas[aligner.cursor - 1]:
            # só quando houve palavra nova (no silêncio a medida não faz sentido)
            source, end = "confirmada", aligner.lidas[aligner.cursor - 1][-1][2]
        else:
            source, end = "", None
        backlog = round(float(msg.get("fila_s", 0.0)) + float(msg.get("pendente_s", 0.0)), 3)
        last_backlog = session.get("_ultimo_backlog", 0.0)
        self._backlog_growth = self._backlog_growth + 1 if backlog > last_backlog + 0.05 else 0
        session["_ultimo_backlog"] = backlog
        if self._backlog_growth == 5 and backlog > 2.0:
            servicos_voz.LOG.warning("Fila de áudio do reconhecimento crescendo: %.2f s pendentes", backlog)
            self._log_event(f"Reconhecimento atrasando ({backlog:.1f} s de áudio na fila)", "#F0A12B")
        if msg.get("dispositivo") and msg.get("dispositivo") != "cuda" and not session.get("_aviso_cpu"):
            session["_aviso_cpu"] = True
            servicos_voz.LOG.warning("Reconhecimento ao vivo em %s (sem CUDA)", msg.get("dispositivo"))
            self._log_event("Reconhecimento rodando em CPU — destaque mais lento", "#F0A12B")

        def r(value):
            return "" if value is None else round(value, 3)

        tempo_audio = msg.get("tempo_audio")
        row = {
            "hora": datetime.now().strftime("%H:%M:%S.%f")[:-3],
            "tempo_gravacao_s": r(now_audio),
            "confirmadas": len(words), "provisorias": len(provisorias), "final": int(bool(final)),
            "dispositivo": msg.get("dispositivo", ""),
            "inferencia_s": msg.get("inferencia_s", msg.get("latencia", "")),
            "janela_s": msg.get("janela_s", ""), "pendente_s": msg.get("pendente_s", ""),
            "fila_itens": msg.get("fila_itens", ""), "fila_s": msg.get("fila_s", ""),
            "backlog_s": backlog,
            "atraso_ipc_s": r(msg["t_recebido"] - msg["t_emissao"]) if msg.get("t_emissao") else "",
            "atraso_confirmacao_s": r(tempo_audio - words[-1]["e"]) if (words and tempo_audio is not None) else "",
            "atraso_provisorio_s": r(tempo_audio - provisorias[-1]["e"]) if (provisorias and tempo_audio is not None) else "",
            "fonte_destaque": source,
            "atraso_visual_medido_s": r(now_audio - end) if end is not None else "",
            "atraso_buffer_estimado_s": LATENCIA_BUFFER_ESTIMADA,
            "processamento_interface_s": r(time.time() - msg["t_recebido"]) if msg.get("t_recebido") else "",
        }
        path = session.get("_latencia_csv")
        if path is None:
            servicos_voz.PASTA_LOGS.mkdir(parents=True, exist_ok=True)
            path = servicos_voz.PASTA_LOGS / f"latencia_{session['started_at'].strftime('%Y%m%d_%H%M%S')}.csv"
            path = str(path)
            session["_latencia_csv"] = path
            self._backlog_growth = 0
            with open(path, "w", newline="", encoding="utf-8") as handle:
                csv.DictWriter(handle, fieldnames=LATENCIA_COLUNAS, delimiter=";").writeheader()
        with open(path, "a", newline="", encoding="utf-8") as handle:
            csv.DictWriter(handle, fieldnames=LATENCIA_COLUNAS, delimiter=";").writerow(row)

    def _show_alignment_event(self, section_index, aligner, event):
        _section, _text, tokens, _units = self._section_reference(section_index)
        unit = min(event.get("unidade", 0), max(0, aligner.n - 1))
        word = tokens[aligner.token_de[unit]]["texto"] if aligner.n else ""
        kind = event["tipo"]
        if kind == "regravacao":
            self._set_narration("Regravando uma frase", "laranja")
            self._log_event(f"Nova tomada: voltou para “{word}…”", "#F0A12B")
        elif kind == "regravacao_concluida":
            self._set_narration("Prosseguindo normalmente", "verde")
            self._log_event("Nova tomada concluída — substituirá a anterior na montagem", "#21D45A")
        elif kind == "regravacao_incompleta":
            self._log_event("Tomada interrompida antes de concluir o trecho", "#F0A12B")
        elif kind == "divergencia":
            self._log_event(f"Possível erro ou improviso perto de “{word}”", "#F0A12B")
        elif kind == "salto":
            self._log_event(f"Trecho pulado — leitura seguiu em “{word}”", "#36A8FF")
        elif kind == "inicio_leitura":
            self._log_event(f"Leitura iniciada em “{word}”", "#21D45A")

    def finish_recording(self, transcribe=True):
        """Encerrar Sessão: fecha o WAV na hora (sem perda) e finaliza o
        reconhecimento pendente de forma assíncrona."""
        if self.session is None or self.session.get("finalizing"):
            return None
        info = self.engine.stop_recording()
        session = self.session
        session["finalizing"] = True
        session["duration"] = info["seconds"] if info else 0.0
        session["device"] = info["device"] if info else self.engine.device_name
        if session["pausas"] and session["pausas"][-1]["fim"] is None:
            session["pausas"][-1]["fim"] = round(session["duration"], 3)
        seconds = session["duration"]
        session["recording_id"] = str(uuid.uuid4())
        recording = {
            "id": session["recording_id"],
            "type": "audio",
            "name": f"🎙 Áudio {session['started_at'].strftime('%d/%m/%Y %H:%M')} — {servicos_voz.formatar_tempo(seconds)}",
            "path": session["path"],
            "added_at": now_text(),
            "duration_s": round(seconds, 2),
            "device": session["device"],
            "format": "WAV 48 kHz mono PCM 16 bits",
            "transcription_status": "Finalizando reconhecimento",
            "transcript": "",
        }
        if session["project_id"]:
            self._project_update(
                session["project_id"],
                lambda project: project.setdefault("recordings", []).insert(0, recording),
            )
        self._set_recording_ui("finalizando")
        self._set_narration("Finalizando reconhecimento…", "cinza")
        self._log_event(f"Sessão encerrada — áudio salvo ({servicos_voz.formatar_tempo(seconds)})", "#D4DCE4")
        self.session_status_label.setText(f"Áudio salvo: {session['path']}")
        if seconds < 0.5:
            self._finalize_session(None, note="Gravação vazia")
            return recording
        self.continuity_timer.stop()
        self._continuity_autosave()  # protege o progresso até o registro final
        if self.fast_tracker.running:
            self.fast_tracker.command("encerrar")
        self.tp_fast_unit = None
        self.tp_preview_unit = None
        self._log_latency_summary(session)
        if transcribe and self.recognizer.running:
            self.recognizer.command("encerrar", id=session["id"])
            sid = session["id"]
            QTimer.singleShot(90000, lambda: self._finalize_timeout(sid))
        else:
            self._finalize_session(None)
        return recording

    def _finalize_timeout(self, sid):
        if self.session is not None and self.session["id"] == sid and self.session.get("finalizing"):
            servicos_voz.LOG.warning("Tempo esgotado ao finalizar o reconhecimento da sessão %s", sid)
            self._finalize_session(None, note="Tempo esgotado no reconhecimento final")

    def _stream_closed(self, sid):
        session = self.session
        if session is None or session["id"] != sid:
            return
        for aligner in self.aligners.values():
            for event in aligner.finalizar():
                pass
        self._refresh_highlight(scroll=False)
        self._set_narration("Revisando a gravação completa…", "cinza")
        # passagem final sobre o arquivo inteiro (mais contexto = mais precisão)
        self.recognizer.command("arquivo", id=sid, caminho=session["path"])

    def _file_result(self, message):
        session = self.session
        if session is None or str(message.get("id")) != session["id"]:
            return
        if message.get("erro"):
            servicos_voz.LOG.error("Passagem final falhou: %s", message["erro"])
            self._finalize_session(None, note="Passagem final falhou; usado o reconhecimento em tempo real")
        else:
            self._finalize_session(message)

    def _offline_alignment(self, words):
        """Alinha as palavras finais com o texto de cada relato lido."""
        session = self.session
        aligners = {}
        resume_times = sorted(p["fim"] for p in session["pausas"] if p.get("fim") is not None)
        if not self.current_project or session["project_id"] != self.current_project.get("id"):
            return aligners
        for index in dict.fromkeys(mark["indice"] for mark in session["sections"]):
            _section, _text, _tokens, units = self._section_reference(index)
            aligners[index] = alinhamento_leitura.ReadingAligner(units)
        pending_resumes = list(resume_times)
        for word in words:
            while pending_resumes and word.get("s", 0.0) >= pending_resumes[0]:
                moment = pending_resumes.pop(0)
                for aligner in aligners.values():
                    aligner.marcar_retomada(moment)
            aligners[self._section_at(word.get("s", 0.0))].alimentar([word])
        for aligner in aligners.values():
            aligner.finalizar()
        return aligners

    def _finalize_session(self, file_message, note=""):
        session = self.session
        if session is None:
            return
        path = Path(session["path"])
        duration = session.get("duration", 0.0)
        final_words = (file_message or {}).get("palavras") or session["palavras"]
        source = "passagem final (arquivo completo)" if file_message and file_message.get("palavras") is not None \
            else "reconhecimento em tempo real"
        text = " ".join(w.get("w", "") for w in final_words).strip()
        result = {"montagem": None, "revisao": [], "tomadas": 0, "regravacoes": 0}
        sections_data = []
        try:
            aligners = self._offline_alignment(final_words) if final_words else {}
            all_segments = []
            for index, aligner in aligners.items():
                section, _text, tokens, _units = self._section_reference(index)
                composition = alinhamento_leitura.compor_montagem(aligner, duration)
                for segment in composition["segmentos"]:
                    segment["relato"] = index
                all_segments.extend(composition["segmentos"])
                retakes = sum(1 for t in aligner.tomadas if t["tipo"] == "regravacao")
                result["tomadas"] += len(aligner.tomadas)
                result["regravacoes"] += retakes
                for item in composition["revisao"]:
                    unit = min(item.get("unidade", 0), max(0, aligner.n - 1))
                    item["palavra"] = tokens[aligner.token_de[unit]]["texto"] if aligner.n else ""
                    item["relato"] = section.get("title", "") if section else ""
                    result["revisao"].append(item)
                sections_data.append({
                    "indice": index,
                    "titulo": section.get("title", "") if section else "",
                    "alinhamento": aligner.exportar(),
                    "composicao": composition,
                    "progresso": aligner.progresso(),
                })
            if all_segments:
                montage = servicos_voz.caminho_montagem_wav(path)
                montage_seconds = servicos_voz.renderizar_montagem(path, all_segments, montage)
                result["montagem"] = str(montage)
                result["montagem_s"] = round(montage_seconds, 2)
        except Exception:
            servicos_voz.LOG.exception("Falha ao compor a montagem da sessão %s", session["id"])
            note = (note + "; " if note else "") + "falha ao compor a montagem (ver log)"

        session_file = servicos_voz.caminho_sessao_json(path)
        transcript_json = servicos_voz.caminho_transcricao_json(path)
        transcript_txt = servicos_voz.caminho_transcricao_txt(path)
        try:
            servicos_voz.gravar_json(session_file, {
                "versao": 1,
                "id": session["id"],
                "arquivo_original": str(path),
                "arquivo_original_preservado": True,
                "montagem": result["montagem"],
                "duracao_s": round(duration, 3),
                "iniciada_em": session["started_at"].isoformat(timespec="seconds"),
                "projeto_id": session["project_id"],
                "dispositivo": session.get("device", ""),
                "pausas": session["pausas"],
                "relatos_lidos": session["sections"],
                "fonte_palavras": source,
                "observacao": note,
                "reconhecimento": self.recognizer.info,
                "palavras_tempo_real": session["palavras"],
                "palavras_finais": final_words,
                "relatos": sections_data,
                "revisao": result["revisao"],
                "ocorrencias": session["ocorrencias"],
            })
            servicos_voz.gravar_json(transcript_json, {
                "arquivo_audio": str(path),
                "gerado_em": datetime.now().isoformat(timespec="seconds"),
                "fonte": source,
                "texto": text,
                "palavras": final_words,
                "parametros": (file_message or {}).get("parametros", {}),
            })
            transcript_txt.write_text(text + "\n", encoding="utf-8")
        except OSError:
            servicos_voz.LOG.exception("Falha ao salvar os dados da sessão %s", session["id"])

        # continuidade: registra o progresso CONFIRMADO desta sessão (alinhamento final)
        if self.current_project and session["project_id"] == self.current_project.get("id"):
            try:
                self._continuity_register(session, locals().get("aligners") or {}, sections_data,
                                          result["montagem"])
            except Exception:
                servicos_voz.LOG.exception("Registrar continuidade da sessão %s", session["id"])
            try:
                if self.audio_config.get("montagem", "v3") == "v3" and servicos_voz.motor_vosk_disponivel():
                    self._v3_start(session, sections_data)
                else:
                    self._v2_start(session, sections_data)
            except Exception:
                servicos_voz.LOG.exception("Iniciar montagem final da sessão %s", session["id"])

        status = "Sessão concluída" if not note else f"Sessão concluída ({note})"
        self._update_recording_entry(
            session["project_id"], session.get("recording_id"),
            transcription_status=status, transcript=text,
            transcript_json=str(transcript_json), transcript_txt=str(transcript_txt),
            transcript_saved_at=now_text(), session_json=str(session_file),
            montage_path=result["montagem"] or "", takes=result["tomadas"],
            retakes=result["regravacoes"], review_items=len(result["revisao"]),
        )
        servicos_voz.LOG.info("Sessão %s finalizada: %s palavras, %s regravações, revisão %s, %s",
                              session["id"], len(final_words), result["regravacoes"], len(result["revisao"]), note)
        if result["revisao"]:
            listed = "; ".join(
                f"{'tomada não aplicada' if r['tipo'] == 'regravacao_nao_aplicada' else 'trecho não lido'} em “{r['palavra']}”"
                for r in result["revisao"][:4])
            self.review_label.setText(f"⚠  Para revisar ({len(result['revisao'])}): {listed}")
        else:
            self.review_label.setText("✓  Nada pendente de revisão.")
        self._log_event(
            f"Sessão salva: {result['regravacoes']} regravação(ões) aplicada(s) na montagem"
            if result["montagem"] else "Sessão salva (sem montagem: nenhum trecho do roteiro reconhecido)",
            "#21D45A")
        self.session_status_label.setText(
            f"Original preservado: {path.name}" + (f"  ·  Montagem: {Path(result['montagem']).name}" if result["montagem"] else ""))
        self._set_narration("Sessão salva", "verde")
        self.session = None
        self.recording_project_id = None
        self._load_resume_state()          # próxima palavra e progresso salvos
        self._set_recording_ui("parado")   # "Continuar Gravação" se o relato estiver incompleto
        self.voice_scroll_label.setText(
            "◌  Rolagem automática pela voz: ativa durante a gravação. Setas e roda do mouse rolam o texto manualmente.")
        self._refresh_highlight(scroll=False)

    def fit_to_viewport(self, height):
        """Teleprompter + controles ocupam no máximo a altura visível. A altura
        do painel é uma fração desse espaço: 0,83 por padrão ou a escolhida
        pelo usuário na alça (salva em config_audio.json)."""
        controls = max(px(58), self.start_button.sizeHint().height())
        self._tp_target_h = max(1, height - controls - px(12) - px(16) - px(8))
        self._tp_apply_size()

    # ------------------------------------------------------------------
    # Teleprompter redimensionável (alça). Só muda as dimensões do painel:
    # rolagem, destaque, reconhecimento e gravação não são tocados.
    # ------------------------------------------------------------------
    def _tp_saved_fractions(self):
        def fraction(key, default):
            try:
                value = float(self.audio_config.get(key, default))
            except (TypeError, ValueError):
                return default
            return min(1.0, max(0.05, value))
        return (fraction("teleprompter_altura_frac", TELEPROMPTER_FATOR_ALTURA),
                fraction("teleprompter_largura_frac", TELEPROMPTER_FRACAO_LARGURA))

    def _tp_limits(self):
        """(alt. mín., alt. máx., larg. mín., larg. máx., larg. disponível): nunca
        menor que o necessário para cabeçalho, setas e aviso; nunca maior que o
        espaço visível (altura) nem que a coluna da página (largura)."""
        panel = self.reading_panel
        min_h = max(px(TELEPROMPTER_ALTURA_MINIMA), panel.minimumSizeHint().height())
        max_h = max(min_h, self._tp_target_h or min_h)
        available = self.narration_panel.width() if self.narration_panel.width() > px(100) else 0
        min_w = max(px(TELEPROMPTER_LARGURA_MINIMA), panel.minimumSizeHint().width())
        max_w = max(min_w, available) if available else QWIDGETSIZE_MAX
        return min_h, max_h, min_w, max_w, available

    def _tp_apply_size(self):
        if self._tp_target_h is None:
            return
        min_h, max_h, min_w, max_w, available = self._tp_limits()
        height = int(round(self._tp_target_h * self.tp_height_frac))
        self.reading_panel.setFixedHeight(min(max_h, max(min_h, height)))
        self._tp_apply_width()

    def _tp_apply_width(self):
        min_h, max_h, min_w, max_w, available = self._tp_limits()
        if not available or self.tp_width_frac >= 0.999:
            width = QWIDGETSIZE_MAX
        else:
            width = min(max_w, max(min_w, int(round(available * self.tp_width_frac))))
        if self.reading_panel.maximumWidth() != width:
            self.reading_panel.setMaximumWidth(width)

    def _tp_capture_anchor(self):
        """Guarda a palavra atual (ou a primeira visível) e sua altura relativa
        na área de texto, para mantê-la no mesmo lugar depois de redimensionar."""
        if not self.tp_tokens:
            return None
        viewport = self.teleprompter.viewport()
        if self.tp_current_token is not None:
            position = self.tp_tokens[self.tp_current_token]["inicio"]
        else:
            position = self.teleprompter.cursorForPosition(QPoint(px(4), px(4))).position()
        cursor = QTextCursor(self.teleprompter.document())
        cursor.setPosition(position)
        y = self.teleprompter.cursorRect(cursor).top()
        ratio = min(0.85, max(0.0, y / max(1, viewport.height())))
        return position, ratio

    def _tp_restore_anchor(self):
        anchor = self._tp_anchor
        if anchor is None or not self.tp_tokens:
            return
        if self.scroll_animation is not None and \
                self.scroll_animation.state() == QAbstractAnimation.State.Running:
            return  # a rolagem automática já está levando o texto ao lugar certo
        position, ratio = anchor
        cursor = QTextCursor(self.teleprompter.document())
        cursor.setPosition(min(position, max(0, self.teleprompter.document().characterCount() - 1)))
        bar = self.teleprompter.verticalScrollBar()
        y = self.teleprompter.cursorRect(cursor).top() + bar.value()
        target = int(y - ratio * self.teleprompter.viewport().height())
        bar.setValue(max(bar.minimum(), min(bar.maximum(), target)))

    def _tp_resize_start(self):
        self._tp_drag = (self.reading_panel.width(), self.reading_panel.height())
        self._tp_anchor = self._tp_capture_anchor()

    def _tp_resize_drag(self, dx, dy):
        if self._tp_drag is None or self._tp_target_h is None:
            return
        start_w, start_h = self._tp_drag
        min_h, max_h, min_w, max_w, available = self._tp_limits()
        height = min(max_h, max(min_h, start_h + dy))
        self.tp_height_frac = height / self._tp_target_h
        if available:
            width = min(max_w, max(min_w, start_w + dx))
            self.tp_width_frac = 1.0 if width >= available - 1 else width / available
        self._tp_apply_size()

    def _tp_resize_end(self):
        if self._tp_drag is None:
            return
        self._tp_drag = None
        self._tp_save_size()
        QTimer.singleShot(30, self._tp_finish_anchor)

    def _tp_finish_anchor(self):
        self._tp_restore_anchor()
        self._tp_anchor = None
        if self.session is not None:
            self._auto_scroll()  # respeita a pausa de rolagem manual, como sempre

    def _tp_resize_reset(self):
        """Duplo clique na alça: volta ao tamanho padrão."""
        self._tp_drag = None
        self._tp_anchor = self._tp_capture_anchor()
        self.tp_height_frac = TELEPROMPTER_FATOR_ALTURA
        self.tp_width_frac = TELEPROMPTER_FRACAO_LARGURA
        self._tp_apply_size()
        self._tp_save_size()
        QTimer.singleShot(30, self._tp_finish_anchor)

    def _tp_save_size(self):
        self.audio_config["teleprompter_altura_frac"] = round(self.tp_height_frac, 4)
        self.audio_config["teleprompter_largura_frac"] = round(self.tp_width_frac, 4)
        try:
            servicos_voz.salvar_config_audio(self.store.directory, self.audio_config)
        except OSError:
            pass  # o tamanho continua valendo nesta execução

    def _show_reading_area(self):
        """Durante a gravação, leva teleprompter e controles para a área visível."""
        if self.outer_scroll is None:
            return
        page_bar = self.outer_scroll.verticalScrollBar()
        top = self.reading_panel.mapTo(self.outer_scroll.widget(), QPoint(0, 0)).y()
        target = max(page_bar.minimum(), min(page_bar.maximum(), top - px(8)))
        animation = QPropertyAnimation(page_bar, b"value", self)
        animation.setDuration(450)
        animation.setStartValue(page_bar.value())
        animation.setEndValue(int(target))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.start()
        self._page_scroll_animation = animation

    def _set_recording_ui(self, state):
        if not hasattr(self, "start_button"):
            return  # chamado durante a construção da página
        active = state in ("gravando", "pausado")
        self.start_button.setEnabled(state == "parado")
        self.pause_button.setEnabled(active)
        self.finish_button.setEnabled(active)
        self.pause_button.setText("▶  Continuar Gravação" if state == "pausado" else "Ⅱ  Pausar Gravação")
        entry = self._continuity_entry() if state == "parado" else None
        has_progress = bool(entry and continuidade.sessoes_validas(entry))
        self.reset_button.setEnabled(state == "parado" and has_progress)
        if state == "finalizando":
            self.start_button.setText("⏳  Finalizando…")
        elif entry is not None and entry["estado"] == "concluido":
            self.start_button.setText("✓  Relato Concluído — Nova Gravação")
        elif entry is not None and entry["estado"] == "em_andamento":
            # sessão encerrada com o relato incompleto (inclusive após reabrir o programa)
            self.start_button.setText("◉  Continuar Gravação")
        else:
            self.start_button.setText("◉  Iniciar Gravação")
        if active:
            self._update_recording_time(self.engine.seconds)
        else:
            self._engine_state_changed(*self.engine.state)
        self.update_microphone_label() if state == "parado" else None

    def _engine_error(self, message):
        if self.session is not None and not self.session.get("finalizing"):
            self._log_event("Problema no microfone — sessão encerrada para preservar o áudio", "#FF6B73")
            self.finish_recording()
        QMessageBox.warning(self, "Problema no microfone", message)

    def _project_update(self, project_id, mutate):
        """Relê o projeto do disco, aplica a alteração e salva (preserva o restante)."""
        if not project_id:
            return None
        project = self.store.get(project_id)
        if not project:
            return None
        mutate(project)
        project["updated_at"] = now_text()
        saved = self.store.save(project)
        if self.current_project and self.current_project.get("id") == project_id:
            self.current_project["recordings"] = saved.get("recordings", [])
            self.current_project["updated_at"] = saved.get("updated_at")
            self.refresh_recordings()
        return saved

    def _update_recording_entry(self, project_id, recording_id, **fields):
        def mutate(project):
            for item in project.get("recordings", []):
                if item.get("id") == recording_id:
                    item.update(fields)
        self._project_update(project_id, mutate)

    def shutdown(self):
        """Ao fechar a janela: finaliza o WAV, salva a sessão e encerra os processos."""
        if self.session is not None:
            if not self.session.get("finalizing"):
                self.finish_recording(transcribe=False)
            if self.session is not None:
                self._finalize_session(None, note="Aplicativo fechado durante a finalização")
        self.meter_timer.stop()
        self.engine.shutdown()
        self.recognizer.stop()
        self.fast_tracker.stop()
        # análise definitiva em andamento: espera terminar (alguns segundos) para
        # não perder a montagem final; depois disso o processo é encerrado
        for job in list(self._v3_jobs.values()):
            runner = job.get("runner")
            if runner is not None and runner.running:
                runner._process.waitForFinished(60000)
                runner.cancel()

class PlaceholderPage(QWidget):
    def __init__(self, name, description):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(28), px(25), px(28), px(25))
        title = QLabel(name)
        title.setObjectName("PageTitle")
        description_label = QLabel(description)
        description_label.setObjectName("Muted")
        description_label.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(description_label)
        layout.addStretch()


class MainWindow(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.prompt_store = PromptStore(store.directory)
        self.setWindowTitle("ARQUIVO RESTRITO — Fábrica de Vídeos | R3.6A")
        self.resize(px(1600), px(900))
        self.setMinimumSize(px(1100), px(700))

        # Estrutura: menu lateral fixo (altura total, desde o topo) à esquerda;
        # à direita, UMA área rolável com o cabeçalho + páginas, e o rodapé.
        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        right_column = QVBoxLayout()
        right_column.setContentsMargins(0, 0, 0, 0)
        right_column.setSpacing(0)
        self.main_scroll = SmoothScroll()
        self.main_scroll.setObjectName("MainScroll")
        self.main_scroll.setWidgetResizable(False)
        self.main_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.main_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.main_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        main_content = QWidget()
        main_content.setObjectName("ContentArea")
        main_layout = QVBoxLayout(main_content)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.main_scroll.setWidget(main_content)

        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(px(112))
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_image = QLabel()
        image_path = os.path.join(os.path.dirname(__file__), "assets", "header_arquivo_restrito.png")
        if os.path.exists(image_path):
            pixmap = QPixmap(image_path)
            header_image.setPixmap(pixmap)
            header_image.setScaledContents(True)
            # a imagem não impõe largura mínima; a altura acompanha a largura
            # da área principal mantendo a proporção original (sem distorção)
            header_image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            header_image.setMinimumSize(1, 1)
            self._header_aspect = pixmap.height() / max(1, pixmap.width())
        else:
            header_image.setText("ARQUIVO RESTRITO — FÁBRICA DE VÍDEOS")
            header_image.setObjectName("HeaderFallback")
        self.header = header
        header_layout.addWidget(header_image)
        main_layout.addWidget(header)  # rola junto com o conteúdo

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        self.sidebar=sidebar
        sidebar.setFixedWidth(px(255))
        self.sidebar_layout = QVBoxLayout(sidebar)
        self.sidebar_layout.setContentsMargins(px(9), px(18), px(9), px(15))
        self.sidebar_layout.setSpacing(px(9))
        self.sidebar_toggle=QPushButton(); self.sidebar_toggle.icon_only("left"); self.sidebar_toggle.setFixedSize(px(35),px(32)); self.sidebar_toggle.setToolTip("Recolher Menu"); self.sidebar_toggle.clicked.connect(self.toggle_sidebar)
        self.sidebar_layout.addWidget(self.sidebar_toggle,0,Qt.AlignmentFlag.AlignRight)
        self.sidebar_compact=False
        self.pages = CurrentStack()
        self.pages.setObjectName("ContentArea")
        self.navigation_buttons = []
        self.page_indices = {}

        self.home_page = ProjectHomePage(self.store, self.open_project, self.new_project)
        self.ai_service = None
        if IA_DISPONIVEL:
            # a IA nunca concorre com uma gravação ativa do Estúdio Inteligente
            self.ai_service = ServicoIA(self.store.directory,
                                        gravacao_ativa=lambda: getattr(getattr(self, "recording_page", None),
                                                                       "session", None) is not None,
                                        parent=self)
        self.episode_page = EpisodePage(self.store, self.prompt_store, self.editor_saved, self.show_home,
                                        ai_service=self.ai_service)
        self.recording_page = RecordingPage(self.store)
        self.prompts_page = PromptLibraryPage(self.prompt_store)

        self.add_page("Home", "⌂", self.home_page)
        self.add_page("Criar Novo Episódio", "＋", self.episode_page)
        self.add_page("Gravação", "◉", self.recording_page)
        self.add_page("Edição Automática", "⚒", PlaceholderPage("Edição Automática", "Montagem e edição dos vídeos gravados."))
        self.add_page("Cortes (Reels/Shorts)", "⊕", PlaceholderPage("Cortes (Reels/Shorts)", "Criação de vídeos curtos a partir dos projetos."))
        self.add_page("Configurações", "⚙", PlaceholderPage("Configurações", "Preferências gerais do sistema."))
        self.add_page("Prompts", "▤", self.prompts_page)

        self.sidebar_layout.addStretch()
        # menu imóvel; só em monitores muito baixos ganha rolagem própria
        sidebar_scroll = QScrollArea()
        sidebar_scroll.setObjectName("SidebarScroll")
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar_scroll=sidebar_scroll
        sidebar_scroll.setFixedWidth(px(255))
        sidebar_scroll.setWidget(sidebar)
        root_layout.addWidget(sidebar_scroll)

        main_layout.addWidget(self.pages, 0)
        main_layout.addStretch(1)
        main_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        right_column.addWidget(self.main_scroll, 1)
        root_layout.addLayout(right_column, 1)
        self.recording_page.outer_scroll = self.main_scroll
        self.main_scroll.viewport().installEventFilter(self)
        self._layout_timer=QTimer(self); self._layout_timer.setSingleShot(True); self._layout_timer.setInterval(40); self._layout_timer.timeout.connect(self._fit_active_layout)
        self.pages.installEventFilter(self)
        self.episode_page.stack.installEventFilter(self)
        QApplication.instance().installEventFilter(self)
        self.episode_page.stack.currentChanged.connect(lambda _: self._layout_timer.start())
        self.pages.currentChanged.connect(self._update_page_policies)
        self._update_page_policies(self.pages.currentIndex())

        footer = QFrame()
        footer.setObjectName("Footer")
        footer.setFixedHeight(px(38))
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(px(18), 0, px(18), 0)
        dot = QLabel("●")
        dot.setObjectName("StatusDot")
        status = QLabel("Projetos e prompts salvos localmente  |  Microfone, reconhecimento e teleprompter inteligente ativos  |  Câmera ainda não conectada")
        status.setObjectName("StatusLabel")
        footer_layout.addWidget(dot)
        footer_layout.addWidget(status)
        footer_layout.addStretch()
        right_column.addWidget(footer)
        self.show_home()
        if QSettings().value("interface/menu_compacto",False,type=bool): self.toggle_sidebar()

    def toggle_sidebar(self):
        self.sidebar_compact=not self.sidebar_compact
        target=px(60 if self.sidebar_compact else 255)
        for name,button in self.navigation_buttons:
            button.setProperty("compact",self.sidebar_compact)
            button.setMinimumWidth(0)
            if self.sidebar_compact: button.icon_only(button._nav_icon)
            else: button.setText(name); button.setIcon(ui_icon(button._nav_icon))
            button.setToolTip(name); button.style().unpolish(button); button.style().polish(button)
        self.sidebar_toggle.icon_only("right" if self.sidebar_compact else "left")
        self.sidebar_toggle.setToolTip("Expandir Menu" if self.sidebar_compact else "Recolher Menu")
        # Animate both widths as one value; header already follows viewport resize.
        old=self.sidebar_scroll.width()
        if hasattr(self,"_menu_anim"): self._menu_anim.stop()
        from PySide6.QtCore import QVariantAnimation
        self._menu_anim=QVariantAnimation(self); self._menu_anim.setStartValue(old); self._menu_anim.setEndValue(target); self._menu_anim.setDuration(160); self._menu_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        def resize_menu(w):
            self.sidebar.setFixedWidth(int(w)); self.sidebar_scroll.setFixedWidth(int(w))
            if hasattr(self,"_layout_timer"): self._layout_timer.start()
        self._menu_anim.valueChanged.connect(resize_menu); self._menu_anim.finished.connect(lambda: self._layout_timer.start()); self._menu_anim.start(); QSettings().setValue("interface/menu_compacto",self.sidebar_compact)

    def _fit_active_layout(self):
        if getattr(self,'_fitting_active',False):return
        page=self.pages.currentWidget()
        if page is None:return
        self._fitting_active=True
        try:
            viewport=self.main_scroll.viewport();content=self.main_scroll.widget()
            width=max(1,viewport.width())
            # A largura atual, após abrir/recolher o menu, vem antes da altura.
            if content.width()!=width:content.resize(width,content.height())
            if self.pages.width()!=width:self.pages.resize(width,self.pages.height())
            if page is self.episode_page:
                self.episode_page.setup_theme_row.setDirection(QHBoxLayout.Direction.LeftToRight if width>=px(1250) else QHBoxLayout.Direction.TopToBottom)
                self.episode_page.stack.fit_height(width)
            h=self.pages.fit_height(width)
            target=max(viewport.height(),self.header.height()+h)
            if content.size()!=QSize(width,target):content.resize(width,target)
            content.layout().activate()
            self.pages.layout().activate()
            # A barra resulta da altura física do conteúdo; quando cabe, o range é zero.
        finally:self._fitting_active=False

    def _update_page_policies(self,current):
        self.pages.refresh_size()
        self.main_scroll.verticalScrollBar().setValue(0)
        if hasattr(self,'_layout_timer'):self._layout_timer.start()

    def eventFilter(self, watched, event):
        try:
            kind=event.type()
            if watched is self.main_scroll.viewport() and kind==QEvent.Type.Resize:
                aspect=getattr(self,'_header_aspect',None)
                if aspect:self.header.setFixedHeight(max(px(60),int(event.size().width()*aspect)))
                self.recording_page.fit_to_viewport(event.size().height())
                if hasattr(self,'_layout_timer'):self._layout_timer.start()
            elif kind==QEvent.Type.LayoutRequest and isinstance(watched,QWidget) and hasattr(self,'_layout_timer'):
                page=self.pages.currentWidget()
                if not getattr(self,'_fitting_active',False) and (watched is page or watched is self.pages or (page is not None and page.isAncestorOf(watched) and watched.isVisible())):
                    self._layout_timer.start()
        except (AttributeError,RuntimeError):pass
        return super().eventFilter(watched,event)

    def closeEvent(self, event):
        # Finaliza com segurança uma gravação em andamento antes de fechar.
        for editor in self.episode_page.report_editors: editor.stop_voice()
        self.recording_page.shutdown()
        if self.ai_service is not None:
            self.ai_service.encerrar()  # descarrega o modelo local (tarefa fica retomável)
        super().closeEvent(event)

    def add_page(self, name, icon, page):
        index = self.pages.addWidget(page)
        self.page_indices[name] = index
        button = QPushButton(name)
        button._nav_icon={"Home":"home","Criar Novo Episódio":"plus","Gravação":"mic","Edição Automática":"film","Cortes (Reels/Shorts)":"scissors","Configurações":"gear","Prompts":"file"}.get(name,"more")
        button.setIcon(ui_icon(button._nav_icon)); button.setToolTip(name)
        button.setObjectName("NavButton")
        button.setMinimumHeight(px(48))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda checked=False, n=name: self.navigate(n))
        self.sidebar_layout.addWidget(button)
        self.navigation_buttons.append((name, button))
        return button

    def navigate(self, name):
        if name == "Criar Novo Episódio":
            self.new_project()
            return
        if name=="Home":
            self.show_home(); return
        if self.pages.currentWidget() is self.episode_page: self.episode_page.persist_on_leave()
        self.pages.setCurrentIndex(self.page_indices[name])
        self.update_nav(name)
        if name == "Home":
            self.home_page.refresh()
        elif name == "Prompts":
            self.prompts_page.refresh()

    def update_nav(self, active_name):
        for name, button in self.navigation_buttons:
            button.setObjectName("ActiveNav" if name == active_name else "NavButton")
            button.style().unpolish(button)
            button.style().polish(button)

    def show_home(self):
        if self.pages.currentWidget() is self.episode_page: self.episode_page.persist_on_leave()
        self.pages.setCurrentIndex(self.page_indices["Home"])
        self.update_nav("Home")
        self.home_page.category_filter.setCurrentText("Todos")
        self.home_page.refresh()

    def new_project(self):
        if self.pages.currentWidget() is self.episode_page: self.episode_page.persist_on_leave()
        self.episode_page.show_setup()
        self.pages.setCurrentIndex(self.page_indices["Criar Novo Episódio"])
        self.update_nav("Criar Novo Episódio")

    def open_project(self, project_id):
        project = self.store.get(project_id)
        if project:
            self.episode_page.load_project(project)
            self.pages.setCurrentIndex(self.page_indices["Criar Novo Episódio"])
            self.update_nav("Criar Novo Episódio")

    def delete_project_confirmed(self,pid):
        p=self.store.get(pid)
        if not p: return
        rec=self.recording_page
        if (self.ai_service and self.ai_service.ocupado) or getattr(rec,'session',None) or getattr(rec,'_v2_jobs',{}) or getattr(rec,'_v3_jobs',{}) or any(e.voice_active() for e in getattr(self.episode_page,'report_editors',[]) if hasattr(e,'voice_active')):
            QMessageBox.warning(self,'Excluir Projeto','Encerre a gravação, montagem ou tarefa de IA antes de excluir.'); return
        answer=QMessageBox.question(self,'Excluir Projeto',f"Você deseja realmente deletar este projeto?\n\n{p.get('title','')}\n\nOs relatos, áudios, vídeos, imagens e arquivos exclusivos serão excluídos definitivamente. Arquivos primários e mídias externas compartilhadas serão preservados. Não poderá desfazer.",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes: return
        if getattr(rec,'current_project',None) and rec.current_project.get('id')==pid:
            if getattr(rec,'player',None):
                rec.player.stop(); rec.player.setSource(QUrl())
            rec.set_project(None)
        try: pending=pr2.delete_owned_project(self.store.file_path,Path(__file__).resolve().parents[1]/'04_PROJETOS',pid)
        except Exception as e:
            QMessageBox.warning(self,'Exclusão Interrompida',str(e)); self.home_page.refresh(); return
        if self.episode_page.project and self.episode_page.project.get('id')==pid:
            self.episode_page.show_setup(); self.episode_page.report_editors=[]
        self.show_home()
        if pending: QMessageBox.warning(self,'Exclusão Incompleta','Projeto removido. Alguns arquivos estavam bloqueados e não foram apagados:\n'+'\n'.join(pending))
    def editor_saved(self, project):
        self.home_page.refresh()
        if project and self.recording_page.current_project:
            if self.recording_page.current_project.get("id") == project.get("id"):
                self.recording_page.set_project(project)


STYLESHEET = """
QMainWindow, QWidget {
    background-color: #080D12;
    color: #E8E9EC;
    font-family: "Segoe UI";
    font-size: 14px;
}
QLabel { background-color: transparent; color: #E8E9EC; }
#Header { background-color: #101820; border-bottom: 2px solid #8F171B; }
#HeaderFallback { color: #F4F1EE; font-size: 30px; font-weight: 900; }
#Sidebar { background-color: #0C131B; border-right: 1px solid #27313B; }
#NavButton {
    background-color: transparent; color: #D1D5DA; border: none; border-radius: 9px;
    text-align: left; padding-left: 15px; font-size: 15px; font-weight: bold;
}
#NavButton:hover { background-color: #202A34; }
#ActiveNav {
    background-color: #351619; color: #FFBFC0; border: 1px solid #671B20;
    border-radius: 9px; text-align: left; padding-left: 15px; font-size: 15px; font-weight: bold;
}
#ContentArea { background-color: #080D12; }
#PageTitle { color: #F0F0F0; font-size: 25px; font-weight: bold; }
#Panel, #ProjectCard, #EditorSection, #EmptyState {
    background-color: #101820; border: 1px solid #303C49; border-radius: 12px;
}
#PanelTitle, #SectionHeading { color: #FFFFFF; font-size: 16px; font-weight: bold; }
#Muted { color: #A7B0BB; font-size: 12px; }
#CameraBadge {
    background-color: #173C2A; color: #B9F5C9; border-radius: 7px;
    padding: 6px 10px; font-weight: bold;
}
#WaitingBadge {
    background-color: #4A171B; color: #FFC2C5; border-radius: 7px;
    padding: 6px 9px; font-size: 11px; font-weight: bold;
}
#ReviewBadge {
    background-color: #17405A; color: #C7E9FF; border-radius: 7px;
    padding: 6px 9px; font-size: 11px; font-weight: bold;
}
#CameraPreview, #VideoPreview { background-color: #05080C; border: 1px solid #263440; border-radius: 9px; }
#PreviewIcon { color: #687786; font-size: 42px; }
#PreviewText { color: #8A96A3; font-size: 17px; font-weight: bold; }
#MeterInactive { background-color: #26333C; border: 1px solid #34424D; border-radius: 2px; }
#MeterGreen { background-color: #21D45A; border: 1px solid #1AA847; border-radius: 2px; }
#MeterYellow { background-color: #F0A12B; border: 1px solid #C47F17; border-radius: 2px; }
#MeterRed { background-color: #E5222D; border: 1px solid #B0141D; border-radius: 2px; }
#StorySelectButton {
    text-align: left; background-color: #17212B; border: 1px solid #263440;
    border-radius: 8px; color: #F1F3F5;
}
#StorySelectButton:checked { background-color: #153B2A; border: 1px solid #25864A; }
#StoryIcon { color: #D7E1EA; font-size: 20px; }
#StoryName { color: #F1F3F5; font-size: 13px; font-weight: bold; }
#SmallRedButton, #PrimaryButton {
    background-color: #A9000B; color: #FFFFFF; border: 1px solid #E12B35;
    border-radius: 8px; padding: 8px 12px; font-weight: bold;
}
#SmallRedButton:hover, #PrimaryButton:hover { background-color: #D71924; }
#StageButton, #ActiveStage, #EdgeStage, #ActiveEdgeStage {
    border-radius: 9px; padding: 6px; min-width: 92px;
}
#StageButton { background-color: #19232D; color: #F0F0F0; border: 1px solid #384552; }
#StageButton:hover { background-color: #273544; }
#ActiveStage { background-color: #49171B; color: #FFB9BA; border: 1px solid #B01C25; }
#EdgeStage, #ActiveEdgeStage { background-color:#F6E4A1; border:1px solid #D9BE64; color:#493B17; }
#ActiveEdgeStage { background-color:#F6E4A1; border:2px solid #BA731B; }
#EdgeStage:hover { background-color:#F9EDBB; }
#EdgeStage QLabel#StageMain, #ActiveEdgeStage QLabel#StageMain { color:#493B17; }
#EdgeStage QLabel#StageDetail, #ActiveEdgeStage QLabel#StageDetail { color:#594B26; }
#StageMain { color: #F5F5F5; font-size: 14px; font-weight: bold; }
#StageDetail { color: #B4BDC6; font-size: 11px; }
#Teleprompter { background-color: #0B1219; color: #E8E9EC; border: 1px solid #273744; border-radius: 8px; padding: 7px; }
#AccentText { color: #F09A78; font-weight: bold; }
#NarrationWaiting { background-color: #202A34; color: #D4DCE4; border: 1px solid #44515E; border-radius: 8px; padding: 12px; font-weight: bold; }
#RecordingRow { background-color: #17212B; border: 1px solid #263440; border-radius: 8px; }
#PlayButton { background-color: #202D38; color: #E8EDF2; border: 1px solid #344451; border-radius: 8px; min-width: 38px; max-width: 38px; min-height: 38px; }
#PlayButton:hover { background-color: #344451; }
#RecordingName { color: #E8EDF2; font-size: 12px; }
#PlayerSlider::groove:horizontal { background: #263744; height: 5px; border-radius: 2px; }
#PlayerSlider::handle:horizontal { background: #D71924; width: 12px; margin: -5px 0; border-radius: 6px; }
#SecondaryButton, #DangerButton {
    background-color: #19232D; color: #F0F0F0; border: 1px solid #303C49;
    border-radius: 9px; padding: 9px 13px; font-weight: bold;
}
#SecondaryButton:hover { background-color: #273544; }
#PrimaryButton:disabled { background-color: #3A1B1E; color: #8E7376; border-color: #3A1B1E; }
#SecondaryButton:disabled { background-color: #141C24; color: #5D6874; }
#DangerButton { color: #FFB9BA; border-color: #74343A; }
#Footer { background-color: #101820; border-top: 1px solid #303A45; }
#StatusDot { color: #24D653; font-size: 15px; }
#StatusLabel { color: #C9D0D7; font-size: 11px; }
#ProjectCard { min-height: 180px; }
#ProjectCard:hover { border: 1px solid #7C343B; }
#ProjectIcon { color: #E4B6B8; font-size: 25px; }
#ProjectTitle { color: #FFFFFF; font-size: 16px; font-weight: bold; }
#ProjectStatus { color: #FFCF9A; background-color: #392A1B; border-radius: 6px; padding: 4px 7px; font-size: 11px; font-weight: bold; }
#ProjectSummary { color: #AEB8C2; font-size: 12px; }
#SearchInput, #EditorInput {
    background-color: #111B24; color: #F0F2F4; border: 1px solid #344451;
    border-radius: 8px; padding: 10px; selection-background-color: #8F171B;
}
#SearchInput { min-height: 22px; }
#ViewToggle, #ViewToggleActive {
    background-color: #19232D; color: #D8E0E7; border: 1px solid #344451;
    border-radius: 8px; padding: 9px 12px; font-weight: bold;
}
#ViewToggleActive { background-color: #351619; color: #FFBFC0; border-color: #8F252C; }
#EmptyIcon { color: #657482; font-size: 42px; }
#EmptyText { color: #C5CED7; font-size: 15px; line-height: 1.5; }
#EditorText { background-color: #0D151D; color: #E8EDF2; border: 1px solid #344451; border-radius: 8px; padding: 8px; }
#ProjectPicker { background-color: #0D151D; color: #E8EDF2; border: 1px solid #344451; border-radius: 8px; padding: 6px; }

#SelectedBadge { color: #8FE1A5; background-color: #153B2A; border: 1px solid #267A49; border-radius: 7px; padding: 6px 10px; font-size: 11px; font-weight: bold; }
#EpisodeThemeInput { background-color: #142A39; color: #F3F6F8; border: 1px solid #3A5263; border-radius: 10px; padding: 13px; font-size: 16px; font-weight: bold; }
#EpisodeThemeDisplay { color: #F3F6F8; background-color: #142A39; border: 1px solid #344B5B; border-radius: 9px; padding: 12px; font-size: 17px; font-weight: bold; }
#EpisodeCombo, #CompactCombo { background-color: #0D1721; color: #F0F2F4; border: 1px solid #405362; border-radius: 8px; padding: 9px; min-height: 24px; }
#PromptSelectedName { color: #F0F4F7; font-size: 15px; font-weight: bold; }
#PromptReady { color: #62D88A; background-color: #153B2A; border: 1px solid #267A49; border-radius: 7px; padding: 4px 8px; font-size: 11px; font-weight: bold; }
#PromptPending { color: #F2C078; background-color: #3A2B18; border: 1px solid #76572B; border-radius: 7px; padding: 4px 8px; font-size: 11px; font-weight: bold; }
#CreateEpisodeButton { background-color: #008B36; color: white; border: 1px solid #1AC05B; border-radius: 12px; padding: 12px 18px; font-size: 17px; font-weight: bold; }
#CreateEpisodeButton:hover { background-color: #0AA64A; }
#ReportCard { background-color: #132A39; border: 1px solid #344B5B; border-radius: 12px; }
#IAPanel { background-color: #101F2C; border: 1px solid #7A2A31; border-radius: 12px; }
#ReportNumber { color: #E7B17A; font-size: 14px; font-weight: 900; letter-spacing: 1px; }
#ReportTitleInput { background-color: #142A39; color: #F1F4F6; border: 1px solid #486071; border-radius: 8px; padding: 8px 10px; font-size: 14px; font-weight: bold; }
#FieldLabel { color: #E8EDF2; font-size: 12px; font-weight: bold; }
#ReportTextEdit { background-color: #0D1B27; color: #E8EDF2; border: 1px solid #405464; border-radius: 7px; padding: 7px; font-size: 12px; }
#ProtagonistCaption { color: #E8C77F; font-size: 11px; font-weight: bold; }
#InlineProtagonistInput, #InlineAgeInput { background-color: transparent; color: #E8D59D; border: none; border-bottom: 1px solid #6A5A35; padding: 3px 5px; font-weight: bold; }
#MicrophoneButton { background-color: #202D38; color: #D5DCE5; border: 1px solid #465764; border-radius: 7px; min-width: 34px; max-width: 34px; min-height: 29px; max-height: 29px; }
#MicrophoneButton:hover { background-color: #2C3C49; }
#HarmonyButton { background-color: #087B3B; color: #FFFFFF; border: 1px solid #21B96B; border-radius: 8px; padding: 7px 12px; font-weight: bold; }
#HarmonyWaiting { color: #E5C27B; font-size: 11px; }
#CharacterNameRow, #ProtagonistNameRow { background-color: #1A3445; border: 1px solid #3B5363; border-radius: 6px; }
#ProtagonistNameRow { background-color: #F5E7B7; border: 1px solid #D7BD72; }
#CharacterNameInput { background-color: transparent; color: #E8EDF2; border: none; padding: 3px; }
#ProtagonistNameRow #CharacterNameInput { color: #24201A; font-weight: bold; }
#MiniActionButton { background-color: transparent; color: #B7C5D0; border: none; padding: 1px 4px; min-width: 20px; max-width: 24px; font-weight: bold; }
#MiniActionButton:hover { color: #FFFFFF; background-color: #354B5A; border-radius: 4px; }
#ProtagonistNameRow #MiniActionButton { color: #51472E; }
#PromptCheck { color: #C9D4DE; font-size: 11px; }
#SaveReportButton { background-color: #078B3C; color: white; border: 1px solid #22C465; border-radius: 7px; padding: 7px 12px; font-weight: bold; }
#PlanningCard { background-color: #15374A; border: 1px solid #2D5268; border-radius: 10px; }
#PlanningIcon { color: #78BCE8; font-size: 20px; }
#PlanningValue { color: #F2F5F7; font-size: 25px; font-weight: bold; }
#PlanningValueSmall { color: #F2F5F7; font-size: 14px; font-weight: bold; }
#PlanningProgress { background-color: #1D3441; border: none; border-radius: 5px; min-height: 9px; max-height: 9px; }
#PlanningProgress::chunk { background-color: #08B86C; border-radius: 5px; }

QScrollArea { border: none; }
QScrollBar:vertical { background: #0B1219; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: #344451; min-height: 28px; border-radius: 5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setOrganizationName("ArquivoRestrito")
    app.setApplicationName(APP_NAME)
    configure_ui_scale()
    app.setStyleSheet(scaled_stylesheet(STYLESHEET + refinement_styles()))

    store = ProjectStore()
    window = MainWindow(store)
    window.showMaximized()
    sys.exit(app.exec())
