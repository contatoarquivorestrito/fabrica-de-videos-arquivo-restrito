# -*- coding: utf-8 -*-
"""
Testes da continuidade persistente (continuidade.py) - sem Qt, sem GPU.
Usa somente arquivos sinteticos em pasta temporaria.

  01_PROGRAMA\\.venv\\Scripts\\python.exe -m unittest testes\\test_continuidade.py -v
"""

import hashlib
import json
import math
import sys
import tempfile
import unittest
import wave
from array import array
from pathlib import Path

PASTA_PROGRAMA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PASTA_PROGRAMA))

import alinhamento_leitura as al  # noqa: E402
import continuidade as ct  # noqa: E402

ROTEIRO = ("Naquela noite o vigia caminhou pelos corredores escuros do armazém abandonado "
           "procurando a origem do barulho metálico que ecoava entre as prateleiras vazias")
TAXA = 48000


def palavras(texto, inicio, passo=0.4):
    return [{"w": w, "s": round(inicio + i * passo, 3), "e": round(inicio + i * passo + 0.32, 3), "p": 0.9}
            for i, w in enumerate(texto.split())]


def gravar_wav(caminho, duracao, freq):
    amostras = array("h", (int(8000 * math.sin(2 * math.pi * freq * i / TAXA)) for i in range(int(duracao * TAXA))))
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes(amostras.tobytes())


def sessao_sintetica(pasta, nome, fala, duracao, freq):
    """Alinhamento e montagem pela logica APROVADA (ReadingAligner + compor_montagem)."""
    _t, _k, unidades = al.preparar_referencia([ROTEIRO])
    a = al.ReadingAligner(unidades)
    for w in fala:
        a.alimentar([w])
    a.finalizar()
    comp = al.compor_montagem(a, duracao)
    wav = Path(pasta) / f"{nome}.wav"
    gravar_wav(wav, duracao, freq)
    lidas = [u for u in range(a.n) if a.lidas[u]]
    return {"wav": str(wav), "duracao_s": duracao, "composicao": json.loads(json.dumps(comp)),
            "alinhamento": json.loads(json.dumps(a.exportar())), "lidas": lidas}


def sha(caminho):
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


class Continuidade(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name)
        _t, _k, unidades = al.preparar_referencia([ROTEIRO])
        self.ref = [u["n"] for u in unidades]
        self.hash = ct.hash_roteiro(self.ref)

    def tearDown(self):
        self.tmp.cleanup()

    def test_tres_sessoes_sobreposicao_e_consolidacao(self):
        s1 = sessao_sintetica(self.pasta, "s1", palavras(
            "Naquela noite o vigia caminhou pelos corredores escuros do", 1.0), 6.0, 220)
        # a 2a sessao recomeca 3 palavras antes (sobreposicao) e continua
        s2 = sessao_sintetica(self.pasta, "s2", palavras(
            "pelos corredores escuros do armazém abandonado procurando a origem", 1.0), 6.0, 440)
        s3 = sessao_sintetica(self.pasta, "s3", palavras(
            "do barulho metálico que ecoava entre as prateleiras vazias", 1.0), 6.0, 880)
        hashes = {s["wav"]: sha(s["wav"]) for s in (s1, s2, s3)}

        arquivo = ct.caminho_arquivo(self.pasta)
        dados = ct.carregar(arquivo)
        entrada = ct.relato(dados, "relato-A", self.hash, len(self.ref))
        self.assertEqual(entrada["estado"], "nao_iniciado")
        for i, s in enumerate((s1, s2)):
            ct.registrar_sessao(entrada, f"id{i}", s["wav"], "x.json", None, s["lidas"], s["duracao_s"], "")
            ct.salvar(arquivo, dados)
            # programa fechado e reaberto: o progresso volta do disco
            dados = ct.carregar(arquivo)
            entrada = ct.relato(dados, "relato-A", self.hash, len(self.ref))
            self.assertEqual(entrada["estado"], "em_andamento")
        self.assertEqual(entrada["proxima_unidade"], max(s2["lidas"]) + 1)
        ct.registrar_sessao(entrada, "id2", s3["wav"], "x.json", None, s3["lidas"], s3["duracao_s"], "")
        self.assertEqual(entrada["estado"], "concluido")

        segs = ct.consolidar([s1, s2, s3])
        # cada unidade aparece uma unica vez e na ordem do roteiro
        cobertas = [u for seg in segs for u in range(seg["unidade_inicial"], seg["unidade_final"] + 1)]
        self.assertEqual(cobertas, sorted(set(cobertas)))
        # trecho lido nas duas primeiras sessoes vem da mais recente (s2)
        for seg in segs:
            if seg["unidade_inicial"] <= 5 <= seg["unidade_final"]:
                self.assertEqual(seg["wav"], s2["wav"])
        self.assertEqual(segs[0]["wav"], s1["wav"])
        self.assertEqual(segs[-1]["wav"], s3["wav"])
        saida = self.pasta / "consolidado.wav"
        dur = ct.renderizar_consolidado(segs, saida)
        self.assertGreater(dur, 3.0)
        # originais intactos
        self.assertEqual(hashes, {s["wav"]: sha(s["wav"]) for s in (s1, s2, s3)})

    def test_segmentos_sem_sobreposicao_ficam_identicos_aos_aprovados(self):
        s1 = sessao_sintetica(self.pasta, "a", palavras("Naquela noite o vigia caminhou pelos", 1.0), 5.0, 220)
        s2 = sessao_sintetica(self.pasta, "b", palavras("corredores escuros do armazém abandonado", 1.0), 5.0, 440)
        segs = ct.consolidar([s1, s2])
        aprovados = [(s["inicio"], s["fim"]) for s in s1["composicao"]["segmentos"] + s2["composicao"]["segmentos"]]
        self.assertEqual([(s["inicio"], s["fim"]) for s in segs], aprovados)

    def test_reiniciar_nao_apaga_e_isola_relatos_e_projetos(self):
        s1 = sessao_sintetica(self.pasta, "r", palavras("Naquela noite o vigia caminhou", 1.0), 4.0, 220)
        arquivo = ct.caminho_arquivo(self.pasta / "projeto1")
        dados = ct.carregar(arquivo)
        e1 = ct.relato(dados, "A", self.hash, len(self.ref))
        ct.registrar_sessao(e1, "x", s1["wav"], "j", None, s1["lidas"], 4.0, "")
        outro = ct.relato(dados, "B", self.hash, len(self.ref))
        self.assertEqual(outro["estado"], "nao_iniciado")
        ct.salvar(arquivo, dados)
        self.assertEqual(ct.relato(ct.carregar(ct.caminho_arquivo(self.pasta / "projeto2")), "A")["estado"],
                         "nao_iniciado")
        ct.reiniciar(e1)
        self.assertEqual(e1["estado"], "nao_iniciado")
        self.assertTrue(e1["sessoes"][0]["descartada"])
        self.assertTrue(Path(s1["wav"]).is_file())

    def test_roteiro_alterado_e_recuperacao_de_queda(self):
        arquivo = ct.caminho_arquivo(self.pasta)
        dados = ct.carregar(arquivo)
        e = ct.relato(dados, "A", self.hash, len(self.ref))
        ct.marcar_em_andamento(e, "viva", "w.wav", 7, range(7))
        self.assertEqual((e["estado"], e["proxima_unidade"]), ("em_andamento", 7))
        ct.salvar(arquivo, dados)
        ct.salvar(arquivo, dados)  # segunda gravacao cria .bak
        arquivo.write_text("{corrompido", encoding="utf-8")
        recuperado = ct.relato(ct.carregar(arquivo), "A")
        self.assertEqual(recuperado["proxima_unidade"], 7)  # veio do .bak
        ct.registrar_sessao(e, "s", "w.wav", "j", None, range(5), 3.0, "")
        self.assertFalse(ct.roteiro_alterado(e, self.hash))
        self.assertTrue(ct.roteiro_alterado(e, ct.hash_roteiro(self.ref + ["novo"])))


if __name__ == "__main__":
    unittest.main(verbosity=2)
