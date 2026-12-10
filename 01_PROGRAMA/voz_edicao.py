# -*- coding: utf-8 -*-
"""Captura exclusiva de instruções curtas, sem usar a sessão do Estúdio."""
import json, tempfile, wave
from pathlib import Path
from PySide6.QtCore import QBuffer,QIODevice,QTimer,QProcess
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QTextEdit,QMessageBox
from refino_ui import IconButton as QPushButton

class VozEdicao(QDialog):
    def __init__(self,root,parent=None):
        super().__init__(parent); self.root=Path(root); self.setWindowTitle('Instrução de Edição por Voz'); self.setMinimumWidth(480)
        self.source=None; self.buffer=None; self.proc=None; self.tmp=None; self.formato=None
        layout=QVBoxLayout(self); self.status=QLabel('Preparando o microfone…'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.texto=QTextEdit(); self.texto.setPlaceholderText('Sua instrução transcrita aparece aqui. Você também pode digitá-la.'); layout.addWidget(self.texto)
        self.mic=QPushButton('■  Encerrar Captura'); self.mic.clicked.connect(self.toggle); layout.addWidget(self.mic)
        row=QHBoxLayout(); cancel=QPushButton('Cancelar'); cancel.clicked.connect(self.reject); row.addWidget(cancel); self.send=QPushButton('Aplicar Instrução'); self.send.clicked.connect(self.send_instruction); row.addWidget(self.send); layout.addLayout(row)
        self.timer=QTimer(self); self.timer.setSingleShot(True); self.timer.timeout.connect(self.finish_capture)
        QTimer.singleShot(0,self.start_capture)
    def start_capture(self):
        try:
            from PySide6.QtMultimedia import QMediaDevices,QAudioSource,QAudioFormat
            device=QMediaDevices.defaultAudioInput()
            # Reutiliza o nome escolhido no Estúdio, se a leitura de configuração o disponibilizar.
            win=self.parent().window() if self.parent() else None
            rec=getattr(win,'recording_page',None)
            if rec and (getattr(rec,'session',None) or getattr(rec,'_v3_jobs',{}) or getattr(rec,'_v2_jobs',{})):
                raise RuntimeError('Encerre a gravação e a montagem antes de usar o microfone de edição.')
            name=getattr(rec,'selected_microphone','') or getattr(getattr(rec,'engine',None),'device_name','')
            if name:
                device=next((d for d in QMediaDevices.audioInputs() if d.description()==name),device)
            if device.isNull(): raise RuntimeError('Nenhum microfone disponível.')
            fmt=None
            for rate in (16000,48000,44100):
                for channels in (1,2):
                    f=QAudioFormat(); f.setSampleRate(rate); f.setChannelCount(channels); f.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                    if device.isFormatSupported(f): fmt=f; break
                if fmt is not None: break
            if fmt is None: raise RuntimeError('Microfone sem formato PCM de 16 bits compatível.')
            self.formato=fmt; self.buffer=QBuffer(self); self.buffer.open(QIODevice.OpenModeFlag.ReadWrite)
            self.source=QAudioSource(device,fmt,self); self.source.start(self.buffer)
            self.status.setText('Ouvindo… fale sua instrução. Clique em Encerrar Captura quando terminar. (Máximo 90 segundos.)')
            self.mic.setText('■  Encerrar Captura'); self.send.setEnabled(False); self.timer.start(90000)
        except Exception as e:
            self.stop_audio(); self.status.setText('Captura indisponível: '+str(e)+' Você pode digitar o comando.'); self.mic.setText('🎙  Tentar Microfone'); self.send.setEnabled(True)
    def toggle(self):
        if self.source is not None: self.finish_capture()
        elif self.proc is None: self.start_capture()
    def stop_audio(self):
        self.timer.stop()
        if self.source is not None:
            self.source.stop(); self.source.deleteLater(); self.source=None
        data=bytes(self.buffer.data()) if self.buffer is not None else b''
        if self.buffer is not None: self.buffer.close(); self.buffer.deleteLater(); self.buffer=None
        return data
    def finish_capture(self):
        data=self.stop_audio()
        try:
            if self.formato is None or len(data)<self.formato.sampleRate()*self.formato.channelCount(): raise RuntimeError('Áudio muito curto; tente novamente.')
            models=[p.parent for p in (self.root/'03_MODELOS_IA'/'whisper').rglob('model.bin') if (p.parent/'config.json').is_file()]
            models.sort(key=lambda p:(0 if 'base' in str(p).lower() else 1 if 'small' in str(p).lower() else 2,len(str(p))))
            if not models: raise RuntimeError('Modelo Whisper local não encontrado; nenhum download foi iniciado.')
            python=self.root/'02_FERRAMENTAS'/'venv_reconhecimento'/'Scripts'/'python.exe'
            if not python.is_file(): raise RuntimeError('Ambiente de reconhecimento não localizado.')
            self.tmp=tempfile.TemporaryDirectory(prefix='fabrica_instrucao_'); path=Path(self.tmp.name)/'instrucao.wav'
            channels=self.formato.channelCount(); data=data[:len(data)//(channels*2)*(channels*2)]
            with wave.open(str(path),'wb') as w: w.setnchannels(channels); w.setsampwidth(2); w.setframerate(self.formato.sampleRate()); w.writeframes(data)
            self.proc=QProcess(self); self.proc.setProgram(str(python)); self.proc.setArguments([str(Path(__file__).with_name('transcrever_instrucao.py')),str(models[0]),str(path)])
            self.proc.finished.connect(self.transcribed); self.proc.errorOccurred.connect(self.process_error); self.mic.setEnabled(False); self.send.setEnabled(False); self.status.setText('Transcrevendo localmente…'); self.proc.start()
        except Exception as e:
            self.cleanup_temp(); self.status.setText(str(e)+' Você também pode digitar a instrução.'); self.mic.setText('🎙  Tentar Microfone'); self.send.setEnabled(True)
    def cleanup_temp(self):
        if self.tmp is not None: self.tmp.cleanup(); self.tmp=None
    def process_error(self,error):
        if self.proc is not None and self.proc.state()==QProcess.ProcessState.NotRunning: self.transcribed(-1,None)
    def transcribed(self,code,status):
        proc=self.proc
        if proc is None: return
        self.proc=None
        try:
            raw=bytes(proc.readAllStandardOutput()).decode('utf-8',errors='replace'); result=json.loads(raw.strip().splitlines()[-1])
            if code or not result.get('texto'): raise ValueError('Nenhuma instrução reconhecida.')
            self.texto.setPlainText(result['texto']); self.status.setText('Confira a instrução e clique em Aplicar Instrução. Somente o texto será enviado ao Gemini.')
        except Exception: self.status.setText('Não foi possível transcrever. Tente novamente ou digite sua instrução.')
        finally:
            proc.deleteLater(); self.cleanup_temp(); self.mic.setEnabled(True); self.mic.setText('🎙  Gravar Novamente'); self.send.setEnabled(True)
    def send_instruction(self):
        if self.texto.toPlainText().strip(): self.accept()
        else: QMessageBox.information(self,'Instrução','Fale ou digite uma instrução primeiro.')
    def done(self,r):
        self.stop_audio()
        if self.proc is not None:
            proc=self.proc; self.proc=None; proc.kill(); proc.waitForFinished(2000); proc.deleteLater()
        self.cleanup_temp(); super().done(r)
