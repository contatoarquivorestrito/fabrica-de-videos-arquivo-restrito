# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Servicos de voz do aplicativo (ambiente 01_PROGRAMA\\.venv).

- AudioEngine: UMA captura real do microfone selecionado (QAudioSource) que
  alimenta o medidor, a deteccao de voz/silencio, a gravacao WAV (48 kHz,
  mono, PCM 16 bits, com pausa/retomada) e o reconhecimento.
- RecognizerClient: processo trabalhador persistente (QProcess) executado
  com o Python de venv_reconhecimento; o modelo fica carregado na sessao.
- TranscriptionJob: transcricao avulsa de um arquivo (processo separado).
- renderizar_montagem: gera o WAV da montagem a partir dos limites das
  tomadas, sem alterar o arquivo original.
- Nenhum modulo do Faster-Whisper/NumPy e importado neste ambiente.
"""

import json
import logging
import math
import re
import struct
import time
import unicodedata
import uuid
import wave
from array import array
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

try:
    from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices, QtAudio
    AUDIO_CAPTURE_AVAILABLE = True
except Exception:  # Qt Multimedia ausente
    QAudioFormat = QAudioSource = QMediaDevices = QtAudio = None
    AUDIO_CAPTURE_AVAILABLE = False


PASTA_PROGRAMA = Path(__file__).resolve().parent
RAIZ = PASTA_PROGRAMA.parent
PASTA_PROJETOS = RAIZ / "04_PROJETOS"
PASTA_LOGS = PASTA_PROGRAMA / "logs"
PYTHON_RECONHECIMENTO = RAIZ / "02_FERRAMENTAS" / "venv_reconhecimento" / "Scripts" / "python.exe"
SCRIPT_TRANSCRICAO = PASTA_PROGRAMA / "reconhecimento" / "transcrever_audio.py"
SCRIPT_TEMPO_REAL = PASTA_PROGRAMA / "reconhecimento" / "reconhecedor_tempo_real.py"
SCRIPT_ACOMPANHADOR = PASTA_PROGRAMA / "reconhecimento" / "acompanhador_rapido.py"
# Motor A (acompanhamento visual) e Motor C (analise definitiva): Vosk/Kaldi, CPU
SCRIPT_ACOMPANHADOR_VOSK = PASTA_PROGRAMA / "reconhecimento" / "acompanhador_vosk.py"
SCRIPT_ALINHADOR_DEFINITIVO = PASTA_PROGRAMA / "reconhecimento" / "alinhador_definitivo.py"
PASTA_MODELO_VOSK = RAIZ / "03_MODELOS_IA" / "vosk" / "vosk-model-small-pt-0.3"
PASTA_MODELO = RAIZ / "03_MODELOS_IA" / "whisper" / "large-v3-turbo"

TAXA_AMOSTRAGEM = 48000
CANAIS = 1
BYTES_POR_AMOSTRA = 2
MICROFONE_PREFERIDO = "fifine"


# --------------------------------------------------------------------------
# Log tecnico
# --------------------------------------------------------------------------

def obter_log():
    logger = logging.getLogger("estudio")
    if not logger.handlers:
        try:
            PASTA_LOGS.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(PASTA_LOGS / "estudio.log", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            logger.addHandler(handler)
        except OSError:
            logger.addHandler(logging.NullHandler())
        logger.setLevel(logging.INFO)
    return logger


LOG = obter_log()


# --------------------------------------------------------------------------
# Caminhos e configuracao
# --------------------------------------------------------------------------

def _slug(texto):
    texto = unicodedata.normalize("NFD", texto or "")
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_").lower()
    return texto[:40] or "projeto"


def pasta_gravacoes(project=None):
    """Pasta de gravacoes do projeto, localizada pelo ID (renomear o projeto
    nao separa o historico)."""
    PASTA_PROJETOS.mkdir(parents=True, exist_ok=True)
    if not project or not project.get("id"):
        pasta = PASTA_PROJETOS / "_sem_projeto"
    else:
        sufixo = str(project["id"])[:8]
        existentes = sorted(PASTA_PROJETOS.glob(f"*_{sufixo}"))
        pasta = existentes[0] if existentes else (
            PASTA_PROJETOS / f"{_slug(project.get('title'))}_{sufixo}")
    destino = pasta / "gravacoes"
    destino.mkdir(parents=True, exist_ok=True)
    return destino


def novo_caminho_gravacao(project=None):
    pasta = pasta_gravacoes(project)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    caminho = pasta / f"audio_{carimbo}.wav"
    contador = 2
    while caminho.exists():
        caminho = pasta / f"audio_{carimbo}_{contador}.wav"
        contador += 1
    return caminho


def _derivado(caminho_wav, sufixo):
    caminho_wav = Path(caminho_wav)
    return caminho_wav.with_name(caminho_wav.stem + sufixo)


def caminho_transcricao_json(caminho_wav):
    return _derivado(caminho_wav, ".transcricao.json")


def caminho_transcricao_txt(caminho_wav):
    return _derivado(caminho_wav, ".transcricao.txt")


def caminho_sessao_json(caminho_wav):
    return _derivado(caminho_wav, ".sessao.json")


def caminho_montagem_wav(caminho_wav):
    return _derivado(caminho_wav, ".montagem.wav")


def carregar_config_audio(pasta_dados):
    arquivo = Path(pasta_dados) / "config_audio.json"
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def salvar_config_audio(pasta_dados, dados):
    arquivo = Path(pasta_dados) / "config_audio.json"
    arquivo.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def gravar_json(caminho, dados):
    caminho = Path(caminho)
    temporario = caminho.with_name(caminho.name + ".parcial")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    temporario.replace(caminho)


def listar_microfones():
    if not AUDIO_CAPTURE_AVAILABLE:
        return []
    try:
        return list(QMediaDevices.audioInputs())
    except Exception:
        return []


def encontrar_microfone(nome=""):
    """Dispositivo pelo nome salvo; senao o Fifine; senao o padrao do Windows."""
    dispositivos = listar_microfones()
    if not dispositivos:
        return None
    if nome:
        for d in dispositivos:
            if d.description() == nome:
                return d
    for d in dispositivos:
        if MICROFONE_PREFERIDO in d.description().lower():
            return d
    padrao = QMediaDevices.defaultAudioInput()
    return padrao if not padrao.isNull() else dispositivos[0]


def formatar_tempo(segundos):
    segundos = max(0, int(segundos))
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f"{horas:d}:{minutos:02d}:{seg:02d}"
    return f"{minutos:02d}:{seg:02d}"


def formato_gravacao():
    fmt = QAudioFormat()
    fmt.setSampleRate(TAXA_AMOSTRAGEM)
    fmt.setChannelCount(CANAIS)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    return fmt


# --------------------------------------------------------------------------
# Captura do microfone: monitor + gravacao
# --------------------------------------------------------------------------

class AudioEngine(QObject):
    """Captura continua do microfone selecionado.

    Estados (codigo, texto): desconectado, selecionado, aguardando,
    voz, capturando, erro.
    """

    levels = Signal(float, float)          # rms dBFS, piso de ruido dBFS (por bloco)
    voice_changed = Signal(bool)
    state_changed = Signal(str, str)
    recorded_pcm = Signal(bytes)           # exatamente o que foi gravado no WAV
    time_changed = Signal(float)
    error_occurred = Signal(str)

    LIMIAR_VOZ_DB = 14.0      # acima do piso de ruido
    VOZ_MINIMA_DB = -66.0     # aceita microfone com ganho baixo
    SEGURA_VOZ = 0.35         # s

    # Modos de deteccao de voz (Fase F). Alteram SOMENTE a decisao
    # "voz detectada / silencio" (indicadores da tela e filtro do
    # acompanhamento rapido). O audio gravado e o audio enviado ao
    # reconhecimento (fonte da montagem) nao mudam em nenhum modo.
    # "normal" = valores originais, comportamento identico ao anterior.
    MODOS_DETECCAO = {
        "normal": {"rotulo": "Normal", "limiar_db": 14.0, "minima_db": -66.0},
        "suave": {"rotulo": "Voz suave", "limiar_db": 9.0, "minima_db": -72.0},
        "sussurro": {"rotulo": "Sussurro", "limiar_db": 6.0, "minima_db": -78.0},
    }
    CALIBRACAO_S = 3.0

    def set_detection_mode(self, modo):
        """Aplica um modo de deteccao (atributos da instancia; a classe guarda
        os valores originais)."""
        cfg = self.MODOS_DETECCAO.get(modo) or self.MODOS_DETECCAO["normal"]
        self.detection_mode = modo if modo in self.MODOS_DETECCAO else "normal"
        self.LIMIAR_VOZ_DB = cfg["limiar_db"]
        self.VOZ_MINIMA_DB = cfg["minima_db"]
        LOG.info("Modo de deteccao de voz: %s (limiar %.0f dB, minima %.0f dBFS)",
                 self.detection_mode, self.LIMIAR_VOZ_DB, self.VOZ_MINIMA_DB)

    def calibrate_noise(self):
        """Inicia a calibracao do ruido de fundo: as janelas de 100 ms dos
        proximos CALIBRACAO_S segundos (o usuario fica em silencio) viram a
        referencia do piso. Devolve False se a captura nao estiver ativa."""
        if not self.monitoring:
            return False
        self._calibration = []
        return True

    @property
    def calibrating(self):
        return self._calibration is not None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = None
        self._io = None
        self._wav = None
        self._pending = b""
        self.device = None
        self.device_name = ""
        self.path = None
        self.frames = 0
        self.paused = False
        self.started_at = None
        self.state = ("selecionado", "")
        self.voice = False
        self.noise_floor = -60.0
        self._windows = []
        self._win_energy = 0.0
        self._win_samples = 0
        self.last_rms = -120.0
        self._last_data = 0.0
        self._monitor_started = 0.0
        self._zero_since = None
        self._voice_change_at = 0.0
        self._error_reported = False
        self.detection_mode = "normal"
        self._calibration = None
        self.calibration_result = None
        # O sinal QAudioSource.stateChanged nao funciona no PySide6 6.12
        # (QAudio::State nao convertido); o estado e verificado por timer.
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(300)
        self._watchdog.timeout.connect(self._check_device)

    # -- propriedades ------------------------------------------------------
    @property
    def monitoring(self):
        return self._source is not None

    @property
    def recording(self):
        return self._wav is not None

    @property
    def seconds(self):
        return self.frames / TAXA_AMOSTRAGEM

    def _set_state(self, code, text):
        if self.state != (code, text):
            self.state = (code, text)
            self.state_changed.emit(code, text)

    # -- monitor -----------------------------------------------------------
    def set_device(self, device):
        """Aplica o dispositivo a captura (reabre o monitor se estiver ativo)."""
        if self.recording:
            raise RuntimeError("Encerre a gravação antes de trocar o microfone.")
        was_monitoring = self.monitoring
        if was_monitoring:
            self.stop_monitor()
        self.device = device
        self.device_name = device.description() if device is not None else ""
        if device is None:
            self._set_state("desconectado", "Microfone desconectado")
        else:
            self._set_state("selecionado", "Dispositivo selecionado")
        if was_monitoring and device is not None:
            self.start_monitor()

    def start_monitor(self):
        if self.monitoring:
            return True
        if not AUDIO_CAPTURE_AVAILABLE:
            self._set_state("erro", "Qt Multimedia indisponível nesta instalação do PySide6")
            return False
        device = self.device
        if device is None or device.isNull():
            self._set_state("desconectado", "Microfone desconectado")
            return False
        fmt = formato_gravacao()
        if not device.isFormatSupported(fmt):
            self._set_state("erro", f"'{device.description()}' não aceita 48 kHz mono 16 bits")
            return False
        source = QAudioSource(device, fmt, self)
        source.setBufferSize(TAXA_AMOSTRAGEM * BYTES_POR_AMOSTRA // 4)  # ~0,25 s
        io = source.start()
        if io is None or source.error() != QtAudio.Error.NoError:
            source.deleteLater()
            LOG.error("Falha ao abrir microfone %s: %s", device.description(), source.error())
            self._set_state("erro", "Erro de dispositivo: o Windows não abriu o microfone "
                                    "(em uso exclusivo por outro programa ou desconectado)")
            return False
        self._source, self._io = source, io
        self._pending = b""
        self._monitor_started = time.monotonic()
        self._last_data = 0.0
        self._zero_since = None
        self._error_reported = False
        self.noise_floor = -60.0
        self._windows = []
        self._win_energy = 0.0
        self._win_samples = 0
        io.readyRead.connect(self._read)
        self._watchdog.start()
        self._set_state("aguardando", "Aguardando sinal")
        LOG.info("Monitor iniciado: %s", device.description())
        return True

    def stop_monitor(self):
        if self.recording:
            return False
        self._close_source()
        if self.device is not None:
            self._set_state("selecionado", "Dispositivo selecionado")
        return True

    def _close_source(self):
        source = self._source
        self._source = self._io = None
        self._calibration = None
        self._watchdog.stop()
        if source is not None:
            source.stop()
            source.deleteLater()
        self.levels.emit(-120.0, self.noise_floor)
        if self.voice:
            self.voice = False
            self.voice_changed.emit(False)

    # -- dados -------------------------------------------------------------
    def _read(self):
        if self._io is None:
            return
        data = bytes(self._io.readAll())
        if not data:
            return
        data = self._pending + data
        usable = len(data) - (len(data) % BYTES_POR_AMOSTRA)
        data, self._pending = data[:usable], data[usable:]
        if not data:
            return
        now = time.monotonic()
        self._last_data = now
        samples = array("h")
        samples.frombytes(data)
        soma = sum(x * x for x in samples)
        rms = math.sqrt(soma / len(samples)) if samples else 0.0
        rms_db = 20 * math.log10(rms / 32768.0) if rms > 0 else -120.0
        self.last_rms = rms_db
        self._zero_since = (self._zero_since or now) if soma == 0 else None

        # Piso de ruido: energia media em janelas de 100 ms; o piso e o minimo
        # das ultimas 3 s (suavizado). Blocos isolados quase mudos do Fifine
        # nao derrubam o piso, e a fala continua nao o eleva.
        self._win_energy += soma
        self._win_samples += len(samples)
        if self._win_samples >= TAXA_AMOSTRAGEM // 10:
            media = self._win_energy / self._win_samples
            janela_db = 10 * math.log10(media / (32768.0 ** 2)) if media > 0 else -120.0
            self._windows.append(janela_db)
            del self._windows[:-30]
            alvo = max(-90.0, min(-30.0, min(self._windows)))
            if self._calibration is not None:
                self._calibration.append(janela_db)
                if len(self._calibration) >= int(self.CALIBRACAO_S * 10):
                    # referencia = mediana do silencio medido (robusta a cliques)
                    ordenadas = sorted(self._calibration)
                    piso = max(-90.0, min(-30.0, ordenadas[len(ordenadas) // 2]))
                    self._windows = [piso] * 30
                    self.noise_floor = alvo = piso
                    self.calibration_result = piso
                    self._calibration = None
                    LOG.info("Calibracao de ruido: piso %.1f dBFS", piso)
            if len(self._windows) < 5:
                self.noise_floor = alvo
            else:
                self.noise_floor += (alvo - self.noise_floor) * 0.2
            self._win_energy = 0.0
            self._win_samples = 0

        is_voice = rms_db > max(self.noise_floor + self.LIMIAR_VOZ_DB, self.VOZ_MINIMA_DB)
        if is_voice:
            self._voice_change_at = now
            if not self.voice:
                self.voice = True
                self.voice_changed.emit(True)
        elif self.voice and now - self._voice_change_at > self.SEGURA_VOZ:
            self.voice = False
            self.voice_changed.emit(False)

        self.levels.emit(rms_db, self.noise_floor)
        if self._wav is not None and not self.paused:
            stats = getattr(self, "read_stats", None)
            if stats is not None:
                stats[0] += 1
                stats[1] += len(samples)
            self._wav.writeframes(data)
            self.frames += len(samples)
            self.recorded_pcm.emit(data)
            self.time_changed.emit(self.seconds)
        self._refresh_state()

    def _refresh_state(self):
        if self.state[0] == "erro":
            return
        if self._wav is not None:
            texto = "Capturando áudio" if not self.paused else "Gravação pausada (microfone aberto)"
            self._set_state("capturando", texto)
        elif self.voice:
            self._set_state("voz", "Detectando voz")
        else:
            self._set_state("aguardando", "Aguardando sinal (silêncio)")

    def _check_device(self):
        if self._source is None:
            return
        now = time.monotonic()
        erro = self._source.error()
        problema = None
        if erro not in (QtAudio.Error.NoError, QtAudio.Error.UnderrunError):
            problema = (f"Erro de dispositivo ({erro.name}): o microfone parou de responder. "
                        "Verifique o cabo USB do Fifine.")
        elif self._last_data == 0.0 and now - self._monitor_started > 2.0:
            problema = ("O Fifine está selecionado, mas não está entregando áudio. Causas prováveis: "
                        "outro programa usando o microfone em modo exclusivo, ou o dispositivo "
                        "desativado no Windows.")
        elif self._last_data and now - self._last_data > 2.0:
            problema = "O microfone parou de enviar dados (desconectado ou suspenso pelo Windows)."
        elif self._zero_since and now - self._zero_since > 3.0:
            problema = ("O Fifine está enviando silêncio digital absoluto. Causas prováveis: "
                        "acesso ao microfone bloqueado em Configurações > Privacidade > Microfone, "
                        "ou o botão de mudo do Fifine acionado.")
        if problema and not self._error_reported:
            self._error_reported = True
            LOG.error("Microfone: %s", problema)
            self._set_state("erro", problema)
            self.error_occurred.emit(problema)
        elif not problema and self._error_reported:
            self._error_reported = False
            self._set_state("aguardando", "Aguardando sinal")
            self._refresh_state()

    # -- gravacao ----------------------------------------------------------
    def start_recording(self, path):
        if self.recording:
            raise RuntimeError("Já existe uma gravação em andamento.")
        if not self.monitoring and not self.start_monitor():
            raise RuntimeError(self.state[1] or "Não foi possível abrir o microfone.")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        wav = wave.open(str(path), "wb")
        wav.setnchannels(CANAIS)
        wav.setsampwidth(BYTES_POR_AMOSTRA)
        wav.setframerate(TAXA_AMOSTRAGEM)
        self._read()  # descarta o que estava no buffer antes do inicio
        self._wav = wav
        self.read_stats = [0, 0, time.monotonic()]  # leituras, amostras, inicio (bloco de captura MEDIDO)
        self.path = path
        self.frames = 0
        self.paused = False
        self.started_at = datetime.now()
        self._refresh_state()
        LOG.info("Gravação iniciada: %s (%s)", path, self.device_name)
        return path

    def pause(self):
        if self.recording:
            self._read()
            self.paused = True
            self._refresh_state()

    def resume(self):
        if self.recording:
            self._read()  # o que chegou durante a pausa nao entra no arquivo
            self.paused = False
            self._refresh_state()

    def stop_recording(self):
        """Fecha o WAV (o monitor continua). Retorna dados da gravacao."""
        if not self.recording:
            return None
        try:
            self._read()  # recolhe o que ainda estiver no buffer
        except Exception:
            LOG.exception("Leitura final do buffer")
        wav = self._wav
        self._wav = None
        wav.close()
        self.paused = False
        self._refresh_state()
        LOG.info("Gravação encerrada: %s (%.2f s)", self.path, self.seconds)
        return {
            "path": str(self.path),
            "seconds": self.seconds,
            "device": self.device_name,
            "started_at": self.started_at,
        }

    def shutdown(self):
        info = self.stop_recording()
        self._close_source()
        return info


# --------------------------------------------------------------------------
# Reconhecimento: processo trabalhador persistente
# --------------------------------------------------------------------------

def verificar_reconhecimento(script=SCRIPT_TEMPO_REAL):
    """Lista de problemas que impedem o reconhecimento (vazia = pronto)."""
    problemas = []
    if not PYTHON_RECONHECIMENTO.is_file():
        problemas.append(f"Python do reconhecimento não encontrado: {PYTHON_RECONHECIMENTO}")
    if not Path(script).is_file():
        problemas.append(f"Módulo de reconhecimento não encontrado: {script}")
    if not (PASTA_MODELO / "model.bin").is_file():
        problemas.append(f"Modelo Large-v3-Turbo não encontrado: {PASTA_MODELO}")
    return problemas


def _ambiente_reconhecimento():
    env = QProcessEnvironment.systemEnvironment()
    # Ambientes separados: nada do venv do aplicativo vaza para o processo.
    for nome in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP"):
        env.remove(nome)
    env.insert("PYTHONIOENCODING", "utf-8")
    env.insert("PYTHONUNBUFFERED", "1")
    return env


class RecognizerClient(QObject):
    state_changed = Signal(str, str)        # codigo, texto
    ready = Signal(dict)
    words_received = Signal(list, str, bool)  # confirmadas, provisorio, final
    live_metrics = Signal(dict)             # evento palavras completo (antes de words_received)
    paused_ack = Signal()
    stream_closed = Signal(str)
    file_result = Signal(dict)
    windows_result = Signal(dict)       # comando "trechos" (montagem V2)
    error_occurred = Signal(str, bool)      # texto, fatal
    NOME = "Reconhecedor"
    SCRIPT = SCRIPT_TEMPO_REAL

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._buffer = b""
        self.state = "parado"
        self.info = {}

    @property
    def running(self):
        return self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning

    @property
    def is_ready(self):
        return self.running and self.state == "pronto"

    def _set_state(self, code, text):
        self.state = code
        self.state_changed.emit(code, text)

    def start(self):
        if self.running:
            return True
        problemas = verificar_reconhecimento(self.SCRIPT)
        if problemas:
            texto = "\n".join(problemas)
            LOG.error("%s indisponível: %s", self.NOME, texto)
            self._set_state("erro", texto)
            self.error_occurred.emit(texto, True)
            return False
        process = QProcess(self)
        process.setProcessEnvironment(_ambiente_reconhecimento())
        process.setWorkingDirectory(str(self.SCRIPT.parent))
        process.readyReadStandardOutput.connect(self._read_stdout)
        process.readyReadStandardError.connect(self._read_stderr)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._process_error)
        self._process = process
        self._buffer = b""
        self._set_state("carregando", "Iniciando reconhecedor")
        process.start(str(PYTHON_RECONHECIMENTO), ["-u", str(self.SCRIPT)])
        LOG.info("%s iniciado (PID pendente)", self.NOME)
        return True

    def _write(self, kind, payload):
        if self.running:
            self._process.write(kind + struct.pack("<I", len(payload)) + payload)

    def send_audio(self, pcm):
        self._write(b"A", pcm)

    def command(self, cmd, **dados):
        self._write(b"C", json.dumps({"cmd": cmd, **dados}, ensure_ascii=False).encode("utf-8"))

    def stop(self):
        if not self.running:
            return
        process = self._process
        try:
            process.finished.disconnect(self._finished)
        except Exception:
            pass
        self.command("sair")
        process.closeWriteChannel()
        if not process.waitForFinished(4000):
            process.kill()
            process.waitForFinished(2000)
        self._process = None
        self._set_state("parado", "Reconhecedor encerrado")
        LOG.info("Reconhecedor encerrado")

    def _read_stdout(self):
        self._buffer += bytes(self._process.readAllStandardOutput())
        while b"\n" in self._buffer:
            raw, self._buffer = self._buffer.split(b"\n", 1)
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                LOG.warning("Reconhecedor (texto): %s", line)
                continue
            self._dispatch(msg)

    def _dispatch(self, msg):
        evento = msg.get("evento")
        if evento == "estado":
            if self.state != "pronto":
                self._set_state("carregando", msg.get("texto", ""))
            else:
                self.state_changed.emit("pronto", msg.get("texto", ""))
        elif evento == "pronto":
            self.info = msg
            LOG.info("Reconhecedor pronto: %s", msg)
            self._set_state("pronto", f"{msg.get('modelo')} · {msg.get('dispositivo')} · {msg.get('tipo')}")
            self.ready.emit(msg)
        elif evento == "palavras":
            msg["t_recebido"] = time.time()
            self.live_metrics.emit(msg)
            self.words_received.emit(msg.get("palavras", []), msg.get("provisorio", ""), bool(msg.get("final")))
        elif evento == "pausado":
            self.paused_ack.emit()
        elif evento == "fluxo_encerrado":
            self.stream_closed.emit(str(msg.get("id")))
        elif evento == "arquivo_resultado":
            self.file_result.emit(msg)
        elif evento == "trechos_resultado":
            self.windows_result.emit(msg)
        elif evento == "aviso":
            LOG.warning("Reconhecedor: %s", msg.get("texto"))
            self.state_changed.emit(self.state, msg.get("texto", ""))
        elif evento == "erro":
            LOG.error("Reconhecedor: %s", msg.get("texto"))
            fatal = bool(msg.get("fatal"))
            if fatal:
                self._set_state("erro", msg.get("texto", ""))
            self.error_occurred.emit(msg.get("texto", ""), fatal)

    def _read_stderr(self):
        texto = bytes(self._process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        if texto:
            LOG.info("Reconhecedor stderr: %s", texto[-3000:])

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            texto = "Não foi possível iniciar o Python do ambiente de reconhecimento."
            LOG.error(texto)
            self._process = None
            self._set_state("erro", texto)
            self.error_occurred.emit(texto, True)

    def _finished(self, exit_code, exit_status):
        self._process = None
        texto = f"O reconhecedor foi encerrado inesperadamente (código {exit_code})."
        LOG.error(texto)
        self._set_state("erro", texto)
        self.error_occurred.emit(texto, True)


class FastTrackerClient(RecognizerClient):
    """Motor de acompanhamento rapido (somente visual do teleprompter).

    Processo separado (Whisper base na GPU). Suas palavras NUNCA entram na
    montagem, no alinhador confirmado nem na continuidade."""

    fast_words = Signal(dict)
    NOME = "Acompanhamento rápido"
    SCRIPT = SCRIPT_ACOMPANHADOR
    motor = "whisper"

    def _dispatch(self, msg):
        if msg.get("evento") == "rapido":
            msg["t_recebido"] = time.time()
            self.fast_words.emit(msg)
        else:
            super()._dispatch(msg)


def motor_vosk_disponivel():
    """Motor A/C instalado? (pacote vosk no venv de reconhecimento + modelo pt)."""
    pacote = RAIZ / "02_FERRAMENTAS" / "venv_reconhecimento" / "Lib" / "site-packages" / "vosk"
    return (PASTA_MODELO_VOSK / "final.mdl").is_file() and pacote.is_dir()


class VoskTrackerClient(FastTrackerClient):
    """Motor A: acompanhamento visual em fluxo restrito ao roteiro (Vosk/Kaldi,
    CPU, blocos de 100 ms). Somente visual, como o FastTrackerClient."""

    NOME = "Acompanhamento rápido (Vosk)"
    SCRIPT = SCRIPT_ACOMPANHADOR_VOSK
    motor = "vosk"


class DefinitiveAlignJob(QObject):
    """Motor C: alinhamento definitivo do audio original completo ao roteiro
    (processo separado no venv de reconhecimento). Somente leitura do WAV;
    grava <audio>.alinhamento_definitivo.json (arquivo novo)."""

    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, pedido, pasta_pedido, parent=None):
        super().__init__(parent)
        self.pedido = pedido
        self.pasta_pedido = Path(pasta_pedido)
        self._process = None
        self._buffer = b""
        self._stderr = b""
        self._resultado = None
        self._erro = ""
        self.inicio = None

    @property
    def running(self):
        return self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning

    def start(self):
        problemas = []
        if not PYTHON_RECONHECIMENTO.is_file():
            problemas.append(f"Python do reconhecimento não encontrado: {PYTHON_RECONHECIMENTO}")
        if not SCRIPT_ALINHADOR_DEFINITIVO.is_file():
            problemas.append(f"Motor C não encontrado: {SCRIPT_ALINHADOR_DEFINITIVO}")
        if not motor_vosk_disponivel():
            problemas.append(f"Modelo/pacote Vosk não encontrado: {PASTA_MODELO_VOSK}")
        if problemas:
            self.failed.emit("\n".join(problemas))
            return False
        self.pasta_pedido.mkdir(parents=True, exist_ok=True)
        arquivo = self.pasta_pedido / f"pedido_motor_c_{uuid.uuid4().hex[:8]}.json"
        arquivo.write_text(json.dumps(self.pedido, ensure_ascii=False), encoding="utf-8")
        process = QProcess(self)
        process.setProcessEnvironment(_ambiente_reconhecimento())
        process.setWorkingDirectory(str(SCRIPT_ALINHADOR_DEFINITIVO.parent))
        process.readyReadStandardOutput.connect(self._read_stdout)
        process.readyReadStandardError.connect(self._read_stderr)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._process_error)
        self._process = process
        self.inicio = time.time()
        process.start(str(PYTHON_RECONHECIMENTO), ["-u", str(SCRIPT_ALINHADOR_DEFINITIVO), "--pedido", str(arquivo)])
        return True

    def cancel(self):
        if self.running:
            self._process.kill()
            self._process.waitForFinished(3000)

    def _read_stdout(self):
        self._buffer += bytes(self._process.readAllStandardOutput())
        while b"\n" in self._buffer:
            raw, self._buffer = self._buffer.split(b"\n", 1)
            try:
                msg = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if msg.get("evento") == "concluido":
                self._resultado = msg
            elif msg.get("evento") == "erro":
                self._erro = msg.get("texto", "")

    def _read_stderr(self):
        self._stderr = (self._stderr + bytes(self._process.readAllStandardError()))[-4000:]

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._process = None
            self.failed.emit("Não foi possível iniciar o Python do ambiente de reconhecimento (Motor C).")

    def _finished(self, exit_code, exit_status):
        self._read_stdout()
        if exit_code == 0 and self._resultado is not None:
            self._resultado["tempo_s"] = round(time.time() - (self.inicio or time.time()), 2)
            self.finished_ok.emit(self._resultado)
        else:
            detalhe = self._erro or self._stderr.decode("utf-8", errors="replace").strip()[-600:]
            self.failed.emit(detalhe or f"O Motor C terminou com código {exit_code}.")


# --------------------------------------------------------------------------
# Transcricao avulsa de arquivo (processo separado, ferramenta independente)
# --------------------------------------------------------------------------

class TranscriptionJob(QObject):
    status_changed = Signal(str)
    progress_changed = Signal(int)
    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, audio_path, parent=None):
        super().__init__(parent)
        self.audio_path = Path(audio_path)
        self.output_path = caminho_transcricao_json(self.audio_path)
        self._process = None
        self._buffer = b""
        self._stderr = b""
        self._error_line = ""

    @property
    def running(self):
        return self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning

    def start(self):
        problemas = verificar_reconhecimento(SCRIPT_TRANSCRICAO)
        if problemas:
            self.failed.emit("\n".join(problemas))
            return False
        process = QProcess(self)
        process.setProcessEnvironment(_ambiente_reconhecimento())
        process.setWorkingDirectory(str(SCRIPT_TRANSCRICAO.parent))
        process.readyReadStandardOutput.connect(self._read_stdout)
        process.readyReadStandardError.connect(self._read_stderr)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._process_error)
        self._process = process
        self.status_changed.emit("Iniciando processo de reconhecimento")
        process.start(str(PYTHON_RECONHECIMENTO), [
            "-u", str(SCRIPT_TRANSCRICAO),
            "--audio", str(self.audio_path),
            "--saida", str(self.output_path),
        ])
        return True

    def cancel(self):
        if self.running:
            self._process.kill()
            self._process.waitForFinished(3000)

    def _read_stdout(self):
        self._buffer += bytes(self._process.readAllStandardOutput())
        while b"\n" in self._buffer:
            raw, self._buffer = self._buffer.split(b"\n", 1)
            line = raw.decode("utf-8", errors="replace").strip()
            tipo, _, texto = line.partition(" ")
            if tipo == "STATUS":
                self.status_changed.emit(texto)
            elif tipo == "PROGRESSO":
                try:
                    self.progress_changed.emit(int(texto))
                except ValueError:
                    pass
            elif tipo == "ERRO":
                self._error_line = texto

    def _read_stderr(self):
        self._stderr = (self._stderr + bytes(self._process.readAllStandardError()))[-4000:]

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failed.emit("Não foi possível iniciar o Python do ambiente de reconhecimento.")
            self._process = None

    def _finished(self, exit_code, exit_status):
        self._read_stdout()
        if exit_code == 0 and exit_status == QProcess.ExitStatus.NormalExit and self.output_path.is_file():
            try:
                data = json.loads(self.output_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as erro:
                self.failed.emit(f"Resultado da transcrição ilegível: {erro}")
                return
            self.finished_ok.emit(data)
        else:
            detalhe = self._error_line or self._stderr.decode("utf-8", errors="replace").strip()[-600:]
            self.failed.emit(detalhe or f"O processo terminou com código {exit_code}.")


# --------------------------------------------------------------------------
# Montagem nao destrutiva
# --------------------------------------------------------------------------

def renderizar_montagem(caminho_original, segmentos, caminho_saida, crossfade=0.02):
    """Gera um NOVO WAV com os segmentos escolhidos, unidos com crossfade curto
    (fade-out/fade-in sobrepostos). O arquivo original nao e alterado."""
    with wave.open(str(caminho_original), "rb") as origem:
        taxa = origem.getframerate()
        canais = origem.getnchannels()
        largura = origem.getsampwidth()
        total = origem.getnframes()
        dados = origem.readframes(total)
    if largura != 2 or canais != 1:
        raise ValueError("A montagem requer WAV mono PCM 16 bits.")
    amostras = array("h")
    amostras.frombytes(dados)
    saida = array("h")
    n_fade = max(1, int(crossfade * taxa))
    for seg in segmentos:
        a = max(0, int(seg["inicio"] * taxa))
        b = min(total, int(seg["fim"] * taxa))
        if b - a < 2 * n_fade:
            continue
        trecho = amostras[a:b]
        if not saida:
            for i in range(n_fade):  # fade-in no inicio da montagem
                trecho[i] = int(trecho[i] * i / n_fade)
            saida.extend(trecho)
            continue
        inicio_sobreposicao = len(saida) - n_fade
        for i in range(n_fade):
            g = i / n_fade
            v = saida[inicio_sobreposicao + i] * (1.0 - g) + trecho[i] * g
            saida[inicio_sobreposicao + i] = max(-32768, min(32767, int(v)))
        saida.extend(trecho[n_fade:])
    if saida:
        for i in range(min(n_fade, len(saida))):  # fade-out no final
            k = len(saida) - 1 - i
            saida[k] = int(saida[k] * i / n_fade)
    temporario = Path(caminho_saida).with_name(Path(caminho_saida).name + ".parcial")
    with wave.open(str(temporario), "wb") as destino:
        destino.setnchannels(1)
        destino.setsampwidth(2)
        destino.setframerate(taxa)
        destino.writeframes(saida.tobytes())
    temporario.replace(caminho_saida)
    return len(saida) / taxa
