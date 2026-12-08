# -*- coding: utf-8 -*-
"""
Teste de concorrencia na GPU (Fase B3) - somente leitura das gravacoes.

Executar com 01_PROGRAMA\\.venv\\Scripts\\python.exe teste_concorrencia_gpu.py A B A B

Cada rodada envia o WAV aprovado em TEMPO REAL (blocos de 100 ms, como o
app) ao reconhecedor principal; nas rodadas "B" o motor rapido roda junto,
recebendo a mesma copia do audio. Compara inferencia do reconhecedor
principal, VRAM e os cortes da montagem (alinhamento + compor_montagem
aprovados) obtidos com as palavras confirmadas de cada rodada.
"""

import json
import os
import queue
import struct
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ = PROGRAMA.parent
sys.path.insert(0, str(PROGRAMA))
sys.path.insert(0, str(PROGRAMA / "testes"))
import alinhamento_leitura as al  # noqa: E402
import test_regressao_montagem as reg  # noqa: E402

PY = RAIZ / "02_FERRAMENTAS" / "venv_reconhecimento" / "Scripts" / "python.exe"
REC = PROGRAMA / "reconhecimento"
WAV = reg.SESSAO_APROVADA.with_name("audio_20261207_213424.wav")


class Trabalhador:
    def __init__(self, script):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
        env["PYTHONIOENCODING"] = "utf-8"
        self.p = subprocess.Popen([str(PY), "-u", str(REC / script)], cwd=str(REC), env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.eventos = queue.Queue()
        self.todos = []
        threading.Thread(target=self._ler, daemon=True).start()

    def _ler(self):
        for linha in self.p.stdout:
            try:
                m = json.loads(linha.decode("utf-8"))
            except ValueError:
                continue
            self.todos.append(m)
            self.eventos.put(m)

    def enviar(self, tipo, dados):
        self.p.stdin.write(tipo + struct.pack("<I", len(dados)) + dados)
        self.p.stdin.flush()

    def cmd(self, c, **x):
        self.enviar(b"C", json.dumps({"cmd": c, **x}).encode())

    def esperar(self, nome, timeout=180):
        while True:
            m = self.eventos.get(timeout=timeout)
            if m.get("evento") == "erro" and m.get("fatal"):
                raise RuntimeError(m["texto"])
            if m.get("evento") == nome:
                return m

    def fechar(self):
        try:
            self.cmd("sair")
            self.p.stdin.close()
            self.p.wait(20)
        except Exception:
            self.p.kill()


def vram():
    try:
        return int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used",
                                            "--format=csv,noheader,nounits"], text=True).split()[0])
    except Exception:
        return None


def rodada(com_motor):
    principal = Trabalhador("reconhecedor_tempo_real.py")
    principal.esperar("pronto")
    motor = None
    if com_motor:
        motor = Trabalhador("acompanhador_rapido.py")
        motor.esperar("pronto")
    vram_pico = vram()
    for t in [principal] + ([motor] if motor else []):
        t.cmd("iniciar")
    with wave.open(str(WAV), "rb") as w:
        t0, n = time.perf_counter(), 0
        while True:
            d = w.readframes(4800)
            if not d:
                break
            principal.enviar(b"A", d)
            if motor:
                motor.enviar(b"A", d)
            n += 1
            if n % 50 == 0:
                vram_pico = max(vram_pico or 0, vram() or 0)
            time.sleep(max(0.0, t0 + n * 0.1 - time.perf_counter()))
    principal.cmd("encerrar", id="c")
    principal.esperar("fluxo_encerrado", timeout=120)
    for t in [principal] + ([motor] if motor else []):
        t.fechar()
    pal = [m for m in principal.todos if m.get("evento") == "palavras"]
    palavras = [w for m in pal for w in m["palavras"]]
    inf = sorted(m["inferencia_s"] for m in pal if m.get("inferencia_s", 0) > 0.05)
    rap = sorted(m["inferencia_s"] for m in (motor.todos if motor else []) if m.get("evento") == "rapido")

    sessao = json.loads(reg.SESSAO_APROVADA.read_text(encoding="utf-8"))
    projetos = json.loads(reg.PROJETOS.read_text(encoding="utf-8"))
    lista = projetos if isinstance(projetos, list) else projetos.get("projects", projetos.get("projetos", []))
    projeto = next(p for p in lista if p.get("id") == sessao["projeto_id"])
    alinhadores = reg.alinhamento_offline(sessao, projeto, palavras)
    segs = []
    for a in alinhadores.values():
        segs += al.compor_montagem(a, sessao["duracao_s"])["segmentos"]
    med = lambda v: round(v[len(v) // 2], 3) if v else None  # noqa: E731
    return {"motor": com_motor, "n_palavras": len(palavras), "texto": " ".join(w["w"] for w in palavras),
            "inferencia_principal_mediana": med(inf), "inferencia_principal_max": max(inf) if inf else None,
            "inferencia_motor_mediana": med(rap), "eventos_motor": len(rap), "vram_pico_mib": vram_pico,
            "cortes": [(s["tomada"], s["unidade_inicial"], s["unidade_final"], s["inicio"], s["fim"]) for s in segs]}


def main():
    aprovado = json.loads(reg.SESSAO_APROVADA.read_text(encoding="utf-8"))
    cortes_aprovados = [(s["tomada"], s["unidade_inicial"], s["unidade_final"], s["inicio"], s["fim"])
                        for r in aprovado["relatos"] for s in r["composicao"]["segmentos"]]
    resultados = []
    for modo in sys.argv[1:] or ["A", "B"]:
        r = rodada(modo == "B")
        r["cortes_iguais_aprovado"] = [list(c) for c in r["cortes"]] == [list(c) for c in cortes_aprovados]
        resultados.append(r)
        print(json.dumps({k: v for k, v in r.items() if k != "texto"}, ensure_ascii=False), flush=True)
    destino = PROGRAMA / "testes" / "resultados" / f"concorrencia_gpu_{datetime.now():%Y%m%d_%H%M%S}.json"
    destino.write_text(json.dumps({"cortes_aprovados": cortes_aprovados, "rodadas": resultados},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
    print("salvo:", destino)


if __name__ == "__main__":
    main()
