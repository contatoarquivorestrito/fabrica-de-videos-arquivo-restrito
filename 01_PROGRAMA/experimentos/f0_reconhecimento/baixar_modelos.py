# -*- coding: utf-8 -*-
"""
F0 - Download unico dos modelos para 03_MODELOS_IA, com verificacao SHA-256.
Uso: venv_reconhecimento\\Scripts\\python.exe baixar_modelos.py [nomes...]
"""

import hashlib
import json
import sys
import time
from datetime import datetime

import ambiente_reconhecimento as amb

amb.configurar(permitir_download=True)

from huggingface_hub import HfApi, snapshot_download  # noqa: E402


def sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def main():
    nomes = sys.argv[1:] or list(amb.MODELOS)
    api = HfApi()
    manifesto = {"data": datetime.now().isoformat(timespec="seconds"),
                 "modelos": {}}
    for nome in nomes:
        repo = amb.MODELOS[nome]
        destino = amb.caminho_modelo(nome)
        if destino.exists() and any(destino.iterdir()):
            print(f"[{nome}] pasta ja existe, NAO sobrescrita: {destino}")
            continue
        info = api.model_info(repo, files_metadata=True)
        esperado = {s.rfilename: (s.lfs.sha256 if s.lfs else None, s.size)
                    for s in info.siblings}
        print(f"[{nome}] baixando {repo} (revisao {info.sha[:10]}) ...")
        t0 = time.time()
        snapshot_download(repo_id=repo, revision=info.sha,
                          local_dir=str(destino))
        arquivos = {}
        for arq, (hash_esp, tam) in esperado.items():
            caminho = destino / arq
            if not caminho.exists():
                raise RuntimeError(f"[{nome}] faltando {arq}")
            real = sha256(caminho) if hash_esp else None
            if hash_esp and real != hash_esp:
                raise RuntimeError(f"[{nome}] SHA-256 divergente em {arq}")
            arquivos[arq] = {"bytes": caminho.stat().st_size,
                             "sha256": real or "(arquivo pequeno, sem LFS)"}
        total = sum(a["bytes"] for a in arquivos.values())
        manifesto["modelos"][nome] = {
            "repositorio": repo, "revisao": info.sha,
            "licenca": (info.card_data or {}).get("license"),
            "pasta": str(destino), "bytes": total,
            "segundos": round(time.time() - t0, 1), "arquivos": arquivos}
        print(f"[{nome}] OK: {total / 1e6:.0f} MB, SHA-256 conferido, "
              f"{time.time() - t0:.0f} s")
    saida = amb.PASTA_RESULTADOS / \
        f"manifesto_modelos_{datetime.now():%Y%m%d_%H%M%S}.json"
    saida.write_text(json.dumps(manifesto, indent=2, ensure_ascii=False),
                     encoding="utf-8")
    print("Manifesto:", saida)


if __name__ == "__main__":
    main()
