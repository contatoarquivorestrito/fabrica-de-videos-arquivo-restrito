# -*- coding: utf-8 -*-
"""
F0 - Carga continua de reconhecimento na GPU (para medir convivencia com a
camera E3). Transcreve o mesmo audio repetidamente durante N segundos.

Uso: venv_reconhecimento\\Scripts\\python.exe carga_continua.py
        --audio A.wav --modelo large-v3-turbo --tipo float16 --segundos 300
"""

import argparse
import json
import statistics
import time
from datetime import datetime

import ambiente_reconhecimento as amb

amb.configurar(permitir_download=False)

from faster_whisper import WhisperModel  # noqa: E402

from teste_inicial import MonitorVRAM  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--audio", required=True)
    p.add_argument("--modelo", default="large-v3-turbo")
    p.add_argument("--dispositivo", default="cuda")
    p.add_argument("--tipo", default="float16")
    p.add_argument("--segundos", type=float, default=300)
    a = p.parse_args()

    audio = amb.carregar_audio_16k(a.audio)
    dur = len(audio) / 16000
    vram = MonitorVRAM()
    vram.start()
    time.sleep(1.0)
    base = vram.base(time.perf_counter())
    modelo = WhisperModel(str(amb.caminho_modelo(a.modelo)),
                          device=a.dispositivo, compute_type=a.tipo,
                          local_files_only=True)
    inicio = time.perf_counter()
    rodadas = []
    while time.perf_counter() - inicio < a.segundos:
        t = time.perf_counter()
        segs, _ = modelo.transcribe(audio, language="pt", beam_size=5,
                                    word_timestamps=True, vad_filter=True,
                                    condition_on_previous_text=False)
        n = sum(len(s.words or []) for s in segs)
        rodadas.append(round(time.perf_counter() - t, 2))
        print(f"rodada {len(rodadas)}: {rodadas[-1]} s ({dur / rodadas[-1]:.1f}x) "
              f"{n} palavras", flush=True)
    fim = time.perf_counter()
    vram.parar()
    r = {"modelo": a.modelo, "tipo": a.tipo, "audio_s": dur,
         "rodadas": len(rodadas), "tempo_mediano_s": statistics.median(rodadas),
         "x_tempo_real_mediano": round(dur / statistics.median(rodadas), 1),
         "vram_pico_mb": (vram.pico(inicio, fim) or 0) - (base or 0),
         "tempos": rodadas}
    saida = amb.PASTA_RESULTADOS / f"carga_continua_{datetime.now():%H%M%S}.json"
    saida.write_text(json.dumps(r, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "tempos"}))


if __name__ == "__main__":
    main()
