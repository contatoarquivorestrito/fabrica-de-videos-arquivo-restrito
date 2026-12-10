# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Trabalhador de reconhecimento em tempo real.

Executar SOMENTE com o Python de 02_FERRAMENTAS\\venv_reconhecimento.
O aplicativo inicia este processo com QProcess e o mantem vivo: o modelo e
carregado UMA vez e reutilizado em todas as gravacoes da sessao.

Entrada (stdin, binario), quadros: 1 byte tipo + uint32 LE tamanho + dados
  b"A" audio PCM int16, 48 kHz, mono (somente o que foi gravado no WAV:
       o tempo do reconhecimento coincide com o tempo do arquivo)
  b"C" comando JSON: config{hotwords} | iniciar | pausa | retomar |
       encerrar{id} | arquivo{id, caminho} | sair

Saida (stdout): uma linha JSON por evento:
  estado, pronto, palavras{palavras:[{w,s,e,p}], provisorio, final},
  fluxo_encerrado{id}, arquivo_resultado{id, palavras, texto}, aviso, erro

Transcricao em fluxo: decodifica a janela de audio ainda nao confirmada a
cada ~0,8 s; confirma as palavras que se repetem em duas decodificacoes
seguidas (concordancia local) e descarta o audio ja confirmado.
"""

import json
import os
import queue
import re
import struct
import sys
import threading
import time
import traceback
import unicodedata
from pathlib import Path

PASTA_F0 = Path(__file__).resolve().parents[1] / "experimentos" / "f0_reconhecimento"
sys.path.insert(0, str(PASTA_F0))

TAXA_ENTRADA = 48000
TAXA = 16000
MODELO = "large-v3-turbo"
INTERVALO_DECODIFICACAO = 0.8
JANELA_MAXIMA = 12.0
HOTWORDS_PADRAO = "Itapecerica, Ubirajara"

_saida_trava = threading.Lock()


def emitir(evento, **dados):
    linha = json.dumps({"evento": evento, **dados}, ensure_ascii=False)
    with _saida_trava:
        sys.stdout.write(linha + "\n")
        sys.stdout.flush()


def log(texto):
    sys.stderr.write(f"[{time.strftime('%H:%M:%S')}] {texto}\n")
    sys.stderr.flush()


def norm(palavra):
    palavra = unicodedata.normalize("NFD", palavra.lower())
    palavra = "".join(c for c in palavra if unicodedata.category(c) != "Mn")
    return re.sub(r"[^\w]", "", palavra)


# --------------------------------------------------------------------------
# Leitura do stdin em thread propria (nada se perde enquanto o modelo carrega)
# --------------------------------------------------------------------------

class EntradaSemBloqueio:
    """Le o stdin (pipe) sem deixar um ReadFile pendente.

    Diagnostico: no Windows, uma leitura bloqueante pendente no pipe do stdin
    trava o carregamento de DLLs em outras threads (a inicializacao do CRT da
    DLL consulta os handles padrao) -> o import do NumPy/CUDA/VAD congelava.
    Aqui so se le o que PeekNamedPipe informa que ja chegou.
    """

    def __init__(self):
        import ctypes
        import msvcrt
        from ctypes import wintypes
        self.ctypes = ctypes
        self.fd = sys.stdin.fileno()
        self.handle = msvcrt.get_osfhandle(self.fd)
        self.peek = ctypes.windll.kernel32.PeekNamedPipe
        self.peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                              ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        self.peek.restype = wintypes.BOOL
        self.disponivel = wintypes.DWORD()
        self.buffer = bytearray()

    def _preencher(self):
        """Retorna False quando o pipe foi fechado."""
        if not self.peek(self.handle, None, 0, None, self.ctypes.byref(self.disponivel), None):
            return False
        if self.disponivel.value:
            self.buffer += os.read(self.fd, self.disponivel.value)
        else:
            time.sleep(0.004)
        return True

    def ler_exato(self, n):
        while len(self.buffer) < n:
            if not self._preencher():
                return None
        dados = bytes(self.buffer[:n])
        del self.buffer[:n]
        return dados


def leitor(fila):
    try:
        entrada = EntradaSemBloqueio()
        while True:
            cabecalho = entrada.ler_exato(5)
            if cabecalho is None:
                break
            tipo = cabecalho[:1]
            tamanho = struct.unpack("<I", cabecalho[1:])[0]
            dados = entrada.ler_exato(tamanho) if tamanho else b""
            if dados is None:
                break
            if tipo == b"A":
                fila.put(("A", dados))
            elif tipo == b"C":
                fila.put(("C", json.loads(dados.decode("utf-8"))))
    except Exception:
        log("leitor: " + traceback.format_exc())
    fila.put(("C", {"cmd": "sair"}))


# --------------------------------------------------------------------------
# Reamostragem 48 kHz -> 16 kHz em fluxo (FIR passa-baixa + decimacao)
# --------------------------------------------------------------------------

class Reamostrador:
    def __init__(self, np):
        self.np = np
        n = 64 * 3 + 1
        t = np.arange(n) - (n - 1) / 2
        corte = 7600 / TAXA_ENTRADA
        h = 2 * corte * np.sinc(2 * corte * t) * np.blackman(n)
        self.h = (h / h.sum()).astype(np.float32)
        self.reiniciar()

    def reiniciar(self):
        np = self.np
        self.cauda = np.zeros(len(self.h) - 1, np.float32)
        self.resto = np.zeros(0, np.float32)

    def processar(self, pcm):
        np = self.np
        x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
        x = np.concatenate([self.resto, x])
        usar = len(x) // 3 * 3
        self.resto = x[usar:]
        x = x[:usar]
        if not usar:
            return np.zeros(0, np.float32)
        buf = np.concatenate([self.cauda, x])
        y = np.convolve(buf, self.h, mode="valid")
        self.cauda = buf[-(len(self.h) - 1):]
        return y[::3].astype(np.float32)


# --------------------------------------------------------------------------
# Transcricao em fluxo
# --------------------------------------------------------------------------

class Fluxo:
    def __init__(self, modelo, np, parametros):
        self.modelo = modelo
        self.np = np
        self.parametros = parametros
        self.reamostrador = Reamostrador(np)
        self.ativo = False
        self.reiniciar()
        self.ativo = False

    def reiniciar(self):
        self.reamostrador.reiniciar()
        self.audio = self.np.zeros(0, self.np.float32)
        self.inicio_buffer = 0.0
        self.tempo_total = 0.0
        self.confirmado_ate = 0.0
        self.hipotese_anterior = []
        self.cauda_confirmada = []
        self.novo = 0.0
        self.ativo = True

    # Instrumentacao (somente leitura; nao participa das decisoes)
    medir_fila = None      # funcao -> {"fila_itens", "fila_s"} definida em main()
    dispositivo = ""

    def adicionar(self, pcm):
        y = self.reamostrador.processar(pcm)
        if len(y):
            self.audio = self.np.concatenate([self.audio, y])
            dur = len(y) / TAXA
            self.tempo_total += dur
            self.novo += dur

    def _transcrever(self, audio):
        segmentos, _ = self.modelo.transcribe(audio, **self.parametros)
        palavras = []
        for seg in segmentos:
            for w in seg.words or []:
                texto = w.word.strip()
                if texto:
                    palavras.append({
                        "w": texto,
                        "s": round(w.start + self.inicio_buffer, 3),
                        "e": round(w.end + self.inicio_buffer, 3),
                        "p": round(w.probability, 3),
                    })
        return palavras

    def decodificar(self, final=False):
        t0 = time.perf_counter()
        pendente_s = self.novo
        janela_s = len(self.audio) / TAXA
        if len(self.audio) >= int(0.3 * TAXA):
            palavras = self._transcrever(self.audio)
        else:
            palavras = list(self.hipotese_anterior) if final else []
        novas = [w for w in palavras if w["s"] >= self.confirmado_ate - 0.12]
        # remove palavras repetidas na fronteira com o que ja foi confirmado
        if novas and self.cauda_confirmada and abs(novas[0]["s"] - self.confirmado_ate) < 1.0:
            for i in range(min(5, len(novas), len(self.cauda_confirmada)), 0, -1):
                if [norm(x["w"]) for x in self.cauda_confirmada[-i:]] == [norm(x["w"]) for x in novas[:i]]:
                    novas = novas[i:]
                    break
        if final:
            confirmar, pendentes = novas, []
        else:
            k = 0
            while (k < min(len(novas), len(self.hipotese_anterior))
                   and norm(novas[k]["w"]) == norm(self.hipotese_anterior[k]["w"])):
                k += 1
            confirmar, pendentes = novas[:k], novas[k:]
            # palavras seguidas por >= 1,5 s de audio sem fala nova: confirma
            while pendentes and pendentes[0]["e"] < self.tempo_total - 1.5:
                confirmar.append(pendentes.pop(0))
        self.hipotese_anterior = pendentes
        if confirmar:
            self.confirmado_ate = confirmar[-1]["e"]
            self.cauda_confirmada = (self.cauda_confirmada + confirmar)[-10:]
        inferencia = time.perf_counter() - t0
        fila = self.medir_fila() if self.medir_fila else {}
        emitir("palavras", palavras=confirmar, provisorio=" ".join(w["w"] for w in pendentes),
               final=final, tempo_audio=round(self.tempo_total, 2),
               latencia=round(inferencia, 3),
               # campos de medicao (aditivos): hipoteses provisorias com tempos e atrasos
               provisorias=pendentes, inferencia_s=round(inferencia, 3),
               janela_s=round(janela_s, 2), pendente_s=round(pendente_s, 3),
               fila_itens=fila.get("fila_itens", 0), fila_s=fila.get("fila_s", 0.0),
               t_emissao=round(time.time(), 3), dispositivo=self.dispositivo)

        duracao = len(self.audio) / TAXA
        if final:
            self.audio = self.np.zeros(0, self.np.float32)
            self.inicio_buffer = self.tempo_total
            self.confirmado_ate = max(self.confirmado_ate, self.tempo_total)
        elif duracao > JANELA_MAXIMA:
            corte = None
            if self.confirmado_ate > self.inicio_buffer + 1.0:
                corte = self.confirmado_ate
            elif duracao > 2 * JANELA_MAXIMA:
                corte = self.tempo_total - 6.0  # longo trecho sem fala confirmada
            if corte is not None:
                indice = int((corte - self.inicio_buffer) * TAXA)
                self.audio = self.audio[indice:]
                self.inicio_buffer = corte
        self.novo = 0.0


# --------------------------------------------------------------------------
# Principal
# --------------------------------------------------------------------------

def carregar_modelo():
    import ambiente_reconhecimento as amb
    emitir("estado", texto="Preparando ambiente de reconhecimento (offline)")
    amb.configurar(permitir_download=False)
    from faster_whisper import WhisperModel
    import numpy as np

    pasta = amb.caminho_modelo(MODELO)
    if not (pasta / "model.bin").is_file():
        raise FileNotFoundError(f"Modelo nao encontrado em {pasta}")
    t0 = time.perf_counter()
    emitir("estado", texto=f"Carregando {MODELO} na GPU (float16)")
    try:
        modelo = WhisperModel(str(pasta), device="cuda", compute_type="float16", local_files_only=True)
        dispositivo, tipo = "cuda", "float16"
    except Exception as erro:
        log("CUDA indisponivel: " + traceback.format_exc())
        emitir("aviso", texto=f"CUDA indisponível ({erro}). Usando CPU (int8), mais lento.")
        modelo = WhisperModel(str(pasta), device="cpu", compute_type="int8", local_files_only=True)
        dispositivo, tipo = "cpu", "int8"
    # aquecimento: inicializa kernels CUDA, VAD e leitura de WAV antes da
    # primeira fala (todas as DLLs ficam carregadas desde o inicio)
    import soundfile  # noqa: F401
    ruido = (np.random.default_rng(0).standard_normal(TAXA * 2) * 0.01).astype(np.float32)
    list(modelo.transcribe(ruido, language="pt", beam_size=5, vad_filter=False, word_timestamps=True)[0])
    list(modelo.transcribe(ruido, language="pt", beam_size=5, vad_filter=True, word_timestamps=True)[0])
    return modelo, np, amb, dispositivo, tipo, time.perf_counter() - t0


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    fila = queue.Queue()
    threading.Thread(target=leitor, args=(fila,), daemon=True).start()

    try:
        modelo, np, amb, dispositivo, tipo, carga = carregar_modelo()
    except Exception as erro:
        log(traceback.format_exc())
        emitir("erro", texto=f"{type(erro).__name__}: {erro}", fatal=True)
        return 1

    parametros = {
        "language": "pt",
        "beam_size": 5,
        "word_timestamps": True,
        "vad_filter": True,
        "condition_on_previous_text": False,
        "hotwords": HOTWORDS_PADRAO,
    }
    fluxo = Fluxo(modelo, np, parametros)
    fluxo.dispositivo = dispositivo

    def medir_fila():
        """Audio que chegou e ainda aguarda processamento (nada e descartado)."""
        with fila.mutex:
            itens = list(fila.queue)
        bytes_audio = sum(len(d) for t, d in itens if t == "A")
        return {"fila_itens": len(itens), "fila_s": round(bytes_audio / 2 / TAXA_ENTRADA, 3)}

    fluxo.medir_fila = medir_fila
    log(f"Reconhecedor pronto: dispositivo={dispositivo} tipo={tipo}")
    if dispositivo != "cuda":
        log("ATENCAO: reconhecimento em CPU (queda do CUDA) - latencia maior")
    emitir("pronto", dispositivo=dispositivo, tipo=tipo, modelo=MODELO, carga_s=round(carga, 2))

    while True:
        try:
            item = fila.get(timeout=0.1)
        except queue.Empty:
            item = None
        itens = [item] if item else []
        while True:  # junta tudo que ja chegou, preservando a ordem
            try:
                itens.append(fila.get_nowait())
            except queue.Empty:
                break
        try:
            for tipo_item, dados in itens:
                if tipo_item == "A":
                    if fluxo.ativo:
                        fluxo.adicionar(dados)
                    continue
                cmd = dados.get("cmd")
                if cmd == "sair":
                    return 0
                if cmd == "config":
                    parametros["hotwords"] = dados.get("hotwords") or HOTWORDS_PADRAO
                    emitir("estado", texto="Contexto do episódio aplicado")
                elif cmd == "iniciar":
                    fluxo.reiniciar()
                    emitir("estado", texto="Ouvindo")
                elif cmd == "pausa":
                    if fluxo.ativo:
                        fluxo.decodificar(final=True)
                    emitir("pausado")
                elif cmd == "retomar":
                    emitir("estado", texto="Ouvindo")
                elif cmd == "encerrar":
                    if fluxo.ativo:
                        fluxo.decodificar(final=True)
                        fluxo.ativo = False
                    emitir("fluxo_encerrado", id=dados.get("id"))
                elif cmd == "arquivo":
                    t0 = time.perf_counter()
                    inicio = fluxo.inicio_buffer
                    try:
                        audio = amb.carregar_audio_16k(dados["caminho"])
                        fluxo.inicio_buffer = 0.0
                        palavras = fluxo._transcrever(audio)
                    except Exception as erro:
                        log(traceback.format_exc())
                        emitir("arquivo_resultado", id=dados.get("id"), erro=f"{type(erro).__name__}: {erro}")
                        continue
                    finally:
                        fluxo.inicio_buffer = inicio
                    emitir("arquivo_resultado", id=dados.get("id"), palavras=palavras,
                           texto=" ".join(w["w"] for w in palavras),
                           duracao_audio_s=round(len(audio) / TAXA, 2),
                           tempo_s=round(time.perf_counter() - t0, 2),
                           parametros=dict(parametros), dispositivo=dispositivo, tipo=tipo, modelo=MODELO)
                elif cmd == "trechos":
                    # Montagem V2 (aditivo; nao toca o fluxo ao vivo): transcreve
                    # janelas curtas do arquivo para refinar os tempos das
                    # palavras nos pontos de emenda.
                    try:
                        audio = amb.carregar_audio_16k(dados["caminho"])
                        janelas = []
                        for t0, t1 in dados.get("janelas") or []:
                            t0 = max(0.0, float(t0))
                            trecho = audio[int(t0 * 16000):int(float(t1) * 16000)]
                            palavras = []
                            if len(trecho) >= 8000:
                                segmentos, _info = modelo.transcribe(
                                    trecho, language="pt", beam_size=5, word_timestamps=True,
                                    vad_filter=False, condition_on_previous_text=False,
                                    hotwords=parametros.get("hotwords"))
                                for seg in segmentos:
                                    for w in seg.words or []:
                                        palavras.append({"w": w.word.strip(), "s": round(t0 + w.start, 3),
                                                         "e": round(t0 + w.end, 3), "p": round(w.probability, 3)})
                            janelas.append(palavras)
                        emitir("trechos_resultado", id=dados.get("id"), janelas=janelas)
                    except Exception as erro:
                        log(traceback.format_exc())
                        emitir("trechos_resultado", id=dados.get("id"), erro=f"{type(erro).__name__}: {erro}")
            if fluxo.ativo and fluxo.novo >= INTERVALO_DECODIFICACAO:
                fluxo.decodificar()
        except Exception as erro:
            log(traceback.format_exc())
            emitir("erro", texto=f"{type(erro).__name__}: {erro}", fatal=False)


if __name__ == "__main__":
    sys.exit(main())
