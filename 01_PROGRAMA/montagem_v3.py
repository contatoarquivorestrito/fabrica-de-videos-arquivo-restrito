# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Montagem V3 (Motor C): selecao POSITIVA de trechos validos.

Executada depois de "Encerrar Sessao", sobre o audio original completo:

1. Alinhamento definitivo (reconhecimento/alinhador_definitivo.py, processo
   separado): Vosk/Kaldi restrito por gramatica ao roteiro -> cada palavra do
   roteiro dita, com inicio/fim precisos (~30 ms). Silabas soltas, fragmentos
   e comentarios fora do roteiro NAO viram palavras.
2. Essas palavras passam pelo MESMO alinhador de leitura aprovado
   (ReadingAligner): tentativas, regravacoes e saltos.
3. Planejamento acustico da V2 (blocos coerentes, ultima tentativa valida,
   limites no som real, pausas pela pontuacao, respiracao preservada), com
   tolerancia curta porque os tempos sao precisos.
4. Selecao positiva: dentro de um trecho aproveitado, todo som que NAO
   pertence a uma palavra do roteiro, entre duas palavras consecutivas do
   roteiro, e retirado (hesitacao, comentario, silaba solta). Se faltar
   palavra do roteiro entre as duas, o som e mantido e sinalizado (pode ser a
   palavra que o alinhador nao reconheceu: nunca se perde texto em silencio).
5. Validacao: cortes em silencio, nenhuma palavra repetida entre trechos,
   palavras ausentes sinalizadas, emendas inseguras sinalizadas.

Nada e sintetizado, nenhuma palavra e inventada e nenhuma palavra de
tentativa antiga e enxertada. Originais somente leitura; arquivos NOVOS
<audio>.montagem_v3.wav/.json (nunca sobrescreve).
"""

import json
from datetime import datetime
from pathlib import Path

import alinhamento_leitura as al
import montagem_v2 as v2

VERSAO = "3.0"
MOTOR = "Motor C: alinhamento por gramática (Vosk/Kaldi) + alinhador de leitura + seleção positiva acústica"
TOL_LIMITE_S = 0.10        # som forte alem disso antes/depois da palavra = emenda insegura
                           # (medido: inicio preciso x inicio do som, mediana 0,00 s, p90 0,06 s)
ILHA_ALHEIA_MIN_S = 0.08   # som minimo considerado fala (fora disso: estalos)
RESPIRACAO_DB = 15.0       # ilha 15 dB abaixo da fala = respiracao (mantida)


# --------------------------------------------------------------------------
# Roteiro e alinhamento definitivo
# --------------------------------------------------------------------------

def preparar(paragrafos):
    """(unidades, ref, exibicao, pontuacao, palavras_da_gramatica)."""
    _texto, tokens, unidades = al.preparar_referencia(paragrafos)
    ref, exibicao, pontuacao = v2.referencia(paragrafos)
    return unidades, ref, exibicao, pontuacao, al.palavras_gramatica(tokens, unidades)


def trechos_do_relato(relatos_lidos, indice, duracao):
    """Intervalos [t0, t1] da gravacao em que o relato estava selecionado."""
    marcas = sorted(relatos_lidos or [{"indice": indice, "inicio": 0.0}], key=lambda m: m["inicio"])
    trechos = []
    for i, m in enumerate(marcas):
        fim = marcas[i + 1]["inicio"] if i + 1 < len(marcas) else duracao
        if m["indice"] == indice and fim > m["inicio"]:
            a = max(0.0, m["inicio"] - 0.5)
            b = min(duracao, fim + 0.5)
            if trechos and a <= trechos[-1][1]:
                trechos[-1][1] = b
            else:
                trechos.append([round(a, 3), round(b, 3)])
    return trechos


def realinhar(unidades, palavras, retomadas=()):
    """Alinhamento definitivo: palavras do Motor C no alinhador aprovado."""
    aligner = al.ReadingAligner(unidades)
    pendentes = sorted(float(t) for t in retomadas)
    for w in sorted(palavras, key=lambda x: float(x["s"])):
        while pendentes and float(w["s"]) >= pendentes[0]:
            aligner.marcar_retomada(pendentes.pop(0))
        aligner.alimentar([w])
    aligner.finalizar()
    return aligner.exportar()


def _extras_vivos(alinhamento, alinhamento_vivo):
    """Falas fora do roteiro ouvidas ao vivo (Whisper) entram como 'alheias'
    e como evidencia de troca, atribuidas a tentativa V3 do mesmo instante."""
    tomadas = [t for t in alinhamento.get("tomadas") or [] if t.get("inicio") is not None]
    extras = []
    for x in (alinhamento_vivo or {}).get("extras") or []:
        dono = None
        for t in tomadas:
            if t["inicio"] - 0.3 <= float(x["s"]) <= (t.get("fim") or t["inicio"]) + 0.5:
                dono = t["id"]
        extras.append({**x, "tomada": dono, "origem": "ao_vivo"})
    return extras


def complementar(palavras, vivas, ref):
    """Palavras do ROTEIRO ouvidas ao vivo (Whisper) onde o alinhamento
    definitivo nao colocou nenhuma palavra (pronuncia distante do modelo,
    ex.: "aloguei"). Falas fora do roteiro nunca entram; havendo palavra
    definitiva no mesmo instante, vale a definitiva."""
    vocab = set(ref)
    extra = []
    for w in vivas or []:
        s, e = float(w.get("s", 0)), float(w.get("e", 0))
        normas = al.normalizar(w.get("w", ""))
        if not normas or e <= s:
            continue
        if not all(n in vocab or any(al.similaridade(n, r) >= 0.8 for r in vocab) for n in normas):
            continue
        # a mesma palavra ja esta no alinhamento definitivo (o Whisper costuma
        # esticar o inicio sobre a pausa anterior): nao duplica
        if any(min(e + 0.3, float(x["e"])) - max(s - 0.3, float(x["s"])) > 0.0
               and any(al.similaridade(n, m) >= 0.8 for n in normas for m in al.normalizar(x.get("w", "")))
               for x in palavras):
            continue
        sobrepostas = [x for x in palavras if min(e, float(x["e"])) - max(s, float(x["s"])) > 0.0]
        if sum(min(e, float(x["e"])) - max(s, float(x["s"])) for x in sobrepostas) > 0.5 * (e - s):
            continue
        # recorta a ponta que encosta numa palavra definitiva (tempos precisos prevalecem)
        for x in sobrepostas:
            if float(x["s"]) > s:
                e = min(e, float(x["s"]))
            else:
                s = max(s, float(x["e"]))
        if e - s < 0.05:
            continue
        extra.append({"w": w["w"], "s": s, "e": e, "p": round(float(w.get("p", 0.8)) * 0.9, 3),
                      "fonte": "ao_vivo"})
    return sorted(list(palavras) + extra, key=lambda x: float(x["s"]))


def _respiracao_nas_pontas(plano, env):
    """Som colado FRACO antes da 1a palavra (ou depois da ultima) e
    respiracao, nao fala: o limite volta para o inicio/fim do som e a
    sinalizacao e retirada. Som colado FORTE continua cortado no vale."""
    manter = []
    for item in plano["revisao"]:
        seg = None
        if item.get("tipo") == "emenda_sem_pausa":
            seg = next((s for s in plano["segmentos"] if s["unidade_inicial"] == item.get("unidade")
                        and not s["limite_inicio_confiavel"] and "antes" in item.get("motivo", "")), None)
        if seg is not None:
            t = float(item["inicio"])
            ilha = next(((a, b) for a, b, _p in env.ilhas if a <= t <= b), None)
            if ilha and ilha[0] < t - 0.02:
                quadros = env.db[int(ilha[0] / v2.QUADRO_S):max(int(ilha[0] / v2.QUADRO_S) + 1,
                                                                int((t - 0.02) / v2.QUADRO_S))]
                if quadros and max(quadros) < env.fala - RESPIRACAO_DB:
                    anterior = max([b for _a, b, _p in env.ilhas if b <= ilha[0] + 1e-6] or [0.0])
                    seg.update({"som_inicio": round(ilha[0], 3), "limite_inicio_confiavel": True,
                                "silencio_antes": round(max(0.0, ilha[0] - anterior), 3)})
                    continue
        manter.append(item)
    plano["revisao"] = manter


# --------------------------------------------------------------------------
# Selecao positiva dentro dos trechos
# --------------------------------------------------------------------------

def _palavras_do_trecho(alinhamento, seg):
    itens = []
    for u, entradas in enumerate(alinhamento.get("lidas") or []):
        if seg["unidade_inicial"] <= u <= seg["unidade_final"]:
            for tomada, s, e, _p in entradas:
                if tomada == seg["tomada"]:
                    itens.append((u, float(s), float(e)))
    return sorted(itens, key=lambda x: x[1])


def _coberta(a, b, palavras):
    return any(min(b, e) - max(a, s) > 0.3 * min(b - a, max(0.03, e - s)) for _u, s, e in palavras)


def _respiracao(env, pico):
    return pico < env.fala - RESPIRACAO_DB


def selecao_positiva(segmentos, env, alinhamento, pontuacao, nome):
    """Divide os trechos retirando sons alheios entre palavras consecutivas.
    Retorna (segmentos, removidos, sinalizados)."""
    saida, removidos, sinalizados = [], [], []
    for seg in segmentos:
        palavras = [x for x in _palavras_do_trecho(alinhamento, seg)
                    if x[2] >= seg["som_inicio"] - 0.05 and x[1] <= seg["som_fim"] + 0.05]
        atual = dict(seg)
        for a, b, pico in env.ilhas:
            if b <= atual["som_inicio"] + 0.02 or a >= atual["som_fim"] - 0.02:
                continue
            if b - a < ILHA_ALHEIA_MIN_S or _respiracao(env, pico) or _coberta(a, b, palavras):
                continue
            antes = [x for x in palavras if x[2] <= a + 0.05]
            depois = [x for x in palavras if x[1] >= b - 0.05]
            if not antes or not depois:
                continue  # nas pontas o limite acustico ja exclui
            ua, ub = antes[-1][0], depois[0][0]
            if ub != ua + 1:
                sinalizados.append({"tipo": "som_sem_palavra", "inicio": round(a, 2), "fim": round(b, 2),
                                    "unidade": ua + 1, "palavra": nome(ua + 1),
                                    "motivo": f"som entre “{nome(ua)}” e “{nome(ub)}” sem palavra reconhecida "
                                              f"(mantido: pode ser palavra do roteiro)"})
                continue
            fim_antes = max([ib for _ia, ib, _p in env.ilhas if ib <= a + 1e-6 and ib > atual["som_inicio"]]
                            or [antes[-1][2]])
            ini_depois = min([ia for ia, _ib, _p in env.ilhas if ia >= b - 1e-6 and ia < atual["som_fim"]]
                             or [depois[0][1]])
            primeira = dict(atual)
            primeira.update({"unidade_final": ua, "som_fim": round(fim_antes, 3),
                             "silencio_depois": round(max(0.0, a - fim_antes), 3),
                             "limite_fim_confiavel": True,
                             "pontuacao_final": pontuacao[ua] if ua < len(pontuacao) else ""})
            saida.append(primeira)
            removidos.append({"tipo": "som_fora_do_roteiro_removido", "inicio": round(a, 2), "fim": round(b, 2),
                              "entre": [nome(ua), nome(ub)], "tomada": seg["tomada"],
                              "motivo": f"som entre “{nome(ua)}” e “{nome(ub)}” que não é palavra do roteiro"})
            atual.update({"unidade_inicial": ub, "som_inicio": round(ini_depois, 3),
                          "silencio_antes": round(max(0.0, ini_depois - b), 3), "limite_inicio_confiavel": True})
        saida.append(atual)
    return saida, removidos, sinalizados


# --------------------------------------------------------------------------
# Validacao final
# --------------------------------------------------------------------------

def validar(segmentos, env, alinhamento, nome):
    problemas = []
    for seg in segmentos:
        for chave in ("corte_inicio", "corte_fim"):
            if env.nivel(seg[chave]) > env.limiar:
                problemas.append({"tipo": "corte_com_som", "inicio": round(seg[chave], 2),
                                  "unidade": seg["unidade_inicial"], "palavra": nome(seg["unidade_inicial"]),
                                  "motivo": "ponto de corte com som (emenda insegura)"})
    ordem = sorted(segmentos, key=lambda s: (s.get("relato", 0), s["unidade_inicial"]))
    for x, y in zip(ordem, ordem[1:]):
        if x.get("relato", 0) == y.get("relato", 0) and y["unidade_inicial"] <= x["unidade_final"]:
            problemas.append({"tipo": "palavra_duplicada", "unidade": y["unidade_inicial"],
                              "palavra": nome(y["unidade_inicial"]), "inicio": round(y["som_inicio"], 2),
                              "motivo": "a mesma palavra aparece em dois trechos"})
    return problemas


# --------------------------------------------------------------------------
# Sessao e consolidacao
# --------------------------------------------------------------------------

def caminhos_sessao(wav):
    base = Path(wav).with_suffix("")
    return (base.with_name(base.name + ".montagem_v3.wav"), base.with_name(base.name + ".montagem_v3.json"),
            base.with_name(base.name + ".alinhamento_definitivo.json"))


def planejar_relato(relato, definitivo, env, wav, bloqueadas=frozenset()):
    """relato: {"indice", "paragrafos", "alinhamento_vivo"?, "palavras_vivas"?, "retomadas"?}."""
    unidades, ref, exibicao, pontuacao, _gram = preparar(relato["paragrafos"])
    palavras = ((definitivo or {}).get("relatos") or {}).get(str(relato["indice"]), {}).get("palavras") or []
    palavras = complementar(palavras, relato.get("palavras_vivas"), ref)
    alinhamento = realinhar(unidades, palavras, relato.get("retomadas") or ())
    alinhamento["extras"] = list(alinhamento.get("extras") or []) + _extras_vivos(
        alinhamento, relato.get("alinhamento_vivo"))

    def nome(u):
        return exibicao[u] if 0 <= u < len(exibicao) else str(u)

    plano = v2.planejar(alinhamento, env, ref, exibicao, pontuacao, relato.get("palavras_vivas") or palavras,
                        bloqueadas=bloqueadas, wav=wav, tol_refinado=TOL_LIMITE_S, tempos_precisos=True)
    _respiracao_nas_pontas(plano, env)
    segmentos, removidos, sinalizados = selecao_positiva(plano["segmentos"], env, alinhamento, pontuacao, nome)
    revisao = []
    for item in plano["revisao"] + sinalizados:
        if item.get("tipo") == "nao_detectada_ao_vivo":
            item["motivo"] = "ouvida no reconhecimento ao vivo, sem tempo preciso no alinhamento definitivo"
        if item.get("tipo") == "fala_fora_do_roteiro" and any(
                r["inicio"] - 0.3 <= item.get("inicio", -1) <= r["fim"] + 0.3 for r in removidos):
            continue  # ja retirada pela selecao positiva
        revisao.append(item)
    for item in revisao + removidos:
        item["relato"] = relato["indice"]
    for seg in segmentos:
        seg["relato"] = relato["indice"]
    return {"segmentos": segmentos, "revisao": revisao, "removidos": removidos, "plano": plano,
            "alinhamento": alinhamento, "nome": nome}


def montar_sessao(wav, relatos, definitivo, gravar=True, bloqueadas=None):
    taxa, bruto = v2.ler_wav(wav)
    env = v2.Envelope(bruto, taxa)
    segmentos, revisao, removidos, blocos, donos, alinhamentos, nomes = [], [], [], {}, {}, {}, {}
    for relato in relatos:
        r = planejar_relato(relato, definitivo, env, wav,
                            (bloqueadas or {}).get(relato["indice"], frozenset()))
        segmentos += r["segmentos"]
        revisao += r["revisao"]
        removidos += r["removidos"]
        blocos[relato["indice"]] = [{k: v for k, v in b.items() if k != "leituras"} for b in r["plano"]["blocos"]]
        donos[relato["indice"]] = r["plano"]["dono"]
        alinhamentos[relato["indice"]] = r["alinhamento"]
        nomes[relato["indice"]] = r["nome"]
    segmentos.sort(key=lambda s: s["som_inicio"])
    v2.definir_cortes(segmentos)
    for indice, nome in nomes.items():
        revisao += [dict(p, relato=indice) for p in validar([s for s in segmentos if s["relato"] == indice],
                                                             env, alinhamentos[indice], nome)]
    resultado = {
        "versao": VERSAO, "motor": MOTOR, "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "arquivo_original": str(wav), "modelo_alinhamento": (definitivo or {}).get("modelo"),
        "limiar_silencio_dbfs": round(env.limiar, 1), "piso_ruido_dbfs": round(env.piso, 1),
        "nivel_fala_dbfs": round(env.fala, 1), "segmentos": segmentos, "revisao": revisao,
        "removidos": removidos, "blocos": blocos,
        "dono": {str(k): {str(u): b for u, b in v.items()} for k, v in donos.items()},
        "alinhamento_definitivo": {str(k): v for k, v in alinhamentos.items()},
    }
    for seg in segmentos:
        seg["corte_inicio_amostra"] = int(seg["corte_inicio"] * taxa)
        seg["corte_fim_amostra"] = int(seg["corte_fim"] * taxa)
    if gravar and segmentos:
        destino_wav, destino_json, _alinh = caminhos_sessao(wav)
        destino_wav = v2.caminho_livre(destino_wav)
        resultado["montagem"] = str(destino_wav)
        resultado["duracao_s"] = round(v2.renderizar(segmentos, destino_wav, {str(wav): (taxa, bruto)}), 2)
        destino_json = v2.caminho_livre(destino_json)
        destino_json.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
        resultado["json"] = str(destino_json)
    resultado["_env"] = env
    return resultado


def consolidar(sessoes, indice_relato, caminho_saida=None):
    """sessoes (ordem cronologica) do MESMO relato:
    [{"wav", "paragrafos", "definitivo", "alinhamento_vivo"?, "palavras_vivas"?, "retomadas"?}].
    A sessao mais recente fica com as unidades que leu."""
    bloqueadas = set()
    partes = []
    for sessao in reversed(sessoes):
        relato = {"indice": indice_relato, "paragrafos": sessao["paragrafos"],
                  "alinhamento_vivo": sessao.get("alinhamento_vivo"), "palavras_vivas": sessao.get("palavras_vivas"),
                  "retomadas": sessao.get("retomadas") or ()}
        r = montar_sessao(sessao["wav"], [relato], sessao["definitivo"], gravar=False,
                          bloqueadas={indice_relato: frozenset(bloqueadas)})
        r.pop("_env", None)
        partes.append(r)
        bloqueadas |= {int(u) for u in r["dono"].get(str(indice_relato), {})}
    segmentos = sorted((s for r in partes for s in r["segmentos"]), key=lambda s: s["unidade_inicial"])
    for s in segmentos:
        s.pop("pausa_emenda", None)
    v2.definir_cortes(segmentos)
    resultado = {"versao": VERSAO, "motor": MOTOR, "segmentos": segmentos,
                 "revisao": [i for r in partes for i in r["revisao"]],
                 "removidos": [i for r in partes for i in r["removidos"]],
                 "sessoes": [str(s["wav"]) for s in sessoes]}
    if caminho_saida:
        caminho_saida = v2.caminho_livre(caminho_saida)
        resultado["arquivo"] = str(caminho_saida)
        resultado["duracao_s"] = round(v2.renderizar(segmentos, caminho_saida), 2)
        caminho_saida.with_suffix(".json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
    return resultado
