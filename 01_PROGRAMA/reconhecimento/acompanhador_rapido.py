# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Motor de acompanhamento rapido do teleprompter.

Executar SOMENTE com o Python de 02_FERRAMENTAS\\venv_reconhecimento.

Uso EXCLUSIVAMENTE VISUAL: as palavras daqui nunca entram na montagem, no
alinhador confirmado nem na continuidade. O reconhecimento que gera a
montagem continua sendo reconhecedor_tempo_real.py (inalterado).

Mesmo protocolo de entrada do reconhecedor (stdin: b"A" PCM int16 48 kHz
mono | b"C" JSON: iniciar | pausa | retomar | encerrar | sair).
Saida (stdout, JSON por linha): estado, pronto{dispositivo}, aviso, erro,
  rapido{palavras:[{w,s,e,p}], tempo_audio, inferencia_s, janela_s, t_emissao}

Transcreve somente a janela dos ultimos JANELA segundos a cada PASSO
segundos de audio novo (Whisper base, GPU float16, beam 1, sem VAD, sem
fallback de temperatura). Audio atrasado e descartado APENAS deste motor
(a gravacao WAV e o reconhecedor principal nao sao afetados): sempre se
decodifica a janela mais recente, sem acumulo.
"""

import json
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# reutiliza (sem alterar) leitura do stdin, reamostragem e saida do reconhecedor
from reconhecedor_tempo_real import TAXA, Reamostrador, emitir, leitor, log  # noqa: E402

MODELO = "base"
JANELA = 3.0
PASSO = 0.45  # decisao do usuario 07/12/2026: divide menos a GPU com o reconhecedor principal
# medicao controlada (simulador de latencia): ACOMPANHADOR_PASSO sobrepoe o valor padrao
PASSO = float(os.environ.get("ACOMPANHADOR_PASSO", PASSO))
PARAMETROS = dict(language="pt", beam_size=1, word_timestamps=True, vad_filter=False,
                  condition_on_previous_text=False, temperature=0.0, max_new_tokens=40)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    fila = queue.Queue()
    threading.Thread(target=leitor, args=(fila,), daemon=True).start()
    try:
        import ambiente_reconhecimento as amb
        amb.configurar(permitir_download=False)
        from faster_whisper import WhisperModel
        import numpy as np
        pasta = amb.caminho_modelo(MODELO)
        if not (pasta / "model.bin").is_file():
            raise FileNotFoundError(f"Modelo nao encontrado em {pasta}")
        # somente GPU: na CPU deste computador o motor fica lento demais
        # (benchmark 07/12/2026) e nao traria ganho visual
        modelo = WhisperModel(str(pasta), device="cuda", compute_type="float16", local_files_only=True)
        list(modelo.transcribe(np.zeros(TAXA, np.float32), **PARAMETROS)[0])
    except Exception as erro:
        log("acompanhador: " + traceback.format_exc())
        emitir("erro", texto=f"Acompanhamento rápido indisponível: {type(erro).__name__}: {erro}", fatal=True)
        return 1

    reamostrador = Reamostrador(np)
    maximo = int(JANELA * TAXA)
    audio = np.zeros(0, np.float32)
    tempo_total, novo, ativo = 0.0, 0.0, False
    emitir("pronto", dispositivo="cuda", tipo="float16", modelo=MODELO)

    while True:
        try:
            itens = [fila.get(timeout=0.1)]
        except queue.Empty:
            itens = []
        while True:
            try:
                itens.append(fila.get_nowait())
            except queue.Empty:
                break
        try:
            for tipo, dados in itens:
                if tipo == "A":
                    if not ativo:
                        continue
                    y = reamostrador.processar(dados)
                    if len(y):
                        audio = np.concatenate([audio, y])[-maximo:]
                        tempo_total += len(y) / TAXA
                        novo += len(y) / TAXA
                    continue
                cmd = dados.get("cmd")
                if cmd == "sair":
                    return 0
                if cmd == "iniciar":
                    reamostrador.reiniciar()
                    audio = np.zeros(0, np.float32)
                    tempo_total, novo, ativo = 0.0, 0.0, True
                elif cmd == "pausa":
                    # a gravacao nao recebe audio na pausa: a janela recomeca
                    audio = np.zeros(0, np.float32)
                    reamostrador.reiniciar()
                    novo = 0.0
                elif cmd == "encerrar":
                    ativo = False
            if ativo and novo >= PASSO and len(audio) >= int(0.5 * TAXA):
                inicio = tempo_total - len(audio) / TAXA
                t0 = time.perf_counter()
                segs, _ = modelo.transcribe(audio, **PARAMETROS)
                palavras = [{"w": w.word.strip(), "s": round(w.start + inicio, 3),
                             "e": round(w.end + inicio, 3), "p": round(w.probability, 3)}
                            for s in segs for w in (s.words or []) if w.word.strip()]
                emitir("rapido", palavras=palavras, tempo_audio=round(tempo_total, 3),
                       inferencia_s=round(time.perf_counter() - t0, 3),
                       janela_s=round(len(audio) / TAXA, 2), t_emissao=round(time.time(), 3))
                novo = 0.0
        except Exception as erro:
            log("acompanhador: " + traceback.format_exc())
            emitir("erro", texto=f"{type(erro).__name__}: {erro}", fatal=False)


if __name__ == "__main__":
    sys.exit(main())
