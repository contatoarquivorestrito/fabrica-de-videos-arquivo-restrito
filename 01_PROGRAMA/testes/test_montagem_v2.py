# -*- coding: utf-8 -*-
"""
Testes da montagem V2 com audio SINTETICO deterministico (rajadas de ruido
no lugar das palavras, silencio digital, respiracao fraca). Cobre: retomada
imediata colada, retomada apos silencio, 3 tentativas, palavra interrompida,
fala fora do roteiro, palavra nao reconhecida (falada x omitida), troca,
respiracao, tempos do reconhecedor com pausa absorvida, fragmento isolado,
continuidade entre sessoes e "nunca sobrescrever".

  01_PROGRAMA\\.venv\\Scripts\\python.exe -m unittest testes\\test_montagem_v2.py -v
"""

import random
import sys
import tempfile
import unittest
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import montagem_v2 as v2  # noqa: E402

TAXA = 16000
REF = ["casa", "porta", "janela", "mesa", "cadeira", "livro", "caneta", "papel", "quadro", "relogio",
       "tapete", "sofa", "cama", "armario", "espelho", "lampada", "cortina", "vaso", "prato", "copo"]
PONT = [""] * len(REF)


def audio(eventos, duracao, seed=1):
    """eventos: [(inicio, fim, amplitude)] -> bytes PCM 16 bits."""
    rnd = random.Random(seed)
    a = array("h", [0]) * int(duracao * TAXA)
    for s, e, amp in eventos:
        for i in range(int(s * TAXA), min(len(a), int(e * TAXA))):
            a[i] = int(rnd.uniform(-amp, amp))
    return a.tobytes()


def gravar(caminho, bruto):
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes(bruto)


FALA = 5600     # ~ -20 dBFS
RESPIRO = 120   # ~ -52 dBFS


def leitura(unidades, inicio, dur=0.30, pausa=0.14):
    """[(u, s, e)] com fala continua (pausa curta entre palavras)."""
    t, out = inicio, []
    for u in unidades:
        out.append((u, round(t, 3), round(t + dur, 3)))
        t += dur + pausa
    return out


def montar(tomadas, extras=(), duracao=None, eventos_extra=(), deslocar_inicio=0.0, segunda=None):
    """tomadas: {id: [(u, s, e)]}. Gera audio com uma rajada por palavra e o
    alinhamento no formato exportado. `deslocar_inicio` simula o Whisper
    incluindo a pausa anterior no inicio da 1a palavra de cada tomada."""
    lidas = [[] for _ in REF]
    eventos = []
    for tomada, itens in tomadas.items():
        for k, (u, s, e) in enumerate(itens):
            eventos.append((s, e, FALA))
            s_rel = s - deslocar_inicio if k == 0 else s
            lidas[u].append([tomada, s_rel, e, 0.95])
    for x in extras:
        eventos.append((x["s"], x["e"], FALA))
    eventos += list(eventos_extra)
    fim = duracao or max(e for _s, e, _a in eventos) + 1.0
    env = v2.Envelope(audio(eventos, fim), TAXA)
    alinhamento = {"lidas": lidas, "extras": list(extras)}
    plano = v2.planejar(alinhamento, env, REF, REF, PONT, segunda)
    v2.definir_cortes(plano["segmentos"])
    return plano, env


def tomada_de(plano, u):
    for seg in plano["segmentos"]:
        if seg["unidade_inicial"] <= u <= seg["unidade_final"]:
            return seg["tomada"]
    return None


def tipos(plano):
    return [r["tipo"] for r in plano["revisao"]]


class MontagemV2(unittest.TestCase):
    def assertCortesEmSilencio(self, plano, env):
        for seg in plano["segmentos"]:
            for t in (seg["corte_inicio"], seg["corte_fim"]):
                self.assertLess(env.nivel(t), env.limiar, f"corte com som em {t}")

    def test_retomada_apos_silencio(self):
        t1 = leitura(range(0, 7), 0.5)               # le 0..6 e erra
        t2 = leitura(range(4, 12), t1[-1][2] + 1.2)  # volta para 4 depois de pausa
        plano, env = montar({1: t1, 2: t2})
        self.assertEqual([tomada_de(plano, u) for u in range(12)], [1] * 4 + [2] * 8)
        seg1 = plano["segmentos"][0]
        self.assertLess(seg1["corte_fim"], t1[4][1], "palavra 4 da tentativa antiga entrou")
        self.assertCortesEmSilencio(plano, env)
        self.assertNotIn("emenda_sem_pausa", tipos(plano))

    def test_tres_tentativas_vale_a_ultima(self):
        t1 = leitura(range(0, 8), 0.5)
        t2 = leitura(range(5, 7), t1[-1][2] + 0.8)
        t3 = leitura(range(5, 9), t2[-1][2] + 0.8)
        t4 = leitura(range(5, 14), t3[-1][2] + 0.9)
        plano, env = montar({1: t1, 2: t2, 3: t3, 4: t4})
        self.assertEqual({tomada_de(plano, u) for u in range(5, 14)}, {4})
        self.assertEqual(len(plano["segmentos"]), 2)
        self.assertCortesEmSilencio(plano, env)

    def test_retomada_imediata_colada_e_sinalizada(self):
        t1 = leitura(range(0, 6), 0.5)
        colado = t1[-1][2] + 0.02                     # sem pausa nenhuma
        t2 = leitura(range(3, 10), colado)
        plano, env = montar({1: t1, 2: t2})
        self.assertEqual(tomada_de(plano, 3), 2)
        self.assertIn("emenda_sem_pausa", tipos(plano))

    def test_palavra_interrompida_nao_entra(self):
        t1 = leitura(range(0, 5), 0.5)
        meia = (t1[-1][2] + 0.14, t1[-1][2] + 0.26, FALA)  # "cane-" interrompida
        t2 = leitura(range(2, 10), meia[1] + 0.9)
        plano, env = montar({1: t1, 2: t2}, eventos_extra=[meia])
        seg1 = plano["segmentos"][0]
        self.assertLess(seg1["corte_fim"], t1[2][1])
        for seg in plano["segmentos"]:
            self.assertFalse(seg["corte_inicio"] < meia[1] and seg["corte_fim"] > meia[0],
                             "fragmento interrompido dentro da montagem")
        self.assertCortesEmSilencio(plano, env)

    def test_fala_fora_do_roteiro_sinalizada(self):
        t1 = leitura(range(0, 10), 0.5)
        extra = {"w": "Porra", "s": 2.0, "e": 2.08, "unidade": 4, "tomada": 1}
        plano, _env = montar({1: t1}, extras=[extra])
        self.assertIn("fala_fora_do_roteiro", tipos(plano))
        self.assertEqual(len(plano["segmentos"]), 1, "nao deve cortar dentro da tomada")

    def test_palavra_nao_reconhecida_falada_x_omitida(self):
        t1 = leitura(range(0, 12), 0.5)
        sem7 = [x for x in t1 if x[0] != 7]
        falada = [{"w": "papel", "s": t1[7][1], "e": t1[7][2]}]
        plano, _ = montar({1: sem7}, segunda=falada)
        self.assertEqual(tipos(plano), ["nao_detectada_ao_vivo"])
        plano, _ = montar({1: sem7}, segunda=[])
        self.assertEqual(tipos(plano), ["possivel_omissao"])
        self.assertEqual(len(plano["segmentos"]), 1, "lacuna nao vira corte nem palavra de outra tentativa")

    def test_troca_de_palavra(self):
        t1 = leitura(range(0, 10), 0.5)
        sem4 = [x for x in t1 if x[0] != 4]
        extra = {"w": "banco", "s": t1[4][1], "e": t1[4][2], "unidade": 4, "tomada": 1}
        plano, _ = montar({1: sem4}, extras=[extra], segunda=[])
        self.assertEqual(tipos(plano), ["troca"])

    def test_nao_mistura_palavra_antiga_na_tentativa_nova(self):
        # V1 pegava a unidade ausente da tentativa nova numa tentativa antiga
        t1 = leitura(range(0, 9), 0.5)
        t2 = [x for x in leitura(range(3, 14), t1[-1][2] + 1.0) if x[0] != 6]
        plano, _ = montar({1: t1, 2: t2}, segunda=[])
        self.assertEqual({tomada_de(plano, u) for u in range(3, 14)}, {2})
        self.assertEqual(len(plano["segmentos"]), 2)

    def test_respiracao_antes_da_fala_preservada(self):
        t1 = leitura(range(0, 8), 1.2)
        respiro = (0.70, 1.00, RESPIRO)
        plano, env = montar({1: t1}, eventos_extra=[respiro])
        self.assertLessEqual(plano["segmentos"][0]["corte_inicio"], respiro[0] + 0.01)

    def test_inicio_do_whisper_com_pausa_absorvida(self):
        t1 = leitura(range(0, 6), 0.5)
        frag = (t1[-1][2] + 0.14, t1[-1][2] + 0.40, FALA)   # fala abandonada
        t2 = leitura(range(3, 10), frag[1] + 0.95)
        # o reconhecedor diz que a 1a palavra da tentativa 2 comeca 0,9 s antes
        plano, env = montar({1: t1, 2: t2}, eventos_extra=[frag], deslocar_inicio=0.9)
        seg2 = plano["segmentos"][1]
        self.assertGreater(seg2["corte_inicio"], frag[1], "fragmento abandonado entrou no inicio")
        self.assertCortesEmSilencio(plano, env)

    def test_fragmento_isolado_nao_vira_tomada(self):
        t1 = leitura(range(0, 10), 0.5)
        frag = [(11, t1[-1][2] + 0.5, t1[-1][2] + 0.8)]      # "para..." de outra frase
        t2 = frag + leitura(range(13, 18), t1[-1][2] + 2.0)  # salta a 12
        plano, _ = montar({1: t1, 2: t2}, segunda=[])
        self.assertTrue(any(d["unidade"] == 11 for d in plano["descartes"]))
        self.assertIsNone(tomada_de(plano, 11) if tomada_de(plano, 11) == 2 else None)

    def test_continuidade_entre_sessoes_e_nunca_sobrescreve(self):
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            s1 = leitura(range(0, 10), 0.5)
            s2 = leitura(range(7, 16), 0.6)
            wavs = []
            for nome, itens in (("s1", s1), ("s2", s2)):
                bruto = audio([(s, e, FALA) for _u, s, e in itens], itens[-1][2] + 1.0)
                gravar(pasta / f"{nome}.wav", bruto)
                wavs.append(pasta / f"{nome}.wav")
            lid1 = [[] for _ in REF]
            lid2 = [[] for _ in REF]
            for u, s, e in s1:
                lid1[u].append([1, s, e, 0.95])
            for u, s, e in s2:
                lid2[u].append([1, s, e, 0.95])
            sessoes = [{"wav": wavs[0], "alinhamento": {"lidas": lid1}, "paragrafos": [" ".join(REF)]},
                       {"wav": wavs[1], "alinhamento": {"lidas": lid2}, "paragrafos": [" ".join(REF)]}]
            saida = pasta / "consolidado.wav"
            saida.write_bytes(b"existente")
            r = v2.consolidar(sessoes, 0, saida)
            self.assertEqual(saida.read_bytes(), b"existente", "arquivo existente foi sobrescrito")
            self.assertNotEqual(Path(r["arquivo"]), saida)
            donos = [(Path(s["wav"]).stem, s["unidade_inicial"], s["unidade_final"]) for s in r["segmentos"]]
            self.assertEqual(donos, [("s1", 0, 6), ("s2", 7, 15)])
            self.assertLess(r["segmentos"][0]["corte_fim"], s1[7][1])


if __name__ == "__main__":
    unittest.main()
