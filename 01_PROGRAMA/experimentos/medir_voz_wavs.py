# -*- coding: utf-8 -*-
"""
Fase F — medicao SOMENTE LEITURA das gravacoes existentes: ruido de fundo,
nivel da fala e quanto do tempo cada modo de deteccao (Normal / Voz suave /
Sussurro) marcaria como "voz detectada". Reproduz a mesma regra do
AudioEngine (blocos de ~250 ms nao: usa blocos de 20 ms, janelas de 100 ms
para o piso, minimo das ultimas 3 s suavizado). Nenhum arquivo e alterado.

  01_PROGRAMA\\.venv\\Scripts\\python.exe experimentos\\medir_voz_wavs.py [pasta_ou_wav ...]
"""

import json
import math
import sys
import wave
from array import array
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAMA))
from servicos_voz import AudioEngine  # noqa: E402

BLOCO_S = 0.02


def simular(caminho):
    with wave.open(str(caminho), "rb") as w:
        taxa, n = w.getframerate(), w.getnframes()
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            return None
        bruto = w.readframes(n)
    amostras = array("h")
    amostras.frombytes(bruto)
    passo = int(taxa * BLOCO_S)
    janela = taxa // 10
    resultados = {m: 0 for m in AudioEngine.MODOS_DETECCAO}
    janelas, energia, contagem, piso = [], 0.0, 0, -60.0
    rms_blocos = []
    for i in range(0, len(amostras) - passo + 1, passo):
        bloco = amostras[i:i + passo]
        soma = sum(x * x for x in bloco)
        rms = math.sqrt(soma / len(bloco))
        rms_db = 20 * math.log10(rms / 32768.0) if rms > 0 else -120.0
        rms_blocos.append(rms_db)
        energia += soma
        contagem += len(bloco)
        if contagem >= janela:
            media = energia / contagem
            jdb = 10 * math.log10(media / 32768.0 ** 2) if media > 0 else -120.0
            janelas.append(jdb)
            del janelas[:-30]
            alvo = max(-90.0, min(-30.0, min(janelas)))
            piso = alvo if len(janelas) < 5 else piso + (alvo - piso) * 0.2
            energia, contagem = 0.0, 0
        for modo, cfg in AudioEngine.MODOS_DETECCAO.items():
            if rms_db > max(piso + cfg["limiar_db"], cfg["minima_db"]):
                resultados[modo] += 1
    total = len(rms_blocos) or 1
    ordenado = sorted(rms_blocos)
    return {
        "arquivo": caminho.name,
        "duracao_s": round(len(amostras) / taxa, 1),
        "ruido_p10_dbfs": round(ordenado[int(total * 0.10)], 1),
        "fala_p90_dbfs": round(ordenado[int(total * 0.90)], 1),
        "pico_dbfs": round(ordenado[-1], 1),
        "voz_detectada_%": {m: round(100 * c / total, 1) for m, c in resultados.items()},
    }


def main():
    alvos = [Path(a) for a in sys.argv[1:]] or [PROGRAMA.parent / "04_PROJETOS"]
    wavs = []
    for alvo in alvos:
        if alvo.is_file():
            wavs.append(alvo)
        else:
            wavs += [p for p in alvo.rglob("*.wav")
                     if ".montagem" not in p.name and "_consolidado_" not in p.name]
    saida = [r for r in (simular(p) for p in sorted(wavs)) if r]
    print(json.dumps(saida, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
