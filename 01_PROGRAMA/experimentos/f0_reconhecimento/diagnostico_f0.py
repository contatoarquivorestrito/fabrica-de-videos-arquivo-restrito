# -*- coding: utf-8 -*-
"""
F0 - Orquestrador do diagnostico. Cada caso roda em processo independente,
com tempo-limite. Registra saida, pilhas (faulthandler), VRAM e resultado em
02_FERRAMENTAS\\F0_INSTALACAO\\diagnostico\\<data>\\.

Uso: venv_reconhecimento\\Scripts\\python.exe diagnostico_f0.py
        --audio A.wav [--casos ...] [--limite 300]
"""

import argparse
import json
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import ambiente_reconhecimento as amb  # noqa: E402

CASOS = ["base_cpu_sem_vad", "base_gpu_sem_vad", "vad_isolado",
         "base_cpu_com_vad", "base_gpu_com_vad"]


def vram_mb():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used",
                            "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return int(r.stdout.strip())
    except Exception:
        return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--audio", required=True)
    p.add_argument("--casos", nargs="*", default=CASOS)
    p.add_argument("--limite", type=float, default=300)
    a = p.parse_args()

    pasta = amb.PASTA_RESULTADOS / "diagnostico" / \
        datetime.now().strftime("%Y%m%d_%H%M%S")
    pasta.mkdir(parents=True, exist_ok=False)
    resumo = []
    for caso in a.casos:
        log = pasta / f"{caso}.log"
        base = vram_mb()
        picos = []
        parar = threading.Event()

        def amostrar():
            while not parar.is_set():
                v = vram_mb()
                if v is not None:
                    picos.append(v)
                parar.wait(0.5)

        amostrador = threading.Thread(target=amostrar, daemon=True)
        amostrador.start()
        t0 = time.perf_counter()
        with open(log, "w", encoding="utf-8") as f:
            proc = subprocess.Popen(
                [sys.executable, "-u", "-X", "faulthandler",
                 str(AQUI / "diag_caso.py"), caso, a.audio, str(a.limite)],
                cwd=str(AQUI), stdout=f, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                codigo = proc.wait(timeout=a.limite)
                estado = "OK" if codigo == 0 else f"ERRO (codigo {codigo})"
            except subprocess.TimeoutExpired:
                estado = f"TRAVOU (tempo-limite {a.limite:.0f} s)"
                # Encerra somente a arvore deste caso (iniciador do venv +
                # o python real que ele abriu).
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                               capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                proc.wait()
        parar.set()
        amostrador.join()
        duracao = time.perf_counter() - t0
        texto = log.read_text(encoding="utf-8", errors="replace")
        resultado = next((l for l in texto.splitlines()
                          if l.startswith("RESULTADO")), None)
        marcos = [l for l in texto.splitlines() if l.startswith("[")]
        item = {"caso": caso, "estado": estado,
                "duracao_s": round(duracao, 1),
                "vram_base_mb": base,
                "vram_pico_mb": max(picos) if picos else None,
                "ultimo_marco": marcos[-1] if marcos else None,
                "resultado": resultado, "log": str(log)}
        resumo.append(item)
        print(f"{caso:18} {estado:28} {duracao:6.1f}s | VRAM {base}->"
              f"{item['vram_pico_mb']} MB | ultimo: "
              f"{(marcos[-1][:70] if marcos else '-')}", flush=True)
        if resultado:
            print("    ", resultado[:200], flush=True)
        time.sleep(2)
    (pasta / "resumo.json").write_text(
        json.dumps(resumo, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Registros em:", pasta, flush=True)


if __name__ == "__main__":
    main()
