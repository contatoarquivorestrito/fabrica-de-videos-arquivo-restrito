# -*- coding: utf-8 -*-
"""
Aceitacao da montagem V3 (Motor C) - os 8 casos obrigatorios, com audio
SINTETICO deterministico: cada palavra e uma rajada de som; fragmentos,
silabas soltas e comentarios fora do roteiro sao rajadas SEM palavra (e o que
o alinhamento por gramatica produz para eles). Verifica a SELECAO POSITIVA:
o audio usado contem apenas as palavras da ultima tentativa valida.

  01_PROGRAMA\\.venv\\Scripts\\python.exe -m unittest testes\\test_montagem_v3.py -v
"""

import random
import sys
import tempfile
import unittest
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import montagem_v3 as v3  # noqa: E402

TAXA = 16000
FALA = 5600
RESPIRO = 120


def gerar_wav(pasta, eventos, duracao, nome="sessao.wav"):
    rnd = random.Random(7)
    a = array("h", [0]) * int(duracao * TAXA)
    for s, e, amp in eventos:
        for i in range(int(s * TAXA), min(len(a), int(e * TAXA))):
            a[i] = int(rnd.uniform(-amp, amp))
    caminho = Path(pasta) / nome
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes(a.tobytes())
    return caminho


class Cena:
    """Monta uma gravacao: fala(palavras) com tempos, sons sem palavra, pausas."""

    def __init__(self):
        self.t = 1.0
        self.eventos = []
        self.palavras = []   # o que o alinhamento definitivo devolve
        self.marcas = {}     # rotulo -> (s, e) de sons que NAO podem entrar

    def fala(self, texto, dur=0.30, pausa=0.14):
        for w in texto.split():
            self.eventos.append((self.t, self.t + dur, FALA))
            self.palavras.append({"w": w, "s": round(self.t, 3), "e": round(self.t + dur, 3), "p": 0.95})
            self.t += dur + pausa
        return self

    def som(self, rotulo, dur, pausa=0.14, amp=FALA):
        self.eventos.append((self.t, self.t + dur, amp))
        self.marcas[rotulo] = (self.t, self.t + dur)
        self.t += dur + pausa
        return self

    def pausa(self, s):
        self.t += s
        return self

    def montar(self, roteiro, pasta):
        wav = gerar_wav(pasta, self.eventos, self.t + 1.0)
        definitivo = {"modelo": "sintetico", "relatos": {"0": {"palavras": self.palavras}}}
        r = v3.montar_sessao(wav, [{"indice": 0, "paragrafos": [roteiro]}], definitivo, gravar=True)
        r.pop("_env", None)
        return r


def usado(r, s, e):
    """Fracao de [s, e] que entra no audio montado."""
    total = 0.0
    for seg in r["segmentos"]:
        total += max(0.0, min(e, seg["corte_fim"]) - max(s, seg["corte_inicio"]))
    return total / (e - s)


def tomadas_por_unidade(r):
    return {u: seg["tomada"] for seg in r["segmentos"] for u in range(seg["unidade_inicial"], seg["unidade_final"] + 1)}


def tempo_da(cena, ordem, palavra):
    vistas = [w for w in cena.palavras if w["w"] == palavra]
    return vistas[ordem]["s"], vistas[ordem]["e"]


class AceitacaoV3(unittest.TestCase):
    ROTEIRO = "A casa estava vazia. O imóvel era antigo."

    def setUp(self):
        self._pasta = tempfile.TemporaryDirectory()
        self.pasta = self._pasta.name

    def tearDown(self):
        self._pasta.cleanup()

    def verificar_texto_final(self, r, n_unidades):
        donos = tomadas_por_unidade(r)
        self.assertEqual(sorted(donos), list(range(n_unidades)), "toda palavra do roteiro aparece uma vez")
        unidades = [u for seg in r["segmentos"] for u in range(seg["unidade_inicial"], seg["unidade_final"] + 1)]
        self.assertEqual(len(unidades), len(set(unidades)), "nenhuma palavra repetida")
        self.assertTrue(Path(r["montagem"]).is_file())

    # 1. silabas incompletas: "A casa estava vazia. O imó... O imóvel era antigo."
    def test_1_silaba_incompleta(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6).fala("o").som("imo", 0.12).pausa(0.7)
        c.fala("o imóvel era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        self.assertEqual(usado(r, *c.marcas["imo"]), 0.0)
        o_antigo = tempo_da(c, 0, "o")
        self.assertEqual(usado(r, *o_antigo), 0.0, "o 'O' da tentativa abandonada nao entra")
        self.assertEqual(usado(r, *tempo_da(c, 1, "o")), 1.0, "o 'O' da tentativa nova entra inteiro")

    # 2. comentario fora do roteiro entre tentativas
    def test_2_comentario_fora_do_roteiro(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6).fala("o imóvel").pausa(0.4)
        c.som("comentario", 1.4).pausa(0.6).fala("o imóvel era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        self.assertEqual(usado(r, *c.marcas["comentario"]), 0.0)

    # 3. palavras aleatorias antes do recomeco (colado ao fim da tentativa velha)
    def test_3_palavras_aleatorias_antes_do_recomeco(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6).fala("o imóvel").som("ha", 0.25).som("espera", 0.4)
        c.pausa(0.5).fala("o imóvel era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        self.assertEqual(usado(r, *c.marcas["ha"]), 0.0)
        self.assertEqual(usado(r, *c.marcas["espera"]), 0.0)

    # 4. varias tentativas: vale a ultima completa
    def test_4_varias_tentativas(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6)
        c.fala("o imóvel").pausa(0.8).fala("o imóvel era").pausa(0.8).fala("o imóvel era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        for ordem in (0, 1):
            self.assertEqual(usado(r, *tempo_da(c, ordem, "imóvel")), 0.0)
        self.assertEqual(usado(r, *tempo_da(c, 2, "imóvel")), 1.0)

    # 5. preservar a frase anterior (lida uma vez, antes das retomadas)
    def test_5_preserva_frase_anterior(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6).fala("o imó").pausa(0.7).fala("o imóvel era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        for w in ("a", "casa", "estava", "vazia"):
            self.assertEqual(usado(r, *tempo_da(c, 0, w)), 1.0, w)

    # 6. recomeco no meio da frase: "entrou depressa... entrou lentamente" -> "entrou lentamente"
    def test_6_recomeco_no_meio_da_frase(self):
        roteiro = "O gato entrou lentamente na sala."
        c = Cena().fala("o gato entrou").som("depressa", 0.45).pausa(0.7).fala("entrou lentamente na sala")
        r = c.montar(roteiro, self.pasta)
        self.verificar_texto_final(r, 6)
        self.assertEqual(usado(r, *c.marcas["depressa"]), 0.0)
        self.assertEqual(usado(r, *tempo_da(c, 0, "entrou")), 0.0, "'entrou' da tentativa errada nao entra")
        self.assertEqual(usado(r, *tempo_da(c, 1, "entrou")), 1.0)
        self.assertEqual(usado(r, *tempo_da(c, 0, "gato")), 1.0, "o inicio da frase e preservado")

    # 7. recomeco imediato SEM silencio: o fragmento colado e cortado no vale e sinalizado
    def test_7_recomeco_sem_silencio(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6).fala("o").som("imo", 0.12, pausa=0.03)  # vale curto (< 90 ms): mesma ilha
        c.fala("o imóvel era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        self.assertLess(usado(r, *c.marcas["imo"]), 0.5)
        self.assertGreaterEqual(usado(r, *tempo_da(c, 1, "o")), 0.8)
        self.assertTrue(any(x["tipo"] in ("emenda_sem_pausa", "corte_com_som") for x in r["revisao"]),
                        "emenda insegura sinalizada")

    # 8. repeticao intencional do roteiro e preservada
    def test_8_repeticao_intencional(self):
        roteiro = "Não, não, não aceito isso."
        c = Cena().fala("não não não aceito isso")
        r = c.montar(roteiro, self.pasta)
        self.verificar_texto_final(r, 5)
        self.assertEqual(len(r["segmentos"]), 1)
        for ordem in range(3):
            self.assertEqual(usado(r, *tempo_da(c, ordem, "não")), 1.0)

    # extra: hesitacao DENTRO de uma leitura continua e retirada (selecao positiva)
    def test_hesitacao_interna_retirada(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6).fala("o imóvel").som("hesitacao", 0.35).fala("era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        self.assertEqual(usado(r, *c.marcas["hesitacao"]), 0.0)
        self.assertEqual(len(r["removidos"]), 1)

    # extra: respiracao fraca dentro do trecho e mantida
    def test_respiracao_mantida(self):
        c = Cena().fala("a casa estava vazia").pausa(0.3).som("respiro", 0.35, amp=RESPIRO).pausa(0.1)
        c.fala("o imóvel era antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.verificar_texto_final(r, 8)
        self.assertEqual(r["removidos"], [])

    # extra: som sem palavra onde FALTA palavra do roteiro e mantido e sinalizado (nunca perde texto)
    def test_palavra_nao_reconhecida_mantida(self):
        c = Cena().fala("a casa estava vazia").pausa(0.6).fala("o imóvel").som("era_nao_reconhecida", 0.3)
        c.fala("antigo")
        r = c.montar(self.ROTEIRO, self.pasta)
        self.assertEqual(usado(r, *c.marcas["era_nao_reconhecida"]), 1.0)
        self.assertTrue(any(x["tipo"] == "som_sem_palavra" for x in r["revisao"]))

    # extra: nunca sobrescreve
    def test_nunca_sobrescreve(self):
        c = Cena().fala("a casa estava vazia o imóvel era antigo")
        r1 = c.montar(self.ROTEIRO, self.pasta)
        r2 = c.montar(self.ROTEIRO, self.pasta)
        self.assertNotEqual(r1["montagem"], r2["montagem"])
        self.assertTrue(Path(r1["montagem"]).is_file() and Path(r2["montagem"]).is_file())


if __name__ == "__main__":
    unittest.main()
