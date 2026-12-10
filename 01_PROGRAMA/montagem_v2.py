# -*- coding: utf-8 -*-
"""
Montagem inteligente V2 (nao destrutiva, separada da montagem V1 aprovada).

Diferencas em relacao a V1 (alinhamento_leitura.compor_montagem, intocada):
  * A escolha e feita por TRECHO COERENTE (bloco de uma tentativa), nunca
    palavra por palavra: dentro do trecho de uma tentativa nova nenhuma
    palavra de tentativa antiga e inserida.
  * Fragmentos isolados (ex.: "para..." de uma frase errada confundido com
    uma retomada) nao viram tomada.
  * Os cortes sao feitos em SILENCIO medido no proprio audio (envelope de
    10 ms), nao em margens fixas sobre os tempos do reconhecedor (que erram
    0,1-1 s). Sem silencio confiavel -> o trecho e sinalizado para revisao.
  * Nao ha cortes dentro de uma mesma tomada continua.
  * Pausas nas emendas seguem a pontuacao (fim de frase / virgula / palavra)
    dentro do silencio disponivel; respiracoes antes da fala sao mantidas.
  * Palavras do roteiro ausentes numa tentativa sao classificadas com a
    segunda passagem: "falada, nao detectada ao vivo" x "possivel omissao" x
    "troca" (o narrador disse outra palavra). Nada e inventado ou sintetizado.

Somente leitura dos WAV originais; gera arquivos NOVOS (*.montagem_v2.*).
"""

import json
import math
import warnings
import wave
from array import array
from datetime import datetime
from pathlib import Path

import alinhamento_leitura as al

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    try:
        import audioop  # Python 3.12: C, rapido (removido no 3.13)
    except ImportError:  # pragma: no cover
        audioop = None

VERSAO = "2.0"
QUADRO_S = 0.01             # envelope de energia
SILENCIO_MIN_S = 0.09       # pausa minima aceita como limite entre palavras
UNIR_ILHAS_S = 0.15         # pausas internas menores pertencem a mesma palavra
TOLERANCIA_S = 0.45         # erro maximo aceito entre tempo do reconhecedor e o som
LACUNA_MAX_UNIDADES = 4     # palavras seguidas nao reconhecidas dentro de um bloco
LACUNA_MAX_S = 3.0
PAUSA_FRASE_S = 0.65        # pausa alvo nas emendas
PAUSA_VIRGULA_S = 0.40
PAUSA_PALAVRA_S = 0.22
RESPIRO_INICIO_S = 0.30
RESPIRO_FIM_S = 0.45
GUARDA_S = 0.02
CROSSFADE_S = 0.012


# --------------------------------------------------------------------------
# Audio
# --------------------------------------------------------------------------

def ler_wav(caminho):
    with wave.open(str(caminho), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("A montagem requer WAV mono PCM 16 bits.")
        return w.getframerate(), w.readframes(w.getnframes())


class Envelope:
    """Nivel (dBFS) em quadros de 10 ms, limiar de silencio adaptado ao
    microfone (piso de ruido e nivel da fala medidos na propria gravacao)."""

    def __init__(self, bruto, taxa):
        self.taxa = taxa
        n = max(1, int(taxa * QUADRO_S)) * 2
        db = []
        for i in range(0, len(bruto) - n + 1, n):
            trecho = bruto[i:i + n]
            if audioop is not None:
                rms = audioop.rms(trecho, 2)
            else:  # pragma: no cover
                a = array("h")
                a.frombytes(trecho)
                rms = math.sqrt(sum(x * x for x in a) / len(a))
            db.append(20 * math.log10(rms / 32768.0) if rms > 0 else -120.0)
        self.db = db
        ordenado = sorted(db) or [-120.0]
        self.piso = ordenado[int(len(ordenado) * 0.05)]
        self.fala = ordenado[int(len(ordenado) * 0.90)]
        # pausa = 40 dB abaixo da fala (o Fifine zera o silencio: piso -120 dBFS;
        # entre palavras o nivel cai a -60/-70, que ja e pausa audivel)
        self.limiar = max(self.piso + 10.0, self.fala - 40.0)
        self.silencio = [d < self.limiar for d in db]
        self.ilhas = self._ilhas()

    @property
    def duracao(self):
        return len(self.db) * QUADRO_S

    def _ilhas(self):
        """Trechos com som (fala/respiracao), separados por silencio >= minimo."""
        ilhas, inicio, ultimo_som = [], None, None
        minimo = int(round(SILENCIO_MIN_S / QUADRO_S))
        for i, silencio in enumerate(self.silencio):
            if not silencio:
                if inicio is None:
                    inicio = i
                elif i - ultimo_som - 1 >= minimo:
                    ilhas.append([inicio, ultimo_som + 1])
                    inicio = i
                ultimo_som = i
        if inicio is not None:
            ilhas.append([inicio, ultimo_som + 1])
        return [(a * QUADRO_S, b * QUADRO_S, max(self.db[a:b])) for a, b in ilhas]

    def nivel(self, t, largura=0.015):
        a = max(0, int((t - largura) / QUADRO_S))
        b = min(len(self.db), int((t + largura) / QUADRO_S) + 1)
        return max(self.db[a:b]) if b > a else -120.0

    def vale(self, t0, t1):
        """Instante de menor energia (media de 3 quadros) em [t0, t1]."""
        a, b = max(1, int(t0 / QUADRO_S)), min(len(self.db) - 1, int(t1 / QUADRO_S))
        if b <= a:
            return t0
        melhor = min(range(a, b), key=lambda i: sum(self.db[i - 1:i + 2]))
        return melhor * QUADRO_S


# --------------------------------------------------------------------------
# Tentativas -> blocos coerentes
# --------------------------------------------------------------------------

def _qualidade(leituras, extensao):
    if not leituras:
        return 0.0, 0.0
    prob = sum(p for _u, _s, _e, p in leituras) / len(leituras)
    return prob, len(leituras) / max(1, extensao)


def _ponta_isolada(a, b, ref=None, segunda=None):
    """a e b: leituras vizinhas (u, s, e, p) de uma tomada. A ponta e isolada
    (palavra solta de outra frase) se ha salto de mais de 1 palavra, ou salto
    de 1 palavra com pausa longa e sem a palavra intermediaria no audio."""
    salto = abs(b[0] - a[0])
    if salto == 1:
        return False
    if salto > 2:
        return True
    primeiro, segundo = (a, b) if a[1] <= b[1] else (b, a)
    if segundo[1] - primeiro[2] <= 0.6:
        return False  # fala continua: a palavra do meio so nao foi reconhecida
    meio = min(a[0], b[0]) + 1
    if ref and meio < len(ref) and _palavra_presente(segunda, ref[meio], primeiro[2] - 0.2, segundo[1] + 0.2):
        return False
    return True


def blocos_coerentes(alinhamento, ref=None, segunda=None):
    """Divide cada tomada do alinhador em blocos de leitura sequencial.
    Remove pontas isoladas (palavra solta antes de um salto), que nao sao
    retomadas reais. Retorna (blocos em ordem cronologica, descartes)."""
    por_tomada = {}
    for u, entradas in enumerate(alinhamento.get("lidas") or []):
        for tomada, s, e, p in entradas:
            por_tomada.setdefault(tomada, []).append((u, float(s), float(e), float(p)))
    blocos, descartes = [], []
    for tomada, leituras in sorted(por_tomada.items()):
        leituras.sort(key=lambda x: x[1])
        grupos, atual = [], [leituras[0]]
        for item in leituras[1:]:
            ant = atual[-1]
            salto = item[0] - ant[0]
            if salto <= 0 or salto > LACUNA_MAX_UNIDADES + 1 or item[1] - ant[2] > LACUNA_MAX_S:
                grupos.append(atual)
                atual = [item]
            else:
                atual.append(item)
        grupos.append(atual)
        for grupo in grupos:
            # pontas isoladas: exige 2 palavras consecutivas no inicio e no fim
            while len(grupo) >= 2 and _ponta_isolada(grupo[0], grupo[1], ref, segunda):
                descartes.append({"tomada": tomada, "unidade": grupo[0][0], "inicio": grupo[0][1],
                                  "fim": grupo[0][2], "motivo": "palavra isolada antes de um salto"})
                grupo = grupo[1:]
            while len(grupo) >= 2 and _ponta_isolada(grupo[-2], grupo[-1], ref, segunda):
                descartes.append({"tomada": tomada, "unidade": grupo[-1][0], "inicio": grupo[-1][1],
                                  "fim": grupo[-1][2], "motivo": "palavra isolada depois de um salto"})
                grupo = grupo[:-1]
            if len(grupo) < 2:
                for u, s, e, _p in grupo:
                    descartes.append({"tomada": tomada, "unidade": u, "inicio": s, "fim": e,
                                      "motivo": "fragmento de uma palavra só"})
                continue
            ui, uf = grupo[0][0], grupo[-1][0]
            prob, cobertura = _qualidade(grupo, uf - ui + 1)
            blocos.append({
                "id": len(blocos) + 1, "tomada": tomada, "ui": ui, "uf": uf,
                "leituras": {u: (s, e, p) for u, s, e, p in grupo},
                "inicio": grupo[0][1], "fim": grupo[-1][2],
                "prob_media": round(prob, 3), "cobertura": round(cobertura, 3),
                "confiavel": prob >= 0.45 and cobertura >= 0.6,
            })
    blocos.sort(key=lambda b: (b["inicio"], b["tomada"]))
    for i, b in enumerate(blocos, 1):
        b["id"] = i
    return blocos, descartes


# --------------------------------------------------------------------------
# Limites acusticos
# --------------------------------------------------------------------------

def _ilha_da_palavra(env, s, e, modo):
    """Ilha de som da palavra [s, e]. O Whisper costuma incluir a pausa
    ANTERIOR no inicio da palavra (inicio cedo) e as vezes a posterior no fim:
    para o inicio vale a ULTIMA ilha que cruza a palavra; para o fim, a PRIMEIRA."""
    cruzam = [i for i, (a, b, _p) in enumerate(env.ilhas) if a < e - 0.03 and b > s + 0.03]
    if cruzam:
        return cruzam[-1] if modo == "inicio" else cruzam[0]
    if not env.ilhas:
        return None
    return min(range(len(env.ilhas)),
               key=lambda i: min(abs(env.ilhas[i][0] - s), abs(env.ilhas[i][1] - e)))


def inicio_acustico(env, s, e, tol=TOLERANCIA_S, alheias=()):
    """(inicio_do_som, silencio_antes_s, confiavel, motivo) da 1a palavra de um trecho."""
    i = _ilha_da_palavra(env, s, e, "inicio")
    if i is None:
        return s, 0.0, False, "sem som medido"
    a = env.ilhas[i][0]
    # pausas curtas internas (oclusivas) pertencem a mesma palavra
    while i > 0 and a - env.ilhas[i - 1][1] <= UNIR_ILHAS_S and env.ilhas[i - 1][1] >= s + 0.05:
        i -= 1
        a = env.ilhas[i][0]
    # som continuo que contem o FIM de uma palavra que nao e deste trecho
    colada = any(a < we - 0.05 and we <= s + 0.05 for _ws, we in alheias)
    if a < s - tol or colada:
        corte = env.vale(max(0.0, s - min(0.25, tol)), s + 0.05)
        return corte, 0.0, False, "fala colada antes da retomada (sem pausa)"
    anterior_fim = env.ilhas[i - 1][1] if i > 0 else 0.0
    # respiracao fraca logo antes da fala faz parte da frase
    if i > 0:
        pa, pb, pico = env.ilhas[i - 1]
        if a - pb <= 0.40 and pb - pa <= 0.8 and pico < env.fala - 15.0:
            a = pa
            anterior_fim = env.ilhas[i - 2][1] if i > 1 else 0.0
    return a, max(0.0, a - anterior_fim), True, ""


def fim_acustico(env, s, e, tol=TOLERANCIA_S, alheias=()):
    """(fim_do_som, silencio_depois_s, confiavel, motivo) da ultima palavra."""
    i = _ilha_da_palavra(env, s, e, "fim")
    if i is None:
        return e, 0.0, False, "sem som medido"
    b = env.ilhas[i][1]
    while (i + 1 < len(env.ilhas) and env.ilhas[i + 1][0] - b <= UNIR_ILHAS_S
           and env.ilhas[i + 1][0] <= e - 0.05):
        i += 1
        b = env.ilhas[i][1]
    colada = any(ws >= e - 0.05 and b >= we - 0.08 for ws, we in alheias)
    if b > e + tol or colada:
        corte = env.vale(e - 0.05, e + min(0.25, tol))
        return corte, 0.0, False, "fala colada depois do trecho (sem pausa)"
    proximo = env.ilhas[i + 1][0] if i + 1 < len(env.ilhas) else env.duracao
    return b, max(0.0, proximo - b), True, ""


def pausa_alvo(pontuacao):
    if pontuacao in (".", "!", "?", "…", ":"):
        return PAUSA_FRASE_S
    if pontuacao in (",", ";"):
        return PAUSA_VIRGULA_S
    return PAUSA_PALAVRA_S


# --------------------------------------------------------------------------
# Referencia do roteiro
# --------------------------------------------------------------------------

def referencia(paragrafos):
    """(palavras normalizadas, texto exibido, pontuacao final) por unidade."""
    _texto, tokens, unidades = al.preparar_referencia(paragrafos)
    ref, exibicao, pontuacao = [], [], []
    for i, u in enumerate(unidades):
        token = tokens[u["token"]]["texto"]
        ultimo_da_palavra = i + 1 >= len(unidades) or unidades[i + 1]["token"] != u["token"]
        ref.append(u["n"])
        exibicao.append(token)
        final = token.rstrip()[-1:] if ultimo_da_palavra else ""
        pontuacao.append(final if final in ".,;:!?…" else "")
    return ref, exibicao, pontuacao


def _palavra_presente(segunda, alvo, t0, t1):
    for w in segunda or []:
        meio = (float(w["s"]) + float(w["e"])) / 2
        if t0 <= meio <= t1:
            for n in al.normalizar(w.get("w", "")):
                if al.similaridade(n, alvo) >= 0.7:
                    return w
    return None


# --------------------------------------------------------------------------
# Planejamento
# --------------------------------------------------------------------------

def _casa(n, alvo):
    return al.similaridade(n, alvo) >= 0.7


def _achar_inicio(hip, ref, ra, s_vivo):
    """Inicio refinado da 1a palavra de um trecho: ultima ocorrencia de
    ref[ra] seguida de ref[ra+1] (ou ra+2) na janela, ate s_vivo + 0.8."""
    candidatos = []
    for i, h in enumerate(hip):
        if not _casa(h["n"], ref[ra]):
            continue
        seguintes = [x["n"] for x in hip[i + 1:i + 3]]
        prox = [ref[k] for k in (ra + 1, ra + 2) if k < len(ref)]
        if not prox or any(_casa(n, alvo) for n in seguintes[:1] for alvo in prox) or \
                (len(seguintes) > 1 and prox and _casa(seguintes[1], prox[-1])):
            candidatos.append(h)
    validos = [h for h in candidatos if h["s"] <= s_vivo + 0.8]
    if validos:
        return validos[-1]
    proximos = [h for h in candidatos if abs(h["s"] - s_vivo) <= 1.0]
    return min(proximos, key=lambda h: abs(h["s"] - s_vivo)) if proximos else None


def _achar_fim(hip, ref, rz, e_vivo):
    """Fim refinado da ultima palavra: primeira ocorrencia de ref[rz]
    precedida de ref[rz-1] (ou rz-2), a partir de e_vivo - 0.8."""
    candidatos = []
    for j, h in enumerate(hip):
        if not _casa(h["n"], ref[rz]):
            continue
        anteriores = [x["n"] for x in hip[max(0, j - 2):j]]
        ant = [ref[k] for k in (rz - 1, rz - 2) if k >= 0]
        if not ant or any(_casa(n, alvo) for n in anteriores for alvo in ant):
            candidatos.append(h)
    validos = [h for h in candidatos if h["e"] >= e_vivo - 0.8]
    if validos:
        return validos[0]
    proximos = [h for h in candidatos if abs(h["e"] - e_vivo) <= 1.0]
    return min(proximos, key=lambda h: abs(h["e"] - e_vivo)) if proximos else None


def planejar(alinhamento, env, ref=None, exibicao=None, pontuacao=None, segunda=None,
             bloqueadas=frozenset(), wav=None, refinador=None, tol_refinado=0.25,
             tempos_precisos=False):
    """Plano da montagem V2 de uma sessao. `bloqueadas`: unidades que
    pertencem a sessoes mais recentes (continuidade). `refinador(janelas)`:
    transcricao de janelas curtas [(t0, t1)] -> [[palavras]] (opcional)."""
    blocos, descartes = blocos_coerentes(alinhamento, ref, segunda)
    revisao = []
    dono = {}
    for b in blocos:
        if not b["confiavel"]:
            revisao.append({"tipo": "tentativa_duvidosa", "inicio": round(b["inicio"], 2),
                            "unidade": b["ui"], "unidade_final": b["uf"],
                            "motivo": f"confiança baixa (prob. {b['prob_media']:.2f}, cobertura {b['cobertura']:.0%})"})
            continue
        for u in range(b["ui"], b["uf"] + 1):
            if u not in bloqueadas:
                dono[u] = b
    # grupos de unidades consecutivas do mesmo bloco
    grupos = []
    for u in sorted(dono):
        b = dono[u]
        if grupos and grupos[-1]["bloco"] is b and u == grupos[-1]["unidades"][-1] + 1:
            grupos[-1]["unidades"].append(u)
        else:
            grupos.append({"bloco": b, "unidades": [u]})

    def nome(u):
        if exibicao and u < len(exibicao):
            return exibicao[u]
        return ref[u] if ref and u < len(ref) else str(u)

    for g in grupos:
        b = g["bloco"]
        g["lidas"] = [u for u in g["unidades"] if u in b["leituras"]]
        if g["lidas"]:
            g["ra"], g["rz"] = g["lidas"][0], g["lidas"][-1]
            g["s_a"], g["e_a"] = b["leituras"][g["ra"]][:2]
            g["s_z"], g["e_z"] = b["leituras"][g["rz"]][:2]
            # tempos ja precisos (alinhamento definitivo V3): sem refino por janelas
            g["refinado"] = [True, True] if tempos_precisos else [False, False]
    # refino dos tempos nas emendas (janelas curtas, mesmo modelo principal)
    validos = [g for g in grupos if g["lidas"]]
    if refinador and ref and validos:
        janelas = []
        for g in validos:
            janelas.append((round(max(0.0, g["s_a"] - 1.6), 3), round(g["e_a"] + 1.4, 3)))
            janelas.append((round(max(0.0, g["s_z"] - 1.4), 3), round(g["e_z"] + 1.6, 3)))
        try:
            respostas = refinador(janelas)
        except Exception as erro:  # sem refino: segue com os tempos ao vivo
            respostas = None
            revisao.append({"tipo": "aviso", "gravidade": "info", "motivo": f"refino indisponível: {erro}"})
        if respostas:
            for k, g in enumerate(validos):
                h = _achar_inicio(al.expandir_hipotese(respostas[2 * k]), ref, g["ra"], g["s_a"])
                if h:
                    g["s_a"], g["e_a"], g["refinado"][0] = h["s"], h["e"], True
                h = _achar_fim(al.expandir_hipotese(respostas[2 * k + 1]), ref, g["rz"], g["e_z"])
                if h:
                    g["s_z"], g["e_z"], g["refinado"][1] = h["s"], h["e"], True

    extras = alinhamento.get("extras") or []
    segmentos = []
    for g in grupos:
        b, unidades, lidas = g["bloco"], g["unidades"], g["lidas"]
        if not lidas:
            revisao.append({"tipo": "trecho_nao_lido", "unidade": unidades[0], "unidade_final": unidades[-1],
                            "palavra": nome(unidades[0]), "motivo": "trecho sem leitura na tentativa mais recente"})
            continue
        ra, rz, s_a, e_a, s_z, e_z = g["ra"], g["rz"], g["s_a"], g["e_a"], g["s_z"], g["e_z"]
        # palavras do roteiro ausentes nesta tentativa
        for u in unidades:
            if u in b["leituras"]:
                continue
            antes = [x for x in lidas if x < u]
            depois = [x for x in lidas if x > u]
            t0 = b["leituras"][antes[-1]][1] - 0.25 if antes else s_a - 1.0
            t1 = b["leituras"][depois[0]][0] + 0.25 if depois else e_z + 1.0
            achada = _palavra_presente(segunda, ref[u], t0, t1) if ref and u < len(ref) else None
            ditas = [x["w"] for x in extras if x.get("tomada") == b["tomada"] and t0 <= x["s"] <= t1]
            if achada:
                item = {"tipo": "nao_detectada_ao_vivo", "gravidade": "info", "unidade": u,
                        "palavra": nome(u), "inicio": round(float(achada["s"]), 2),
                        "motivo": "falada (confirmada pela segunda passagem), não detectada ao vivo"}
            elif ditas:
                item = {"tipo": "troca", "unidade": u, "palavra": nome(u), "inicio": round(t0 + 0.25, 2),
                        "motivo": f"o narrador disse “{' '.join(ditas)}” no lugar de “{nome(u)}”"}
            else:
                item = {"tipo": "possivel_omissao", "unidade": u, "palavra": nome(u), "inicio": round(t0 + 0.25, 2),
                        "motivo": f"“{nome(u)}” não foi encontrada nesta tentativa nem na segunda passagem"}
            revisao.append(item)
        # falas fora do roteiro dentro do trecho (mantidas e sinalizadas)
        for x in extras:
            if x.get("tomada") == b["tomada"] and s_a < x["s"] < e_z:
                trocas = [r for r in revisao if r.get("tipo") == "troca" and x["w"] in r.get("motivo", "")]
                if not trocas:
                    revisao.append({"tipo": "fala_fora_do_roteiro", "inicio": round(x["s"], 2),
                                    "palavra": x["w"], "unidade": x.get("unidade"),
                                    "motivo": f"“{x['w']}” dita dentro do trecho aproveitado"})
        tol_ini = tol_refinado if g["refinado"][0] else TOLERANCIA_S
        tol_fim = tol_refinado if g["refinado"][1] else TOLERANCIA_S
        # palavras que NAO pertencem a este trecho (outras tentativas, falas fora do roteiro)
        alheias = [(float(x[1]), float(x[2])) for u2, ents in enumerate(alinhamento.get("lidas") or [])
                   for x in ents if x[0] != b["tomada"] or not (unidades[0] <= u2 <= unidades[-1])]
        alheias += [(float(x["s"]), float(x["e"])) for x in extras
                    if x.get("tomada") != b["tomada"] or not (s_a <= x["s"] <= e_z)]
        ini, sil_antes, ok_ini, mot_ini = inicio_acustico(env, s_a, e_a, tol_ini,
                                                          [w for w in alheias if w[1] <= s_a + 0.05])
        fim, sil_depois, ok_fim, mot_fim = fim_acustico(env, s_z, e_z, tol_fim,
                                                        [w for w in alheias if w[0] >= e_z - 0.05])
        if fim <= ini:
            revisao.append({"tipo": "corte_duvidoso", "unidade": ra, "palavra": nome(ra), "inicio": round(s_a, 2),
                            "motivo": "limites acústicos inconsistentes"})
            ini, fim, ok_ini, ok_fim, sil_antes, sil_depois = s_a, e_z, False, False, 0.0, 0.0
        for ok, motivo, u, t in ((ok_ini, mot_ini, ra, s_a), (ok_fim, mot_fim, rz, e_z)):
            if not ok:
                revisao.append({"tipo": "emenda_sem_pausa", "unidade": u, "palavra": nome(u),
                                "inicio": round(t, 2), "motivo": motivo})
        segmentos.append({
            "wav": str(wav) if wav else None, "bloco": b["id"], "tomada": b["tomada"],
            "unidade_inicial": unidades[0], "unidade_final": unidades[-1],
            "som_inicio": round(ini, 3), "som_fim": round(fim, 3),
            "silencio_antes": round(sil_antes, 3), "silencio_depois": round(sil_depois, 3),
            "limite_inicio_confiavel": ok_ini, "limite_fim_confiavel": ok_fim,
            "tempos_refinados": list(g["refinado"]),
            "pontuacao_final": (pontuacao[rz] if pontuacao and rz < len(pontuacao) else ""),
        })
    for d in descartes:
        d["palavra"] = nome(d["unidade"])
    return {"blocos": blocos, "descartes": descartes, "segmentos": segmentos,
            "revisao": revisao, "dono": {u: b["id"] for u, b in dono.items()}}


def definir_cortes(segmentos, primeiro=True, ultimo=True):
    """Converte inicio/fim do som em pontos de corte dentro do silencio,
    distribuindo a pausa alvo de cada emenda entre os dois lados."""
    for seg in segmentos:
        seg["corte_inicio"], seg["corte_fim"] = seg["som_inicio"], seg["som_fim"]
        seg.pop("pausa_emenda", None)
    for i, seg in enumerate(segmentos):
        disponivel_antes = max(0.0, seg["silencio_antes"] - GUARDA_S)
        disponivel_depois = max(0.0, seg["silencio_depois"] - GUARDA_S)
        if i == 0:
            seg["corte_inicio"] = seg["som_inicio"] - min(disponivel_antes, RESPIRO_INICIO_S)
        if i == len(segmentos) - 1:
            seg["corte_fim"] = seg["som_fim"] + min(disponivel_depois, RESPIRO_FIM_S)
        if i + 1 < len(segmentos):
            prox = segmentos[i + 1]
            alvo = pausa_alvo(seg.get("pontuacao_final", ""))
            prox_antes = max(0.0, prox["silencio_antes"] - GUARDA_S)
            lado_a = min(disponivel_depois, alvo / 2)
            lado_b = min(prox_antes, alvo - lado_a)
            lado_a = min(disponivel_depois, alvo - lado_b)
            seg["corte_fim"] = seg["som_fim"] + lado_a
            prox["corte_inicio"] = prox["som_inicio"] - lado_b
            seg["pausa_emenda"] = round(lado_a + lado_b, 3)
    for seg in segmentos:
        seg["corte_inicio"] = round(max(0.0, seg["corte_inicio"]), 3)
        seg["corte_fim"] = round(seg["corte_fim"], 3)
    return segmentos


# --------------------------------------------------------------------------
# Avaliacao objetiva (V1 x V2)
# --------------------------------------------------------------------------

def mapa_palavras(alinhamento):
    """[(s, e, tomada, unidade|None, texto)] de todas as palavras atribuidas."""
    itens = []
    for u, entradas in enumerate(alinhamento.get("lidas") or []):
        for tomada, s, e, _p in entradas:
            itens.append((float(s), float(e), tomada, u, None))
    for x in alinhamento.get("extras") or []:
        itens.append((float(x["s"]), float(x["e"]), x.get("tomada"), None, x.get("w")))
    return itens


def avaliar(segmentos, env, alinhamento, dono_tomada, chave_inicio="corte_inicio", chave_fim="corte_fim"):
    """Metricas objetivas de uma lista de segmentos (V1 ou V2):
    cortes_com_som: pontos de corte com nivel acima do limiar de silencio;
    palavras_de_outra_tentativa: palavras de tomada diferente (ou fora do
      roteiro) com mais de 30% do som dentro do audio usado;
    unidades_de_tentativa_antiga: palavras do roteiro tiradas de uma
      tentativa que nao e a mais recente coerente."""
    cortes_com_som = []
    for seg in segmentos:
        for t in (seg[chave_inicio], seg[chave_fim]):
            nivel = env.nivel(t)
            if nivel > env.limiar:
                cortes_com_som.append(round(t, 2))
    estranhas = []
    for s, e, tomada, unidade, texto in mapa_palavras(alinhamento):
        dur = max(0.02, e - s)
        for seg in segmentos:
            dentro = min(e, seg[chave_fim]) - max(s, seg[chave_inicio])
            if dentro / dur > 0.3:
                if unidade is None:
                    estranhas.append({"t": round(s, 2), "palavra": texto, "motivo": "fora do roteiro"})
                elif tomada != seg["tomada"]:
                    estranhas.append({"t": round(s, 2), "unidade": unidade, "tomada": tomada,
                                      "motivo": f"de outra tentativa (trecho da tomada {seg['tomada']})"})
                break
    antigas = []
    for seg in segmentos:
        for u in range(seg["unidade_inicial"], seg["unidade_final"] + 1):
            certa = dono_tomada.get(u)
            if certa is not None and certa != seg["tomada"]:
                antigas.append(u)
    return {"segmentos": len(segmentos), "cortes_com_som": cortes_com_som,
            "palavras_de_outra_tentativa": estranhas, "unidades_de_tentativa_antiga": antigas,
            "limiar_silencio_dbfs": round(env.limiar, 1)}


# --------------------------------------------------------------------------
# Renderizacao e arquivos
# --------------------------------------------------------------------------

def renderizar(segmentos, caminho_saida, cache=None):
    """Novo WAV a partir de trechos (somente leitura dos originais).
    Cortes em silencio + crossfade curto."""
    cache = {} if cache is None else cache
    saida = bytearray()
    taxa = None
    for seg in segmentos:
        if seg["wav"] not in cache:
            cache[seg["wav"]] = ler_wav(seg["wav"])
        t, bruto = cache[seg["wav"]]
        if taxa is None:
            taxa = t
        elif t != taxa:
            raise ValueError("Sessões com taxas de amostragem diferentes.")
        a = max(0, int(seg["corte_inicio"] * taxa)) * 2
        b = min(len(bruto), int(seg["corte_fim"] * taxa) * 2)
        if b - a < 4:
            continue
        trecho = array("h")
        trecho.frombytes(bruto[a:b])
        n_fade = min(len(trecho) // 2, max(1, int(CROSSFADE_S * taxa)))
        for i in range(n_fade):  # entrada e saida suaves (o corte ja esta em silencio)
            g = i / n_fade
            trecho[i] = int(trecho[i] * g)
            trecho[-1 - i] = int(trecho[-1 - i] * g)
        saida.extend(trecho.tobytes())
    caminho_saida = Path(caminho_saida)
    temporario = caminho_saida.with_name(caminho_saida.name + ".parcial")
    with wave.open(str(temporario), "wb") as destino:
        destino.setnchannels(1)
        destino.setsampwidth(2)
        destino.setframerate(taxa or 48000)
        destino.writeframes(bytes(saida))
    temporario.replace(caminho_saida)
    return len(saida) / 2 / (taxa or 48000)


def caminho_livre(caminho):
    """Nunca sobrescreve: acrescenta data/hora se o arquivo ja existir."""
    caminho = Path(caminho)
    if not caminho.exists():
        return caminho
    marca = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = caminho.name[: -len("".join(caminho.suffixes))] if caminho.suffixes else caminho.name
    return caminho.with_name(f"{stem}_{marca}{''.join(caminho.suffixes)}")


def caminhos_sessao(wav):
    wav = Path(wav)
    base = wav.with_suffix("")
    return (base.with_name(base.name + ".montagem_v2.wav"), base.with_name(base.name + ".montagem_v2.json"),
            base.with_name(base.name + ".segunda_passagem.json"))


def montar_sessao(wav, relatos, segunda=None, gravar=True, bloqueadas=None, refinador=None):
    """relatos: [{"indice", "alinhamento", "paragrafos" (ou ref/exibicao/pontuacao)}].
    Gera <audio>.montagem_v2.wav/.json (arquivos novos). Retorna o resultado."""
    taxa, bruto = ler_wav(wav)
    env = Envelope(bruto, taxa)
    segmentos, revisao, blocos, descartes, donos = [], [], {}, [], {}
    for relato in relatos:
        if "paragrafos" in relato:
            ref, exibicao, pontuacao = referencia(relato["paragrafos"])
        else:
            ref, exibicao, pontuacao = relato.get("ref"), relato.get("exibicao"), relato.get("pontuacao")
        plano = planejar(relato["alinhamento"], env, ref, exibicao, pontuacao, segunda,
                         bloqueadas=(bloqueadas or {}).get(relato["indice"], frozenset()), wav=wav,
                         refinador=refinador)
        for seg in plano["segmentos"]:
            seg["relato"] = relato["indice"]
        for item in plano["revisao"]:
            item["relato"] = relato["indice"]
        segmentos += plano["segmentos"]
        revisao += plano["revisao"]
        descartes += plano["descartes"]
        blocos[relato["indice"]] = [{k: v for k, v in b.items() if k != "leituras"} for b in plano["blocos"]]
        donos[relato["indice"]] = plano["dono"]
    definir_cortes(segmentos)
    resultado = {
        "versao": VERSAO, "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "arquivo_original": str(wav), "segunda_passagem": segunda is not None,
        "limiar_silencio_dbfs": round(env.limiar, 1), "piso_ruido_dbfs": round(env.piso, 1),
        "nivel_fala_dbfs": round(env.fala, 1), "segmentos": segmentos, "revisao": revisao,
        "descartes": descartes, "blocos": blocos,
        "dono": {str(k): {str(u): b for u, b in v.items()} for k, v in donos.items()},
    }
    for seg in segmentos:
        seg["corte_inicio_amostra"] = int(seg["corte_inicio"] * taxa)
        seg["corte_fim_amostra"] = int(seg["corte_fim"] * taxa)
    if gravar and segmentos:
        destino_wav, destino_json, _sp = caminhos_sessao(wav)
        destino_wav = caminho_livre(destino_wav)
        resultado["montagem"] = str(destino_wav)
        resultado["duracao_s"] = round(renderizar(segmentos, destino_wav, {str(wav): (taxa, bruto)}), 2)
        destino_json = caminho_livre(destino_json)
        destino_json.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
        resultado["json"] = str(destino_json)
    resultado["_env"] = env
    return resultado


def consolidar(sessoes, indice_relato, caminho_saida=None, refinadores=None):
    """sessoes (ordem cronologica): [{"wav", "alinhamento", "paragrafos", "segunda"}]
    do MESMO relato. A sessao mais recente fica com as unidades que leu; as
    anteriores sao replanejadas sem essas unidades (cortes em silencio)."""
    bloqueadas = set()
    partes = []
    for sessao in reversed(sessoes):
        r = montar_sessao(sessao["wav"], [{"indice": indice_relato, "alinhamento": sessao["alinhamento"],
                                           "paragrafos": sessao["paragrafos"]}],
                          sessao.get("segunda"), gravar=False,
                          bloqueadas={indice_relato: frozenset(bloqueadas)},
                          refinador=(refinadores or {}).get(str(sessao["wav"])))
        partes.append(r)
        bloqueadas |= {int(u) for u in r["dono"].get(str(indice_relato), {})}
    segmentos = sorted((s for r in partes for s in r["segmentos"]), key=lambda s: s["unidade_inicial"])
    for s in segmentos:  # pausa recalculada entre sessoes
        s.pop("pausa_emenda", None)
    definir_cortes(segmentos)
    revisao = [item for r in partes for item in r["revisao"]]
    resultado = {"versao": VERSAO, "segmentos": segmentos, "revisao": revisao,
                 "sessoes": [str(s["wav"]) for s in sessoes]}
    if caminho_saida:
        caminho_saida = caminho_livre(caminho_saida)
        resultado["arquivo"] = str(caminho_saida)
        resultado["duracao_s"] = round(renderizar(segmentos, caminho_saida), 2)
    return resultado
