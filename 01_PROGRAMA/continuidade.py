# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Continuidade persistente da gravacao (Python puro).

Guarda, por projeto e por relato, o progresso CONFIRMADO da leitura e o
historico das sessoes, para que a gravacao possa ser continuada depois de
pausar, encerrar a sessao ou fechar o programa.

- Arquivo: 04_PROJETOS/<projeto>/continuidade.json (gravacao atomica, com
  copia .bak da versao anterior).
- Somente posicoes confirmadas (alinhamento final de cada sessao, ou o
  cursor confirmado ao vivo como protecao contra queda). Nunca previas.
- Nenhum arquivo de audio e alterado ou apagado. "Reiniciar do zero" apenas
  marca as sessoes anteriores como descartadas.
- Montagem consolidada: junta as montagens das sessoes; quando o mesmo
  trecho foi lido em mais de uma sessao, vale a sessao mais recente (mesma
  regra da "ultima tentativa"). Gera um NOVO WAV.

Estrutura preparada para video (midias.video / offset_video_s), ainda sem
captura de video integrada.
"""

import hashlib
import json
import shutil
import wave
from array import array
from datetime import datetime
from pathlib import Path

VERSAO = 1
COBERTURA_CONCLUIDO = 0.97
PRE_ROLL = 0.10   # mesmos valores de alinhamento_leitura (montagem aprovada)
POS_ROLL = 0.14
CROSSFADE = 0.02


def agora():
    return datetime.now().isoformat(timespec="seconds")


def caminho_arquivo(pasta_projeto):
    return Path(pasta_projeto) / "continuidade.json"


def hash_roteiro(unidades):
    """SHA-256 das unidades normalizadas do roteiro (detecta alteracoes)."""
    return hashlib.sha256("\n".join(unidades).encode("utf-8")).hexdigest()


def carregar(caminho):
    caminho = Path(caminho)
    for candidato in (caminho, caminho.with_name(caminho.name + ".bak")):
        try:
            dados = json.loads(candidato.read_text(encoding="utf-8"))
            if isinstance(dados, dict) and isinstance(dados.get("relatos"), dict):
                return dados
        except (OSError, ValueError):
            continue
    return {"versao": VERSAO, "relatos": {}}


def salvar(caminho, dados):
    """Gravacao atomica: .parcial -> substitui; a versao anterior vira .bak."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    dados["versao"] = VERSAO
    dados["atualizado_em"] = agora()
    temporario = caminho.with_name(caminho.name + ".parcial")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    if caminho.exists():
        shutil.copy2(caminho, caminho.with_name(caminho.name + ".bak"))
    temporario.replace(caminho)


def relato(dados, relato_id, hash_atual=None, total=0):
    entrada = dados["relatos"].setdefault(str(relato_id), {
        "relato_id": str(relato_id), "hash_roteiro": hash_atual, "total_unidades": total,
        "estado": "nao_iniciado", "proxima_unidade": 0, "rolagem": 0, "sessoes": [],
        "sessao_em_andamento": None, "reinicios": [], "consolidado": None,
    })
    if total:
        entrada["total_unidades"] = total
    if entrada.get("hash_roteiro") is None and hash_atual:
        entrada["hash_roteiro"] = hash_atual
    return entrada


def sessoes_validas(entrada):
    return [s for s in entrada.get("sessoes", []) if not s.get("descartada")]


def unidades_lidas(entrada):
    lidas = set()
    for s in sessoes_validas(entrada):
        lidas.update(s.get("unidades_lidas") or [])
    em_andamento = entrada.get("sessao_em_andamento") or {}
    lidas.update(em_andamento.get("unidades_lidas") or [])
    return lidas


def roteiro_alterado(entrada, hash_atual):
    return bool(sessoes_validas(entrada)) and entrada.get("hash_roteiro") not in (None, hash_atual)


def recalcular(entrada):
    """Estado e proxima palavra a partir das sessoes validas (somente confirmadas)."""
    validas = sessoes_validas(entrada)
    em_andamento = entrada.get("sessao_em_andamento")
    alcance = [s["unidade_final"] + 1 for s in validas if s.get("unidade_final") is not None]
    if em_andamento and em_andamento.get("proxima_unidade") is not None:
        alcance.append(em_andamento["proxima_unidade"])
    entrada["proxima_unidade"] = max(alcance) if alcance else 0
    total = entrada.get("total_unidades") or 0
    lidas = unidades_lidas(entrada)
    if not validas and not em_andamento:
        entrada["estado"] = "nao_iniciado"
    elif total and len(lidas) >= COBERTURA_CONCLUIDO * total and entrada["proxima_unidade"] >= total - 1:
        entrada["estado"] = "concluido"
    else:
        entrada["estado"] = "em_andamento"
    return entrada


def marcar_em_andamento(entrada, sessao_id, wav, proxima_unidade, unidades, rolagem=0):
    """Protecao durante a gravacao (queda/fechamento): cursor CONFIRMADO ao vivo."""
    entrada["sessao_em_andamento"] = {
        "id": sessao_id, "wav": str(wav), "proxima_unidade": int(proxima_unidade),
        "unidades_lidas": sorted(int(u) for u in unidades), "salvo_em": agora(),
    }
    entrada["rolagem"] = int(rolagem)
    return recalcular(entrada)


def registrar_sessao(entrada, sessao_id, wav, sessao_json, montagem, unidades, duracao_s, inicio):
    """Sessao encerrada: guarda as unidades confirmadas pelo alinhamento final."""
    unidades = sorted(int(u) for u in unidades)
    entrada["sessoes"] = [s for s in entrada.get("sessoes", []) if s.get("id") != sessao_id]
    entrada["sessoes"].append({
        "id": sessao_id, "data": agora(), "iniciada_em": inicio,
        "wav": str(wav), "sessao_json": str(sessao_json), "montagem": montagem,
        "duracao_s": round(float(duracao_s or 0.0), 3),
        "unidade_inicial": unidades[0] if unidades else None,
        "unidade_final": unidades[-1] if unidades else None,
        "unidades_lidas": unidades, "descartada": False,
        "midias": {"audio": str(wav), "video": None, "offset_video_s": None},
    })
    em_andamento = entrada.get("sessao_em_andamento") or {}
    if em_andamento.get("id") == sessao_id:
        entrada["sessao_em_andamento"] = None
    return recalcular(entrada)


def reiniciar(entrada, motivo="reiniciar do zero"):
    """Marca as sessoes como descartadas. NENHUM arquivo e apagado."""
    for s in entrada.get("sessoes", []):
        if not s.get("descartada"):
            s["descartada"] = True
            s["descartada_em"] = agora()
    entrada.setdefault("reinicios", []).append({"data": agora(), "motivo": motivo})
    entrada["sessao_em_andamento"] = None
    entrada["consolidado"] = None
    return recalcular(entrada)


# --------------------------------------------------------------------------
# Montagem consolidada entre sessoes
# --------------------------------------------------------------------------

def _tempos_unidade(alinhamento, unidade, tomada):
    for entrada in reversed(alinhamento["lidas"][unidade] if unidade < len(alinhamento["lidas"]) else []):
        if entrada[0] == tomada:
            return float(entrada[1]), float(entrada[2])
    return None


def consolidar(sessoes):
    """sessoes: em ordem cronologica, [{"wav", "duracao_s", "composicao", "alinhamento"}]
    (composicao/alinhamento do relato, como gravados no .sessao.json).

    Cada unidade fica com a sessao MAIS RECENTE que a usou na sua montagem.
    Segmentos de sessoes anteriores sao recortados nos limites de palavra; os
    segmentos nao sobrepostos sao usados exatamente como na montagem aprovada
    de cada sessao. Retorna a lista ordenada pelo roteiro:
    [{"wav", "inicio", "fim", "unidade_inicial", "unidade_final", "sessao"}]."""
    dono = {}
    for indice, sessao in enumerate(sessoes):
        for seg in sessao["composicao"]["segmentos"]:
            for u in range(seg["unidade_inicial"], seg["unidade_final"] + 1):
                dono[u] = indice
    resultado = []
    for indice, sessao in enumerate(sessoes):
        for seg in sessao["composicao"]["segmentos"]:
            unidades = range(seg["unidade_inicial"], seg["unidade_final"] + 1)
            proprias = [u for u in unidades if dono.get(u) == indice]
            if not proprias:
                continue
            if len(proprias) == len(unidades):
                resultado.append({"wav": sessao["wav"], "inicio": seg["inicio"], "fim": seg["fim"],
                                  "unidade_inicial": seg["unidade_inicial"],
                                  "unidade_final": seg["unidade_final"], "sessao": indice})
                continue
            # recorte em trechos continuos de unidades proprias
            trechos, atual = [], [proprias[0]]
            for u in proprias[1:]:
                if u == atual[-1] + 1:
                    atual.append(u)
                else:
                    trechos.append(atual)
                    atual = [u]
            trechos.append(atual)
            for trecho in trechos:
                ini = _tempos_unidade(sessao["alinhamento"], trecho[0], seg["tomada"])
                fim = _tempos_unidade(sessao["alinhamento"], trecho[-1], seg["tomada"])
                if not ini or not fim:
                    continue
                inicio = seg["inicio"] if trecho[0] == seg["unidade_inicial"] else max(0.0, ini[0] - PRE_ROLL)
                final = seg["fim"] if trecho[-1] == seg["unidade_final"] else min(
                    float(sessao.get("duracao_s") or fim[1] + POS_ROLL), fim[1] + POS_ROLL)
                if final > inicio:
                    resultado.append({"wav": sessao["wav"], "inicio": round(inicio, 3), "fim": round(final, 3),
                                      "unidade_inicial": trecho[0], "unidade_final": trecho[-1],
                                      "sessao": indice})
    resultado.sort(key=lambda s: (s["unidade_inicial"], s["sessao"]))
    return resultado


def renderizar_consolidado(segmentos, caminho_saida, crossfade=CROSSFADE):
    """Gera um NOVO WAV unindo trechos de VARIOS arquivos originais (somente
    leitura), com o mesmo crossfade curto da montagem aprovada."""
    cache, taxa = {}, None
    saida = array("h")
    for seg in segmentos:
        if seg["wav"] not in cache:
            with wave.open(str(seg["wav"]), "rb") as origem:
                if origem.getsampwidth() != 2 or origem.getnchannels() != 1:
                    raise ValueError("A montagem requer WAV mono PCM 16 bits.")
                if taxa is None:
                    taxa = origem.getframerate()
                elif origem.getframerate() != taxa:
                    raise ValueError("Sessões com taxas de amostragem diferentes.")
                amostras = array("h")
                amostras.frombytes(origem.readframes(origem.getnframes()))
                cache[seg["wav"]] = amostras
        amostras = cache[seg["wav"]]
        n_fade = max(1, int(crossfade * taxa))
        a = max(0, int(seg["inicio"] * taxa))
        b = min(len(amostras), int(seg["fim"] * taxa))
        if b - a < 2 * n_fade:
            continue
        trecho = amostras[a:b]
        if not saida:
            for i in range(n_fade):
                trecho[i] = int(trecho[i] * i / n_fade)
            saida.extend(trecho)
            continue
        inicio_sobreposicao = len(saida) - n_fade
        for i in range(n_fade):
            g = i / n_fade
            v = saida[inicio_sobreposicao + i] * (1.0 - g) + trecho[i] * g
            saida[inicio_sobreposicao + i] = max(-32768, min(32767, int(v)))
        saida.extend(trecho[n_fade:])
    if not saida or taxa is None:
        return 0.0
    n_fade = max(1, int(crossfade * taxa))
    for i in range(min(n_fade, len(saida))):
        k = len(saida) - 1 - i
        saida[k] = int(saida[k] * i / n_fade)
    caminho_saida = Path(caminho_saida)
    temporario = caminho_saida.with_name(caminho_saida.name + ".parcial")
    with wave.open(str(temporario), "wb") as destino:
        destino.setnchannels(1)
        destino.setsampwidth(2)
        destino.setframerate(taxa)
        destino.writeframes(saida.tobytes())
    temporario.replace(caminho_saida)
    return len(saida) / taxa
