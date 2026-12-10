# -*- coding: utf-8 -*-
"""Dados da interface: não grava áudio, não usa rede e não acessa credenciais."""
import hashlib, json, re, unicodedata
from datetime import datetime
from copy import deepcopy

CAMPOS = ('title','summary','terror','ending','narrative','protagonist','age','protagonist_gender','female_names','male_names')

def assinatura_ficha(s):
    return hashlib.sha256(json.dumps([s.get(k) for k in ('title','summary','terror','ending')],ensure_ascii=False).encode()).hexdigest()

def assunto(s):
    if s.get('card_topic') and s.get('card_topic_source')==assinatura_ficha(s):
        return str(s['card_topic']).strip()
    # Fallback sem IA: título e trecho da FICHA, jamais início da narrativa.
    t=(s.get('title') or 'Relato').strip()
    resumo=' '.join((s.get('summary') or '').split())
    if not resumo: return t
    trecho=re.split(r'(?<=[.!?])\s+',resumo,maxsplit=1)[0]
    if len(trecho)>85: trecho=trecho[:82].rsplit(' ',1)[0]+'…'
    return t+' — '+trecho

def progresso(p):
    ss=p.get('sections') or []
    if not ss: return 0
    aprovados=sum(bool(s.get('saved_at') and all((s.get(k) or '').strip() for k in ('summary','terror','ending'))) for s in ss)
    if p.get('status') in ('Pronto para gravar','Finalizado') and aprovados==len(ss): return 100
    return min(99,int(100*aprovados/len(ss)))

def dados_editoriais(p):
    return [p.get(k) for k in ('title','theme','duration','duration_minutes','prompt_id','opening','closing','episode_number','volume','category')]+[[s.get('id'),*[s.get(k) for k in CAMPOS]] for s in p.get('sections',[])]

def atualizar_datas(p, anterior, agora):
    if anterior:
        p['created_at']=anterior.get('created_at') or p.get('created_at','')
        mudou=dados_editoriais(p)!=dados_editoriais(anterior)
        if mudou:
            p['last_edited_at']=agora
        else:
            p['last_edited_at']=anterior.get('last_edited_at') or anterior.get('updated_at','')
        if progresso(p)==100:
            p['creation_finalized_at']=(agora if progresso(anterior)!=100 or mudou else anterior.get('creation_finalized_at',''))
        else:
            p['creation_finalized_at']=''
    else:
        p['last_edited_at']=p.get('created_at') or agora
        p['creation_finalized_at']=agora if progresso(p)==100 else ''
    return p

def data_legivel(s):
    if not s: return 'Não Registrada'
    try:
        return datetime.fromisoformat(str(s)).strftime('%d/%m/%Y às %H:%M')
    except ValueError:
        return str(s).replace('T',' ').replace(' às ',' ',1).replace(' ',' às ',1)

def data_ord(s):
    for f in ('%d/%m/%Y %H:%M','%d/%m/%Y às %H:%M','%Y-%m-%dT%H:%M:%S','%Y-%m-%d %H:%M:%S'):
        try: return datetime.strptime(str(s),f)
        except ValueError: pass
    try: return datetime.fromisoformat(str(s)).replace(tzinfo=None)
    except ValueError: return datetime.min

def chave_nome(s):
    return ''.join(c for c in unicodedata.normalize('NFD',s.casefold().strip()) if unicodedata.category(c)!='Mn')

def mapa_seguro(pares):
    """Rejeita duplicidades e ambiguidades de nomes compostos."""
    usados=set(); mapa={}; orig=set()
    for a,b in pares:
        a=a.strip(); b=b.strip()
        if not a or not b: raise ValueError('Preencha todos os nomes antes de aprovar.')
        ka,kb=chave_nome(a),chave_nome(b)
        if ka in orig or kb in usados: raise ValueError('Há nomes duplicados. Escolha nomes distintos.')
        orig.add(ka); usados.add(kb); mapa[a]=b
    return mapa

def substituir(texto,mapa):
    """Substituição simultânea; usa apelido inicial apenas quando inequívoco."""
    if not texto or not mapa: return texto
    m=dict(mapa); iniciais={}
    for a,b in mapa.items():
        partes=a.split()
        if len(partes)>1: iniciais.setdefault(partes[0],[]).append(b.split()[0])
    for a,bs in iniciais.items():
        if len(bs)==1 and a not in m: m[a]=bs[0]
    pat=r'(?<!\w)(?:'+'|'.join(re.escape(k) for k in sorted(m,key=len,reverse=True))+r')(?!\w)'
    return re.sub(pat,lambda x:m[x.group()],texto)

def aplicar_nomes(s,mapa):
    n=deepcopy(s)
    for k in ('title','summary','terror','ending','narrative','card_topic'):
        if k in n: n[k]=substituir(n[k],mapa)
    n['protagonist']=mapa.get(s.get('protagonist',''),s.get('protagonist',''))
    for k in ('female_names','male_names'): n[k]=[mapa.get(x,x) for x in s.get(k,[])]
    for c in n.get('characters',[]): c['nome']=mapa.get(c.get('nome'),c.get('nome',''))
    n['versions']=list(s.get('versions',[]))+[dict({k:s.get(k,'') for k in CAMPOS},reason='Antes da aprovação dos nomes',saved_at=datetime.now().strftime('%d/%m/%Y %H:%M'))]
    n['saved_at']=''; n['harmony_status']='Aguardando verificação de harmonia'
    if s.get('card_topic_source')==assinatura_ficha(s): n['card_topic_source']=assinatura_ficha(n)
    return n


def assunto_compacto(s):
    fresh=s.get('card_topic') and s.get('card_topic_source')==assinatura_ficha(s)
    if fresh:
        t=' '.join(str(s['card_topic']).split())
        # Drop the action clause when older cards contain a sentence instead of an assunto.
        t=re.split(r'\s+(?:enfrenta|enfrentou|enfrentam|descobre|encontra|encontrou|testemunha|vive|vivencia|assume|assumiu|sofre|percebe|investiga|trabalha|trabalhou|é\s+assombrad[oa])\b',t,maxsplit=1,flags=re.I)[0]
    else:
        text=' '.join(str(s.get('summary') or '').split())
        # Only use words present in the current ficha, never invent a new premise.
        match=re.search(r'\b(?:motorista de caminhão|motorista de ônibus|vigilante noturn[oa]|segurança de hospital|frentista noturn[oa]|enfermeir[oa]|caminhoneir[oa]|galpão abandonado|casa abandonada|fábrica têxtil|hospital abandonado|subestação|central de triagem)\b',text,re.I)
        t=match.group(0) if match else str(s.get('title') or 'Relato sem título').strip()
    return ' '.join(t.split()[:9]).upper()
