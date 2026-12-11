# -*- coding: utf-8 -*-
"""
Interface da Central de IA dentro de "Criar Novo Episodio": painel de estado
(modelo, carregamento, tarefa, relato, progresso REAL, tempo, cancelar,
retomar), dialogos de revisao (titulos, nomes, harmonia) e o controlador que
liga os botoes existentes as tarefas do roteirista.

Nao conhece o Estudio Inteligente. Recebe do app.py apenas px() e Panel.
"""

import copy
import json
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QInputDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMessageBox, QProgressBar, QPushButton, QScrollArea, QTextEdit,
                               QVBoxLayout, QWidget)

from . import catalogo, eventos, historico, roteirista, credenciais_gemini
from .calibracao import calibrar_ppm
from . import revisao_editor as rev
from refino_ui import IconButton as QPushButton, label_icon
import refino_dados as rd

_px = int
_Panel = QFrame


def configurar(px, panel_cls):
    global _px, _Panel
    _px, _Panel = px, panel_cls


ROTULOS_TIPO = {"relatos": "Criação dos relatos", "recriar": "Recriar relato", "historia": "História completa",
                "titulos": "Sugestão de títulos", "nomes": "Novos nomes", "harmonia": "Harmonização",
                "abertura": "Abertura e encerramento", "revisao_editor":"Revisão Contextual", "auditoria_editor":"Originalidade", "personagens_editor":"Integração de Personagens"}


def _mmss(segundos):
    segundos = int(segundos or 0)
    return f"{segundos // 60:02d}:{segundos % 60:02d}"


# ----------------------------------------------------------------------
class PainelIA(QFrame):
    def __init__(self, controlador, parent=None):
        super().__init__(parent)
        self.setObjectName("IAPanel")
        self.controlador = controlador
        layout = QVBoxLayout(self)
        layout.setContentsMargins(_px(14), _px(10), _px(14), _px(10))
        layout.setSpacing(_px(6))
        topo = QHBoxLayout()
        titulo = QLabel("CENTRAL DE IA")
        titulo.setObjectName("PanelTitle")
        topo.addWidget(label_icon("spark"))
        topo.addWidget(titulo,1)
        self.modelo = QLabel("")
        self.modelo.setObjectName("Muted")
        self.modelo.setWordWrap(True)
        self.chip = QLabel("Desligada")
        self.chip.setObjectName("PromptPending")
        topo.addWidget(self.chip)
        layout.addLayout(topo)
        layout.addWidget(self.modelo)
        self.configurar_ia = QPushButton("⚙  Configurar IA")
        self.configurar_ia.setObjectName("SecondaryButton")
        self.configurar_ia.clicked.connect(controlador.configurar_motor)
        layout.addWidget(self.configurar_ia, 0, Qt.AlignmentFlag.AlignLeft)
        self.uso_api = QLabel("")
        self.uso_api.setObjectName("Muted")
        self.uso_api.setWordWrap(True)
        layout.addWidget(self.uso_api)
        self.descricao = QLabel("O modelo é carregado automaticamente quando você pede uma criação.")
        self.descricao.setObjectName("Muted")
        self.descricao.setWordWrap(True)
        layout.addWidget(self.descricao)
        self.barra = QProgressBar()
        self.barra.setObjectName("PlanningProgress")
        self.barra.setTextVisible(False)
        self.barra.setRange(0, 1000)
        self.barra.setValue(0)
        layout.addWidget(self.barra)
        baixo = QVBoxLayout()
        self.detalhe = QLabel("")
        self.detalhe.setObjectName("Muted")
        self.detalhe.setWordWrap(True)
        baixo.addWidget(self.detalhe)
        self.retomar = QPushButton("↻  Retomar geração interrompida")
        self.retomar.setObjectName("SecondaryButton")
        self.retomar.clicked.connect(controlador.retomar_pendente)
        self.retomar.hide()
        baixo.addWidget(self.retomar)
        self.descarregar = QPushButton("Liberar memória")
        self.descarregar.setObjectName("SecondaryButton")
        self.descarregar.setToolTip("Descarrega o modelo agora (ele volta a carregar no próximo pedido)")
        self.descarregar.clicked.connect(controlador.descarregar)
        self.descarregar.hide()
        baixo.addWidget(self.descarregar)
        self.cancelar = QPushButton("■  Cancelar")
        self.cancelar.setObjectName("DangerButton")
        self.cancelar.clicked.connect(controlador.cancelar)
        self.cancelar.hide()
        baixo.addWidget(self.cancelar)
        layout.addLayout(baixo)
        self._ultimo = {}
        self.relogio = QTimer(self)
        self.relogio.setInterval(1000)
        self.relogio.timeout.connect(self._tique)

    def _chip(self, texto, pronto):
        self.chip.setText(texto)
        self.chip.setObjectName("PromptReady" if pronto else "PromptPending")
        self.chip.style().unpolish(self.chip)
        self.chip.style().polish(self.chip)

    def mostrar_estado(self, estado):
        self.modelo.setText(f"   {estado.get('modelo', '')}" + (f"  ·  {estado['plano']}" if estado.get("plano") else ""))
        nomes = {"desligado": ("Desligada", False), "carregando": ("Carregando", False),
                 "gerando": ("Gerando", True), "pronto": ("Pronta", True)}
        texto, pronto = nomes.get(estado.get("estado"), ("—", False))
        if self.controlador.servico.online and estado.get('estado')=='desligado':
            pronto=self.controlador.servico.disponibilidade()[0]; texto='Pronta' if pronto else 'Não Configurada'
        self._chip(texto, pronto)
        self.setStyleSheet('QFrame#IAPanel {background:#101F2C;border:1px solid '+('#32664a' if pronto else '#34434f')+';border-radius:12px;}')
        ocupado = self.controlador.servico.ocupado
        self.configurar_ia.setEnabled(not ocupado)
        self.cancelar.setVisible(ocupado)
        self.descarregar.setVisible(not ocupado and estado.get("estado") == "pronto" and not self.controlador.servico.online)
        self._atualizar_uso()
        if not ocupado:
            self.relogio.stop()
            self.descricao.setText(estado.get("texto", ""))

    def _atualizar_uso(self):
        motor = self.controlador.servico.motor
        self.uso_api.setVisible(self.controlador.servico.online)
        if self.controlador.servico.online:
            self.uso_api.setText(f"Sessão atual: {motor.chamadas} solicitações · "
                                 f"{motor.tokens_entrada} tokens de entrada · {motor.tokens_saida} de saída. "
                                 "Cota oficial: consulte o AI Studio.")

    def mostrar_progresso(self, info):
        self._atualizar_uso()
        self._chip('Reconectando' if info.get('fase')=='reconectando' else 'Processando',False)
        self.setStyleSheet('QFrame#IAPanel{background:#101F2C;border:1px solid #34434f;border-radius:12px;}')
        self.configurar_ia.setEnabled(False)
        self._ultimo = dict(info)
        if not self.relogio.isActive():
            self.relogio.start()
        self.cancelar.show()
        self.descarregar.hide()
        rel = f" — relato {info['relato']}" if info.get("relato") else ""
        self.descricao.setText(f"{ROTULOS_TIPO.get(info.get('tipo'), 'Tarefa')}{rel}: {info.get('descricao', '')}")
        if info.get("palavras_alvo"):
            fracao = min(1.0, (info.get("palavras") or 0) / max(1, info["palavras_alvo"]))
        elif info.get("total"):
            fracao = min(1.0, (info.get("atual") or 0) / max(1, info["total"]))
        else:
            fracao = 0.0
        self.barra.setValue(int(fracao * 1000))
        self._tique()

    def _tique(self):
        info = self._ultimo
        partes = []
        if info.get("total"):
            partes.append(f"etapa {min(info.get('atual', 0) + 1, info['total'])} de {info['total']}")
        if info.get("palavras_alvo"):
            partes.append(f"{info.get('palavras', 0)} de ~{info['palavras_alvo']} palavras")
        if info.get("fase") == "lendo_prompt":
            partes.append("lendo o Prompt Mestre e o contexto")
        elif info.get("fase") == "reconectando":
            partes.append("Reconectando automaticamente")
        elif info.get("fase") == "limite_api":
            partes.append("aguardando intervalo de segurança da API")
        elif info.get("tokens"):
            partes.append(f"{info['tokens']} tokens nesta etapa")
        inicio = self.controlador.inicio_tarefa
        if inicio:
            partes.append(f"tempo {_mmss((datetime.now() - inicio).total_seconds())}")
        self.detalhe.setText("  ·  ".join(partes))

    def finalizar(self, texto):
        self.configurar_ia.setEnabled(True)
        self._atualizar_uso()
        self.relogio.stop()
        self.cancelar.hide()
        self.barra.setValue(0)
        self.descricao.setText(texto)
        if texto.startswith('A geração não foi concluída'):
            self._chip('Falha na Geração',False);self.setStyleSheet('QFrame#IAPanel{background:#101F2C;border:1px solid #a84b4b;border-radius:12px;}')
        elif self.controlador.servico.disponibilidade()[0]:self._chip('Pronta',True)
        self.detalhe.setText("")


# ----------------------------------------------------------------------
class EscolhaTituloDialog(QDialog):
    def __init__(self, titulos, atual, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Recriar título")
        self.setMinimumSize(_px(560), _px(420))
        layout = QVBoxLayout(self)
        nota = QLabel(f"Título atual: {atual}\nEscolha um dos títulos sugeridos (a história não é alterada).")
        nota.setObjectName("Muted")
        nota.setWordWrap(True)
        layout.addWidget(nota)
        self.lista = QListWidget()
        self.lista.setObjectName("ProjectPicker")
        self.lista.addItems(titulos)
        if titulos:
            self.lista.setCurrentRow(0)
        self.lista.itemDoubleClicked.connect(lambda _i: self.accept())
        layout.addWidget(self.lista, 1)
        layout.addLayout(_botoes(self, "Usar este título"))

    def escolhido(self):
        item = self.lista.currentItem()
        return item.text() if item else None


class NomesDialog(QDialog):
    def __init__(self, substituicoes, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Recriar nomes")
        self.setMinimumWidth(_px(560))
        layout = QVBoxLayout(self)
        nota = QLabel("Novos nomes propostos (papéis, gêneros e relações preservados). Você pode editar antes de "
                      "aplicar. Todas as menções na ficha e na história serão atualizadas.")
        nota.setObjectName("Muted")
        nota.setWordWrap(True)
        layout.addWidget(nota)
        grade = QGridLayout()
        self.campos = []
        for linha, s in enumerate(substituicoes):
            atual = QLabel(f"{s['atual']}  ({s.get('genero', '')})")
            novo = QLineEdit(s["novo"])
            novo.setObjectName("EditorInput")
            usar = QCheckBox("trocar")
            usar.setChecked(True)
            grade.addWidget(atual, linha, 0)
            grade.addWidget(QLabel("→"), linha, 1)
            grade.addWidget(novo, linha, 2)
            grade.addWidget(usar, linha, 3)
            self.campos.append((s["atual"], novo, usar))
        layout.addLayout(grade)
        layout.addLayout(_botoes(self, "Aplicar nomes"))

    def mapa(self):
        return {a: n.text().strip() for a, n, u in self.campos if u.isChecked() and n.text().strip()}


class HarmoniaDialog(QDialog):
    CAMPOS = [("title", "titulo", "TÍTULO"), ("summary", "bloco1_introducao", "BLOCO 1 — INTRODUÇÃO"),
              ("terror", "bloco2_terror", "BLOCO 2 — TERROR"), ("ending", "bloco3_desfecho", "BLOCO 3 — DESFECHO")]

    def __init__(self, antes, depois, alteracoes, referencia, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Criar Harmonia — revise antes de aplicar")
        self.resize(_px(1100), _px(760))
        layout = QVBoxLayout(self)
        motivos = "\n".join(f"• {a.get('campo')}: {a.get('motivo')}" for a in alteracoes) or "• Nenhuma alteração proposta."
        topo = QLabel(f"Campo de referência (preservado): {referencia}\n\nAjustes propostos:\n{motivos}")
        topo.setObjectName("Muted")
        topo.setWordWrap(True)
        layout.addWidget(topo)
        area = QScrollArea()
        area.setWidgetResizable(True)
        corpo = QWidget()
        grade = QGridLayout(corpo)
        grade.addWidget(QLabel("ATUAL"), 0, 1)
        grade.addWidget(QLabel("PROPOSTA (editável)"), 0, 2)
        self.itens = []
        for linha, (chave, chave_ia, rotulo) in enumerate(self.CAMPOS, start=1):
            velho = (antes.get(chave) or "").strip()
            novo = (depois.get(chave_ia) or "").strip() or velho
            usar = QCheckBox(rotulo)
            usar.setChecked(novo != velho)
            a = QTextEdit()
            a.setPlainText(velho)
            a.setReadOnly(True)
            a.setObjectName("ReportTextEdit")
            b = QTextEdit()
            b.setPlainText(novo)
            b.setObjectName("ReportTextEdit")
            altura = _px(60 if chave == "title" else 150)
            a.setMinimumHeight(altura)
            b.setMinimumHeight(altura)
            grade.addWidget(usar, linha, 0, Qt.AlignmentFlag.AlignTop)
            grade.addWidget(a, linha, 1)
            grade.addWidget(b, linha, 2)
            self.itens.append((chave, usar, b))
        area.setWidget(corpo)
        layout.addWidget(area, 1)
        layout.addLayout(_botoes(self, "Aplicar ajustes marcados"))

    def aplicar(self):
        return {chave: caixa.toPlainText().strip() for chave, usar, caixa in self.itens if usar.isChecked()}


def _botoes(dialogo, texto_ok):
    linha = QHBoxLayout()
    linha.addStretch()
    cancelar = QPushButton("Cancelar")
    cancelar.setObjectName("SecondaryButton")
    cancelar.clicked.connect(dialogo.reject)
    ok = QPushButton(texto_ok)
    ok.setObjectName("PrimaryButton")
    ok.clicked.connect(dialogo.accept)
    linha.addWidget(cancelar)
    linha.addWidget(ok)
    return linha


# ----------------------------------------------------------------------
class EpisodioIA(QObject):
    """Liga os botoes do episodio (Criar Roteiro, Recriar Relato/Titulo/Nomes,
    Criar Harmonia, Escrever Historia, Abertura) as tarefas do roteirista."""

    def __init__(self, pagina, servico, pasta_projetos):
        super().__init__(pagina)
        self.pagina = pagina
        self.servico = servico
        self.pasta_projetos = pasta_projetos
        self.inicio_tarefa = None
        self.paineis = []
        self._ppm_calibrado = None
        servico.estado_mudou.connect(self._estado)
        servico.progresso.connect(self._progresso)
        servico.concluida.connect(self._concluida)
        servico.falhou.connect(self._falhou)

    # -------------------------------------------------- painel
    def configurar_motor(self):
        if self.servico.ocupado or self.servico.gravacao_ativa():
            QMessageBox.information(self.pagina, "IA ocupada", "Encerre a tarefa ou a gravação antes de configurar.")
            return False
        dialogo = QDialog(self.pagina)
        dialogo.setWindowTitle("Configurar Central de IA")
        dialogo.setMinimumWidth(_px(540))
        layout = QVBoxLayout(dialogo)
        label = QLabel("Motor de IA textual: Gemini. Use o projeto gratuito do Google AI Studio.")
        label.setWordWrap(True)
        layout.addWidget(label)
        combo = QComboBox(dialogo)
        ids = list(catalogo.MODELOS)
        for mid in ids:
            combo.addItem(catalogo.MODELOS[mid]["nome"], mid)
        combo.setCurrentIndex(max(0, combo.findData(self.servico.config["modelo"])))
        combo.setEnabled(False)
        layout.addWidget(combo)
        aviso = QLabel("Para Gemini: mantenha o projeto no nível gratuito, sem faturamento. "
                       "O Google recebe o Prompt Mestre integral, histórias e o contexto necessário; "
                       "a modalidade gratuita pode usar esses dados para melhorar seus produtos. "
                       "A chave será protegida no perfil Windows, fora do Git e do projeto. Para outro Windows, use o backup criptografado. "
                       "Não há troca automática de conta nem acesso a API paga.")
        aviso.setWordWrap(True)
        layout.addWidget(aviso)
        consentimento = QCheckBox("Confirmo o nível gratuito e autorizo o envio desse conteúdo ao Google.")
        layout.addWidget(consentimento)
        chave = QLineEdit(dialogo)
        chave.setEchoMode(QLineEdit.EchoMode.Password)
        salva = self.servico.chave_salva()
        chave.setPlaceholderText("Chave salva — deixe vazio para reutilizar" if salva else "Cole sua chave Gemini aqui (Ctrl+V)")
        layout.addWidget(chave)
        consentimento.setChecked(bool(salva))
        status_cofre = QLabel("Chave protegida neste Windows." if salva else
                             "Cofre não pôde ser aberto; informe ou importe a chave." if self.servico._erro_cofre else
                             "Nenhuma chave salva neste Windows.")
        status_cofre.setWordWrap(True)
        layout.addWidget(status_cofre)
        portabilidade = QHBoxLayout()
        exportar = QPushButton("Exportar chave protegida")
        importar = QPushButton("Importar chave protegida")
        remover = QPushButton("Esquecer chave")
        for b in (exportar, importar, remover):
            portabilidade.addWidget(b)
        layout.addLayout(portabilidade)
        botoes = QHBoxLayout()
        cancelar = QPushButton("Cancelar")
        aplicar = QPushButton("Salvar seleção")
        cancelar.clicked.connect(dialogo.reject)
        aplicar.clicked.connect(dialogo.accept)
        botoes.addWidget(cancelar)
        botoes.addWidget(aplicar)
        layout.addLayout(botoes)
        def atualizar(*_):
            online = catalogo.e_online(combo.currentData())
            aviso.setVisible(online)
            consentimento.setVisible(online)
            chave.setVisible(online)
            status_cofre.setVisible(online)
            for b in (exportar, importar, remover):
                b.setVisible(online)
            exportar.setEnabled(bool(salva))
            remover.setEnabled(bool(salva) or self.servico._erro_cofre or (self.servico.online and bool(self.servico.motor._chave)))
            aplicar.setEnabled(not online or (consentimento.isChecked() and
                (len(chave.text().strip()) >= 30 or (not chave.text().strip() and bool(salva)))))

        def exportar_cofre():
            destino, _ = QFileDialog.getSaveFileName(dialogo, "Salvar backup pessoal da chave", "gemini.fabrica-chave", "Chave protegida (*.fabrica-chave)")
            if not destino:
                return
            senha, ok = QInputDialog.getText(dialogo, "Senha de transferência", "Crie uma senha forte (mínimo 12 caracteres):", QLineEdit.EchoMode.Password)
            if not ok:
                return
            confirmacao, ok = QInputDialog.getText(dialogo, "Confirmar senha", "Repita a senha de transferência:", QLineEdit.EchoMode.Password)
            if not ok:
                return
            if senha != confirmacao:
                QMessageBox.warning(dialogo, "Senhas diferentes", "As senhas não coincidem.")
                return
            try:
                credenciais_gemini.exportar(salva, senha, destino)
            except (OSError, credenciais_gemini.ErroCredencial) as erro:
                QMessageBox.warning(dialogo, "Falha ao exportar", str(erro) if isinstance(erro, credenciais_gemini.ErroCredencial) else "Não foi possível gravar o backup.")
                return
            QMessageBox.information(dialogo, "Backup protegido", "Guarde o arquivo e a senha separadamente. No outro Windows, use Importar chave protegida. Nunca publique o backup no GitHub.")

        def importar_cofre():
            origem, _ = QFileDialog.getOpenFileName(dialogo, "Abrir backup pessoal da chave", "", "Chave protegida (*.fabrica-chave);;Todos os arquivos (*)")
            if not origem:
                return
            senha, ok = QInputDialog.getText(dialogo, "Senha de transferência", "Informe a senha do backup:", QLineEdit.EchoMode.Password)
            if not ok:
                return
            try:
                chave.setText(credenciais_gemini.importar(senha, origem))
            except (OSError, credenciais_gemini.ErroCredencial) as erro:
                QMessageBox.warning(dialogo, "Falha ao importar", str(erro) if isinstance(erro, credenciais_gemini.ErroCredencial) else "Não foi possível abrir o backup.")
                return
            consentimento.setChecked(False)
            status_cofre.setText("Chave importada; confirme a autorização e salve para proteger neste Windows.")
            atualizar()

        def remover_cofre():
            nonlocal salva
            if QMessageBox.question(dialogo, "Esquecer chave", "Remover a chave salva e a chave em memória deste Windows? O backup pessoal não será apagado.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            ok, msg = self.servico.esquecer_chave_salva()
            if not ok:
                QMessageBox.warning(dialogo, "Falha ao remover", msg)
                return
            salva = ""
            self.servico._erro_cofre = False
            chave.clear()
            chave.setPlaceholderText("Cole sua chave Gemini aqui (Ctrl+V)")
            status_cofre.setText("Chave removida deste Windows.")
            consentimento.setChecked(False)
            atualizar()

        exportar.clicked.connect(exportar_cofre)
        importar.clicked.connect(importar_cofre)
        remover.clicked.connect(remover_cofre)
        combo.currentIndexChanged.connect(atualizar)
        chave.textChanged.connect(atualizar)
        consentimento.toggled.connect(atualizar)
        atualizar()
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            chave.clear()
            return False
        ok, msg = self.servico.configurar_motor(combo.currentData(), chave.text().strip() or salva)
        chave.clear()
        if not ok:
            QMessageBox.warning(self.pagina, "Configuração não aplicada", msg)
        return ok

    def criar_painel(self):
        painel = PainelIA(self)
        painel.mostrar_estado(self.servico.estado)
        self.paineis.append(painel)
        return painel

    def _estado(self, estado):
        for p in self._paineis_vivos():
            p.mostrar_estado(estado)
        self._atualizar_bloqueio()

    def _progresso(self, info):
        for p in self._paineis_vivos():
            p.mostrar_progresso(info)

    def _paineis_vivos(self):
        vivos = []
        for p in self.paineis:
            try:
                p.objectName()
                vivos.append(p)
            except RuntimeError:
                pass
        self.paineis = vivos
        return vivos

    def _atualizar_bloqueio(self):
        ocupado = self.servico.ocupado
        for editor in getattr(self.pagina, "report_editors", []):
            try:
                editor.set_ai_busy(ocupado)
            except RuntimeError:
                pass
        for botao in getattr(self.pagina, "ai_buttons", []):
            try:
                botao.setEnabled(not ocupado)
            except RuntimeError:
                pass
        self.verificar_pendentes()
        if ocupado and self.inicio_tarefa is None: QTimer.singleShot(200,self._atualizar_bloqueio)

    # -------------------------------------------------- dados
    def ppm(self):
        if self._ppm_calibrado is None:
            valor, n = calibrar_ppm(self.pasta_projetos)
            self._ppm_calibrado = (valor, n)
        valor, _n = self._ppm_calibrado
        return int(valor or self.servico.config.get("palavras_por_minuto", 140))

    def descricao_ppm(self):
        self.ppm()
        valor, n = self._ppm_calibrado
        if valor:
            return f"{valor} palavras/min (calibrado em {n} montagens suas)"
        return f"{self.servico.config.get('palavras_por_minuto', 140)} palavras/min (configuração)"

    def _prompt(self):
        projeto = self.pagina.project or {}
        loja = self.pagina.prompt_store
        prompt = loja.get(projeto.get("prompt_id", "")) or None
        texto = (prompt or {}).get("content", "") or projeto.get("master_prompt", "")
        if not texto.strip():
            com_conteudo = [p.get("name", "") for p in loja.all() if (p.get("content") or "").strip()]
            dica = ("\n\nPrompts cadastrados com conteúdo: " + ", ".join(com_conteudo)
                    + ".\nSelecione um deles com o botão de Prompt ao criar o episódio.") if com_conteudo else ""
            QMessageBox.warning(
                self.pagina, "Prompt Mestre não cadastrado",
                f"Este episódio usa o prompt \"{(prompt or {}).get('name', 'sem nome')}\", que está vazio.\n\n"
                "Cadastre ou selecione o seu Prompt Mestre na aba Prompts (e carregue-o ao criar o episódio). "
                "A IA não usa prompt genérico." + dica)
            return None, None
        sha = roteirista.sha_prompt(texto)
        nome = (prompt or {}).get("name") or projeto.get("prompt_name", "Prompt Mestre")
        arquivo = self.servico.registro.guardar_versao_prompt(sha, texto, nome)
        info = {"id": (prompt or {}).get("id", projeto.get("prompt_id", "")), "nome": nome, "sha": sha,
                "atualizado_em": (prompt or {}).get("updated_at", ""), "copia": arquivo,
                "caracteres": len(texto)}
        return texto, info

    def _projeto_atual(self):
        projeto = copy.deepcopy(self.pagina.project)
        projeto["sections"] = [e.section_data() for e in self.pagina.report_editors]
        return projeto

    def _historico(self):
        projetos = self.pagina.store.all()
        atual = (self.pagina.project or {}).get("id")
        return historico.resumo_para_prompt(projetos, excluir_projeto_id=atual), historico.nomes_usados(projetos)

    def _executar(self, tipo, funcao, argumentos, secao_ids=(), tarefa=None, prompt_info=None):
        if any(e.voice_active() for e in getattr(self.pagina,"report_editors",[]) if hasattr(e,"voice_active")):
            QMessageBox.information(self.pagina,"Edição por Voz","Encerre a captura da instrução antes de iniciar outra tarefa.");return False
        if self.servico.online and not self.servico.disponibilidade()[0]:
            if not self.configurar_motor():
                return False
        ok, msg = self.servico.executar(tipo, funcao, argumentos, projeto_id=self.pagina.project.get("id", ""),
                                        secao_ids=secao_ids, prompt_info=prompt_info, tarefa=tarefa)
        if not ok:
            QMessageBox.warning(self.pagina, "IA indisponível no momento", msg)
            return False
        self.inicio_tarefa = datetime.now()
        self._atualizar_bloqueio()
        return True

    def _confirmar(self, titulo, texto):
        return QMessageBox.question(self.pagina, titulo, texto,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    # -------------------------------------------------- acoes
    def criar_relatos(self, indices=None):
        texto, info = self._prompt()
        if texto is None:
            return False
        projeto = self._projeto_atual()
        hist, _nomes = self._historico()
        args = {"projeto": projeto, "prompt_mestre": texto, "ppm": self.ppm(), "historico_txt": hist,
                "indices": indices}
        secoes = [projeto["sections"][i]["id"] for i in (indices or range(len(projeto["sections"])))]
        return self._executar("relatos" if indices is None else "recriar", rev.tarefa_criar_relatos_verificada,
                              args, secoes, prompt_info=info)

    def recriar(self, editor):
        if editor.has_pending_names():
            QMessageBox.information(self.pagina,"Nomes Pendentes","Aprove os nomes antes de recriar o relato."); return
        dados = editor.section_data()
        if (dados.get("summary") or dados.get("narrative")) and not self._confirmar(
                "Recriar relato",
                f"Recriar somente o Relato {editor.index:02d}?\n\nOs demais relatos são preservados. O conteúdo "
                "atual deste relato fica guardado no histórico de versões e o novo fica como rascunho, até "
                "você revisar e clicar em Salvar Relato."):
            return
        self.criar_relatos([editor.index - 1])

    def historia(self, editor):
        if editor.has_pending_names():
            QMessageBox.information(self.pagina,"Nomes Pendentes","Aprove os nomes antes de escrever a história."); return
        dados = editor.section_data()
        if not all((dados.get(k) or "").strip() for k in ("summary", "terror", "ending")):
            QMessageBox.information(self.pagina, "Ficha incompleta",
                                    "Preencha (ou gere) os três blocos da ficha antes de escrever a história.")
            return
        if (dados.get("narrative") or "").strip() and not self._confirmar(
                "Escrever história completa",
                "Este relato já tem uma história completa. Escrever de novo? A versão atual fica guardada no "
                "histórico de versões."):
            return
        texto, info = self._prompt()
        if texto is None:
            return
        projeto = self._projeto_atual()
        hist, _ = self._historico()
        args = {"projeto": projeto, "indice": editor.index - 1, "prompt_mestre": texto, "ppm": self.ppm(),
                "palavras_por_bloco": 1800 if self.servico.online else int(self.servico.config.get("palavras_por_bloco", 650)),
                "historico_txt": hist}
        self._executar("historia", rev.tarefa_historia_verificada, args, [dados["id"]], prompt_info=info)

    def titulos(self, editor):
        texto, info = self._prompt()
        if texto is None:
            return
        hist, _ = self._historico()
        args = {"projeto": self._projeto_atual(), "indice": editor.index - 1, "prompt_mestre": texto,
                "historico_txt": hist}
        self._executar("titulos", rev.tarefa_titulos_compacta, args, [editor.section_data()["id"]], prompt_info=info)

    def nomes(self, editor):
        if not (editor.section_data().get("female_names") or editor.section_data().get("male_names")):
            QMessageBox.information(self.pagina, "Sem personagens", "Este relato ainda não tem personagens nomeados.")
            return
        texto, info = self._prompt()
        if texto is None:
            return
        projeto = self._projeto_atual()
        _hist, usados = self._historico()
        for i, s in enumerate(projeto["sections"]):  # nomes dos outros relatos do episodio
            if i != editor.index - 1:
                usados.update(s.get("female_names", []) + s.get("male_names", []))
        args = {"projeto": projeto, "indice": editor.index - 1, "prompt_mestre": texto, "nomes_evitar": sorted(usados, key=str.lower)}
        self._executar("nomes", roteirista.tarefa_nomes, args, [editor.section_data()["id"]], prompt_info=info)

    def harmonia(self,editor):
        self._iniciar_revisao(editor,"harmonia")

    def revisar_por_voz(self,editor,campo,instrucao):
        if instrucao.strip(): self._iniciar_revisao(editor,"voz",campo,instrucao)

    def _iniciar_revisao(self,editor,modo,campo="summary",instrucao=""):
        if editor.has_pending_names():
            QMessageBox.information(self.pagina,"Nomes Pendentes","Aprove os nomes antes da revisão."); return
        if modo=="voz_campo":
            instrucao, ok = QInputDialog.getMultiLineText(editor,"Conferir instrução por voz","Confira ou corrija o texto reconhecido antes de enviar ao Gemini:",instrucao)
            if not ok or not instrucao.strip(): return False
        dados=editor.section_data()
        if not all((dados.get(k) or "").strip() for k in ("summary","terror","ending")):
            QMessageBox.information(self.pagina,"Ficha Incompleta","Preencha Resumo, Partes de Terror e Final antes de revisar."); return
        texto,info=self._prompt()
        if texto is None: return
        hist,_=self._historico()
        args={"projeto":self._projeto_atual(),"indice":editor.index-1,"prompt_mestre":texto,"secao_atual":dados,"modo":modo,"campo":campo,"instrucao":instrucao,"historico_txt":hist}
        if self._executar("revisao_editor",rev.tarefa_editar_campo if modo=="voz_campo" else rev.tarefa_revisar,args,[dados["id"]],prompt_info=info):
            if modo in ("harmonia","manual"): editor.harmony_status.setText("VERIFICANDO HARMONIA..."); editor.update_harmony()
            return True
        return False

    def aprovar_personagens(self,editor,atual,novo,anterior):
        texto,info=self._prompt()
        if texto is None: return False
        if not all((atual.get(k) or '').strip() for k in ('summary','terror','ending')):
            QMessageBox.information(self.pagina,'Ficha Incompleta','Preencha os três campos antes de integrar personagens.');return False
        if self.servico.ocupado or self.servico.gravacao_ativa(): return False
        hist,_=self._historico()
        # Identifica as propostas visíveis para evitar aplicar resultado antigo.
        args={'projeto':self._projeto_atual(),'indice':editor.index-1,'prompt_mestre':texto,'secao_atual':atual,'candidato_nomes':novo,'roster_anterior':anterior,'propostas':[[r.original_name,r.value()] for r in editor._all_name_rows()],'historico_txt':hist}
        return self._executar('personagens_editor',rev.tarefa_personagens,args,[atual['id']],prompt_info=info)

    def _aplicar_personagens_editor(self,resultado,tarefa):
        idx=int(tarefa.get('parametros',{}).get('indice',0)); editor=self._editor(idx)
        if editor is None: return
        if resultado.get('propostas')!=[[r.original_name,r.value()] for r in editor._all_name_rows()]:
            QMessageBox.warning(self.pagina,'Personagens Alterados','As propostas mudaram durante a análise. Aprove novamente.');return
        atual=editor.section_data()
        if resultado.get('assinatura')!=rev.signature(atual) or resultado.get('contexto')!=rev.episode_signature(self._projeto_atual()):
            QMessageBox.warning(self.pagina,'Relato Alterado','O relato mudou durante a análise. Nenhuma alteração foi aplicada.');return
        conflicts=resultado.get('conflitos',[])
        escolha=self._decisao_conflitos(conflicts)
        if escolha in ('cancelar','alternativa'):
            QMessageBox.information(self.pagina,'Personagens Pendentes','A integração não foi aplicada. Ajuste a proposta ou os acontecimentos e aprove novamente.');return
        nova=resultado['secao']; nova.setdefault('versions',[]).append(_versao(atual,'Antes da integração de personagens'))
        nova['harmony_status']='Aguardando verificação de harmonia';nova['originality_signature']=resultado.get('novo_contexto','');nova['originality_exceptions']=conflicts if escolha=='manter' else []
        nova['card_topic_source']=rd.assinatura_ficha(nova)
        nova.setdefault('ia_geracoes',[]).append(self._registro_geracao(tarefa,'personagens_editor'))
        editor.apply_section(nova); self.pagina.persist_draft('Personagens aprovados e integrados.',[idx])

    def validar_salvamento(self,editor):
        if modo=="voz_campo":
            instrucao, ok = QInputDialog.getMultiLineText(editor,"Conferir instrução por voz","Confira ou corrija o texto reconhecido antes de enviar ao Gemini:",instrucao)
            if not ok or not instrucao.strip(): return False
        dados=editor.section_data()
        if not all((dados.get(k) or "").strip() for k in ("summary","terror","ending")): return True
        if dados.get("originality_signature")==rev.episode_signature(self._projeto_atual()): return True
        if self.servico.ocupado:
            QMessageBox.information(self.pagina,"IA Ocupada","Aguarde a revisão em andamento antes de salvar."); return False
        texto,info=self._prompt()
        if texto is None: return False
        hist,_=self._historico()
        args={"projeto":self._projeto_atual(),"indice":editor.index-1,"prompt_mestre":texto,"historico_txt":hist}
        self._executar("auditoria_editor",rev.tarefa_auditar,args,[dados["id"]],prompt_info=info)
        return False

    def _conflitos_texto(self,conflitos):
        linhas=[]
        for c in conflitos:
            i,j=c["relato"],c["outro_relato"]
            outro=self._editor(j-1) if j else None
            linhas.append(f"Relato {i:02d} × "+(f"Relato {j:02d} — {outro.title_edit.text()}" if outro else "Histórico Anterior")+f": {c['elemento']}\n{c['explicacao']}")
        return "\n\n".join(linhas)

    def _decisao_conflitos(self,conflitos):
        if not conflitos: return "ok"
        dialog=QMessageBox(self.pagina); dialog.setIcon(QMessageBox.Icon.Warning); dialog.setWindowTitle("Conflito de Originalidade"); dialog.setText("O Gemini identificou possíveis acontecimentos repetidos:"); dialog.setInformativeText(self._conflitos_texto(conflitos))
        alternativa=dialog.addButton("Criar Alternativa Inédita",QMessageBox.ButtonRole.ActionRole)
        manter=dialog.addButton("Manter Mesmo Assim",QMessageBox.ButtonRole.AcceptRole)
        cancelar=dialog.addButton("Cancelar Alteração",QMessageBox.ButtonRole.RejectRole); dialog.setDefaultButton(cancelar); dialog.exec()
        return "alternativa" if dialog.clickedButton() is alternativa else "manter" if dialog.clickedButton() is manter else "cancelar"

    def _aplicar_auditoria_editor(self,resultado,tarefa):
        idx=int(tarefa.get("parametros",{}).get("indice",0)); editor=self._editor(idx)
        if editor is None: return
        atual=editor.section_data()
        if resultado.get("assinatura")!=rev.signature(atual) or resultado.get("contexto")!=rev.episode_signature(self._projeto_atual()):
            QMessageBox.warning(self.pagina,"Relato Alterado","O texto mudou durante a verificação. Salve novamente para conferir a nova versão."); return
        conflicts=resultado.get("conflitos",[]); escolha=self._decisao_conflitos(conflicts)
        if escolha=="alternativa":
            QTimer.singleShot(250,lambda:self._iniciar_revisao(editor,"voz","terror","Substitua os mecanismos em conflito por alternativas inéditas: "+self._conflitos_texto(conflicts))); return
        if escolha=="cancelar": return
        editor.section["originality_signature"]=rev.episode_signature(self._projeto_atual())
        editor.section["originality_exceptions"]=conflicts if escolha=="manter" else []
        if resultado.get("assunto_card"):
            editor.section["card_topic"]=resultado["assunto_card"]
            editor.section["card_topic_source"]=rd.assinatura_ficha(atual)
        editor.save_report_confirmed()

    def _aplicar_revisao_editor(self,resultado,tarefa):
        par=tarefa.get("parametros",{}); idx=int(par.get("indice",0)); editor=self._editor(idx)
        if editor is None: return
        atual=editor.section_data()
        if resultado.get("assinatura")!=rev.signature(atual) or resultado.get("contexto")!=rev.episode_signature(self._projeto_atual()):
            editor.harmony_status.setText("Aguardando verificação de harmonia"); editor.update_harmony()
            QMessageBox.warning(self.pagina,"Relato Alterado","O texto mudou durante a análise; nenhuma revisão foi aplicada."); return
        conflicts=resultado.get("conflitos",[]); escolha=self._decisao_conflitos(conflicts)
        if escolha in ("cancelar","alternativa"):
            editor.harmony_status.setText("Aguardando verificação de harmonia"); editor.update_harmony()
            if escolha=="alternativa":
                instr=(par.get("instrucao") or "Preserve a premissa e corrija a harmonia.")+" Evite os conflitos e use alternativa inédita: "+self._conflitos_texto(conflicts)
                QTimer.singleShot(250,lambda:self._iniciar_revisao(editor,"voz",par.get("campo","terror"),instr))
            return
        nova=resultado["secao"]
        if par.get('modo')=='voz_campo':
            nova.setdefault('versions',[]).append(_versao(atual,'Antes da edição por voz'))
            editor.apply_section(nova)
            if editor._voz: editor._voz.idle(); editor._voz.deleteLater(); editor._voz=None
            self.pagina.persist_draft('Campo atualizado. Clique em Alterar para adaptar o relato inteiro.',[idx]); return
        if not resultado.get('harmonia_verificada'):
            editor.harmony_status.setText("Aguardando verificação de harmonia"); editor.update_harmony()
            QMessageBox.warning(self.pagina,"Revisão não confirmada","A conferência de coerência não foi concluída. Nenhum resultado aplicado."); return
        nova.setdefault("versions",[]).append(_versao(atual,"Antes da revisão contextual"))
        nova["harmony_status"]="O RELATO ESTÁ HARMONIOSO" if par.get("modo")=="harmonia" else "Aguardando verificação de harmonia"
        nova["originality_signature"]=resultado.get("novo_contexto", ""); nova["originality_exceptions"]=conflicts if escolha=="manter" else []
        nova["card_topic_source"]=rd.assinatura_ficha(nova)
        nova.setdefault("ia_geracoes",[]).append(self._registro_geracao(tarefa,"revisao_editor"))
        nova.pop('fields_ok_signature',None)
        modo=par.get('modo')
        if modo in ('manual','harmonia','voz'): nova['fields_ok_signature']=rev.signature(nova);nova['pending_fields']=[]
        editor.apply_section(nova)
        if modo=='voz': editor._validated_voice=(rev.signature(editor.section_data()),rev.episode_signature(self._projeto_atual()))
        if editor._voz: editor._voz.idle(); editor._voz.deleteLater(); editor._voz=None
        self.pagina.persist_draft("Harmonia verificada; versão anterior preservada." if modo=="harmonia" else "Ficha e história sincronizadas; versão anterior preservada.",[idx])

    def _aviso_auditoria_geracao(self,resultado,indices):
        if not resultado.get("auditoria_ok",False):
            QMessageBox.warning(self.pagina,"Originalidade Não Verificada","A geração foi preservada como rascunho, mas a auditoria adicional não terminou. Clique em Salvar Relato para verificar antes de aprovar."); return
        conflitos=resultado.get("conflitos",[])
        afetados={n for c in conflitos for n in (c["relato"],c["outro_relato"]) if n}
        for idx in indices:
            editor=self._editor(idx)
            if editor and idx+1 not in afetados: editor.section["originality_signature"]=rev.episode_signature(self._projeto_atual())
        if conflitos:
            QMessageBox.warning(self.pagina,"Possível Repetição entre Relatos",self._conflitos_texto(conflitos)+"\n\nO rascunho foi preservado. Revise ou use Criar Harmonia/Salvar Relato para resolver.")

    def abertura(self):
        texto, info = self._prompt()
        if texto is None:
            return
        self._executar("abertura", roteirista.tarefa_abertura,
                       {"projeto": self._projeto_atual(), "prompt_mestre": texto}, prompt_info=info)

    def cancelar(self):
        self.servico.cancelar()

    def descarregar(self):
        if not self.servico.ocupado:
            self.servico.desligar("Modelo descarregado (memória liberada)")

    # -------------------------------------------------- retomada
    def verificar_pendentes(self):
        projeto = getattr(self.pagina, "project", None)
        pendentes = self.servico.registro.pendentes(projeto.get("id")) if projeto else []
        pendentes = [t for t in pendentes if t.get("tipo") in ("relatos", "recriar", "historia")]
        self._pendente = pendentes[0] if pendentes and not self.servico.ocupado else None
        for p in self._paineis_vivos():
            p.retomar.setVisible(self._pendente is not None)
            if self._pendente:
                p.retomar.setToolTip(f"{ROTULOS_TIPO.get(self._pendente['tipo'])} — iniciada em "
                                     f"{self._pendente.get('criada_em', '')}; continua do último passo salvo.")

    def retomar_pendente(self):
        tarefa = getattr(self, "_pendente", None)
        if not tarefa:
            return
        texto, info = self._prompt()
        if texto is None:
            return
        if info["sha"] != (tarefa.get("prompt") or {}).get("sha") and not self._confirmar(
                "Prompt Mestre alterado",
                "O Prompt Mestre mudou desde o início desta geração. Retomar usando a versão ATUAL?"):
            return
        projeto = self._projeto_atual()
        par = tarefa.get("parametros", {})
        hist, _ = self._historico()
        if tarefa["tipo"] == "historia":
            args = {"projeto": projeto, "indice": int(par.get("indice", 0)), "prompt_mestre": texto,
                    "ppm": int(par.get("ppm") or self.ppm()),
                    "palavras_por_bloco": int(par.get("palavras_por_bloco", 650)), "historico_txt": hist}
            funcao = rev.tarefa_historia_verificada
        else:
            args = {"projeto": projeto, "prompt_mestre": texto, "ppm": int(par.get("ppm") or self.ppm()),
                    "historico_txt": hist, "indices": par.get("indices")}
            funcao = rev.tarefa_criar_relatos_verificada
        tarefa["prompt"] = info
        self._executar(tarefa["tipo"], funcao, args, tarefa.get("secao_ids", []), tarefa=tarefa, prompt_info=info)

    # -------------------------------------------------- resultados
    def _registro_geracao(self, tarefa, tipo):
        prompt = tarefa.get("prompt") or {}
        return {"tipo": tipo, "quando": datetime.now().isoformat(timespec="seconds"),
                "modelo": catalogo.MODELOS.get(tarefa.get("modelo", ""), {}).get("nome", tarefa.get("modelo")),
                "prompt_nome": prompt.get("nome"), "prompt_sha": prompt.get("sha"),
                "tarefa_id": tarefa.get("id"), "duracao_s": tarefa.get("duracao_s")}

    def _editor(self, indice):
        editores = self.pagina.report_editors
        return editores[indice] if 0 <= indice < len(editores) else None

    def _concluida(self, tipo, resultado, tarefa):
        for p in self._paineis_vivos():
            p.finalizar(f"{ROTULOS_TIPO.get(tipo, 'Tarefa')} concluída em "
                        f"{_mmss(tarefa.get('duracao_s'))} (minutos:segundos).")
        self.inicio_tarefa = None
        if not self.pagina.project or self.pagina.project.get("id") != tarefa.get("projeto_id"):
            self._atualizar_bloqueio()
            return  # o usuario abriu outro episodio: o resultado fica no arquivo da tarefa
        try:
            getattr(self, f"_aplicar_{tipo}")(resultado, tarefa)
        except Exception as exc:
            QMessageBox.warning(self.pagina,"Resultado Não Aplicado",f"Não foi possível aplicar o resultado: {type(exc).__name__}. Verifique o relato antes de continuar.")
        finally:
            self._atualizar_bloqueio()

    def _aplicar_fichas(self, resultado, tarefa, tipo):
        for chave, ficha in resultado.get("fichas", {}).items():
            editor = self._editor(int(chave))
            if editor is None:
                continue
            atual = editor.section_data()
            nova = roteirista.ficha_para_secao(ficha, atual)
            if (atual.get("summary") or atual.get("narrative") or "").strip():
                nova.setdefault("versions", []).append(_versao(atual, "Versão anterior preservada antes da recriação"))
            nova["narrative"] = ""  # a historia antiga nao corresponde a nova ficha (guardada nas versoes)
            nova["saved_at"] = ""
            nova.pop("approved_roster",None); nova.pop("fields_ok_signature",None)
            nova.setdefault("ia_geracoes", []).append(self._registro_geracao(tarefa, tipo))
            editor.apply_section(nova)
        self._aviso_auditoria_geracao(resultado,[int(k) for k in resultado.get("fichas",{})])
        self.pagina.persist_draft("Rascunho gerado pela IA salvo (revise e clique em Salvar Relato para aprovar).",
                                  [int(k) for k in resultado.get("fichas", {})])
        contagem = roteirista.contagem_nomes([e.section_data() for e in self.pagina.report_editors])
        self.pagina.show_names_count(contagem)

    def _aplicar_relatos(self, resultado, tarefa):
        self._aplicar_fichas(resultado, tarefa, "relatos")

    def _aplicar_recriar(self, resultado, tarefa):
        self._aplicar_fichas(resultado, tarefa, "recriar")

    def _aplicar_historia(self, resultado, tarefa):
        indice = int(tarefa.get("parametros", {}).get("indice", 0))
        editor = self._editor(indice)
        if editor is None:
            return
        atual = editor.section_data()
        if (atual.get("narrative") or "").strip():
            atual.setdefault("versions", []).append(_versao(atual, "História anterior preservada"))
        atual.update({"narrative": resultado["narrative"] if "narrative" in resultado else resultado["narrativa"],
                      "target_minutes": resultado.get("minutos_alvo"), "ia_revisao": resultado.get("revisao", []),
                      "ia_revisao_parcial": resultado.get("revisao_parcial", False), "saved_at": "", "harmony_status":"Aguardando verificação de harmonia", "originality_signature":""})
        atual.setdefault("ia_geracoes", []).append(self._registro_geracao(tarefa, "historia"))
        editor.apply_section(atual)
        self._aviso_auditoria_geracao(resultado,[indice])
        self.pagina.persist_draft(f"História do relato {indice + 1} salva como rascunho (aguarda sua aprovação).",
                                  [indice])

    def _aplicar_titulos(self, resultado, tarefa):
        editor = self._editor(int(tarefa.get("parametros", {}).get("indice", 0)))
        if editor is None or not resultado.get("titulos"):
            return
        dialogo = EscolhaTituloDialog(resultado["titulos"], editor.title_edit.text(), self.pagina)
        if dialogo.exec() == QDialog.DialogCode.Accepted and dialogo.escolhido():
            editor.title_edit.setText(dialogo.escolhido())
            self.pagina.persist_draft("Título atualizado.",[editor.index-1])

    def _aplicar_nomes(self, resultado, tarefa):
        editor = self._editor(int(tarefa.get("parametros", {}).get("indice", 0)))
        if editor is None:
            return
        if not resultado.get("substituicoes"):
            QMessageBox.information(self.pagina, "Recriar nomes", "A IA não propôs nomes válidos. Tente novamente.")
            return
        dialogo = NomesDialog(resultado["substituicoes"], self.pagina)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return
        editor.apply_section(aplicar_mapa_nomes(editor.section_data(), dialogo.mapa()))

    def _aplicar_harmonia(self, resultado, tarefa):
        indice = int(tarefa.get("parametros", {}).get("indice", 0))
        editor = self._editor(indice)
        if editor is None:
            return
        atual = editor.section_data()
        referencia = tarefa.get("parametros", {}).get("campo_referencia", "")
        dialogo = HarmoniaDialog(atual, resultado, resultado.get("alteracoes", []), referencia, self.pagina)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return
        mudancas = dialogo.aplicar()
        if not mudancas:
            return
        atual.setdefault("versions", []).append(_versao(atual, "Versão anterior preservada antes da harmonização"))
        atual.update(mudancas)
        atual["harmony_status"] = "✓ Harmonia aplicada — revise e salve o relato"
        if (atual.get("narrative") or "").strip():
            atual["harmony_status"] += " (a história completa pode precisar ser reescrita)"
        atual.setdefault("ia_geracoes", []).append(self._registro_geracao(tarefa, "harmonia"))
        editor.apply_section(atual)

    def _aplicar_abertura(self, resultado, tarefa):
        self.pagina.apply_opening(resultado.get("abertura", ""), resultado.get("encerramento", ""))

    def _falhou(self, tipo, mensagem, tarefa):
        if tipo in ("revisao_editor","personagens_editor") and self.pagina.project and self.pagina.project.get("id")==tarefa.get("projeto_id"):
            ed=self._editor(int(tarefa.get("parametros",{}).get("indice",0)))
            if ed and ed._voz: ed._voz.idle(); ed._voz.deleteLater(); ed._voz=None
            if ed and ed.harmony_status.text().startswith("VERIFICANDO"):
                ed.harmony_status.setText("Aguardando verificação de harmonia"); ed.update_harmony()
        self.inicio_tarefa = None
        if mensagem == "cancelada":
            texto = "Geração cancelada. O que já foi concluído ficou salvo e pode ser retomado."
        elif mensagem == "interrompida_gravacao":
            texto = "Geração interrompida porque uma gravação começou no Estúdio. Ela pode ser retomada depois."
        else:
            texto = "A geração não foi concluída. Detalhe técnico registrado no arquivo da tarefa."
            QMessageBox.warning(self.pagina, "Falha na geração", f"{texto}\n\n{mensagem[:900]}")
        for p in self._paineis_vivos():
            p.finalizar(texto)
        self._atualizar_bloqueio()


def _versao(secao, motivo):
    return {"saved_at": datetime.now().strftime("%d/%m/%Y %H:%M"), "reason": motivo,
            "title": secao.get("title", ""), "summary": secao.get("summary", ""), "terror": secao.get("terror", ""),
            "ending": secao.get("ending", ""), "narrative": secao.get("narrative", ""),
            "protagonist": secao.get("protagonist", "")}


def aplicar_mapa_nomes(secao, mapa):
    """Atualiza nomes em todos os campos e listas, preservando papeis."""
    if not mapa:
        return secao
    nova = json.loads(json.dumps(secao))
    for campo in ("title", "summary", "terror", "ending", "narrative"):
        nova[campo] = roteirista.substituir_nomes(nova.get(campo, ""), mapa)
    nova["protagonist"] = mapa.get(nova.get("protagonist", ""), nova.get("protagonist", ""))
    nova["female_names"] = [mapa.get(n, n) for n in nova.get("female_names", [])]
    nova["male_names"] = [mapa.get(n, n) for n in nova.get("male_names", [])]
    for p in nova.get("characters", []) or []:
        p["nome"] = mapa.get(p.get("nome", ""), p.get("nome", ""))
    nova.setdefault("versions", []).append(_versao(secao, "Nomes anteriores preservados"))
    return nova
