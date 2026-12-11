# -*- coding: utf-8 -*-
"""Transcricao local exclusiva da edicao de relatos. Nao altera a narracao."""
import json
import sys
import subprocess
from pathlib import Path

def read_audio(path):
    import numpy as np
    # O interpretador fica em 02_FERRAMENTAS/venv_reconhecimento/Scripts.
    ffmpeg = Path(sys.executable).parents[2] / "FFmpeg" / "bin" / "ffmpeg.exe"
    if not ffmpeg.is_file():
        raise FileNotFoundError("FFmpeg local nao localizado: " + str(ffmpeg))
    result = subprocess.run(
        [str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error",
         "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
         "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    audio = np.frombuffer(result.stdout, dtype="<f4").astype(np.float32, copy=True)
    if not audio.size or not np.isfinite(audio).all():
        raise ValueError("Audio PCM vazio ou invalido")
    return audio

def main():
    from faster_whisper import WhisperModel
    audio = read_audio(sys.argv[2])
    model = WhisperModel(sys.argv[1], device="cpu", compute_type="int8",
                         cpu_threads=4, local_files_only=True)
    if "--autoteste" in sys.argv[3:]:
        import numpy as np
        assert audio.ndim == 1 and audio.dtype == np.float32
        assert 15990 <= audio.size <= 16010, audio.size
        for vad in (True, False):
            segments, _ = model.transcribe(audio, language="pt", beam_size=1,
                vad_filter=vad, condition_on_previous_text=False)
            list(segments)
        print(json.dumps({"autoteste": True, "amostras": int(audio.size)}), flush=True)
        return
    for vad in (True, False):
        try:
            segments, _ = model.transcribe(audio, language="pt", beam_size=1,
                vad_filter=vad, condition_on_previous_text=False)
            text = " ".join(s.text.strip() for s in segments).strip()
            if text:
                print(json.dumps({"texto": text}, ensure_ascii=True), flush=True)
                return
        except Exception:
            if not vad:
                raise
    raise RuntimeError("Nenhuma fala reconhecida")
if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"erro": type(exc).__name__ + ": " + str(exc)[:400]},
                         ensure_ascii=True), flush=True)
        sys.exit(1)
