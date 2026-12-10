# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Motor A: acompanhamento VISUAL do teleprompter.

Executar SOMENTE com o Python de 02_FERRAMENTAS\\venv_reconhecimento.

Reconhecimento em fluxo Vosk/Kaldi (modelo pt pequeno, CPU) RESTRITO ao
roteiro: a gramatica contem apenas sequencias de ate 4 palavras do texto do
relato. Fala fora do roteiro nao vira palavra (o destaque nao avanca com
comentarios nem no silencio). Blocos de 100 ms, ~1 ms de CPU por bloco,
sem GPU (nao disputa a placa com o reconhecedor principal).

Uso EXCLUSIVAMENTE VISUAL: estas palavras nunca entram na montagem, no
alinhador confirmado nem na continuidade.

Mesmo protocolo do acompanhador anterior (stdin: b"A" PCM int16 48 kHz mono |
b"C" JSON: roteiro{palavras} | iniciar | pausa | retomar | encerrar | sair).
Saida (stdout, JSON por linha): pronto, erro, rapido{palavras:[{w,s,e,p,est}],
  tempo_audio, inferencia_s, janela_s, t_emissao, motor, frase}
(est=true: palavra da frase EM CURSO, numero `frase`; as demais sao de frases ja fechadas)

Tempos: o texto PARCIAL do Kaldi chega ~0,3 s depois do fim da palavra, mas
os tempos por palavra do parcial so chegam ~1,5 s depois (medido 09/12/2026).
Por isso as palavras parciais levam fim ESTIMADO (instante em que apareceram,
marcado est=true); as palavras finais (fim de frase) levam tempos precisos.
A latencia real e medida depois contra o alinhamento definitivo (Motor C).
"""

import json
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from reconhecedor_tempo_real import emitir, leitor, log  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
MODELO_VOSK = RAIZ / "03_MODELOS_IA" / "vosk" / "vosk-model-small-pt-0.3"
TAXA_ENTRADA = 48000
BLOCO_S = 0.10
JANELA_S = 4.0     # palavras finais recentes enviadas junto (contexto da continuidade)
NGRAMA = 4


def gramatica(palavras, n=NGRAMA):
    frases = {" ".join(palavras[i:i + k]) for k in range(1, n + 1) for i in range(len(palavras) - k + 1)}
    return sorted(f for f in frases if f.strip()) + ["[unk]"]


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    fila = queue.Queue()
    threading.Thread(target=leitor, args=(fila,), daemon=True).start()
    try:
        from vosk import KaldiRecognizer, Model, SetLogLevel
        SetLogLevel(-1)
        if not (MODELO_VOSK / "final.mdl").is_file():
            raise FileNotFoundError(f"Modelo Vosk não encontrado em {MODELO_VOSK}")
        modelo = Model(str(MODELO_VOSK))
    except Exception as erro:
        log("acompanhador_vosk: " + traceback.format_exc())
        emitir("erro", texto=f"Acompanhamento rápido indisponível: {type(erro).__name__}: {erro}", fatal=True)
        return 1

    estado = {"frases": None}

    def novo_reconhecedor():
        if estado["frases"]:
            rec = KaldiRecognizer(modelo, TAXA_ENTRADA, json.dumps(estado["frases"], ensure_ascii=False))
        else:
            rec = KaldiRecognizer(modelo, TAXA_ENTRADA)
        rec.SetWords(True)
        return rec

    rec = novo_reconhecedor()
    bloco = int(TAXA_ENTRADA * BLOCO_S) * 2
    pendente = bytearray()
    amostras = 0            # amostras recebidas desde "iniciar" (= tempo gravado)
    base = 0.0              # inicio (s) do reconhecedor atual na linha do tempo da gravacao
    finais, vistas = [], {}  # palavras finais recentes; (indice, palavra) -> instante da 1a aparicao
    ativo, ultimo = False, None
    frase = 0              # frase (enunciado) em curso: as palavras parciais sao dela
    emitir("pronto", dispositivo="cpu", tipo="kaldi", modelo=MODELO_VOSK.name, motor="vosk")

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
                    if ativo:
                        pendente.extend(dados)
                    continue
                cmd = dados.get("cmd")
                if cmd == "sair":
                    return 0
                if cmd == "roteiro":
                    palavras = [p for p in dados.get("palavras") or [] if p]
                    estado["frases"] = gramatica(palavras) if palavras else None
                    rec = novo_reconhecedor()
                    base, vistas, ultimo = amostras / TAXA_ENTRADA, {}, None
                elif cmd == "iniciar":
                    rec = novo_reconhecedor()
                    pendente.clear()
                    amostras, base, finais, vistas, ultimo, ativo = 0, 0.0, [], {}, None, True
                    frase += 1
                elif cmd == "pausa":
                    # a gravacao nao recebe audio na pausa: a frase recomeca
                    rec = novo_reconhecedor()
                    pendente.clear()
                    base, finais, vistas, ultimo = amostras / TAXA_ENTRADA, [], {}, None
                    frase += 1
                elif cmd == "encerrar":
                    ativo = False
            while ativo and len(pendente) >= bloco:
                trecho = bytes(pendente[:bloco])
                del pendente[:bloco]
                t0 = time.perf_counter()
                fechou = rec.AcceptWaveform(trecho)
                amostras += len(trecho) // 2
                agora = amostras / TAXA_ENTRADA
                if fechou:
                    for w in json.loads(rec.Result()).get("result", []):
                        if w.get("word") and w["word"] != "[unk]":
                            finais.append({"w": w["word"], "s": round(base + w["start"], 3),
                                           "e": round(base + w["end"], 3), "p": round(float(w.get("conf", 1.0)), 3)})
                    parciais, vistas = [], {}
                    frase += 1
                else:
                    texto = json.loads(rec.PartialResult()).get("partial", "")
                    parciais = []
                    anterior = finais[-1]["e"] if finais else 0.0
                    for k, palavra in enumerate(p for p in texto.split() if p != "[unk]"):
                        fim = vistas.setdefault((k, palavra), agora)
                        fim = max(fim, anterior)
                        parciais.append({"w": palavra, "s": round(max(anterior, fim - 0.3), 3), "e": round(fim, 3),
                                         "p": 0.9, "est": True})
                        anterior = fim
                custo = time.perf_counter() - t0
                finais = [w for w in finais if w["e"] >= agora - JANELA_S]
                palavras = finais + parciais
                assinatura = " ".join(w["w"] for w in palavras)
                if palavras and assinatura != ultimo:
                    ultimo = assinatura
                    emitir("rapido", palavras=palavras, tempo_audio=round(agora, 3),
                           inferencia_s=round(custo, 4), janela_s=JANELA_S, t_emissao=round(time.time(), 3),
                           motor="vosk", frase=frase)
        except Exception as erro:
            log("acompanhador_vosk: " + traceback.format_exc())
            emitir("erro", texto=f"{type(erro).__name__}: {erro}", fatal=False)


if __name__ == "__main__":
    sys.exit(main())
