# Processo isolado de edição, não utilizado pela narração.
import json,sys
from pathlib import Path

def main():
    from faster_whisper import WhisperModel
    model=WhisperModel(sys.argv[1],device='cpu',compute_type='int8',cpu_threads=4,local_files_only=True)
    for vad in (True,False):
        try:
            segments,_=model.transcribe(sys.argv[2],language='pt',beam_size=1,vad_filter=vad,condition_on_previous_text=False)
            text=' '.join(s.text.strip() for s in segments).strip()
            if text:
                print(json.dumps({'texto':text},ensure_ascii=True),flush=True);return
        except Exception as e:
            if not vad:raise
    raise RuntimeError('Nenhuma fala reconhecida')
if __name__=='__main__':
    try: main()
    except Exception as e:
        print(json.dumps({'erro':type(e).__name__+': '+str(e)[:400]},ensure_ascii=True),flush=True);sys.exit(1)
