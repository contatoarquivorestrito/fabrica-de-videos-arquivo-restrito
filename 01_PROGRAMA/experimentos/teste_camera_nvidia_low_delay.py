import sys
import socket
import struct
import plistlib
import subprocess
import threading
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel,
    QPushButton, QVBoxLayout
)

FFMPEG = r"D:\FABRICA_ARQUIVO_RESTRITO\02_FERRAMENTAS\FFmpeg\bin\ffmpeg.exe"

LARGURA = 960
ALTURA = 540

def receber(sock, n):
    dados = bytearray()
    while len(dados) < n:
        parte = sock.recv(n - len(dados))
        if not parte:
            raise ConnectionError("Conexao encerrada")
        dados.extend(parte)
    return bytes(dados)

def comando(sock, mensagem):
    mensagem.update({
        "ClientVersionString": "Fabrica de Videos",
        "ProgName": "Arquivo Restrito",
        "kLibUSBMuxVersion": 3
    })

    dados = plistlib.dumps(mensagem)
    sock.sendall(
        struct.pack("<IIII", 16 + len(dados), 1, 8, 1) + dados
    )

    tamanho, versao, tipo, tag = struct.unpack(
        "<IIII", receber(sock, 16)
    )

    if not 16 <= tamanho <= 1048576:
        raise ValueError("Resposta USBMux invalida")

    return plistlib.loads(receber(sock, tamanho - 16))


class Camera(QWidget):

    def __init__(self):
        super().__init__()

        self.setWindowTitle(
            "FABRICA DE VIDEOS - CAMERA AO VIVO"
        )
        self.resize(1000, 650)

        self.setStyleSheet("""
            QWidget {
                background: #111318;
                color: white;
                font-family: Segoe UI;
                font-size: 15px;
            }
            QPushButton {
                background: #b91c1c;
                border: none;
                border-radius: 6px;
                padding: 12px;
                font-weight: bold;
            }
        """)

        self.ativo = True
        self.ultimo_quadro = None
        self.lock = threading.Lock()
        self.socket = None
        self.ffmpeg = None
        self.recebidos = 0
        self.decodificados = 0
        self.status = "CONECTANDO AO IPHONE..."

        layout = QVBoxLayout(self)

        titulo = QLabel("ARQUIVO RESTRITO | CAMERA AO VIVO")
        titulo.setAlignment(Qt.AlignCenter)
        layout.addWidget(titulo)

        self.imagem = QLabel("Aguardando imagem da camera...")
        self.imagem.setAlignment(Qt.AlignCenter)
        self.imagem.setMinimumSize(480, 270)
        self.imagem.setStyleSheet("background: black;")
        layout.addWidget(self.imagem, 1)

        self.info = QLabel(self.status)
        layout.addWidget(self.info)

        self.botao = QPushButton("ENCERRAR TESTE")
        self.botao.clicked.connect(self.close)
        layout.addWidget(self.botao)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.atualizar)
        self.timer.start(16)

        threading.Thread(
            target=self.capturar,
            daemon=True
        ).start()

    def capturar(self):

        try:
            with socket.create_connection(
                ("127.0.0.1", 27015), timeout=8
            ) as s:
                resposta = comando(
                    s, {"MessageType": "ListDevices"}
                )

            usb = [
                d for d in resposta.get("DeviceList", [])
                if d.get("Properties", {}).get(
                    "ConnectionType"
                ) == "USB"
            ]

            if len(usb) != 1:
                raise RuntimeError("iPhone USB indisponivel")

            self.socket = socket.create_connection(
                ("127.0.0.1", 27015), timeout=5
            )

            resposta = comando(self.socket, {
                "MessageType": "Connect",
                "DeviceID": usb[0]["DeviceID"],
                "PortNumber": socket.htons(9979)
            })

            if resposta.get("Number") != 0:
                raise RuntimeError("LensLink recusou conexao")

            if not self.ativo:
                return

            self.status = "USB CONECTADO - AGUARDANDO VIDEO"

            self.ffmpeg = subprocess.Popen([
                FFMPEG,
                "-hide_banner",
                "-loglevel", "error",
                "-probesize", "32768",
                "-analyzeduration", "0",
                "-f", "h264",
                "-c:v", "h264_cuvid",
                "-resize", "960x540",
                "-flags", "low_delay",
                "-i", "pipe:0",
                "-an",
                "-pix_fmt", "rgb24",
                "-f", "rawvideo",
                "pipe:1"
            ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=None,
                bufsize=0
            )

            threading.Thread(
                target=self.ler_imagens,
                daemon=True
            ).start()

            iniciado = False

            while self.ativo:

                cabecalho = receber(self.socket, 20)

                magic, versao, tipo, flags, pts, tamanho = \
                    struct.unpack(">4sBBHQI", cabecalho)

                if magic != b"OBSC" or versao != 1:
                    raise ValueError("Cabecalho invalido")

                if tamanho > 16 * 1024 * 1024:
                    raise ValueError("Pacote muito grande")

                dados = receber(self.socket, tamanho)

                if tipo == 3:

                    if flags & 1:
                        iniciado = True

                    if iniciado:
                        restante = memoryview(dados)
                        while restante and self.ativo:
                            n = self.ffmpeg.stdin.write(restante)
                            if not n:
                                raise RuntimeError("Pipe encerrado")
                            restante = restante[n:]

                        self.recebidos += 1
                        self.status = "CAMERA USB CONECTADA"

        except Exception as erro:
            if self.ativo:
                self.status = "ERRO: " + str(erro)
                print(self.status)

        finally:
            self.limpar()

    def ler_imagens(self):

        tamanho = LARGURA * ALTURA * 3

        try:
            while self.ativo:

                dados = bytearray()

                while len(dados) < tamanho:
                    parte = self.ffmpeg.stdout.read(
                        tamanho - len(dados)
                    )

                    if not parte:
                        return

                    dados.extend(parte)

                imagem = QImage(
                    bytes(dados),
                    LARGURA,
                    ALTURA,
                    LARGURA * 3,
                    QImage.Format_RGB888
                ).copy()

                with self.lock:
                    self.ultimo_quadro = imagem
                    self.decodificados += 1

        except Exception as erro:
            if self.ativo:
                self.status = "ERRO DE VIDEO: " + str(erro)

    def atualizar(self):

        with self.lock:
            imagem = self.ultimo_quadro
            self.ultimo_quadro = None

        if imagem is not None:
            self.imagem.setPixmap(
                QPixmap.fromImage(imagem).scaled(
                    self.imagem.size(),
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation
                )
            )

        self.info.setText(
            f"{self.status} | "
            f"Recebidos: {self.recebidos} | "
            f"Decodificados: {self.decodificados}"
        )

    def limpar(self):

        if self.socket:
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.socket.close()
            except OSError:
                pass

        if self.ffmpeg:
            try:
                self.ffmpeg.terminate()
            except OSError:
                pass

    def closeEvent(self, evento):
        self.ativo = False
        self.timer.stop()
        self.limpar()
        print("TESTE DE CAMERA ENCERRADO")
        evento.accept()


app = QApplication(sys.argv)
janela = Camera()
janela.show()
sys.exit(app.exec())
