# -*- coding: utf-8 -*-
"""Processo isolado, sem rede. Usa somente modelo Whisper já presente."""
import json,sys
from pathlib import Path

def main():
    from faster_whisper import WhisperModel
    model=WhisperModel(sys.argv[1],device='cpu',compute_type='int8',cpu_threads=4,local_files_only=True)
    segments,_=model.transcribe(sys.argv[2],language='pt',beam_size=3,vad_filter=True,condition_on_previous_text=False)
    print(json.dumps({'texto':' '.join(s.text.strip() for s in segments).strip()},ensure_ascii=True),flush=True)
if __name__=='__main__':
    try: main()
    except Exception as exc:
        print(json.dumps({'erro':type(exc).__name__},ensure_ascii=True),flush=True); sys.exit(1)
