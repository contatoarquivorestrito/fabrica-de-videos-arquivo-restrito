# -*- coding: utf-8 -*-
"""
Teste do teleprompter redimensionavel pela alca (canto inferior direito).
SEM microfone, SEM reconhecedor, SEM gravar nos dados reais: os projetos sao
copiados para uma pasta temporaria (a configuracao salva tambem vai para la).

  01_PROGRAMA\\.venv\\Scripts\\python.exe testes\\test_teleprompter_redimensionavel.py [largura altura escala]
"""

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAMA))

import servicos_voz  # noqa: E402

servicos_voz.RecognizerClient.start = lambda self: False
servicos_voz.AudioEngine.start_monitor = lambda self: False

import app  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QTextCursor, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

GRAVACOES = PROGRAMA.parent / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes"
TMP = Path(tempfile.mkdtemp(prefix="teleprompter_redim_"))
falhas = []


def confere(nome, condicao, detalhe=""):
    if not condicao:
        falhas.append(f"{nome}: {detalhe}")
    return bool(condicao)


def main():
    largura, altura = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (1366, 768)
    escala = float(sys.argv[3]) if len(sys.argv) > 3 else None
    qt = QApplication(sys.argv)
    qt.setOrganizationName("ArquivoRestritoTesteRedim")
    qt.setApplicationName(app.APP_NAME)
    app.configure_ui_scale()
    if escala:
        app.UI_SCALE = escala
    qt.setStyleSheet(app.scaled_stylesheet(app.STYLESHEET))
    store = app.ProjectStore.__new__(app.ProjectStore)
    store.directory = TMP / "dados"
    store.directory.mkdir(parents=True)
    store.file_path = store.directory / "projetos.json"
    shutil.copy2(Path(os.environ["LOCALAPPDATA"]) / "ArquivoRestrito" / "Arquivo Restrito" / "projetos.json",
                 store.file_path)
    sessao = json.loads((GRAVACOES / "audio_20261207_213424.sessao.json").read_text(encoding="utf-8"))

    def abrir():
        janela = app.MainWindow(store)
        janela.resize(largura, altura)
        janela.show()
        pagina = janela.recording_page
        janela.pages.setCurrentWidget(pagina)
        pagina.set_project(store.get(sessao["projeto_id"]))
        assentar()
        return janela, pagina

    def assentar(n=6):
        for _ in range(n):
            qt.processEvents()
            time.sleep(0.03)

    def arrastar(pagina, dx, dy, passos=8):
        """Arraste real em tempo real: varios movimentos intermediarios."""
        pagina._tp_resize_start()
        for k in range(1, passos + 1):
            pagina._tp_resize_drag(int(dx * k / passos), int(dy * k / passos))
            qt.processEvents()
        pagina._tp_resize_end()
        assentar()

    def medidas(pagina):
        p = pagina.reading_panel
        return {"x": p.x(), "largura": p.width(), "altura": p.height(),
                "texto": [pagina.teleprompter.width(), pagina.teleprompter.viewport().height()]}

    def palavra_visivel(pagina, token):
        c = QTextCursor(pagina.teleprompter.document())
        c.setPosition(pagina.tp_tokens[token]["inicio"])
        r = pagina.teleprompter.cursorRect(c)
        return 0 <= r.top() and r.bottom() <= pagina.teleprompter.viewport().height()

    def cores(pagina):
        contagem = {}
        for token in pagina.tp_tokens:
            c = QTextCursor(pagina.teleprompter.document())
            c.setPosition(token["inicio"] + 1)
            nome = c.charFormat().foreground().color().name()
            contagem[nome] = contagem.get(nome, 0) + 1
        return contagem

    janela, pagina = abrir()
    rel = {"janela": [largura, altura, app.UI_SCALE]}
    padrao = medidas(pagina)
    rel["padrao"] = padrao
    fonte = pagina.teleprompter.font().toString()
    rel["alca_cursor_redimensionar"] = pagina.tp_resize_grip.cursor().shape() == Qt.CursorShape.SizeFDiagCursor
    confere("alca com cursor de redimensionar", rel["alca_cursor_redimensionar"])
    canto = pagina.tp_resize_grip.mapTo(pagina.reading_panel, QPoint(0, 0))
    rel["alca_no_canto_inferior_direito"] = (pagina.reading_panel.width() - canto.x() < app.px(40)
                                             and pagina.reading_panel.height() - canto.y() < app.px(40))
    confere("alca no canto inferior direito", rel["alca_no_canto_inferior_direito"], str(canto))
    confere("padrao = altura anterior (fator 0,83)",
            abs(padrao["altura"] - max(pagina._tp_limits()[0],
                                       int(round(pagina._tp_target_h * app.TELEPROMPTER_FATOR_ALTURA)))) <= 1)
    confere("padrao = largura total", padrao["largura"] == pagina.narration_panel.width(),
            f'{padrao["largura"]} x {pagina.narration_panel.width()}')

    # leitura em andamento: 30 palavras confirmadas (mesmo caminho do destaque)
    alinhador = pagina._aligner_for(pagina.selected_section_index)
    for w in sessao["palavras_finais"][:30]:
        alinhador.alimentar([w])
    pagina.session = {"id": "teste"}  # o destaque so marca a palavra atual com sessao ativa
    pagina._measure_visual_advance = lambda *a, **k: None  # teste: nao grava log de latencia
    pagina._refresh_highlight(scroll=False)
    pagina._auto_scroll(force=True)
    assentar(20)
    atual = pagina.tp_current_token
    cores_antes = cores(pagina)
    cursor_antes = alinhador.cursor
    rel["palavra_atual"] = atual
    rel["cores_antes"] = cores_antes
    confere("palavra atual visivel antes", atual is not None and palavra_visivel(pagina, atual))

    scroll = janela.main_scroll
    g = lambda w: w.mapTo(scroll.widget(), QPoint(0, 0)).y()  # noqa: E731

    def acompanhamento_visivel_no_fim():
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        qt.processEvents()
        topo = scroll.verticalScrollBar().value()
        n = pagina.narration_panel
        return max(0, min(g(n) + n.height(), topo + scroll.viewport().height()) - max(g(n), topo))

    rel["acompanhamento_visivel_padrao_px"] = acompanhamento_visivel_no_fim()

    casos = {}
    for nome, dx, dy in (("vertical_diminuir", 0, -app.px(140)), ("vertical_aumentar", 0, app.px(70)),
                         ("horizontal_diminuir", -app.px(200), 0), ("horizontal_aumentar", app.px(120), 0),
                         ("diagonal", -app.px(90), -app.px(60))):
        antes = medidas(pagina)
        arrastar(pagina, dx, dy)
        depois = medidas(pagina)
        casos[nome] = {"antes": antes, "depois": depois,
                       "palavra_atual_visivel": palavra_visivel(pagina, atual),
                       "cores_iguais": cores(pagina) == cores_antes,
                       "cursor_leitura_igual": alinhador.cursor == cursor_antes,
                       "fonte_igual": pagina.teleprompter.font().toString() == fonte,
                       "x_igual": depois["x"] == antes["x"]}
        confere(f"{nome}: altura", abs(depois["altura"] - (antes["altura"] + dy)) <= 1, f'{antes} -> {depois}')
        confere(f"{nome}: largura", abs(depois["largura"] - (antes["largura"] + dx)) <= 1, f'{antes} -> {depois}')
        for chave in ("palavra_atual_visivel", "cores_iguais", "cursor_leitura_igual", "fonte_igual", "x_igual"):
            confere(f"{nome}: {chave}", casos[nome][chave])
    rel["casos"] = casos
    rel["acompanhamento_visivel_apos_reduzir_px"] = acompanhamento_visivel_no_fim()
    confere("espaco liberado mostra mais do acompanhamento",
            rel["acompanhamento_visivel_apos_reduzir_px"] > rel["acompanhamento_visivel_padrao_px"])

    # limites: nada sobrepoe, botoes nunca somem, nunca passa da janela
    arrastar(pagina, -5000, -5000)
    minimo = medidas(pagina)
    min_h, max_h, min_w, max_w, disponivel = pagina._tp_limits()
    rel["minimo"] = minimo
    confere("minimo altura", minimo["altura"] == min_h, f"{minimo} min_h={min_h}")
    confere("minimo largura", minimo["largura"] == min_w, f"{minimo} min_w={min_w}")
    confere("texto ainda legivel no minimo (>= 2 linhas)",
            pagina.teleprompter.viewport().height() >= 2 * pagina.teleprompter.fontMetrics().lineSpacing())
    cabecalho_ok = all(w.isVisible() and w.mapTo(pagina.reading_panel, QPoint(w.width(), 0)).x()
                       <= pagina.reading_panel.width() for w in (pagina.fast_tracking_check, pagina.paragraph_counter))
    confere("cabecalho inteiro no minimo", cabecalho_ok)
    arrastar(pagina, 5000, 5000)
    maximo = medidas(pagina)
    rel["maximo"] = maximo
    confere("maximo largura = coluna", maximo["largura"] == pagina.narration_panel.width())
    fim_controles = g(pagina.start_button) + pagina.start_button.height()
    confere("teleprompter + botoes cabem na tela no maximo",
            fim_controles - g(pagina.reading_panel) <= scroll.viewport().height(),
            f"{fim_controles - g(pagina.reading_panel)} > {scroll.viewport().height()}")
    confere("botoes abaixo do teleprompter (sem sobreposicao)",
            g(pagina.start_button) >= g(pagina.reading_panel) + pagina.reading_panel.height())
    confere("palavra atual visivel no maximo", palavra_visivel(pagina, atual))

    # rolagem manual (roda e setas) e automatica continuam iguais
    arrastar(pagina, -app.px(200), -app.px(150))
    bar = pagina.teleprompter.verticalScrollBar()
    v0 = bar.value()
    roda = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120),
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(pagina.teleprompter.viewport(), roda)
    rel["roda_mouse_rola"] = bar.value() > v0
    confere("roda do mouse rola o texto", rel["roda_mouse_rola"], f"{v0} -> {bar.value()}")
    v1 = bar.value()
    pagina.move_teleprompter(1)
    assentar(15)
    rel["seta_rola"] = bar.value() > v1
    confere("seta rola o texto", rel["seta_rola"])
    pagina.manual_scroll_until = 0
    pagina._auto_scroll(force=True)
    assentar(25)
    c = QTextCursor(pagina.teleprompter.document())
    c.setPosition(pagina.tp_tokens[atual]["inicio"])
    terco = pagina.teleprompter.cursorRect(c).top() / max(1, pagina.teleprompter.viewport().height())
    rel["rolagem_automatica_terco"] = round(terco, 2)
    confere("rolagem automatica leva a palavra a ~1/3", 0.15 <= terco <= 0.5 or bar.value() in (0, bar.maximum()),
            str(terco))

    # mudar o tamanho da janela mantem as proporcoes escolhidas
    frac = (pagina.tp_height_frac, pagina.tp_width_frac)
    janela.resize(int(largura * 1.15), int(altura * 1.1))
    assentar()
    rel["apos_redimensionar_janela"] = medidas(pagina)
    confere("proporcao mantida ao mudar a janela",
            abs(pagina.reading_panel.width() - round(pagina.narration_panel.width() * frac[1])) <= 2
            and abs(pagina.reading_panel.height() - max(pagina._tp_limits()[0], round(pagina._tp_target_h * frac[0])))
            <= 2)
    janela.resize(largura, altura)
    assentar()
    escolhido = medidas(pagina)

    # memoria: fechar e reabrir
    config = json.loads((store.directory / "config_audio.json").read_text(encoding="utf-8"))
    rel["config_salva"] = {k: config.get(k) for k in ("teleprompter_altura_frac", "teleprompter_largura_frac")}
    pagina.session = None
    pagina.meter_timer.stop()
    janela.close()
    janela.deleteLater()
    assentar()
    janela, pagina = abrir()
    reaberto = medidas(pagina)
    rel["escolhido"] = escolhido
    rel["apos_reabrir"] = reaberto
    confere("mesmo tamanho apos reabrir", reaberto["largura"] == escolhido["largura"]
            and reaberto["altura"] == escolhido["altura"], f"{escolhido} x {reaberto}")

    # duplo clique: volta ao padrao (e salva)
    pagina._tp_resize_reset()
    assentar()
    rel["apos_duplo_clique"] = medidas(pagina)
    confere("duplo clique volta ao padrao", medidas(pagina)["altura"] == padrao["altura"]
            and medidas(pagina)["largura"] == padrao["largura"], f'{medidas(pagina)} x {padrao}')
    pagina.meter_timer.stop()

    rel["falhas"] = falhas
    print(json.dumps(rel, ensure_ascii=False, indent=1))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
