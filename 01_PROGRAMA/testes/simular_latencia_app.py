# -*- coding: utf-8 -*-
"""
Simulacao de ponta a ponta da LATENCIA DO TELEPROMPTER no aplicativo real:
os dois reconhecedores reais (GPU), a mesma logica de destaque e a mesma
medicao por palavra; a gravacao real e enviada em tempo real, em blocos do
tamanho do buffer do microfone. Projetos, gravacoes e logs ficam numa pasta
temporaria (a gravacao original e apenas LIDA). Ao final, encerra a sessao
como o botao (Encerrar Sessao) e espera a analise definitiva (Motor C / V3)
em segundo plano. Motor visual: variavel MOTOR_VISUAL=vosk (padrao) | whisper.

  01_PROGRAMA\\.venv\\Scripts\\python.exe testes\\simular_latencia_app.py <wav> <rapido:1|0> [bloco_ms] [rotulo]
"""

import csv
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAMA))
TMP = Path(tempfile.mkdtemp(prefix="latencia_app_"))

import servicos_voz  # noqa: E402

servicos_voz.PASTA_PROJETOS = TMP / "04_PROJETOS"
servicos_voz.PASTA_LOGS = TMP / "logs"
servicos_voz.AudioEngine.start_monitor = lambda self: True

import app  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

RESULTADOS = Path(__file__).resolve().parent / "resultados"


class FonteWav:
    """Substitui o QIODevice do microfone: entrega o WAV em tempo real."""

    def __init__(self, caminho, bloco_ms):
        with wave.open(str(caminho), "rb") as w:
            self.taxa = w.getframerate()
            self.dados = w.readframes(w.getnframes())
        self.passo = int(self.taxa * bloco_ms / 1000) * 2
        self.pos = 0
        self.pendente = b""
        self.inicio = None

    def tick(self):
        """Libera o audio que ja 'aconteceu' no relogio real, em blocos fixos."""
        if self.inicio is None:
            self.inicio = time.monotonic()
        devido = int((time.monotonic() - self.inicio) * self.taxa) * 2
        if devido - self.pos >= self.passo:
            n = (devido - self.pos) // self.passo * self.passo
            self.pendente += self.dados[self.pos:self.pos + n]
            self.pos += n
            return True
        return False

    def readAll(self):  # noqa: N802 (interface Qt)
        dados, self.pendente = self.pendente, b""
        return dados

    @property
    def acabou(self):
        return self.pos >= len(self.dados)


class WavNulo:
    def writeframes(self, _dados):
        pass

    def close(self):
        pass


def esperar(qt, condicao, limite, passo=0.05):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        qt.processEvents()
        if condicao():
            return True
        time.sleep(passo)
    return False


def estatisticas(valores):
    v = sorted(valores)
    if not v:
        return {}

    def q(p):
        k = (len(v) - 1) * p
        i = int(k)
        return v[i] + (v[min(i + 1, len(v) - 1)] - v[i]) * (k - i)
    return {"n": len(v), "media": round(statistics.mean(v), 3), "mediana": round(q(0.5), 3),
            "min": round(v[0], 3), "max": round(v[-1], 3), "p90": round(q(0.9), 3), "p95": round(q(0.95), 3)}


def main():
    wav = Path(sys.argv[1]).resolve()
    rapido = sys.argv[2] == "1"
    bloco_ms = int(sys.argv[3]) if len(sys.argv) > 3 else 250
    rotulo = sys.argv[4] if len(sys.argv) > 4 else f"rapido{int(rapido)}_bloco{bloco_ms}"
    sessao_real = json.loads(wav.with_suffix(".sessao.json").read_text(encoding="utf-8"))

    qt = QApplication(sys.argv)
    qt.setOrganizationName("ArquivoRestritoTesteLatencia")
    store = app.ProjectStore.__new__(app.ProjectStore)
    store.directory = TMP / "dados"
    store.directory.mkdir(parents=True)
    store.file_path = store.directory / "projetos.json"
    reais = Path(os.environ["LOCALAPPDATA"]) / "ArquivoRestrito" / "Arquivo Restrito" / "projetos.json"
    shutil.copy2(reais, store.file_path)
    motor_visual = os.environ.get("MOTOR_VISUAL", "vosk")
    (store.directory / "config_audio.json").write_text(json.dumps({"acompanhamento_rapido": rapido,
                                                                    "motor_visual": motor_visual}))
    janela = app.MainWindow(store)
    janela.resize(1600, 900)
    janela.show()
    pagina = janela.recording_page
    janela.pages.setCurrentWidget(pagina)
    pagina.set_project(store.get(sessao_real["projeto_id"]))
    pagina.select_section(sessao_real["relatos"][0]["indice"])
    qt.processEvents()
    pronto = esperar(qt, lambda: pagina.recognizer.info.get("dispositivo") and
                     (not rapido or pagina.fast_tracker.running), 120)
    if rapido:
        esperar(qt, lambda: False, 6)  # aquecimento do acompanhador
    if not pronto:
        print("reconhecedor nao ficou pronto")
        return 1

    fonte = FonteWav(wav, bloco_ms)
    eng = pagina.engine
    eng._source = object()

    def start_recording(path):
        eng._wav, eng.frames, eng.paused = WavNulo(), 0, False
        eng.started_at = __import__("datetime").datetime.now()
        eng.path = Path(path)
        eng.read_stats = [0, 0, time.monotonic()]
        eng._io = fonte
        return path

    def stop_recording():
        destino = Path(eng.path)
        destino.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(destino), "wb") as w:  # copia do original (o original nao e tocado)
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(fonte.taxa)
            w.writeframes(fonte.dados[:fonte.pos])
        eng._wav = None
        return {"path": str(destino), "seconds": eng.frames / fonte.taxa, "device": "simulado",
                "started_at": eng.started_at}

    eng.start_recording = start_recording
    eng.stop_recording = stop_recording
    pagina.start_recording()
    relogio = QTimer()
    relogio.setInterval(5)
    relogio.timeout.connect(lambda: fonte.tick() and eng._read())
    relogio.start()
    # REDIMENSIONAR=1: arrasta a alca do teleprompter durante a gravacao
    redim = {"n": 0, "palavra_visivel_apos": [], "leitura_mudou_no_arraste": 0, "sessao_trocada": 0,
             "motores_parados": 0}
    sessao_inicial = pagina.session
    movimentos = [(0, -120), (0, 90), (-220, 0), (180, 0), (-120, -80), (140, 110), (0, -200), (0, 160)]

    def verificar_depois():
        token = pagina.tp_current_token
        if token is None or not pagina.tp_tokens:
            return
        from PySide6.QtGui import QTextCursor
        c = QTextCursor(pagina.teleprompter.document())
        c.setPosition(pagina.tp_tokens[token]["inicio"])
        r = pagina.teleprompter.cursorRect(c)
        redim["palavra_visivel_apos"].append(0 <= r.top() and r.bottom() <= pagina.teleprompter.viewport().height())

    def redimensionar():
        if pagina.session is None:
            return
        dx, dy = movimentos[redim["n"] % len(movimentos)]
        alinhador = pagina.aligners.get(pagina.selected_section_index)
        antes = (alinhador.cursor, alinhador.max_cursor) if alinhador else None
        pagina._tp_resize_start()
        for k in range(1, 7):
            pagina._tp_resize_drag(int(dx * k / 6), int(dy * k / 6))
        pagina._tp_resize_end()
        depois = (alinhador.cursor, alinhador.max_cursor) if alinhador else None
        redim["leitura_mudou_no_arraste"] += int(antes != depois)
        redim["sessao_trocada"] += int(pagina.session is not sessao_inicial)
        redim["motores_parados"] += int(not pagina.recognizer.running or not pagina.fast_tracker.running)
        redim["n"] += 1
        QTimer.singleShot(700, verificar_depois)

    arraste = QTimer()
    if os.environ.get("REDIMENSIONAR") == "1":
        arraste.setInterval(1500)
        arraste.timeout.connect(redimensionar)
        arraste.start()
    esperar(qt, lambda: fonte.acabou, len(fonte.dados) / 2 / fonte.taxa + 30, 0.002)
    esperar(qt, lambda: False, 2.0, 0.01)
    relogio.stop()
    arraste.stop()
    alinhador_final = pagina.aligners.get(pagina.selected_section_index)
    unidades_lidas = alinhador_final.progresso()[0] if alinhador_final else None
    pagina._ultimas_retomadas = list((pagina.session or {}).get("_retomadas_visuais") or [])
    pagina.finish_recording(transcribe=False)
    v2_ok = esperar(qt, lambda: not pagina._v2_jobs and not pagina._v3_jobs, 240)
    esperar(qt, lambda: not pagina._v2_jobs, 240)  # reserva V2, se o Motor C falhar
    qt.processEvents()

    linhas = []
    for arq in (TMP / "logs").glob("latencia_palavras_*.csv"):
        with open(arq, encoding="utf-8") as h:
            linhas += list(csv.DictReader(h, delimiter=";"))
    vistos, primeiras = set(), []
    for r in linhas:
        chave = (r["tentativa"], r["unidade"])
        if chave not in vistos:
            vistos.add(chave)
            if r["atraso_medido_s"] not in ("", None):
                primeiras.append(float(r["atraso_medido_s"]))
    reais, vistos_reais = [], set()
    for arq in (TMP / "logs").glob("latencia_definitiva_*.csv"):
        with open(arq, encoding="utf-8") as h:
            for r in csv.DictReader(h, delimiter=";"):
                chave = (r["tentativa"], r["unidade"])
                if chave not in vistos_reais:
                    vistos_reais.add(chave)
                    reais.append(float(r["atraso_real_s"]))
    fontes = {}
    for r in linhas:
        fontes[r["fonte"]] = fontes.get(r["fonte"], 0) + 1
    eventos = []
    for arq in (TMP / "logs").glob("latencia_2*.csv"):
        with open(arq, encoding="utf-8") as h:
            eventos += [float(r["inferencia_s"]) for r in csv.DictReader(h, delimiter=";")
                        if r.get("inferencia_s") and float(r["inferencia_s"]) > 0.05]
    stats = eng.read_stats or [0, 1]
    # tempo ate o destaque voltar em cada retomada (referencia: inicio da retomada
    # segundo o alinhamento da sessao real)
    sessao_sim = pagina.session or {}
    voltas = getattr(pagina, "_ultimas_retomadas", None) or []
    retomadas = [ev["tempo"] for r in sessao_real["relatos"] for ev in r["alinhamento"]["eventos"]
                 if ev["tipo"] == "regravacao"]
    atrasos_volta = []
    for t0 in retomadas:
        depois = [v for v in voltas if v[0] >= t0 - 0.2]
        if depois and depois[0][0] - t0 < 8:
            atrasos_volta.append((round(t0, 2), round(depois[0][0] - t0, 2), depois[0][1]))
    relatorio = {
        "rotulo": rotulo, "audio": wav.name, "acompanhamento_rapido": rapido, "bloco_ms": bloco_ms,
        "passo_acompanhador": os.environ.get("ACOMPANHADOR_PASSO", "0.45 (padrao)"),
        "motor_visual": getattr(pagina.fast_tracker, "motor", "?"),
        "latencia_real_contra_alinhamento_definitivo_s": estatisticas(reais),
        "latencia_por_palavra_tempos_do_motor_s": estatisticas(primeiras),
        "destaques_por_fonte": fontes,
        "linhas_csv": len(linhas),
        "inferencia_principal_s": estatisticas(eventos),
        "travamentos_principal_acima_2s": sum(1 for x in eventos if x > 2.0),
        "volta_do_destaque_nas_retomadas": atrasos_volta,
        "volta_mediana_s": round(statistics.median([x[1] for x in atrasos_volta]), 2) if atrasos_volta else None,
        "bloco_captura_medido_ms": round(1000 * stats[1] / max(1, stats[0]) / fonte.taxa, 1),
        "montagem_final_concluida": v2_ok,
        "unidades_lidas_ao_encerrar": unidades_lidas,
        "redimensionamento_durante_gravacao": (
            {"arrastes": redim["n"], "palavra_atual_visivel_apos": sum(redim["palavra_visivel_apos"]),
             "verificados": len(redim["palavra_visivel_apos"]),
             "leitura_alterada_pelo_arraste": redim["leitura_mudou_no_arraste"],
             "sessao_reiniciada": redim["sessao_trocada"], "motores_parados": redim["motores_parados"],
             "tamanho_final": [pagina.reading_panel.width(), pagina.reading_panel.height()]}
            if os.environ.get("REDIMENSIONAR") == "1" else None),
        "arquivos": sorted(p.name for p in (TMP / "04_PROJETOS").rglob("*") if p.is_file()),
        "pasta": str(TMP),
    }
    eng._source = eng._io = None
    pagina.shutdown()
    RESULTADOS.mkdir(exist_ok=True)
    destino = RESULTADOS / f"latencia_{rotulo}.json"
    destino.write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in relatorio.items() if k not in ("arquivos",)}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
