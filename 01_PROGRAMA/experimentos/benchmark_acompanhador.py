# -*- coding: utf-8 -*-
"""
Benchmark do motor de acompanhamento rapido (Fase B3.0) - somente leitura.

Executar com 02_FERRAMENTAS\\venv_reconhecimento\\Scripts\\python.exe
  benchmark_acompanhador.py --modelo base --threads 4

Simula o fluxo em tempo real sobre o WAV aprovado: a cada PASSO segundos
transcreve a janela dos ultimos JANELA segundos (CPU int8, beam 1, sem VAD)
e avanca a posicao visual com alinhamento_leitura.acompanhar_continuidade.
Mede o tempo de inferencia e o atraso por palavra destacada
(instante em que fica disponivel - fim da palavra no audio), sem o buffer Qt.
"""

import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ = PROGRAMA.parent
sys.path.insert(0, str(PROGRAMA))
sys.path.insert(0, str(PROGRAMA / "experimentos" / "f0_reconhecimento"))

import alinhamento_leitura as al  # noqa: E402

SESSAO = RAIZ / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes" / "audio_20261207_213424"
PROJETOS = Path(os.environ["LOCALAPPDATA"]) / "ArquivoRestrito" / "Arquivo Restrito" / "projetos.json"


def roteiro():
    sessao = json.loads(SESSAO.with_suffix(".sessao.json").read_text(encoding="utf-8"))
    projetos = json.loads(PROJETOS.read_text(encoding="utf-8"))
    lista = projetos if isinstance(projetos, list) else projetos.get("projects", projetos.get("projetos", []))
    projeto = next(p for p in lista if p.get("id") == sessao["projeto_id"])
    secao = projeto["sections"][sessao["relatos_lidos"][0]["indice"]]
    campos = [secao.get(k, "") for k in ("summary", "terror", "ending")]
    texto = "\n\n".join(c.strip() for c in campos if c and c.strip()) or secao.get("text", "")
    paragrafos = [p.strip() for p in re.split(r"\n\s*\n", texto) if p.strip()]
    _t, _k, unidades = al.preparar_referencia(paragrafos)
    return [u["n"] for u in unidades]


def pct(valores, q):
    if not valores:
        return None
    v = sorted(valores)
    return round(v[min(len(v) - 1, int(round(q * (len(v) - 1))))], 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", default="base")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--passo", type=float, default=0.3)
    ap.add_argument("--janela", type=float, default=3.0)
    ap.add_argument("--dispositivo", default="cpu")
    args = ap.parse_args()

    import ambiente_reconhecimento as amb
    amb.configurar(permitir_download=False)
    from faster_whisper import WhisperModel

    ref = roteiro()
    audio = amb.carregar_audio_16k(str(SESSAO.with_suffix(".wav")))
    duracao = len(audio) / 16000
    t0 = time.perf_counter()
    modelo = WhisperModel(str(amb.caminho_modelo(args.modelo)), device=args.dispositivo, compute_type=("float16" if args.dispositivo == "cuda" else "int8"),
                          cpu_threads=args.threads, local_files_only=True)
    carga = time.perf_counter() - t0
    parametros = dict(language="pt", beam_size=1, word_timestamps=True, vad_filter=False,
                      condition_on_previous_text=False, without_timestamps=False,
                      temperature=0.0, max_new_tokens=40)
    list(modelo.transcribe(audio[:16000], **parametros)[0])  # aquecimento

    t, cursor = args.passo, 0
    inferencias, atrasos, avancos = [], [], []
    while t <= duracao + 1e-6:
        ini = max(0.0, t - args.janela)
        janela = audio[int(ini * 16000):int(t * 16000)]
        a = time.perf_counter()
        segs, _ = modelo.transcribe(janela, **parametros)
        palavras = [{"w": w.word.strip(), "s": w.start + ini, "e": w.end + ini, "p": w.probability}
                    for s in segs for w in (s.words or []) if w.word.strip()]
        inf = time.perf_counter() - a
        inferencias.append(inf)
        disponivel = t + inf
        novo, tempos = al.acompanhar_continuidade(ref, cursor, palavras)
        if novo > cursor:
            for u in range(cursor, novo):
                if u in tempos:
                    atrasos.append(disponivel - tempos[u])
            avancos.append((round(disponivel, 2), cursor, novo))
            cursor = novo
        t = max(t + args.passo, disponivel)  # tempo real: nao processa o futuro

    resultado = {
        "modelo": args.modelo, "threads": args.threads, "passo_s": args.passo, "janela_s": args.janela,
        "carga_s": round(carga, 2), "duracao_audio_s": round(duracao, 2), "unidades_roteiro": len(ref),
        "posicao_final": cursor,
        "inferencia_s": {"mediana": pct(inferencias, 0.5), "p90": pct(inferencias, 0.9),
                         "max": round(max(inferencias), 3), "n": len(inferencias)},
        "atraso_por_palavra_s_sem_buffer": {"mediana": pct(atrasos, 0.5), "p90": pct(atrasos, 0.9),
                                            "p95": pct(atrasos, 0.95),
                                            "max": round(max(atrasos), 3) if atrasos else None,
                                            "n": len(atrasos)},
        "avancos": avancos,
    }
    print(json.dumps(resultado, ensure_ascii=False))


if __name__ == "__main__":
    main()
