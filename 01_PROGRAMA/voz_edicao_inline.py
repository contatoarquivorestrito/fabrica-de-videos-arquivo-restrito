import json,tempfile,wave
from pathlib import Path
from PySide6.QtCore import QObject,QBuffer,QIODevice,QTimer,QProcess
from PySide6.QtWidgets import QMessageBox
from refino_ui import icon

class _Status:
    def __init__(self,owner): self.owner=owner
    def setText(self,text):
        o=self.owner
        if text.startswith('Ouvindo'): o.state('Ouvindo...',True)
        elif text.startswith('Transcrevendo'): o.state('Transcrevendo...')
        elif text.startswith('Atualizando'): o.state('Atualizando...')
        elif text.startswith('Captura indisponível') or 'muito curto' in text or 'não encontrado' in text or 'não localizado' in text or text.startswith('Falha'):
            o.state('Aguardando'); o.label.setToolTip(text); QMessageBox.warning(o.parent(),'Edição por Voz',text)
        else:
            o.state('Aguardando'); o.label.setToolTip(text); QMessageBox.warning(o.parent(),'Edição por Voz',text)
class _Mic:
    def __init__(self,owner): self.owner=owner
    def setText(self,text): pass
    def setEnabled(self,ok): self.owner.button.setEnabled(ok)
class _Null:
    def setEnabled(self,ok): pass
class VozInline(QObject):
    def __init__(self,root,parent,button,label,callback):
        super().__init__(parent); self.root=Path(root); self.button=button; self.label=label; self.callback=callback
        self.source=None; self.buffer=None; self.proc=None; self.tmp=None; self.formato=None
        self.status=_Status(self); self.mic=_Mic(self); self.send=_Null()
        self.timer=QTimer(self); self.timer.setSingleShot(True); self.timer.timeout.connect(self.finish_capture)
        self.idle()
    def state(self,text,green=False):
        self.label.setText(text); self.label.setStyleSheet('color:'+('#4ADE80' if green else '#9EABB9'))
        self.button.setIcon(icon('mic','#4ADE80' if green else '#B2C0CC'))
    def idle(self): self.state('Aguardando'); self.button.setEnabled(True)
    def active(self): return self.source is not None or self.proc is not None
    def cancel(self):
        self.stop_audio()
        if self.proc is not None:
            p=self.proc;self.proc=None;p.kill();p.waitForFinished(1000);p.deleteLater()
        self.cleanup_temp();self.idle()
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
            self.status.setText('Ouvindo… clique novamente no microfone para terminar. (Máximo 90 segundos.)')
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
            self.proc=QProcess(self); self.proc.setProgram(str(python)); self.proc.setArguments([str(Path(__file__).with_name('transcrever_instrucao_v3.py')),str(models[0]),str(path)])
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
        self.proc=None; texto=''
        try:
            raw=bytes(proc.readAllStandardOutput()).decode('utf-8',errors='replace'); result=json.loads(raw.strip().splitlines()[-1])
            if code or not result.get('texto'): raise ValueError('Nenhuma instrução reconhecida.')
            texto=result['texto'].strip()
        except Exception:
            detail=result.get('erro','') if 'result' in locals() and isinstance(result,dict) else ''
            stderr=bytes(proc.readAllStandardError()).decode('utf-8',errors='replace').strip()
            # Apenas diagnóstico local; não envia áudio ou logs ao Gemini.
            from datetime import datetime
            try:
                win=self.parent().window(); dest=win.store.directory/'diagnostico_voz_edicao.log'
                with dest.open('a',encoding='utf-8') as f:f.write(f"{datetime.now().isoformat()} | código {code} | {detail} | {stderr[-1800:]}\n")
            except Exception: pass
            self.status.setText('Falha na transcrição ('+str(detail or 'sem texto reconhecido')+'). Consulte diagnostico_voz_edicao.log na pasta de dados da Fábrica.')
        finally:
            proc.deleteLater(); self.cleanup_temp(); self.mic.setEnabled(True)
        if texto:
            self.status.setText('Atualizando...'); self.callback(texto)
        else: self.idle()
