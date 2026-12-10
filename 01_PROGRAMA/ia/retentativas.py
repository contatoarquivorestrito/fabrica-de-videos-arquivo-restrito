"""Retentativa apenas para falhas HTTP transitórias antes de aplicar resultados."""
import time, math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from .motor_local import Cancelado, ErroMotor

def gerar_com_retentativas(chamada,cancelado,espera,sleep=time.sleep,clock=time.monotonic):
    tentativa=0
    while True:
        if cancelado(): raise Cancelado('cancelado')
        try: return chamada()
        except ErroMotor as e:
            if getattr(e,'http_status',None) not in (500,502,503,504) and not getattr(e,'transient',False): raise
            tentativa+=1
            atraso=min(60,2**min(tentativa,6))
            raw=getattr(e,'retry_after',None)
            if raw:
                try: atraso=max(atraso,math.ceil(float(raw)))
                except (ValueError,TypeError,OverflowError):
                    try: atraso=max(atraso,math.ceil((parsedate_to_datetime(raw)-datetime.now(timezone.utc)).total_seconds()))
                    except Exception: pass
            fim=clock()+atraso
            while clock()<fim:
                if cancelado(): raise Cancelado('cancelado durante reconexão')
                espera(tentativa,max(1,math.ceil(fim-clock())))
                sleep(min(1,max(0,fim-clock())))
