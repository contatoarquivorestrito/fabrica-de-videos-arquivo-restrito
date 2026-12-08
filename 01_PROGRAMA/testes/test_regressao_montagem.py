# -*- coding: utf-8 -*-
"""
Testes de regressao da montagem automatica aprovada (commit edfc49a).

Executar com o Python do aplicativo:
  01_PROGRAMA\\.venv\\Scripts\\python.exe -m unittest 01_PROGRAMA\\testes\\test_regressao_montagem.py -v
  (opcional: variavel REGRESSAO_ROTULO=antes|depois para nomear o resultado)

Somente LEITURA da sessao aprovada e do arquivo de projetos; o resultado de
cada execucao e salvo em 01_PROGRAMA\\testes\\resultados\\.
"""

import copy
import json
import os
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path

PASTA_PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ = PASTA_PROGRAMA.parent
sys.path.insert(0, str(PASTA_PROGRAMA))

import alinhamento_leitura as al  # noqa: E402

SESSAO_APROVADA = (RAIZ / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes"
                   / "audio_20261207_213424.sessao.json")
PROJETOS = Path(os.environ.get("LOCALAPPDATA", "")) / "ArquivoRestrito" / "Arquivo Restrito" / "projetos.json"
RESULTADOS = Path(__file__).resolve().parent / "resultados"
WORKER = PASTA_PROGRAMA / "reconhecimento" / "reconhecedor_tempo_real.py"


# Copias fieis de app.py (split_paragraphs, section_text) para nao importar a interface
def split_paragraphs(text):
    return [part.strip() for part in re.split(r"\n\s*\n", text or "") if part.strip()]


def section_text(section):
    fields = [(section or {}).get("summary", ""), (section or {}).get("terror", ""),
              (section or {}).get("ending", "")]
    combined = "\n\n".join(value.strip() for value in fields if value and value.strip())
    return combined or (section or {}).get("text", "")


def unidades_do_relato(projeto, indice):
    secao = projeto["sections"][indice]
    _texto, _tokens, unidades = al.preparar_referencia(split_paragraphs(section_text(secao)))
    return unidades


def alinhamento_offline(sessao, projeto, palavras):
    """Reproduz app.MainWindow._offline_alignment (mesma ordem de chamadas)."""
    def secao_em(momento):
        indice = sessao["relatos_lidos"][0]["indice"]
        for marca in sessao["relatos_lidos"]:
            if marca["inicio"] <= momento + 0.05:
                indice = marca["indice"]
        return indice

    alinhadores = {}
    retomadas = sorted(p["fim"] for p in sessao["pausas"] if p.get("fim") is not None)
    for indice in dict.fromkeys(m["indice"] for m in sessao["relatos_lidos"]):
        alinhadores[indice] = al.ReadingAligner(unidades_do_relato(projeto, indice))
    pendentes = list(retomadas)
    for palavra in palavras:
        while pendentes and palavra.get("s", 0.0) >= pendentes[0]:
            momento = pendentes.pop(0)
            for a in alinhadores.values():
                a.marcar_retomada(momento)
        alinhadores[secao_em(palavra.get("s", 0.0))].alimentar([palavra])
    for a in alinhadores.values():
        a.finalizar()
    return alinhadores


def json_normal(valor):
    return json.loads(json.dumps(valor, ensure_ascii=False))


def salvar_resultado(nome, dados):
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    rotulo = os.environ.get("REGRESSAO_ROTULO", "execucao")
    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = RESULTADOS / f"{nome}_{rotulo}_{carimbo}.json"
    destino.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino


class GoldenSessaoAprovada(unittest.TestCase):
    """Reexecuta o alinhamento + compor_montagem sobre as palavras da sessao
    aprovada e compara com o que foi salvo quando o usuario aprovou."""

    def test_golden(self):
        if not SESSAO_APROVADA.is_file() or not PROJETOS.is_file():
            self.skipTest("sessao aprovada ou projetos.json indisponivel")
        sessao = json.loads(SESSAO_APROVADA.read_text(encoding="utf-8"))
        projetos = json.loads(PROJETOS.read_text(encoding="utf-8"))
        lista = projetos if isinstance(projetos, list) else projetos.get("projects", projetos.get("projetos", []))
        projeto = next(p for p in lista if p.get("id") == sessao["projeto_id"])

        alinhadores = alinhamento_offline(sessao, projeto, sessao["palavras_finais"])
        obtido = []
        for indice, a in alinhadores.items():
            comp = al.compor_montagem(a, sessao["duracao_s"])
            for seg in comp["segmentos"]:
                seg["relato"] = indice
            obtido.append({"indice": indice, "alinhamento": a.exportar(), "composicao": comp,
                           "progresso": list(a.progresso())})
        obtido = json_normal(obtido)
        esperado = [{"indice": r["indice"], "alinhamento": r["alinhamento"],
                     "composicao": r["composicao"], "progresso": r["progresso"]}
                    for r in sessao["relatos"]]
        destino = salvar_resultado("golden", {
            "sessao": str(SESSAO_APROVADA), "identico": obtido == json_normal(esperado),
            "segmentos_obtidos": [x["composicao"]["segmentos"] for x in obtido],
            "segmentos_aprovados": [x["composicao"]["segmentos"] for x in esperado],
        })
        print(f"\nResultado golden salvo em {destino}")
        self.assertEqual(obtido, json_normal(esperado))


def _palavras(texto, inicio, passo=0.4, p=0.9):
    saida = []
    for i, w in enumerate(texto.split()):
        s = round(inicio + i * passo, 3)
        saida.append({"w": w, "s": s, "e": round(s + passo * 0.8, 3), "p": p})
    return saida


ROTEIRO = ("Naquela noite o vigia caminhou pelos corredores escuros do armazém abandonado "
           "procurando a origem do barulho metálico que ecoava entre as prateleiras vazias")


class CenarioErroERetomadas(unittest.TestCase):
    """Erro proposital + duas repeticoes: a montagem usa a ultima tentativa."""

    def montar(self):
        _t, _k, unidades = al.preparar_referencia([ROTEIRO])
        a = al.ReadingAligner(unidades)
        fala = (_palavras("Naquela noite o vigia caminhou pelos corredores escuros", 1.0)
                + _palavras("do armazém errado palavra trocada", 4.4)
                + _palavras("caminhou pelos corredores escuros do armazém abandonado", 7.0)
                + _palavras("caminhou pelos corredores escuros do armazém abandonado procurando "
                            "a origem do barulho metálico que ecoava entre as prateleiras vazias", 11.0))
        for w in fala:
            a.alimentar([w])
        a.finalizar()
        return a, al.compor_montagem(a, 30.0)

    def test_ultima_tentativa(self):
        a, comp = self.montar()
        ultima = max(t["id"] for t in a.tomadas)
        segs = comp["segmentos"]
        self.assertTrue(segs)
        # o trecho repetido ("caminhou ... abandonado") vem da ultima tomada
        self.assertEqual(segs[-1]["tomada"], ultima)
        self.assertGreaterEqual(sum(1 for t in a.tomadas if t["tipo"] == "regravacao"), 2)
        salvar_resultado("cenario_retomadas", json_normal({"segmentos": segs, "tomadas": a.tomadas}))

    def test_previa_nao_altera_estado(self):
        if not hasattr(al.ReadingAligner, "prever"):
            self.skipTest("prever() ainda nao implementado")
        _t, _k, unidades = al.preparar_referencia([ROTEIRO])
        ref = al.ReadingAligner(unidades)
        com_previa = al.ReadingAligner(unidades)
        fala = _palavras("Naquela noite o vigia caminhou pelos corredores escuros do armazém", 1.0)
        for i, w in enumerate(fala):
            ref.alimentar([w])
            com_previa.alimentar([w])
            antes = copy.deepcopy(com_previa.exportar())
            pend = copy.deepcopy(com_previa.pendentes)
            com_previa.prever(fala[i + 1:i + 4])
            self.assertEqual(antes, com_previa.exportar())
            self.assertEqual(pend, com_previa.pendentes)
        ref.finalizar()
        com_previa.finalizar()
        self.assertEqual(ref.exportar(), com_previa.exportar())
        self.assertEqual(al.compor_montagem(ref, 30.0), al.compor_montagem(com_previa, 30.0))


class PreviaVisual(unittest.TestCase):
    def setUp(self):
        if not hasattr(al.ReadingAligner, "prever"):
            self.skipTest("prever() ainda nao implementado")
        _t, _k, unidades = al.preparar_referencia([ROTEIRO])
        self.a = al.ReadingAligner(unidades)
        for w in _palavras("Naquela noite o vigia caminhou", 1.0):
            self.a.alimentar([w])

    def test_antecipa_com_provisorias(self):
        base = self.a.prever([])  # so as 2 palavras retidas pelo lookahead
        self.assertEqual(base, 5)
        self.assertEqual(self.a.cursor, 3)
        prov = _palavras("pelos corredores escuros", 3.0)
        self.assertEqual(self.a.prever(prov), 8)

    def test_silencio_nao_avanca(self):
        self.a.finalizar()
        self.assertIsNone(self.a.prever([]))

    def test_divergencia_e_baixa_confianca_nao_avancam(self):
        self.a.finalizar()
        self.assertIsNone(self.a.prever(_palavras("banana laranja", 3.0)))
        self.assertIsNone(self.a.prever(_palavras("pelos corredores", 3.0, p=0.2)))

    def test_limite_de_avanco(self):
        self.a.finalizar()
        prov = _palavras("pelos corredores escuros do armazém abandonado procurando a origem do barulho", 3.0)
        self.assertEqual(self.a.prever(prov, max_avanco=8), self.a.cursor + 8)


class AcompanhamentoRapido(unittest.TestCase):
    def setUp(self):
        _t, _k, unidades = al.preparar_referencia([ROTEIRO])
        self.ref = [u["n"] for u in unidades]

    def test_avanca_em_continuidade_com_janela_sobreposta(self):
        janela = _palavras("o vigia caminhou pelos corredores", 1.0)  # repete trecho ja lido
        pos, tempos = al.acompanhar_continuidade(self.ref, 3, janela)
        self.assertEqual(pos, 7)  # "corredores" e a unidade 6
        self.assertEqual(sorted(tempos), [3, 4, 5, 6])

    def test_nao_salta_para_longe_nem_para_tras(self):
        self.assertEqual(al.acompanhar_continuidade(self.ref, 3, _palavras("prateleiras vazias", 1.0))[0], 3)
        self.assertEqual(al.acompanhar_continuidade(self.ref, 10, _palavras("Naquela noite o", 1.0))[0], 10)

    def test_sem_palavras_ou_ruido_nao_avanca(self):
        self.assertEqual(al.acompanhar_continuidade(self.ref, 3, [])[0], 3)
        self.assertEqual(al.acompanhar_continuidade(self.ref, 3, _palavras("obrigado", 1.0))[0], 3)
        self.assertEqual(al.acompanhar_continuidade(self.ref, 3, _palavras("vigia caminhou", 1.0, p=0.1))[0], 3)

    def test_limite_de_avanco(self):
        longa = _palavras("o vigia caminhou pelos corredores escuros do armazém abandonado procurando a origem "
                          "do barulho metálico", 1.0)
        self.assertEqual(al.acompanhar_continuidade(self.ref, 2, longa, avanco=12)[0], 14)


class ParametrosAprovados(unittest.TestCase):
    """O reconhecimento ao vivo (fonte da montagem aprovada) nao muda."""

    def test_parametros_ao_vivo(self):
        fonte = WORKER.read_text(encoding="utf-8")
        self.assertIn('MODELO = "large-v3-turbo"', fonte)
        self.assertRegex(fonte, r"\nINTERVALO_DECODIFICACAO = 0\.8\n")
        self.assertRegex(fonte, r"\nJANELA_MAXIMA = 12\.0\n")
        bloco = re.search(r"parametros = \{(.*?)\}", fonte, re.S).group(1)
        for trecho in ('"language": "pt"', '"beam_size": 5', '"word_timestamps": True',
                       '"vad_filter": True', '"condition_on_previous_text": False',
                       '"hotwords": HOTWORDS_PADRAO'):
            self.assertIn(trecho, bloco)


if __name__ == "__main__":
    unittest.main(verbosity=2)
