# -*- coding: utf-8 -*-
"""
F0 - Diagnostico: executa UM caso de teste isolado, com marcos de etapa.
Chamado por diagnostico_f0.py em processo proprio (python -u -X faulthandler).

Casos: base_cpu_sem_vad | base_gpu_sem_vad | vad_isolado |
       base_cpu_com_vad | base_gpu_com_vad
"""

import faulthandler
import sys
import time

T0 = time.perf_counter()


def marco(texto):
    print(f"[{time.perf_counter() - T0:7.2f}s] {texto}", flush=True)


def main():
    caso, audio_path, limite = sys.argv[1], sys.argv[2], float(sys.argv[3])
    # Se travar, grava a pilha de TODAS as threads antes do tempo-limite.
    faulthandler.dump_traceback_later(max(5.0, limite - 10), repeat=True,
                                      file=sys.stderr)
    marco(f"caso {caso}")

    import ambiente_reconhecimento as amb
    amb.configurar(permitir_download=False)
    marco("ambiente configurado")

    audio = amb.carregar_audio_16k(audio_path)
    dur = len(audio) / 16000
    marco(f"audio carregado: {dur:.1f} s")

    if caso == "vad_isolado":
        marco("importando VAD (onnxruntime)")
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        marco("executando Silero VAD")
        trechos = get_speech_timestamps(audio, VadOptions())
        marco(f"VAD OK: {len(trechos)} trechos de fala")
        print("RESULTADO", {"trechos": len(trechos),
                            "fala_s": round(sum(t['end'] - t['start']
                                                for t in trechos) / 16000, 1)},
              flush=True)
        return

    modelo_nome, disp, vad = {
        "base_cpu_sem_vad": ("base", "cpu", False),
        "base_gpu_sem_vad": ("base", "cuda", False),
        "base_cpu_com_vad": ("base", "cpu", True),
        "base_gpu_com_vad": ("base", "cuda", True),
    }[caso]
    tipo = "float16" if disp == "cuda" else "int8"

    marco("importando faster_whisper / ctranslate2")
    import ctranslate2
    from faster_whisper import WhisperModel
    marco(f"ctranslate2 {ctranslate2.__version__}, GPUs "
          f"{ctranslate2.get_cuda_device_count()}")

    marco(f"carregando modelo {modelo_nome} em {disp}/{tipo}")
    modelo = WhisperModel(str(amb.caminho_modelo(modelo_nome)), device=disp,
                          compute_type=tipo, local_files_only=True)
    marco("modelo carregado")

    marco(f"iniciando transcricao (vad_filter={vad})")
    ti = time.perf_counter()
    segmentos, info = modelo.transcribe(
        audio, language="pt", beam_size=5, word_timestamps=True,
        vad_filter=vad, condition_on_previous_text=False)
    marco("gerador criado; consumindo segmentos")
    n_seg = n_pal = 0
    texto = []
    for s in segmentos:
        n_seg += 1
        n_pal += len(s.words or [])
        texto.append(s.text.strip())
        marco(f"  segmento {n_seg}: {s.start:.1f}-{s.end:.1f}s")
    tt = time.perf_counter() - ti
    marco(f"transcricao OK em {tt:.1f} s ({dur / tt:.1f}x tempo real)")
    print("RESULTADO", {"segmentos": n_seg, "palavras": n_pal,
                        "transcricao_s": round(tt, 2),
                        "x_tempo_real": round(dur / tt, 1),
                        "inicio_texto": " ".join(texto)[:160]}, flush=True)


if __name__ == "__main__":
    main()
