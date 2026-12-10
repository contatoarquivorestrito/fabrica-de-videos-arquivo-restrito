"""Operações de propriedade exclusiva do projeto; nunca segue referências externas."""
import json, os, shutil, stat, uuid, re
from pathlib import Path

def read_json(p):
    return json.loads(p.read_text(encoding='utf-8'))

def atomic_json(p,data):
    tmp=p.with_name(p.name+'.refino2-'+uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('x',encoding='utf-8') as f:
            json.dump(data,f,ensure_ascii=False,indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if tmp.exists(): tmp.unlink()

def check_regular(p):
    st=p.lstat()
    if p.is_symlink() or getattr(st,'st_file_attributes',0)&0x400:
        raise ValueError('Link ou junção protegido: '+str(p))
    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
        raise ValueError('Tipo de arquivo não permitido: '+str(p))

def check_path(p):
    for a in [p,*p.parents]:
        if a.exists() or a.is_symlink(): check_regular(a)

def check_tree(p):
    check_path(p)
    if p.is_dir():
        for parent,dirs,files in os.walk(p,followlinks=False):
            for n in dirs+files: check_regular(Path(parent)/n)

def reorder(ids,src,dst,after=False):
    ids=list(ids)
    if src==dst or src not in ids or dst not in ids: return ids
    ids.remove(src); ids.insert(ids.index(dst)+int(after),src); return ids

def strings(obj):
    if isinstance(obj,str): yield obj
    elif isinstance(obj,dict):
        for v in obj.values(): yield from strings(v)
    elif isinstance(obj,list):
        for v in obj: yield from strings(v)

def delete_owned_project(db,projects_root,project_id):
    db=Path(db); projects_root=Path(projects_root); pid=str(uuid.UUID(str(project_id)))
    check_path(db); all_projects=read_json(db)
    if not isinstance(all_projects,list) or any(not isinstance(x,dict) for x in all_projects): raise ValueError('Base de projetos inválida.')
    selected=[p for p in all_projects if p.get('id')==project_id]
    if len(selected)!=1: raise ValueError('Projeto não identificado unicamente.')
    others=[p for p in all_projects if p.get('id')!=project_id]
    prefix=pid[:8]
    if any(str(p.get('id','')).lower().startswith(prefix) for p in others): raise ValueError('Identificador de pasta ambíguo.')
    owned=[]
    if projects_root.exists():
        check_path(projects_root)
        # Convenção do Estúdio: slug_<8 primeiros caracteres do UUID>.
        for p in projects_root.iterdir():
            if p.name.lower().endswith('_'+prefix) or p.name.lower()==pid:
                check_tree(p)
                if not p.is_dir(): raise ValueError('Pasta de projeto inválida.')
                # Recursos primários não pertencem ao diretório de um projeto.
                if any(x.name.lower() in ('primarios','primários','biblioteca','shared','compartilhados','arquivos_primarios') for x in p.rglob('*') if x.is_dir()):
                    raise ValueError('Biblioteca primária detectada; exclusão bloqueada.')
                owned.append(p)
    # Não seguir referências externas (vídeos importados, trilhas, vinhetas).
    for other in others:
        for v in strings(other):
            try:
                q=Path(v)
                if q.is_absolute() and any(q.resolve().is_relative_to(p.resolve()) for p in owned):
                    raise ValueError('Arquivo referenciado por outro projeto; exclusão bloqueada.')
            except (OSError,TypeError): pass
    tasks=db.parent/'tarefas_ia'
    if tasks.exists():
        check_path(tasks)
        for p in tasks.glob('*.json*'):
            check_path(p)
            try: data=read_json(p)
            except (OSError,ValueError): continue
            if isinstance(data,dict) and data.get('projeto_id')==project_id: owned.append(p)
    queue=db.parent/'fila_visual.json'; old_queue=None; new_queue=None
    if queue.exists():
        check_path(queue); old_queue=read_json(queue)
        if not isinstance(old_queue,list) or any(not isinstance(x,dict) for x in old_queue): raise ValueError('Fila visual inválida.')
        new_queue=[x for x in old_queue if x.get('projeto_id')!=project_id]
    staged=[]; queue_written=False
    try:
        for p in owned:
            q=p.with_name('.exclusao_'+pid+'_'+uuid.uuid4().hex)
            p.rename(q); staged.append((p,q))
        if new_queue is not None and new_queue!=old_queue:
            atomic_json(queue,new_queue); queue_written=True
        atomic_json(db,others)
    except BaseException:
        if queue_written: atomic_json(queue,old_queue)
        for p,q in reversed(staged):
            if q.exists() and not p.exists(): q.rename(p)
        raise
    pending=[]
    for p,q in staged:
        try:
            check_tree(q)
            if q.is_dir(): shutil.rmtree(q)
            else: q.unlink()
        except (OSError,ValueError): pending.append(str(q))
    return pending
