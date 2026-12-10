# -*- coding: utf-8 -*-
"""
Verificacao da interface SEM microfone, SEM reconhecedor e SEM gravar nada
(somente leitura dos projetos). Gera capturas de tela em testes/resultados.

  01_PROGRAMA\\.venv\\Scripts\\python.exe testes\\verificar_interface.py [largura altura]
"""

import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAMA))

import servicos_voz  # noqa: E402

# nada de processos, GPU ou microfone durante a verificacao
servicos_voz.RecognizerClient.start = lambda self: False
servicos_voz.AudioEngine.start_monitor = lambda self: False

import app  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

RESULTADOS = Path(__file__).resolve().parent / "resultados"


def main():
    largura, altura = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (1920, 1020)
    escala = float(sys.argv[3]) if len(sys.argv) > 3 else None
    qt = QApplication(sys.argv)
    qt.setOrganizationName("ArquivoRestrito")
    qt.setApplicationName(app.APP_NAME)
    app.configure_ui_scale()
    if escala:
        app.UI_SCALE = escala  # simula a escala do monitor real
    qt.setStyleSheet(app.scaled_stylesheet(app.STYLESHEET))
    store = app.ProjectStore()
    store.save = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("verificacao nao grava"))
    janela = app.MainWindow(store)
    janela.resize(largura, altura)
    janela.show()
    pagina = janela.recording_page
    janela.pages.setCurrentWidget(pagina)
    sessao = json.loads((PROGRAMA.parent / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes"
                         / "audio_20261207_213424.sessao.json").read_text(encoding="utf-8"))
    projeto = store.get(sessao["projeto_id"])
    pagina.set_project(projeto)
    for _ in range(5):
        qt.processEvents()
        time.sleep(0.05)

    # destaque: alimenta o alinhador com as palavras aprovadas
    alinhador = pagina._aligner_for(pagina.selected_section_index)
    for w in sessao["palavras_finais"][:30]:
        alinhador.alimentar([w])
    pagina.tp_states = {}
    pagina._refresh_highlight(scroll=False)
    qt.processEvents()

    relatorio = {"janela": [largura, altura]}
    fundos, cores = {}, {}
    for token in pagina.tp_tokens:
        c = QTextCursor(pagina.teleprompter.document())
        c.setPosition(token["inicio"] + 1)
        fmt = c.charFormat()
        alfa = fmt.background().color().alpha() if fmt.background().style() != Qt.BrushStyle.NoBrush else 0
        fundos[alfa] = fundos.get(alfa, 0) + 1
        cor = fmt.foreground().color().name()
        cores[cor] = cores.get(cor, 0) + 1
    relatorio["fundo_alfa_por_palavras"] = fundos   # 0 = sem fundo
    relatorio["cor_letras_por_palavras"] = cores
    scroll = janela.main_scroll
    g = lambda w: w.mapTo(scroll.widget(), w.rect().topLeft())  # noqa: E731
    relatorio["menu_x_y_altura"] = [janela.centralWidget().layout().itemAt(0).widget().x(),
                                    janela.centralWidget().layout().itemAt(0).widget().y(),
                                    janela.centralWidget().layout().itemAt(0).widget().height()]
    relatorio["area_principal_x"] = scroll.x()
    relatorio["acompanhamento_y_altura_largura"] = [g(pagina.narration_panel).y(), pagina.narration_panel.height(),
                                                    pagina.narration_panel.width()]
    relatorio["teleprompter_y_altura_largura"] = [g(pagina.reading_panel).y(), pagina.reading_panel.height(),
                                                  pagina.reading_panel.width()]
    relatorio["viewport_altura_largura"] = [scroll.viewport().height(), scroll.viewport().width()]
    relatorio["rolagem_max"] = scroll.verticalScrollBar().maximum()
    # area REAL do texto do teleprompter (o que o narrador ve) e controles
    relatorio["texto_teleprompter_altura_largura"] = [pagina.teleprompter.height(), pagina.teleprompter.width(),
                                                      pagina.teleprompter.viewport().height()]
    relatorio["fonte_teleprompter_pt"] = pagina.teleprompter.font().pointSizeF()
    relatorio["botao_iniciar_y_altura"] = [g(pagina.start_button).y(), pagina.start_button.height()]

    # estabilidade: medidores, estados e mensagens nao podem mover as caixas
    caixas = {"audio": pagina.audio_level_label.parentWidget(), "acompanhamento": pagina.narration_panel,
              "teleprompter": pagina.reading_panel, "menu": janela.centralWidget().layout().itemAt(0).widget()}
    for nome, w in [("status", pagina.audio_status_label), ("nivel", pagina.audio_level_label),
                    ("ouvindo", pagina.heard_label), ("revisao", pagina.review_label)]:
        caixas[nome] = w
    antes = {k: w.mapTo(janela, w.rect().topLeft()).toTuple() + w.size().toTuple() for k, w in caixas.items()}
    import random
    rnd = random.Random(1)
    colunas_iguais = True
    pagina.engine.voice = True
    for i in range(200):
        pagina._store_audio_level(rnd.uniform(-95, -15), -70.0)
        pagina._refresh_meter()
        nomes = [[s.objectName() for s in col] for col in pagina.meter_columns]
        colunas_iguais &= nomes[0] == nomes[1]
        if i % 20 == 0:
            pagina._engine_state_changed(rnd.choice(["voz", "aguardando", "erro"]),
                                         "texto de estado " * rnd.randint(1, 12))
            pagina.heard_label.setText("<b>Ouvindo:</b> " + "palavra " * rnd.randint(1, 40))
            pagina.review_label.setText("⚠  Para revisar: " + "trecho " * rnd.randint(1, 30))
            pagina.recognizer_status_label.setText("●  Reconhecimento: " + "estado " * rnd.randint(1, 15))
        if i % 5 == 0:
            pagina._log_event(f"Ocorrência de teste {i} " + "detalhe " * rnd.randint(1, 12), "#D4DCE4")
        qt.processEvents()
    depois = {k: w.mapTo(janela, w.rect().topLeft()).toTuple() + w.size().toTuple() for k, w in caixas.items()}
    relatorio["caixas_que_mudaram"] = {k: [antes[k], depois[k]] for k in antes if antes[k] != depois[k]}
    relatorio["medidores_sempre_iguais"] = colunas_iguais
    pagina.engine.voice = False
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    janela.grab().save(str(RESULTADOS / f"tela_topo_{largura}x{altura}.png"))
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    qt.processEvents()
    janela.grab().save(str(RESULTADOS / f"tela_fim_{largura}x{altura}.png"))
    # demais paginas: nenhuma deve herdar a altura da Gravacao
    for nome in ("Home", "Criar Novo Episódio", "Prompts"):
        janela.pages.setCurrentIndex(janela.page_indices[nome])
        qt.processEvents()
        relatorio[f"rolagem_max_{nome}"] = scroll.verticalScrollBar().maximum()
    janela.pages.setCurrentIndex(janela.page_indices["Home"])
    qt.processEvents()
    janela.grab().save(str(RESULTADOS / f"tela_home_{largura}x{altura}.png"))
    print(json.dumps(relatorio, ensure_ascii=False, indent=1))
    pagina.meter_timer.stop()


if __name__ == "__main__":
    main()
