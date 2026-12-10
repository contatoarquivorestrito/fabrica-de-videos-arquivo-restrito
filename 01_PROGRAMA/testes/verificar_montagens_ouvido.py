# -*- coding: utf-8 -*-
"""
Verificacao INDEPENDENTE das montagens: transcreve cada audio montado (V1, V2,
V3) com o Large-v3-Turbo (o mesmo modelo local do reconhecedor principal) e
compara o texto ouvido com o trecho do roteiro que a montagem deveria conter.
Somente leitura dos audios.

  02_FERRAMENTAS\\venv_reconhecimento\\Scripts\\python.exe testes\\verificar_montagens_ouvido.py
"""

import json
import re
import sys
import unicodedata
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ = PROGRAMA.parent
PASTA = RAIZ / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes"
RESULTADOS = Path(__file__).resolve().parent / "resultados"
SESSOES = ["audio_20261207_213424", "audio_20261207_221522", "audio_20261207_234110",
           "audio_20261207_234311", "audio_20261209_182011", "audio_20261209_203314"]


def norm(t):
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", t)


def distancia(a, b):
    """Levenshtein por palavra + operacoes (para listar o que sobrou/faltou)."""
    n, m = len(a), len(b)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    i, j, extras, faltas, trocas = n, m, [], [], []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            if a[i - 1] != b[j - 1]:
                trocas.append(f"{b[j - 1]}->{a[i - 1]}")
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            extras.append(a[i - 1])
            i -= 1
        else:
            faltas.append(b[j - 1])
            j -= 1
    return d[n][m], extras[::-1], faltas[::-1], trocas[::-1]


def ler_16k(arquivo):
    """Le o WAV (somente leitura) e converte para mono 16 kHz float32, sem PyAV."""
    import numpy as np
    import soundfile as sf
    dados, taxa = sf.read(str(arquivo), dtype="float32", always_2d=True)
    mono = dados.mean(axis=1)
    if taxa == 48000:
        n = len(mono) // 3 * 3
        return mono[:n].reshape(-1, 3).mean(axis=1).astype(np.float32)
    if taxa != 16000:
        t = np.arange(0, len(mono) / taxa, 1 / 16000)
        return np.interp(t, np.arange(len(mono)) / taxa, mono).astype(np.float32)
    return mono


def main():
    sys.path.insert(0, str(PROGRAMA / "experimentos" / "f0_reconhecimento"))
    import ambiente_reconhecimento as amb
    amb.configurar(permitir_download=False)
    from faster_whisper import WhisperModel
    modelo = WhisperModel(str(amb.caminho_modelo("large-v3-turbo")), device="cuda", compute_type="float16",
                          local_files_only=True)
    roteiros = {}
    for f in RESULTADOS.glob("roteiro_audio_*.json"):
        roteiros[f.stem.replace("roteiro_", "")] = json.loads(f.read_text(encoding="utf-8"))["paragrafos"]
    texto_roteiro = norm(" ".join(next(iter(roteiros.values()))))
    linhas = []
    for nome in SESSOES:
        sessao = json.loads((PASTA / f"{nome}.sessao.json").read_text(encoding="utf-8"))
        v3 = json.loads((PASTA / f"{nome}.montagem_v3.json").read_text(encoding="utf-8"))
        u0 = min(s["unidade_inicial"] for s in v3["segmentos"])
        u1 = max(s["unidade_final"] for s in v3["segmentos"])
        esperado = texto_roteiro[u0:u1 + 1]
        for versao, arquivo in (("V1", PASTA / f"{nome}.montagem.wav"), ("V2", PASTA / f"{nome}.montagem_v2.wav"),
                                ("V3", PASTA / f"{nome}.montagem_v3.wav")):
            if not arquivo.is_file():
                continue
            segs, _ = modelo.transcribe(ler_16k(arquivo), language="pt", beam_size=5, vad_filter=False,
                                        condition_on_previous_text=False, word_timestamps=False)
            ouvido = norm(" ".join(s.text for s in segs))
            dist, extras, faltas, trocas = distancia(ouvido, esperado)
            linhas.append({"sessao": nome, "versao": versao, "palavras_esperadas": len(esperado),
                           "palavras_ouvidas": len(ouvido), "erros": dist,
                           "taxa_erro": round(dist / max(1, len(esperado)), 3),
                           "sobrando": extras, "faltando": faltas, "trocadas": trocas})
            print(f"{nome[-6:]} {versao}: erros {dist}/{len(esperado)} | sobrando {extras} | faltando {faltas} "
                  f"| trocadas {trocas}", flush=True)
    (RESULTADOS / "verificacao_ouvido_v1_v2_v3.json").write_text(json.dumps(linhas, ensure_ascii=False, indent=1),
                                                                encoding="utf-8")


if __name__ == "__main__":
    main()
