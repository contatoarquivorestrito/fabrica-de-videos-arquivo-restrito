# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Motor C (analise definitiva, depois da sessao).

Executar SOMENTE com o Python de 02_FERRAMENTAS\\venv_reconhecimento.

Alinha o AUDIO ORIGINAL COMPLETO ao roteiro com reconhecimento restrito por
gramatica (Vosk/Kaldi, modelo pt pequeno, CPU). A gramatica contem somente
sequencias de ate 4 palavras do proprio roteiro: o decodificador e forcado a
explicar o som com palavras do texto, na ordem local do texto, e devolve o
inicio e o fim de cada palavra com precisao de ~30 ms. Fragmentos, silabas
soltas e comentarios fora do roteiro NAO viram palavras: ficam como som sem
palavra (detectado depois pela analise acustica da montagem).

Somente leitura do WAV original. Grava um arquivo NOVO por gravacao
(<audio>.alinhamento_definitivo.json); nunca sobrescreve (nome com data).

Uso:
  python alinhador_definitivo.py --pedido pedido.json
pedido.json: {"itens": [{"wav": "...", "saida": "...json",
               "relatos": [{"indice": 0, "palavras": [...], "trechos": [[t0, t1], ...]}]}]}
Saida (stdout, JSON por linha): progresso{item, total}, concluido{saidas}, erro{texto}
"""

import argparse
import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
MODELO_VOSK = RAIZ / "03_MODELOS_IA" / "vosk" / "vosk-model-small-pt-0.3"
NOME_MODELO = MODELO_VOSK.name
NGRAMA = 4
BLOCO_S = 1.0


def emitir(evento, **dados):
    print(json.dumps({"evento": evento, **dados}, ensure_ascii=False), flush=True)


def gramatica(palavras, n=NGRAMA):
    """Todas as sequencias de 1..n palavras consecutivas do roteiro + [unk]."""
    frases = {" ".join(palavras[i:i + k]) for k in range(1, n + 1) for i in range(len(palavras) - k + 1)}
    return sorted(f for f in frases if f.strip()) + ["[unk]"]


def caminho_livre(caminho):
    caminho = Path(caminho)
    if not caminho.exists():
        return caminho
    marca = datetime.now().strftime("%Y%m%d_%H%M%S")
    return caminho.with_name(caminho.name.replace(".json", f"_{marca}.json"))


def alinhar_trecho(modelo, audio, taxa, t0, t1, frases):
    from vosk import KaldiRecognizer
    import numpy as np
    rec = KaldiRecognizer(modelo, taxa, json.dumps(frases, ensure_ascii=False))
    rec.SetWords(True)
    a, b = max(0, int(t0 * taxa)), min(len(audio), int(t1 * taxa))
    pcm = (np.clip(audio[a:b], -1.0, 1.0) * 32767).astype("<i2").tobytes()
    passo = int(taxa * BLOCO_S) * 2
    resultado = []
    for i in range(0, len(pcm), passo):
        if rec.AcceptWaveform(pcm[i:i + passo]):
            resultado += json.loads(rec.Result()).get("result", [])
    resultado += json.loads(rec.FinalResult()).get("result", [])
    base = a / taxa
    return [{"w": w["word"], "s": round(w["start"] + base, 3), "e": round(w["end"] + base, 3),
             "p": round(float(w.get("conf", 1.0)), 3)}
            for w in resultado if w.get("word") and w["word"] != "[unk]"]


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--pedido", required=True)
    args = parser.parse_args()
    try:
        import soundfile as sf
        from vosk import Model, SetLogLevel
        SetLogLevel(-1)
        if not (MODELO_VOSK / "final.mdl").is_file():
            raise FileNotFoundError(f"Modelo Vosk não encontrado em {MODELO_VOSK}")
        pedido = json.loads(Path(args.pedido).read_text(encoding="utf-8"))
        t_carga = time.perf_counter()
        modelo = Model(str(MODELO_VOSK))
        carga = time.perf_counter() - t_carga
        saidas = []
        itens = pedido.get("itens") or []
        for k, item in enumerate(itens, 1):
            inicio = time.perf_counter()
            audio, taxa = sf.read(item["wav"], dtype="float32", always_2d=False)
            if getattr(audio, "ndim", 1) > 1:
                audio = audio.mean(axis=1)
            duracao = len(audio) / taxa
            relatos = {}
            for relato in item.get("relatos") or []:
                frases = gramatica(relato["palavras"])
                palavras = []
                for t0, t1 in relato.get("trechos") or [[0.0, duracao]]:
                    palavras += alinhar_trecho(modelo, audio, taxa, float(t0), min(float(t1), duracao), frases)
                palavras.sort(key=lambda w: w["s"])
                relatos[str(relato["indice"])] = {"palavras": palavras, "trechos": relato.get("trechos")}
            destino = caminho_livre(item["saida"])
            temporario = destino.with_name(destino.name + ".parcial")
            temporario.write_text(json.dumps({
                "versao": 1, "motor": "vosk-kaldi (gramática do roteiro, n<=%d)" % NGRAMA,
                "modelo": NOME_MODELO, "wav": item["wav"], "duracao_s": round(duracao, 3),
                "gerado_em": datetime.now().isoformat(timespec="seconds"),
                "tempo_processamento_s": round(time.perf_counter() - inicio, 3),
                "carga_modelo_s": round(carga, 3), "relatos": relatos,
            }, ensure_ascii=False, indent=1), encoding="utf-8")
            temporario.replace(destino)
            saidas.append(str(destino))
            emitir("progresso", item=k, total=len(itens), arquivo=str(destino))
        emitir("concluido", saidas=saidas)
        return 0
    except Exception as erro:
        print(traceback.format_exc(), file=sys.stderr, flush=True)
        emitir("erro", texto=f"{type(erro).__name__}: {erro}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
