# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Modulo independente de transcricao.

Executar SOMENTE com o Python do ambiente de reconhecimento:
  02_FERRAMENTAS\\venv_reconhecimento\\Scripts\\python.exe
      01_PROGRAMA\\reconhecimento\\transcrever_audio.py
      --audio gravacao.wav --saida gravacao.transcricao.json

- Nao importa nada do aplicativo PySide6 (ambientes separados).
- Reutiliza a configuracao de DLLs NVIDIA / modo offline de
  experimentos/f0_reconhecimento/ambiente_reconhecimento.py.
- Trabalha offline: nenhum modelo e baixado.
- Comunica o andamento pela saida padrao, uma linha por evento:
    STATUS <texto>
    PROGRESSO <0-100>
    CONCLUIDO <caminho do JSON>
    ERRO <mensagem>
"""

import argparse
import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

PASTA_F0 = Path(__file__).resolve().parents[1] / "experimentos" / "f0_reconhecimento"
sys.path.insert(0, str(PASTA_F0))

MODELO = "large-v3-turbo"
DISPOSITIVO = "cuda"
TIPO_CALCULO = "float16"
PARAMETROS = {
    "language": "pt",
    "beam_size": 5,
    "word_timestamps": True,
    "vad_filter": True,
    "condition_on_previous_text": False,
    "hotwords": "Itapecerica, Ubirajara",
}


def avisar(tipo, texto=""):
    print(f"{tipo} {texto}".rstrip(), flush=True)


def gravar_json(caminho, dados):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(caminho.suffix + ".parcial")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    temporario.replace(caminho)


def transcrever(caminho_audio, caminho_saida, hotwords=None):
    import ambiente_reconhecimento as amb

    avisar("STATUS", "Preparando ambiente de reconhecimento (offline)")
    amb.configurar(permitir_download=False)

    from faster_whisper import WhisperModel

    pasta_modelo = amb.caminho_modelo(MODELO)
    if not (pasta_modelo / "model.bin").is_file():
        raise FileNotFoundError(f"Modelo nao encontrado em {pasta_modelo}")

    avisar("STATUS", "Lendo o arquivo de audio")
    audio = amb.carregar_audio_16k(caminho_audio)
    duracao = len(audio) / 16000.0
    if duracao < 0.3:
        raise ValueError("Gravacao muito curta para transcrever")

    avisar("STATUS", f"Carregando {MODELO} na GPU ({TIPO_CALCULO})")
    t0 = time.perf_counter()
    modelo = WhisperModel(
        str(pasta_modelo),
        device=DISPOSITIVO,
        compute_type=TIPO_CALCULO,
        local_files_only=True,
    )
    t_carga = time.perf_counter() - t0

    parametros = dict(PARAMETROS)
    if hotwords is not None:
        parametros["hotwords"] = hotwords

    avisar("STATUS", "Transcrevendo")
    t1 = time.perf_counter()
    segmentos_iter, info = modelo.transcribe(audio, **parametros)
    segmentos = []
    ultimo = -1
    for seg in segmentos_iter:
        segmentos.append({
            "inicio": round(seg.start, 3),
            "fim": round(seg.end, 3),
            "texto": seg.text.strip(),
            "palavras": [
                {
                    "palavra": w.word.strip(),
                    "inicio": round(w.start, 3),
                    "fim": round(w.end, 3),
                    "probabilidade": round(w.probability, 4),
                }
                for w in (seg.words or [])
            ],
        })
        progresso = int(min(99, 100 * seg.end / max(duracao, 0.001)))
        if progresso != ultimo:
            avisar("PROGRESSO", str(progresso))
            ultimo = progresso
    t_transcricao = time.perf_counter() - t1

    texto = " ".join(s["texto"] for s in segmentos if s["texto"]).strip()
    resultado = {
        "arquivo_audio": str(Path(caminho_audio).resolve()),
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "modelo": MODELO,
        "dispositivo": DISPOSITIVO,
        "tipo_calculo": TIPO_CALCULO,
        "parametros": parametros,
        "idioma_detectado": getattr(info, "language", "pt"),
        "duracao_audio_s": round(duracao, 2),
        "tempo_carga_modelo_s": round(t_carga, 2),
        "tempo_transcricao_s": round(t_transcricao, 2),
        "texto": texto,
        "segmentos": segmentos,
    }
    gravar_json(caminho_saida, resultado)
    avisar("PROGRESSO", "100")
    return resultado


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Transcricao offline com Faster-Whisper")
    parser.add_argument("--audio", required=True, help="Arquivo WAV a transcrever")
    parser.add_argument("--saida", required=True, help="Arquivo JSON de resultado")
    parser.add_argument("--hotwords", default=None, help="Substitui as hotwords padrao")
    args = parser.parse_args()

    if not Path(args.audio).is_file():
        avisar("ERRO", f"Arquivo de audio nao encontrado: {args.audio}")
        return 2
    try:
        transcrever(args.audio, args.saida, args.hotwords)
    except Exception as erro:
        traceback.print_exc(file=sys.stderr)
        avisar("ERRO", f"{type(erro).__name__}: {erro}")
        return 1
    avisar("CONCLUIDO", str(Path(args.saida).resolve()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
