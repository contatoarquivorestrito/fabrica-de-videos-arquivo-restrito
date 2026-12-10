# -*- coding: utf-8 -*-
"""
Simulacao de ponta a ponta da continuidade NO APLICATIVO (sem microfone, sem
GPU, sem tocar nos dados reais): projetos, gravacoes e logs vao para uma
pasta temporaria; a gravacao aprovada e apenas LIDA.

A leitura aprovada (audio_20261207_213424) e dividida em duas sessoes:
  sessao 1 = primeiros 15 s  ->  encerrar (relato incompleto)
  fechar o programa e reabrir  ->  botao "Continuar Gravacao", posicao salva
  sessao 2 = restante          ->  encerrar -> montagem consolidada

  01_PROGRAMA\\.venv\\Scripts\\python.exe testes\\simular_continuidade_app.py
"""

import json
import os
import shutil
import sys
import tempfile
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAMA))
TMP = Path(tempfile.mkdtemp(prefix="continuidade_app_"))

import servicos_voz  # noqa: E402

servicos_voz.PASTA_PROJETOS = TMP / "04_PROJETOS"
servicos_voz.PASTA_LOGS = TMP / "logs"
servicos_voz.RecognizerClient.start = lambda self: False
servicos_voz.AudioEngine.start_monitor = lambda self: False

import app  # noqa: E402
import continuidade  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APROVADA = PROGRAMA.parent / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes"
SESSAO = json.loads((APROVADA / "audio_20261207_213424.sessao.json").read_text(encoding="utf-8"))
WAV = APROVADA / "audio_20261207_213424.wav"
CORTE = 15.0


def fatia_wav(destino, inicio, fim):
    with wave.open(str(WAV), "rb") as w:
        taxa = w.getframerate()
        w.setpos(int(inicio * taxa))
        dados = w.readframes(int((fim - inicio) * taxa))
    with wave.open(str(destino), "wb") as d:
        d.setnchannels(1)
        d.setsampwidth(2)
        d.setframerate(taxa)
        d.writeframes(dados)
    return len(dados) / 2 / taxa


def instalar_motor_falso(pagina, inicio, fim):
    eng = pagina.engine
    estado = {}

    def start_recording(path):
        estado["path"] = Path(path)
        eng.frames, eng.paused, eng._wav = 0, False, object()
        eng.started_at = __import__("datetime").datetime.now()
        return path

    def stop_recording():
        segundos = fatia_wav(estado["path"], inicio, fim)
        eng._wav = None
        eng.frames = int(segundos * 48000)
        return {"path": str(estado["path"]), "seconds": segundos, "device": "simulado",
                "started_at": eng.started_at}

    eng.start_recording = start_recording
    eng.stop_recording = stop_recording


def abrir_janela(qt, store, projeto):
    janela = app.MainWindow(store)
    janela.resize(1920, 1020)
    janela.show()
    pagina = janela.recording_page
    janela.pages.setCurrentWidget(pagina)
    pagina.set_project(store.get(projeto["id"]))
    qt.processEvents()
    return janela, pagina


def gravar_sessao(qt, pagina, inicio, fim):
    instalar_motor_falso(pagina, inicio, fim)
    pagina.start_recording()
    palavras = [dict(w, s=round(w["s"] - inicio, 3), e=round(w["e"] - inicio, 3))
                for w in SESSAO["palavras_finais"] if inicio <= w["s"] < fim]
    for i in range(0, len(palavras), 3):  # eventos como os do reconhecedor
        pagina.engine.frames = int(palavras[min(i + 2, len(palavras) - 1)]["e"] * 48000)
        pagina._words_received(palavras[i:i + 3], "", False)
        qt.processEvents()
    pagina.finish_recording(transcribe=False)
    qt.processEvents()


def main():
    qt = QApplication(sys.argv)
    qt.setOrganizationName("ArquivoRestritoTesteContinuidade")
    qt.setApplicationName("Teste")
    app.UI_SCALE = 1.148
    qt.setStyleSheet(app.scaled_stylesheet(app.STYLESHEET))
    origem = app.ProjectStore()
    store = app.ProjectStore.__new__(app.ProjectStore)
    store.directory = TMP / "dados"
    store.directory.mkdir(parents=True)
    store.file_path = store.directory / "projetos.json"
    reais = Path(os.environ["LOCALAPPDATA"]) / "ArquivoRestrito" / "Arquivo Restrito" / "projetos.json"
    shutil.copy2(reais, store.file_path)  # copia; o original nao e alterado
    del origem
    projeto = store.get(SESSAO["projeto_id"])
    rel = {}

    janela, pagina = abrir_janela(qt, store, projeto)
    rel["botao_inicial"] = pagina.start_button.text()
    gravar_sessao(qt, pagina, 0.0, CORTE)
    rel["botao_apos_sessao_1"] = pagina.start_button.text()
    rel["reiniciar_habilitado"] = pagina.reset_button.isEnabled()
    rel["proxima_unidade_sessao_1"] = pagina.tp_resume_unit
    pagina.shutdown()
    janela.close()
    qt.processEvents()

    # programa fechado e reaberto
    janela, pagina = abrir_janela(qt, store, projeto)
    rel["botao_apos_reabrir"] = pagina.start_button.text()
    rel["proxima_unidade_apos_reabrir"] = pagina.tp_resume_unit
    rel["palavras_ja_lidas_em_amarelo"] = sum(1 for k, v in pagina.tp_states.items() if v[0] == "lida")
    rel["teleprompter_na_proxima_palavra"] = (
        pagina.tp_current_token == pagina.tp_units[pagina.tp_resume_unit]["token"]
        if pagina.tp_resume_unit is not None else None)
    rel["progresso"] = pagina.reading_progress_label.text()
    gravar_sessao(qt, pagina, CORTE, SESSAO["duracao_s"])
    rel["botao_apos_sessao_2"] = pagina.start_button.text()
    limite = __import__("time").monotonic() + 120  # analise definitiva (Motor C) em segundo plano
    while (pagina._v3_jobs or pagina._v2_jobs) and __import__("time").monotonic() < limite:
        qt.processEvents()
        __import__("time").sleep(0.05)
    rel["motor_c_concluido"] = not pagina._v3_jobs

    pasta = servicos_voz.pasta_gravacoes(projeto)
    dados = continuidade.carregar(continuidade.caminho_arquivo(pasta.parent))
    entrada = next(iter(dados["relatos"].values()))
    rel["estado"] = entrada["estado"]
    rel["sessoes"] = [(s["unidade_inicial"], s["unidade_final"]) for s in entrada["sessoes"]]
    cons = entrada.get("consolidado") or {}
    rel["consolidado"] = Path(cons["arquivo"]).name if cons else None
    rel["consolidado_unidades"] = sorted({u for s in cons.get("segmentos", [])
                                          for u in range(s["unidade_inicial"], s["unidade_final"] + 1)})
    aprovadas = sorted({u for r in SESSAO["relatos"] for s in r["composicao"]["segmentos"]
                        for u in range(s["unidade_inicial"], s["unidade_final"] + 1)})
    rel["mesmas_unidades_da_montagem_aprovada"] = rel["consolidado_unidades"] == aprovadas
    c3 = entrada.get("consolidado_v3") or {}
    rel["consolidado_v3"] = Path(c3["arquivo"]).name if c3 else None
    rel["consolidado_v3_unidades"] = len({u for s in c3.get("segmentos", [])
                                          for u in range(s["unidade_inicial"], s["unidade_final"] + 1)})
    rel["consolidado_v3_trechos"] = [(s["tomada"], s["unidade_inicial"], s["unidade_final"], Path(s["wav"]).name)
                                     for s in c3.get("segmentos", [])]
    rel["consolidado_v3_revisao"] = [(r["tipo"], r.get("palavra")) for r in c3.get("revisao", [])]
    rel["arquivos"] = sorted(p.name for p in pasta.iterdir())
    pagina.shutdown()
    janela.close()
    rel["consolidado_unidades"] = f"{len(rel['consolidado_unidades'])} unidades"
    print(json.dumps(rel, ensure_ascii=False, indent=1))
    print("pasta temporaria:", TMP)


if __name__ == "__main__":
    main()
