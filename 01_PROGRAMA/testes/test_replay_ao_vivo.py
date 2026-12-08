# -*- coding: utf-8 -*-
"""
Replay DETERMINISTICO do caminho ao vivo (fonte da montagem aprovada).

Envia o WAV aprovado ao trabalhador reconhecedor_tempo_real.py em blocos
fixos de 0,8 s e espera cada decodificacao antes do bloco seguinte, de modo
que o resultado nao dependa do tempo real nem da carga da maquina.

1a execucao: grava a referencia em testes/resultados/replay_referencia.json.
Execucoes seguintes: as palavras confirmadas (texto e tempos) devem ser
IDENTICAS a referencia.

Usa a GPU (um unico modelo). Executar com o Python do aplicativo:
  01_PROGRAMA\\.venv\\Scripts\\python.exe -m unittest testes\\test_replay_ao_vivo.py -v
"""

import json
import os
import queue
import struct
import subprocess
import threading
import unittest
import wave
from datetime import datetime
from pathlib import Path

PASTA_PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ = PASTA_PROGRAMA.parent
PYTHON_REC = RAIZ / "02_FERRAMENTAS" / "venv_reconhecimento" / "Scripts" / "python.exe"
WORKER = PASTA_PROGRAMA / "reconhecimento" / "reconhecedor_tempo_real.py"
WAV = (RAIZ / "04_PROJETOS" / "trabalhadores_noturnos_teste_c6138a51" / "gravacoes"
       / "audio_20261207_213424.wav")
RESULTADOS = Path(__file__).resolve().parent / "resultados"
REFERENCIA = RESULTADOS / "replay_referencia.json"
BLOCO = 38400  # 0,8 s a 48 kHz


def executar_replay():
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP")}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen([str(PYTHON_REC), "-u", str(WORKER)], cwd=str(WORKER.parent), env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    eventos = queue.Queue()

    def ler():
        for linha in proc.stdout:
            try:
                eventos.put(json.loads(linha.decode("utf-8")))
            except ValueError:
                pass
    threading.Thread(target=ler, daemon=True).start()

    def enviar(tipo, dados):
        proc.stdin.write(tipo + struct.pack("<I", len(dados)) + dados)
        proc.stdin.flush()

    def comando(cmd, **extra):
        enviar(b"C", json.dumps({"cmd": cmd, **extra}).encode("utf-8"))

    def esperar(nome, timeout=180):
        while True:
            m = eventos.get(timeout=timeout)
            if m.get("evento") == "erro" and m.get("fatal"):
                raise RuntimeError(m.get("texto"))
            if m.get("evento") == nome:
                return m

    try:
        pronto = esperar("pronto")
        confirmadas, provisorios = [], []
        comando("iniciar")
        esperar("estado")
        with wave.open(str(WAV), "rb") as w:
            while True:
                dados = w.readframes(BLOCO)
                if not dados:
                    break
                enviar(b"A", dados)
                if len(dados) // 2 == BLOCO:  # bloco completo -> uma decodificacao
                    m = esperar("palavras")
                    confirmadas.extend(m["palavras"])
                    provisorios.append(m["provisorio"])
        comando("encerrar", id="replay")
        while True:
            m = eventos.get(timeout=120)
            if m.get("evento") == "palavras":
                confirmadas.extend(m["palavras"])
            elif m.get("evento") == "fluxo_encerrado":
                break
        comando("sair")
        proc.stdin.close()
        proc.wait(30)
    finally:
        if proc.poll() is None:
            proc.kill()
    return {"dispositivo": pronto.get("dispositivo"), "palavras": confirmadas, "provisorios": provisorios}


class ReplayAoVivo(unittest.TestCase):
    def test_replay_identico(self):
        if not (PYTHON_REC.is_file() and WAV.is_file()):
            self.skipTest("ambiente de reconhecimento ou WAV aprovado indisponivel")
        resultado = executar_replay()
        RESULTADOS.mkdir(parents=True, exist_ok=True)
        rotulo = os.environ.get("REGRESSAO_ROTULO", "execucao")
        destino = RESULTADOS / f"replay_{rotulo}_{datetime.now():%Y%m%d_%H%M%S}.json"
        destino.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nReplay salvo em {destino} ({len(resultado['palavras'])} palavras, {resultado['dispositivo']})")
        self.assertEqual(resultado["dispositivo"], "cuda")
        if not REFERENCIA.is_file():
            REFERENCIA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Referencia criada: {REFERENCIA}")
            return
        referencia = json.loads(REFERENCIA.read_text(encoding="utf-8"))
        self.assertEqual(resultado["palavras"], referencia["palavras"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
