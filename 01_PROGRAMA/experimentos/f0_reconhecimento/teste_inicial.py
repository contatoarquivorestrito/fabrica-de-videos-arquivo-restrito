# -*- coding: utf-8 -*-
"""
F0 - Primeiros testes dos modelos de reconhecimento (somente leitura de
arquivos de audio; nenhuma alteracao em gravacoes ou no projeto).

Mede por modelo/configuracao: tempo de carga, tempo de transcricao,
velocidade (x tempo real), pico de VRAM (nvidia-smi), WER contra o texto
falado e fidelidade a erros (a palavra errada foi transcrita como dita?).

Uso:
  venv_reconhecimento\\Scripts\\python.exe teste_inicial.py --audio A.wav
      --referencia texto.txt [--configs base:cuda:float16 ...] [--repetir N]
"""

import argparse
import json
import re
import subprocess
import threading
import time
import unicodedata
from datetime import datetime

import ambiente_reconhecimento as amb

DLLS = amb.configurar(permitir_download=False)

import ctranslate2  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from rapidfuzz.distance import Levenshtein  # noqa: E402

CONFIGS_PADRAO = [
    "base:cuda:float16", "base:cpu:int8",
    "small:cuda:float16", "small:cuda:int8_float16", "small:cpu:int8",
    "medium:cuda:int8_float16", "medium:cuda:float16",
    "large-v3-turbo:cuda:int8_float16", "large-v3-turbo:cuda:float16",
]
ERROS_ESPERADOS = ["atravessou"]   # ditos de proposito no audio de teste


def normalizar(texto):
    texto = unicodedata.normalize("NFC", texto.lower())
    texto = re.sub(r"[^\w\s]", " ", texto)
    return texto.split()


class MonitorVRAM(threading.Thread):
    """Le a memoria usada da GPU a cada 100 ms (nvidia-smi)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.valores = []
        self.proc = subprocess.Popen(
            ["nvidia-smi", "--query-gpu=memory.used",
             "--format=csv,noheader,nounits", "-lms", "100"],
            stdout=subprocess.PIPE, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        import atexit
        atexit.register(self.parar)   # nunca deixar o nvidia-smi pendurado

    def run(self):
        for linha in self.proc.stdout:
            try:
                self.valores.append((time.perf_counter(), int(linha)))
            except ValueError:
                pass

    def pico(self, ini, fim):
        v = [m for t, m in self.valores if ini <= t <= fim]
        return max(v) if v else None

    def base(self, ate):
        v = [m for t, m in self.valores if t <= ate]
        return min(v[-10:]) if v else None

    def parar(self):
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
        except Exception:
            pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--audio", required=True)
    p.add_argument("--referencia", required=True)
    p.add_argument("--configs", nargs="*", default=CONFIGS_PADRAO)
    p.add_argument("--repetir", type=int, default=1,
                   help="repete a transcricao (para testes de carga)")
    p.add_argument("--saida", default=None)
    a = p.parse_args()

    print("DLLs NVIDIA carregadas do venv:", DLLS or "nenhuma")
    print("CTranslate2", ctranslate2.__version__, "| GPUs CUDA:",
          ctranslate2.get_cuda_device_count())
    if ctranslate2.get_cuda_device_count():
        print("Tipos suportados na GPU:",
              sorted(ctranslate2.get_supported_compute_types("cuda")))

    referencia = normalizar(open(a.referencia, encoding="utf-8").read())
    audio = amb.carregar_audio_16k(a.audio)
    duracao = len(audio) / 16000
    print(f"Audio: {duracao:.1f} s | referencia: {len(referencia)} palavras\n")

    vram = MonitorVRAM()
    vram.start()
    try:
        resultados = executar(a, vram, referencia, audio, duracao)
    finally:
        vram.parar()   # sempre encerra o nvidia-smi, mesmo com erro

    saida = a.saida or str(amb.PASTA_RESULTADOS /
                           f"teste_inicial_{datetime.now():%Y%m%d_%H%M%S}.json")
    with open(saida, "w", encoding="utf-8") as f:
        json.dump({"audio": a.audio, "duracao_s": duracao,
                   "resultados": resultados}, f, indent=2, ensure_ascii=False)
    print("\nResultados:", saida, flush=True)


def executar(a, vram, referencia, audio, duracao):
    time.sleep(1.0)
    resultados = []
    for cfg in a.configs:
        nome, disp, tipo = cfg.split(":")
        r = {"modelo": nome, "dispositivo": disp, "tipo": tipo}
        modelo = None
        try:
            t0 = time.perf_counter()
            base_vram = vram.base(t0)
            modelo = WhisperModel(str(amb.caminho_modelo(nome)), device=disp,
                                  compute_type=tipo, local_files_only=True)
            t1 = time.perf_counter()
            tempos = []
            for _ in range(a.repetir):
                ti = time.perf_counter()
                segmentos, info = modelo.transcribe(
                    audio, language="pt", beam_size=5, word_timestamps=True,
                    vad_filter=True, condition_on_previous_text=False)
                palavras = [w for s in segmentos for w in (s.words or [])]
                tempos.append(time.perf_counter() - ti)
            t2 = time.perf_counter()
            texto = " ".join(w.word.strip() for w in palavras)
            hip = normalizar(texto)
            wer = Levenshtein.distance(referencia, hip) / len(referencia)
            probs = [w.probability for w in palavras]
            r.update({
                "carga_s": round(t1 - t0, 2),
                "transcricao_s": round(min(tempos), 2),
                "x_tempo_real": round(duracao / min(tempos), 1),
                "vram_pico_mb": (vram.pico(t0, t2) - base_vram)
                if base_vram is not None and vram.pico(t0, t2) else None,
                "wer_pct": round(100 * wer, 1),
                "palavras": len(hip),
                "confianca_media": round(sum(probs) / len(probs), 3)
                if probs else None,
                "fidelidade_erros": {e: (e in hip) for e in ERROS_ESPERADOS},
                "texto": texto,
            })
        except Exception as erro:
            r["erro"] = f"{type(erro).__name__}: {erro}"
        finally:
            del modelo   # libera a GPU mesmo quando ha erro
        resultados.append(r)
        if "erro" in r:
            print(f"{cfg:34} ERRO {r['erro']}")
        else:
            print(f"{cfg:34} carga {r['carga_s']:5.1f}s | transcr "
                  f"{r['transcricao_s']:6.1f}s | {r['x_tempo_real']:5.1f}x "
                  f"| VRAM +{r['vram_pico_mb']} MB | WER {r['wer_pct']:4.1f}% "
                  f"| conf {r['confianca_media']} | 'atravessou' "
                  f"{'SIM' if r['fidelidade_erros']['atravessou'] else 'NAO'}",
                  flush=True)
        time.sleep(1.5)
    return resultados


if __name__ == "__main__":
    main()
