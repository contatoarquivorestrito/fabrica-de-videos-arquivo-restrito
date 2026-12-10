# -*- coding: utf-8 -*-
"""
Compara V1 (aprovada edfc49a), V2 e V3 (Motor C) nas gravacoes REAIS, com o
MESMO juiz objetivo: o alinhamento definitivo (gramatica do roteiro) + ilhas de
som. Somente leitura das gravacoes. Com --gravar gera arquivos NOVOS
<audio>.alinhamento_definitivo.json e <audio>.montagem_v3.wav/.json (nunca
sobrescreve).

  01_PROGRAMA\\.venv\\Scripts\\python.exe testes\\comparar_v3.py [--gravar] [sessao ...]
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAMA))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import montagem_v2 as v2  # noqa: E402
import montagem_v3 as v3  # noqa: E402
from comparar_montagens import PASTA, paragrafos_do_relato  # noqa: E402

PY_RECONHECIMENTO = PROGRAMA.parent / "02_FERRAMENTAS" / "venv_reconhecimento" / "Scripts" / "python.exe"
ALINHADOR = PROGRAMA / "reconhecimento" / "alinhador_definitivo.py"
RESULTADOS = Path(__file__).resolve().parent / "resultados"
SESSOES = ["audio_20261207_213424", "audio_20261207_221522", "audio_20261207_234110",
           "audio_20261207_234311", "audio_20261209_182011", "audio_20261209_203314"]


def definitivo(nome, sessao, relatos, gravar):
    """Roda o Motor C (processo separado, venv_reconhecimento). Cache em resultados/."""
    wav = PASTA / f"{nome}.wav"
    destino = v3.caminhos_sessao(wav)[2] if gravar else RESULTADOS / f"{nome}.alinhamento_definitivo.json"
    if destino.is_file():
        return json.loads(destino.read_text(encoding="utf-8")), destino, 0.0
    duracao = float(sessao.get("duracao_s") or 0) or 1e9
    pedido = {"itens": [{"wav": str(wav), "saida": str(destino), "relatos": [
        {"indice": r["indice"], "palavras": v3.preparar(r["paragrafos"])[4],
         "trechos": v3.trechos_do_relato(sessao.get("relatos_lidos"), r["indice"], duracao)} for r in relatos]}]}
    arquivo = RESULTADOS / f"pedido_{nome}.json"
    arquivo.write_text(json.dumps(pedido, ensure_ascii=False), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    env["PYTHONIOENCODING"] = "utf-8"
    t = time.perf_counter()
    proc = subprocess.run([str(PY_RECONHECIMENTO), "-u", str(ALINHADOR), "--pedido", str(arquivo)],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    gasto = time.perf_counter() - t
    eventos = [json.loads(x) for x in proc.stdout.splitlines() if x.startswith("{")]
    fim = next((e for e in eventos if e["evento"] in ("concluido", "erro")), None)
    if not fim or fim["evento"] == "erro":
        raise RuntimeError(f"Motor C falhou: {fim} {proc.stderr[-800:]}")
    saida = Path(fim["saidas"][0])
    return json.loads(saida.read_text(encoding="utf-8")), saida, gasto


def juiz(segmentos, env, alinhamento, dono_bloco, blocos, nome, ci="corte_inicio", cf="corte_fim"):
    """Metricas objetivas com o alinhamento definitivo como referencia."""
    tomada_do_bloco = {b["id"]: b["tomada"] for b in blocos}
    dono = {int(u): tomada_do_bloco[b] for u, b in dono_bloco.items()}
    # a numeracao de tentativas de V1/V2 (alinhamento ao vivo) difere da do juiz:
    # cada trecho recebe a tentativa do juiz que mais ocupa o seu tempo
    ocupacao = [(t, float(s), float(e)) for ents in alinhamento.get("lidas") or [] for t, s, e, _p in ents]
    convertidos = []
    for seg in segmentos:
        soma = {}
        for t, s, e in ocupacao:
            dentro = min(e, seg[cf]) - max(s, seg[ci])
            if dentro > 0:
                soma[t] = soma.get(t, 0.0) + dentro
        convertidos.append(dict(seg, tomada=max(soma, key=soma.get) if soma else seg.get("tomada")))
    segmentos = convertidos
    m = v2.avaliar(segmentos, env, alinhamento, dono, ci, cf)
    # palavras do roteiro usadas mais de uma vez (mesma unidade em trechos/tomadas diferentes)
    usadas = {}
    for u, entradas in enumerate(alinhamento.get("lidas") or []):
        for tomada, s, e, _p in entradas:
            for k, seg in enumerate(segmentos):
                if (min(e, seg[cf]) - max(s, seg[ci])) / max(0.02, e - s) > 0.5:
                    usadas.setdefault(u, set()).add((tomada, round(s, 2)))
    duplicadas = [nome(u) for u, vezes in sorted(usadas.items()) if len(vezes) > 1]
    # som (nao respiracao) dentro do audio usado sem nenhuma palavra do roteiro
    palavras = [(u, float(s), float(e)) for u, ents in enumerate(alinhamento.get("lidas") or []) for _t, s, e, _p in ents]
    sem_palavra = []
    for seg in segmentos:
        for a, b, pico in env.ilhas:
            a2, b2 = max(a, seg[ci]), min(b, seg[cf])
            if b2 - a2 < v3.ILHA_ALHEIA_MIN_S or pico < env.fala - v3.RESPIRACAO_DB:
                continue
            if not v3._coberta(a2, b2, palavras):
                sem_palavra.append((round(a2, 2), round(b2, 2)))
    return {"detalhe_outra_ou_fora": m["palavras_de_outra_tentativa"], "segmentos": m["segmentos"], "cortes_com_som": len(m["cortes_com_som"]),
            "palavras_de_outra_tentativa_ou_fora": len(m["palavras_de_outra_tentativa"]),
            "unidades_de_tentativa_antiga": len(m["unidades_de_tentativa_antiga"]),
            "palavras_duplicadas": duplicadas, "som_sem_palavra_do_roteiro": sem_palavra}


def comparar(nome, gravar):
    sessao = json.loads((PASTA / f"{nome}.sessao.json").read_text(encoding="utf-8"))
    wav = PASTA / f"{nome}.wav"
    relatos = [{"indice": r["indice"], "paragrafos": paragrafos_do_relato(sessao["projeto_id"], r["indice"]),
                "alinhamento_vivo": r["alinhamento"], "v1": r["composicao"]["segmentos"]}
               for r in sessao["relatos"]]
    retomadas = [p["fim"] for p in sessao.get("pausas") or [] if p.get("fim") is not None]
    for r in relatos:
        r["palavras_vivas"] = sessao.get("palavras_tempo_real")
        r["retomadas"] = retomadas
    sessao["duracao_s"] = sessao.get("duracao_s")
    dados, arquivo_def, gasto = definitivo(nome, sessao, relatos, gravar)
    t = time.perf_counter()
    r3 = v3.montar_sessao(wav, relatos, dados, gravar=gravar)
    gasto_montagem = time.perf_counter() - t
    env = r3.pop("_env")
    linhas = {"sessao": nome, "motor_c_s": round(gasto, 2), "montagem_v3_s": round(gasto_montagem, 2),
              "alinhamento_definitivo": str(arquivo_def)}
    v2json = PASTA / f"{nome}.montagem_v2.json"
    v2segs = json.loads(v2json.read_text(encoding="utf-8"))["segmentos"] if v2json.is_file() else None
    for relato in relatos:
        i = relato["indice"]
        alinh = r3["alinhamento_definitivo"][str(i)]
        blocos = r3["blocos"][i]
        dono = r3["dono"][str(i)]
        _u, _ref, exib, _p, _g = v3.preparar(relato["paragrafos"])

        def nome_u(u):
            return exib[u] if 0 <= u < len(exib) else str(u)
        linhas["V1"] = juiz(relato["v1"], env, alinh, dono, blocos, nome_u, "inicio", "fim")
        if v2segs is not None:
            linhas["V2"] = juiz([s for s in v2segs if s.get("relato", 0) == i], env, alinh, dono, blocos, nome_u)
        seg3 = [s for s in r3["segmentos"] if s["relato"] == i]
        linhas["V3"] = juiz(seg3, env, alinh, dono, blocos, nome_u)
        linhas["V3_trechos"] = [(s["tomada"], nome_u(s["unidade_inicial"]), nome_u(s["unidade_final"]),
                                 s["corte_inicio"], s["corte_fim"]) for s in seg3]
        linhas["V3_removidos"] = [(x["inicio"], x["fim"], x["motivo"]) for x in r3["removidos"] if x["relato"] == i]
        linhas["V3_revisao"] = [(x["tipo"], x.get("palavra"), x.get("inicio"), x.get("motivo"))
                                for x in r3["revisao"] if x.get("relato") == i and x.get("gravidade") != "info"]
        linhas["V3_info"] = [(x["tipo"], x.get("palavra"), x.get("inicio"))
                             for x in r3["revisao"] if x.get("relato") == i and x.get("gravidade") == "info"]
    if gravar:
        linhas["arquivo_v3"] = r3.get("montagem")
        linhas["duracao_v3_s"] = r3.get("duracao_s")
    return linhas


def main():
    gravar = "--gravar" in sys.argv
    nomes = [a for a in sys.argv[1:] if not a.startswith("--")] or SESSOES
    RESULTADOS.mkdir(exist_ok=True)
    todos = []
    for nome in nomes:
        linhas = comparar(nome, gravar)
        todos.append(linhas)
        print(json.dumps(linhas, ensure_ascii=False, indent=1))
    if gravar and all(n in nomes for n in CONSOLIDAR):
        todos.append(consolidar_par())
        print(json.dumps(todos[-1], ensure_ascii=False, indent=1))
    (RESULTADOS / "comparacao_v1_v2_v3.json").write_text(json.dumps(todos, ensure_ascii=False, indent=1),
                                                         encoding="utf-8")


CONSOLIDAR = ["audio_20261207_234110", "audio_20261207_234311"]  # mesma leitura continuada


def consolidar_par():
    """Montagem consolidada V3 das duas sessoes do mesmo relato (arquivo NOVO)."""
    from datetime import datetime
    sessoes = []
    for nome in CONSOLIDAR:
        sessao = json.loads((PASTA / f"{nome}.sessao.json").read_text(encoding="utf-8"))
        relato = sessao["relatos"][0]
        wav = PASTA / f"{nome}.wav"
        base = v3.caminhos_sessao(wav)[2]
        arquivo = sorted(base.parent.glob(base.stem + "*.json"), key=lambda p: p.stat().st_mtime)[-1]
        sessoes.append({"wav": str(wav), "paragrafos": paragrafos_do_relato(sessao["projeto_id"], relato["indice"]),
                        "definitivo": json.loads(arquivo.read_text(encoding="utf-8")),
                        "alinhamento_vivo": relato["alinhamento"], "palavras_vivas": sessao["palavras_tempo_real"],
                        "retomadas": [x["fim"] for x in sessao.get("pausas") or [] if x.get("fim") is not None]})
    saida = PASTA / f"relato_1_consolidado_v3_{datetime.now():%Y%m%d_%H%M%S}.wav"
    r = v3.consolidar(sessoes, 0, saida)
    return {"consolidado_v3": r.get("arquivo"), "duracao_s": r.get("duracao_s"),
            "trechos": [(Path(x["wav"]).stem[-6:], x["tomada"], x["unidade_inicial"], x["unidade_final"])
                        for x in r["segmentos"]],
            "revisao": [(x["tipo"], x.get("palavra"), x.get("inicio")) for x in r["revisao"]
                        if x.get("gravidade") != "info"]}


if __name__ == "__main__":
    main()
