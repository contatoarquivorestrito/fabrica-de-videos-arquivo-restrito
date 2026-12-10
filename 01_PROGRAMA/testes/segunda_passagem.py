# -*- coding: utf-8 -*-
"""
Segunda passagem (somente leitura) sobre gravacoes existentes, usando o
MESMO reconhecedor principal (comando "arquivo" do reconhecedor_tempo_real.py,
large-v3-turbo, beam 5, contexto do arquivo inteiro). O resultado vai para
testes/resultados/segunda_passagem_<audio>.json (cache). Nenhuma gravacao e
alterada.

  01_PROGRAMA\\.venv\\Scripts\\python.exe testes\\segunda_passagem.py <wav> [<wav> ...]
"""

import json
import os
import queue
import struct
import subprocess
import sys
import threading
from pathlib import Path

PASTA_PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ = PASTA_PROGRAMA.parent
PYTHON_REC = RAIZ / "02_FERRAMENTAS" / "venv_reconhecimento" / "Scripts" / "python.exe"
WORKER = PASTA_PROGRAMA / "reconhecimento" / "reconhecedor_tempo_real.py"
RESULTADOS = Path(__file__).resolve().parent / "resultados"


def caminho_cache(wav):
    return RESULTADOS / f"segunda_passagem_{Path(wav).stem}.json"


def transcrever(wavs, usar_cache=True):
    """Devolve {wav: [palavras]} (formato do reconhecedor: w, s, e, p)."""
    saida, faltam = {}, []
    for wav in wavs:
        cache = caminho_cache(wav)
        if usar_cache and cache.is_file():
            saida[str(wav)] = json.loads(cache.read_text(encoding="utf-8"))["palavras"]
        else:
            faltam.append(wav)
    if not faltam:
        return saida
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

    def comando(cmd, **extra):
        dados = json.dumps({"cmd": cmd, **extra}).encode("utf-8")
        proc.stdin.write(b"C" + struct.pack("<I", len(dados)) + dados)
        proc.stdin.flush()

    def esperar(nome, timeout=300):
        while True:
            m = eventos.get(timeout=timeout)
            if m.get("evento") == "erro" and m.get("fatal"):
                raise RuntimeError(m.get("texto"))
            if m.get("evento") == nome:
                return m
    try:
        esperar("pronto")
        RESULTADOS.mkdir(parents=True, exist_ok=True)
        for wav in faltam:
            comando("arquivo", id=str(wav), caminho=str(wav))
            m = esperar("arquivo_resultado")
            if m.get("erro"):
                raise RuntimeError(m["erro"])
            caminho_cache(wav).write_text(json.dumps(
                {"arquivo": str(wav), "tempo_s": m.get("tempo_s"), "modelo": m.get("modelo"),
                 "palavras": m["palavras"]}, ensure_ascii=False, indent=1), encoding="utf-8")
            saida[str(wav)] = m["palavras"]
            print(f"segunda passagem: {Path(wav).name} ({len(m['palavras'])} palavras, {m.get('tempo_s')} s)")
        comando("sair")
        proc.stdin.close()
        proc.wait(30)
    finally:
        if proc.poll() is None:
            proc.kill()
    return saida


class Trabalhador:
    """Reconhecedor principal em processo separado, para os comandos
    "trechos" (refino dos tempos nas emendas da montagem V2)."""

    def __init__(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP")}
        env["PYTHONIOENCODING"] = "utf-8"
        self.proc = subprocess.Popen([str(PYTHON_REC), "-u", str(WORKER)], cwd=str(WORKER.parent), env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.eventos = queue.Queue()
        threading.Thread(target=self._ler, daemon=True).start()
        self._esperar("pronto")

    def _ler(self):
        for linha in self.proc.stdout:
            try:
                self.eventos.put(json.loads(linha.decode("utf-8")))
            except ValueError:
                pass

    def _esperar(self, nome, timeout=300):
        while True:
            m = self.eventos.get(timeout=timeout)
            if m.get("evento") == "erro" and m.get("fatal"):
                raise RuntimeError(m.get("texto"))
            if m.get("evento") == nome:
                return m

    def _comando(self, cmd, **extra):
        dados = json.dumps({"cmd": cmd, **extra}).encode("utf-8")
        self.proc.stdin.write(b"C" + struct.pack("<I", len(dados)) + dados)
        self.proc.stdin.flush()

    def refinador(self, wav):
        def refinar(janelas):
            self._comando("trechos", id=str(wav), caminho=str(Path(wav).resolve()), janelas=janelas)
            m = self._esperar("trechos_resultado")
            if m.get("erro"):
                raise RuntimeError(m["erro"])
            return m["janelas"]
        return refinar

    def fechar(self):
        try:
            self._comando("sair")
            self.proc.stdin.close()
            self.proc.wait(30)
        finally:
            if self.proc.poll() is None:
                self.proc.kill()


if __name__ == "__main__":
    transcrever([Path(a).resolve() for a in sys.argv[1:]])
