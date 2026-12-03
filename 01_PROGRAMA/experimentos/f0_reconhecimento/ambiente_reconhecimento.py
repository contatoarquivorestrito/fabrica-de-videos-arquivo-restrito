# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - F0 Reconhecimento de fala
Configuracao do ambiente experimental (somente para o processo atual).

- Nao altera PATH, variaveis globais, registro ou drivers do Windows.
- Caches no disco D:, modelos em 03_MODELOS_IA.
- Modo offline do Hugging Face ligado por padrao (nada sai do computador).
- DLLs NVIDIA (cuBLAS/cuDNN) carregadas do proprio venv_reconhecimento
  via os.add_dll_directory, que vale apenas para este processo.

Importar ESTE modulo antes de faster_whisper / ctranslate2.
"""

import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
FERRAMENTAS = RAIZ / "02_FERRAMENTAS"
PASTA_MODELOS = RAIZ / "03_MODELOS_IA" / "whisper"
PASTA_RESULTADOS = FERRAMENTAS / "F0_INSTALACAO"
VENV = FERRAMENTAS / "venv_reconhecimento"

MODELOS = {
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}


def configurar(permitir_download=False):
    """Prepara o processo. Retorna a lista de pastas de DLL adicionadas."""
    cache_hf = FERRAMENTAS / "cache_hf"
    cache_hf.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(cache_hf)
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    os.environ["HF_HUB_OFFLINE"] = "0" if permitir_download else "1"

    if Path(sys.prefix).resolve() != VENV.resolve():
        raise RuntimeError(
            f"Execute com o Python de {VENV} (atual: {sys.prefix})")

    adicionadas = []
    nvidia = VENV / "Lib" / "site-packages" / "nvidia"
    for sub in ("cublas", "cudnn", "cuda_nvrtc", "cuda_runtime"):
        pasta = nvidia / sub / "bin"
        if pasta.is_dir():
            os.add_dll_directory(str(pasta))
            adicionadas.append(str(pasta))
    _precarregar_dlls_nvidia(adicionadas)
    return adicionadas


DLLS_CARREGADAS = []


def _precarregar_dlls_nvidia(pastas):
    """Carrega cuBLAS/cuDNN/NVRTC pelo caminho completo (so neste processo).

    Diagnostico F0: o CTranslate2 carrega cublas64_12.dll sob demanda, pelo
    nome, numa busca que ignora os.add_dll_directory -> "cublas64_12.dll is
    not found". Com as DLLs ja carregadas no processo, a busca as encontra.
    Nao altera PATH nem nenhuma configuracao do Windows.
    """
    import ctypes
    pendentes = [Path(p) / f for p in pastas
                 for f in os.listdir(p) if f.lower().endswith(".dll")]
    # Ordem: dependencias primeiro; repete ate nada mais carregar.
    for _ in range(4):
        restantes = []
        for dll in pendentes:
            try:
                ctypes.WinDLL(str(dll))
                DLLS_CARREGADAS.append(dll.name)
            except OSError:
                restantes.append(dll)
        if not restantes or len(restantes) == len(pendentes):
            pendentes = restantes
            break
        pendentes = restantes
    return pendentes


def caminho_modelo(nome):
    return PASTA_MODELOS / nome


def carregar_audio_16k(caminho):
    """Le um WAV e devolve float32 mono 16 kHz.

    Substitui faster_whisper.audio.decode_audio, que e incompativel com o
    PyAV 19 instalado (parametro 'metadata_errors' removido). Usa soundfile
    + reamostragem por fator inteiro com filtro passa-baixa (numpy).
    """
    import numpy as np
    import soundfile as sf

    dados, taxa = sf.read(str(caminho), dtype="float32", always_2d=True)
    mono = dados.mean(axis=1)
    if taxa == 16000:
        return mono.astype(np.float32)
    if taxa % 16000 != 0:
        raise ValueError(f"Taxa {taxa} Hz nao suportada (use 16/32/48 kHz)")
    fator = taxa // 16000
    # Filtro FIR passa-baixa (sinc com janela de Blackman), corte em 7,6 kHz
    n = 64 * fator + 1
    t = np.arange(n) - (n - 1) / 2
    corte = 7600 / taxa
    h = 2 * corte * np.sinc(2 * corte * t) * np.blackman(n)
    h /= h.sum()
    filtrado = np.convolve(mono, h, mode="same")
    return filtrado[::fator].astype(np.float32)
