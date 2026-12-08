# -*- coding: utf-8 -*-
"""
F0 - Analise da gravacao com a voz real do usuario (Fifine).
Somente LE o arquivo WAV; grava apenas o relatorio JSON em F0_INSTALACAO.

Uso:
  venv_reconhecimento\\Scripts\\python.exe analisar_voz_real.py
      --audio voz_usuario_XXXX.wav [--configs medium:cuda:int8_float16 ...]
"""

import argparse
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import ambiente_reconhecimento as amb

amb.configurar(permitir_download=False)

import numpy as np  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from rapidfuzz.distance import Levenshtein  # noqa: E402

from teste_inicial import MonitorVRAM  # noqa: E402

PASTA_VOZ = amb.PASTA_RESULTADOS / "voz_real"
CONFIGS = ["base:cuda:float16", "small:cuda:float16",
           "medium:cuda:int8_float16", "large-v3-turbo:cuda:float16"]

# O que precisa aparecer na transcricao (fidelidade a fala real)
VERIFICACOES = {
    "alteracao 'se jogou na rua'": ["se", "jogou", "na", "rua"],
    "alteracao 'so havia poeira'": ["só", "havia", "poeira"],
    "retomada: fragmento 'abandonada con'": ["abandonada", "con"],
    "retomada: 'alguem sussurrou'": ["alguém", "sussurrou"],
    "repeticao 'passos passos passos'": ["passos", "passos", "passos"],
    "nome 'Itapecerica'": ["itapecerica"],
    "nome 'Ubirajara'": ["ubirajara"],
    "numero 1982 (extenso ou digitos)": None,
}
ISOLADAS = ["lanterna", "neblina", "ferrugem", "silêncio", "caderno"]


def normalizar(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(
        c for c in texto if unicodedata.category(c) != "Mn"
    )
    texto = re.sub(r"[^\w\s]", " ", texto)
    return texto.split()


def contem_sequencia(lista, seq):
    n = len(seq)
    return any(lista[i:i + n] == seq for i in range(len(lista) - n + 1))


def regioes_de_som(audio, sr=16000, janela=0.01):
    """Divide o audio em fala/silencio por energia (referencia independente)."""
    n = int(sr * janela)
    quadros = audio[: len(audio) // n * n].reshape(-1, n)
    rms = np.sqrt((quadros.astype(np.float64) ** 2).mean(axis=1)) + 1e-9
    db = 20 * np.log10(rms)
    piso = np.percentile(db, 10)
    ativo = db > piso + 15
    regioes, ini = [], None
    for i, a in enumerate(ativo):
        if a and ini is None:
            ini = i
        elif not a and ini is not None:
            regioes.append((ini * janela, i * janela))
            ini = None
    if ini is not None:
        regioes.append((ini * janela, len(ativo) * janela))
    # junta trechos separados por menos de 150 ms
    unidas = []
    for r in regioes:
        if unidas and r[0] - unidas[-1][1] < 0.15:
            unidas[-1] = (unidas[-1][0], r[1])
        else:
            unidas.append(r)
    return unidas


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--audio", required=True)
    p.add_argument("--configs", nargs="*", default=CONFIGS)
    a = p.parse_args()

    referencia = normalizar(
        (PASTA_VOZ / "referencia_falada.txt").read_text(encoding="utf-8"))
    audio = amb.carregar_audio_16k(a.audio)
    dur = len(audio) / 16000
    som = regioes_de_som(audio)
    silencios = [(b0[1], b1[0]) for b0, b1 in zip(som, som[1:])
                 if b1[0] - b0[1] >= 1.0]
    print(f"Audio: {dur:.1f} s | {len(som)} trechos com som | "
          f"silencios >= 1 s: {[(round(s, 1), round(e - s, 1)) for s, e in silencios]}")

    vram = MonitorVRAM()
    vram.start()
    time.sleep(1.0)
    resultados = []
    for cfg in a.configs:
        nome, disp, tipo = cfg.split(":")
        t0 = time.perf_counter()
        base_vram = vram.base(t0)
        modelo = WhisperModel(str(amb.caminho_modelo(nome)), device=disp,
                              compute_type=tipo, local_files_only=True)
        ti = time.perf_counter()
        segs, _ = modelo.transcribe(
            audio, language="pt", beam_size=5, word_timestamps=True,
            vad_filter=True, condition_on_previous_text=False)
        palavras = [w for s in segs for w in (s.words or [])]
        tf = time.perf_counter()
        hip = normalizar(" ".join(w.word for w in palavras))
        wer = Levenshtein.distance(referencia, hip) / len(referencia)

        verif = {}
        for rotulo, seq in VERIFICACOES.items():
            if seq is None:
                verif[rotulo] = contem_sequencia(
                    hip, ["mil", "novecentos", "e", "oitenta", "e", "dois"]) \
                    or "1982" in hip
            else:
                verif[rotulo] = contem_sequencia(hip, normalizar(" ".join(seq)))

        # precisao dos horarios nas palavras isoladas (ultimos trechos de som)
        erros_ts = {}
        trechos_finais = som[-7:]
        for alvo in ISOLADAS:
            cand = [w for w in palavras if normalizar(w.word) == normalizar(alvo)]
            if not cand:
                erros_ts[alvo] = None
                continue
            w = cand[-1]
            onset = min(trechos_finais, key=lambda r: abs(r[0] - w.start))[0]
            erros_ts[alvo] = round((w.start - onset) * 1000)

        # palavras "inventadas" dentro de silencios longos
        em_silencio = [w.word.strip() for w in palavras
                       for s, e in silencios
                       if s + 0.2 < (w.start + w.end) / 2 < e - 0.2]
        validos = [abs(v) for v in erros_ts.values() if v is not None]
        r = {
            "config": cfg, "carga_s": round(ti - t0, 1),
            "transcricao_s": round(tf - ti, 1),
            "x_tempo_real": round(dur / (tf - ti), 1),
            "vram_pico_mb": (vram.pico(t0, tf) or 0) - (base_vram or 0),
            "wer_pct": round(100 * wer, 1),
            "verificacoes": verif,
            "erro_horario_ms_palavras_isoladas": erros_ts,
            "erro_horario_medio_ms": round(sum(validos) / len(validos))
            if validos else None,
            "palavras_em_silencio": em_silencio,
            "texto": " ".join(w.word.strip() for w in palavras),
        }
        resultados.append(r)
        ok = sum(1 for v in verif.values() if v)
        print(f"\n{cfg}: {r['x_tempo_real']}x tempo real | VRAM +"
              f"{r['vram_pico_mb']} MB | WER {r['wer_pct']}% | verificacoes "
              f"{ok}/{len(verif)} | horario medio {r['erro_horario_medio_ms']} ms"
              f" | palavras em silencio: {em_silencio or 'nenhuma'}")
        for k, v in verif.items():
            print(f"    {'OK ' if v else 'NAO'} {k}")
        del modelo
        time.sleep(1.5)
    vram.parar()
    saida = amb.PASTA_RESULTADOS / \
        f"voz_real_{Path(a.audio).stem}_{datetime.now():%H%M%S}.json"
    saida.write_text(json.dumps({"audio": a.audio, "duracao_s": dur,
                                 "silencios": silencios,
                                 "resultados": resultados},
                                indent=2, ensure_ascii=False),
                     encoding="utf-8")
    print("\nResultados:", saida)


if __name__ == "__main__":
    main()
