# -*- coding: utf-8 -*-
"""
Compara objetivamente a montagem V1 (gravada no .sessao.json, aprovada em
edfc49a) com a montagem V2 sobre as gravacoes REAIS. Somente leitura das
gravacoes; com --gravar gera arquivos NOVOS *.montagem_v2.wav/.json e o
consolidado V2 (nunca sobrescreve: nomes com data se ja existirem).

  01_PROGRAMA\\.venv\\Scripts\\python.exe testes\\comparar_montagens.py [--gravar]
"""

import json
import os
import sys
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAMA))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import montagem_v2 as v2  # noqa: E402
import segunda_passagem  # noqa: E402

PASTA = PROGRAMA.parent / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes"
SESSOES = ["audio_20261207_213424", "audio_20261207_221522", "audio_20261207_234110",
           "audio_20261207_234311", "audio_20261209_182011"]
CONSOLIDAR = ["audio_20261207_234110", "audio_20261207_234311"]  # mesma leitura continuada
RESULTADOS = Path(__file__).resolve().parent / "resultados"


def paragrafos_do_relato(projeto_id, indice):
    from app import section_text, split_paragraphs  # funcoes puras do app
    arquivo = Path(os.environ["LOCALAPPDATA"]) / "ArquivoRestrito" / "Arquivo Restrito" / "projetos.json"
    for projeto in json.loads(arquivo.read_text(encoding="utf-8")):
        if projeto.get("id") == projeto_id:
            return split_paragraphs(section_text(projeto["sections"][indice]))
    raise KeyError(projeto_id)


def carregar(nome):
    sessao = json.loads((PASTA / f"{nome}.sessao.json").read_text(encoding="utf-8"))
    wav = PASTA / f"{nome}.wav"
    segunda = segunda_passagem.transcrever([wav])[str(wav)]
    relatos = [{"indice": r["indice"], "alinhamento": r["alinhamento"],
                "paragrafos": paragrafos_do_relato(sessao["projeto_id"], r["indice"]),
                "v1": r["composicao"]["segmentos"]} for r in sessao["relatos"]]
    return sessao, wav, segunda, relatos


def comparar(nome, gravar, trabalhador):
    sessao, wav, segunda, relatos = carregar(nome)
    r = v2.montar_sessao(wav, relatos, segunda, gravar=gravar,
                         refinador=trabalhador.refinador(wav) if trabalhador else None)
    env = r.pop("_env")
    linhas = {"sessao": nome}
    for relato in relatos:
        blocos = {b["id"]: b["tomada"] for b in r["blocos"][relato["indice"]]}
        dono = {int(u): blocos[b] for u, b in r["dono"][str(relato["indice"])].items()}
        seg2 = [s for s in r["segmentos"] if s["relato"] == relato["indice"]]
        m1 = v2.avaliar(relato["v1"], env, relato["alinhamento"], dono, "inicio", "fim")
        m2 = v2.avaliar(seg2, env, relato["alinhamento"], dono)
        linhas.update({
            "V1": {"segmentos": m1["segmentos"], "cortes_com_som": len(m1["cortes_com_som"]),
                   "palavras_de_outra_tentativa": len(m1["palavras_de_outra_tentativa"]),
                   "unidades_de_tentativa_antiga": m1["unidades_de_tentativa_antiga"]},
            "V2": {"segmentos": m2["segmentos"], "cortes_com_som": len(m2["cortes_com_som"]),
                   "palavras_de_outra_tentativa": len(m2["palavras_de_outra_tentativa"]),
                   "unidades_de_tentativa_antiga": m2["unidades_de_tentativa_antiga"]},
            "V2_detalhe_estranhas": m2["palavras_de_outra_tentativa"],
            "V1_detalhe_estranhas": m1["palavras_de_outra_tentativa"][:12],
            "V2_trechos": [(s["tomada"], s["unidade_inicial"], s["unidade_final"], s["corte_inicio"],
                            s["corte_fim"], s.get("pausa_emenda"), s["tempos_refinados"]) for s in seg2],
            "V2_revisao": [(x["tipo"], x.get("palavra"), x.get("inicio"), x.get("motivo"))
                           for x in r["revisao"] if x.get("relato") == relato["indice"]],
            "V2_descartes": [(d["tomada"], d["palavra"], round(d["inicio"], 2), d["motivo"]) for d in r["descartes"]],
            "limiar_dbfs": m2["limiar_silencio_dbfs"],
        })
    if gravar:
        linhas["arquivo_v2"] = r.get("montagem")
        linhas["duracao_v2_s"] = r.get("duracao_s")
    return linhas


def main():
    gravar = "--gravar" in sys.argv
    trabalhador = None if "--sem-refino" in sys.argv else segunda_passagem.Trabalhador()
    try:
        relatorio = [comparar(nome, gravar, trabalhador) for nome in SESSOES]
        relatorio += consolidado(gravar, trabalhador)
    finally:
        if trabalhador:
            trabalhador.fechar()
    RESULTADOS.mkdir(exist_ok=True)
    destino = RESULTADOS / "comparacao_montagens.json"
    destino.write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")
    for linha in relatorio:
        if "V1" in linha:
            print(f"{linha['sessao']}: V1 {linha['V1']}  |  V2 {linha['V2']}")
    print("detalhes:", destino)


def consolidado(gravar, trabalhador):
    # consolidado V2 da leitura continuada em duas sessoes
    sessoes = []
    for nome in CONSOLIDAR:
        sessao, wav, segunda, relatos = carregar(nome)
        sessoes.append({"wav": wav, "alinhamento": relatos[0]["alinhamento"],
                        "paragrafos": relatos[0]["paragrafos"], "segunda": segunda})
    saida = (PASTA / f"relato_1_consolidado_v2_{CONSOLIDAR[-1][6:]}.wav") if gravar else None
    refinadores = {str(s["wav"]): trabalhador.refinador(s["wav"]) for s in sessoes} if trabalhador else None
    c = v2.consolidar(sessoes, 0, saida, refinadores)
    return [{"consolidado_v2": c.get("arquivo"), "duracao_s": c.get("duracao_s"),
                      "trechos": [(Path(s["wav"]).stem[-6:], s["tomada"], s["unidade_inicial"],
                                   s["unidade_final"], s["corte_inicio"], s["corte_fim"]) for s in c["segmentos"]],
             "revisao": [(x["tipo"], x.get("palavra"), x.get("inicio")) for x in c["revisao"]]}]


if __name__ == "__main__":
    main()
