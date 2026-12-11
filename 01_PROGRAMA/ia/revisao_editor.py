# -*- coding: utf-8 -*-
"""Novas tarefas de revisão; não altera adaptador Gemini, cofre ou motor de voz."""
import copy, json, re, hashlib
from . import roteirista as r
from .motor_local import Cancelado

TEXT_FIELDS=('title','summary','terror','ending','narrative','protagonist','age','protagonist_gender','female_names','male_names')
STR={'type':'string'}
INT={'type':'integer'}

def obj(props): return {'type':'object','properties':props,'required':list(props)}
def arr(item): return {'type':'array','items':item}
CONFLICT_SCHEMA=obj({'conflitos':arr(obj({'relato':INT,'outro_relato':INT,'elemento':STR,'explicacao':STR}))})
CONFLICT_SCHEMA['properties']['assuntos']=arr(obj({'relato':INT,'assunto':STR}))
REVIEW_SCHEMA=obj({'summary':STR,'terror':STR,'ending':STR,'assunto_card':STR,
                   'edicoes':arr(obj({'paragrafo':INT,'texto':STR})), 'ordem':arr(INT), 'alteracoes':arr(STR)})

def signature(s):
    return hashlib.sha256(json.dumps([s.get(k) for k in TEXT_FIELDS],ensure_ascii=False).encode()).hexdigest()

def episode_signature(projeto):
    return hashlib.sha256(json.dumps([signature(s) for s in projeto.get('sections',[])],ensure_ascii=False).encode()).hexdigest()

def paragraphs(s): return [p.strip() for p in re.split(r'\n\s*\n',s or '') if p.strip()]

def apply_revision(sec,res):
    new=copy.deepcopy(sec)
    for k in ('summary','terror','ending'):
        if not isinstance(res.get(k),str) or not res[k].strip(): raise ValueError('Revisão incompleta; original preservado.')
        new[k]=res[k].strip()
    ps=paragraphs(sec.get('narrative'))
    edits={}
    for item in res.get('edicoes',[]):
        i=item['paragrafo']; t=item['texto']
        if type(i)!=int or not 1<=i<=len(ps) or i in edits or not isinstance(t,str) or not t.strip(): raise ValueError('Edição de parágrafo inválida; original preservado.')
        edits[i]=t.strip()
    order=res.get('ordem',[]) or list(range(1,len(ps)+1))
    if any(type(i)!=int for i in order) or sorted(order)!=list(range(1,len(ps)+1)):
        raise ValueError('Ordem de parágrafos inválida; original preservado.')
    if edits or order!=list(range(1,len(ps)+1)):
        new['narrative']='\n\n'.join(edits.get(i,ps[i-1]) for i in order)
    topic=res.get('assunto_card','').strip()
    if topic: new['card_topic']=topic[:180]
    return new

def verify(ctx,projeto,prompt_mestre,indices=None,historico_txt='',with_topics=False):
    ss=projeto.get('sections',[])
    if len(ss)<2 and not historico_txt and not with_topics: return []
    fichas=[]
    for i,s in enumerate(ss):
        fichas.append(r.ficha_texto(s,i+1)+'\nMatriz anterior (pode estar desatualizada; prevalece texto atual): '+json.dumps(s.get('ia_meta',{}),ensure_ascii=False)+'\nHistória completa:\n'+(s.get('narrative') or 'Ainda não escrita.'))
    request=('ETAPA: auditoria independente de ORIGINALIDADE, não escreva histórias. Compare os mecanismos de terror explícitos e implícitos, cenas secundárias, clímax e finais. Não considere atividades cotidianas ou cenários incidentais uma repetição. Objetos distintos que se movem sozinhos são o mesmo mecanismo. Máximo um relato com entidade maligna/demoníaca no conjunto; não confunda espírito independente com entidade demoníaca. Só indique conflitos fundamentados, com número real dos dois relatos e descrição concreta. Para conflito com histórico anterior, outro_relato=0 e informe o episódio no texto. Se não houver conflito, lista vazia.\n'
        f'Relatos focais (verifique todos os pares que os envolvem): {indices if indices is not None else "todos"}.\nHISTÓRICO DISPONÍVEL:\n{historico_txt or "Não disponível"}\n\n'+'\n\n'.join(fichas))
    if with_topics: request+='\nTambém informe em assuntos, para cada relato focal, uma frase de 2 a 6 palavras (frase nominal, sem verbo narrativo) que descreva sua premissa concreta atual (cenário, trabalho, evento), sem narrar a abertura.'
    ctx.progresso(descricao='Conferindo originalidade entre relatos')
    res=r.extrair_json(ctx.gerar(r.mensagens(prompt_mestre,request),max_tokens=2500,esquema=CONFLICT_SCHEMA,rotulo='auditoria_originalidade')['texto'])
    conflicts=[]
    for c in res.get('conflitos',[]):
        i,j=c.get('relato'),c.get('outro_relato')
        if type(i)!=int or type(j)!=int or not 1<=i<=len(ss) or not 0<=j<=len(ss) or i==j or (j==0 and not historico_txt): continue
        if indices is not None and i not in indices and j not in indices: continue
        if c.get('elemento','').strip() and c.get('explicacao','').strip(): conflicts.append(c)
    if with_topics:
        topics={x['relato']:x['assunto'].strip()[:180] for x in res.get('assuntos',[]) if type(x.get('relato'))==int and 1<=x['relato']<=len(ss) and isinstance(x.get('assunto'),str)}
        return conflicts,topics
    return conflicts

def tarefa_auditar(ctx,projeto,indice,prompt_mestre,historico_txt=''):
    conflitos,topics=verify(ctx,projeto,prompt_mestre,[indice+1],historico_txt,with_topics=True)
    return {'conflitos':conflitos,'assunto_card':topics.get(indice+1,''),'assinatura':signature(projeto['sections'][indice]),'contexto':episode_signature(projeto)}

def tarefa_revisar(ctx,projeto,indice,prompt_mestre,secao_atual,modo='harmonia',campo='summary',instrucao='',historico_txt=''):
    s=copy.deepcopy(secao_atual)
    campos=('summary','terror','ending')
    fixos=set(s.get('pending_fields') or []) & set(campos)
    if modo=='manual' and campo in campos: fixos.add(campo)
    # A revisão independente não pode desfazer uma alteração ainda pendente.
    bloqueados={k:s[k] for k in campos if k in fixos}
    def ficha_completa(sec):
        ps=paragraphs(sec.get('narrative'))
        return r.ficha_texto(sec,indice+1)+'\nHISTÓRIA NUMERADA:\n'+('\n\n'.join(f'[{i}] {v}' for i,v in enumerate(ps,1)) or 'Ainda não escrita.')
    regras=('Preserve os personagens, a voz narrativa, o estilo, a duração aproximada e todos os acontecimentos não afetados. '
        'Os campos explicitamente fixados pelo usuário são a fonte de verdade SEMÂNTICA: preserve acontecimentos, intenção, desfecho e detalhes solicitados. Pode ajustar palavras, pronomes, gênero e concordância para manter coerência. A identidade atual de cada personagem prevalece sobre referências antigas. '
        'Se o final, ações ou consequências divergirem da história completa, substitua TODOS os parágrafos afetados, inclusive referências anteriores e posteriores. '
        'Não basta mudar a ficha nem declarar que a história está coerente. Confira cronologia, causa e efeito, nomes, concordância, transições e desfecho. '
        'Retorne summary, terror, ending completos; assunto_card curto; edicoes com índice original e texto integral de cada parágrafo alterado; '
        'ordem vazia ou permutação completa; alteracoes com descrição concreta. Não elimine parágrafos. '
        'Se não existir narrativa, não crie uma. Se nada precisar mudar, preserve o texto exatamente.')
    def revisar(sec,extra):
        pedido=('ETAPA: HARMONIZAÇÃO CONTEXTUAL DO RELATO, modo '+modo+'.\n'+regras+'\n'+extra+'\nCAMPOS FIXOS: '+json.dumps(bloqueados,ensure_ascii=False)+'\n'+ficha_completa(sec))
        res=r.extrair_json(ctx.gerar(r.mensagens(prompt_mestre,pedido),max_tokens=8192,esquema=REVIEW_SCHEMA,rotulo='revisao_contextual')['texto'])
        nova=apply_revision(sec,res)
        return nova,res.get('alteracoes',[])
    ctx.progresso(atual=0,total=3,descricao='Sincronizando ficha e história completa')
    nova,mudancas=revisar(s,instrucao or 'Verifique a coerência global sem privilegiar um campo não fixado.')
    esquema=obj({'problemas':arr(STR)})
    def conferir(sec):
        pedido=('ETAPA: VERIFICAÇÃO INDEPENDENTE DE COERÊNCIA. Compare a ficha e cada parágrafo integral. '
                'Liste somente contradições concretas, identificando campos e parágrafos, em problemas. '
                'Confira especialmente se o desfecho e suas consequências coincidem e se a sequência cronológica é válida. '
                'Verifique também a preservação SEMÂNTICA de cada campo editado (não exija identidade literal), a instrução original, nomes e gênero de TODOS os personagens segundo a ficha atual, inclusive artigos, pronomes, profissão, adjetivos e plurais. Não aceite mudança de fatos solicitados. Se não houver contradições, devolva lista vazia. Não exija narrativa quando ainda não escrita.\nCAMPOS EDITADOS: '+json.dumps(bloqueados,ensure_ascii=False)+'\nINSTRUÇÃO: '+instrucao+'\n'+ficha_completa(sec))
        res=r.extrair_json(ctx.gerar(r.mensagens(prompt_mestre,pedido),max_tokens=2048,esquema=esquema,rotulo='verificacao_harmonia')['texto'])
        problemas=res.get('problemas')
        if not isinstance(problemas,list) or any(not isinstance(x,str) or not x.strip() for x in problemas): raise ValueError('Verificação de harmonia inválida.')
        return problemas
    ctx.progresso(atual=1,total=3,descricao='Conferindo a coerência da versão proposta')
    problemas=conferir(nova)
    if problemas:
        nova,mais=revisar(nova,instrucao+'\nCorrija estas contradições específicas: '+json.dumps(problemas,ensure_ascii=False))
        mudancas=list(mudancas)+list(mais)
        if conferir(nova): raise ValueError('Ainda há inconsistências após a segunda revisão. Nenhuma alteração aplicada; tente novamente.')
    candidato=copy.deepcopy(projeto); candidato['sections'][indice]=nova
    ctx.progresso(atual=2,total=3,descricao='Conferindo exclusividade dos acontecimentos')
    conflicts=verify(ctx,candidato,prompt_mestre,[indice+1],historico_txt)
    ctx.progresso(atual=3,total=3,descricao='Revisão e conferência concluídas')
    return {'secao':nova,'assinatura':signature(s),'contexto':episode_signature(projeto),'novo_contexto':episode_signature(candidato),'conflitos':conflicts,'alteracoes':mudancas,'harmonia_verificada':True}

def _audit_generation(ctx,projeto,prompt_mestre,indices,history):
    try: return {'conflitos':verify(ctx,projeto,prompt_mestre,indices,history),'auditoria_ok':True}
    except Cancelado: raise
    except Exception: return {'conflitos':[],'auditoria_ok':False}

def tarefa_criar_relatos_verificada(ctx,projeto,prompt_mestre,ppm,historico_txt,indices=None):
    result=r.tarefa_criar_relatos(ctx,projeto,prompt_mestre,ppm,historico_txt,indices)
    candidato=copy.deepcopy(projeto)
    for k,f in result.get('fichas',{}).items():
        i=int(k); candidato['sections'][i]=r.ficha_para_secao(f,candidato['sections'][i]); candidato['sections'][i]['narrative']=''
    result.update(_audit_generation(ctx,candidato,prompt_mestre,None if indices is None else [i+1 for i in indices],historico_txt))
    return result

def tarefa_historia_verificada(ctx,projeto,indice,prompt_mestre,ppm,palavras_por_bloco=650,historico_txt=''):
    result=r.tarefa_historia(ctx,projeto,indice,prompt_mestre,ppm,palavras_por_bloco,historico_txt)
    candidato=copy.deepcopy(projeto); candidato['sections'][indice]['narrative']=result.get('narrative',result.get('narrativa',''))
    result.update(_audit_generation(ctx,candidato,prompt_mestre,[indice+1],historico_txt))
    return result


CHAR_SCHEMA=copy.deepcopy(REVIEW_SCHEMA)
CHAR_SCHEMA['properties']['personagens']=arr(obj({'nome':STR,'genero':STR,'funcao':STR}))
CHAR_SCHEMA['required'].append('personagens')

def tarefa_personagens(ctx,projeto,indice,prompt_mestre,secao_atual,candidato_nomes,roster_anterior,propostas,historico_txt=''):
    s=candidato_nomes
    ps=paragraphs(s.get('narrative'))
    personagens=s.get('characters',[])
    # Cadastro aprovado é a fonte de verdade, inclusive se a lista antiga estiver desatualizada.
    roles={x.get('nome'):x.get('funcao','') for x in personagens}
    roster={n:'Feminino' for n in s.get('female_names',[])}
    roster.update({n:'Masculino' for n in s.get('male_names',[])})
    if s.get('protagonist'): roster[s['protagonist']]=s.get('protagonist_gender','Feminino')
    personagens=[{'nome':n,'genero':g,'funcao':roles.get(n,'')} for n,g in roster.items()]
    pedido=('ETAPA: aprovar nova composição dos personagens. A lista NOVA é obrigatória e prevalece sobre qualquer nome, gênero ou função gramatical antigos. Corrija cada referência individual e coletiva, inclusive todos os grupos que passaram de homens para mulheres ou vice-versa. Corrija também a flexão da profissão do protagonista. Preserve os acontecimentos e os gêneros de pessoas não alteradas. Integre cada novo personagem de forma orgânica, respeite profissão/papel já especificado na ficha ou deduza uma função coerente se ausente. Ajuste pronomes, gênero e concordância, cenas, diálogos e consequências. Remova referências aos personagens excluídos, preservando enredo, estilo e partes não afetadas. Não acrescente nomes além dos aprovados. O protagonista não se apresenta pelo próprio nome. Retorne summary, terror, ending, assunto_card curto (2–6 palavras, frase nominal sem verbo narrativo), personagens com nome, gênero e função coerentes para todos os personagens aprovados, edicoes somente para parágrafos que precisam mudar (índice original, texto integral; se necessário, acrescente cenas dentro de uma substituição), ordem vazia ou permutação de TODOS os índices originais, alteracoes. Não gere história se ela ainda não existir.\n'
      + 'LISTA ANTERIOR: '+json.dumps(roster_anterior,ensure_ascii=False)+'\nLISTA NOVA: '+json.dumps(personagens,ensure_ascii=False)
      +'\nFICHA ATUAL:\n'+r.ficha_texto(s,indice+1)+'\nHISTÓRIA NUMERADA:\n'+'\n\n'.join(f'[{i}] {p}' for i,p in enumerate(ps,1)))
    ctx.progresso(atual=0,total=2,descricao='Integrando personagens ao relato')
    res=r.extrair_json(ctx.gerar(r.mensagens(prompt_mestre,pedido),max_tokens=8192,esquema=CHAR_SCHEMA,rotulo='integracao_personagens')['texto'])
    new=apply_revision(s,res)
    expected={(x['nome'],x['genero']) for x in personagens}
    returned=res.get('personagens',[])
    if len(returned)!=len(expected) or {(x['nome'],x['genero']) for x in returned}!=expected or any(not x.get('funcao','').strip() for x in returned): raise ValueError('Lista de personagens da revisão não corresponde à lista aprovada.')
    # O novo personagem precisa participar da narrativa existente, não só da ficha.
    old=set(roster_anterior.get('female',[])+roster_anterior.get('male',[]))
    new_names={x['nome'] for x in returned}; added=new_names-old
    if ps:
        for n in added-{s.get('protagonist','')}:
            if not re.search(r'(?<!\w)'+re.escape(n)+r'(?!\w)',new['narrative'],re.I): raise ValueError('Personagem novo não localizado na narrativa: '+n)
    new['characters']=returned
    for person in returned:
        if person['nome']==new.get('protagonist') and person['funcao'].strip().casefold()!='protagonista':
            new['protagonist_profession']=person['funcao'].strip()
    # Segunda verificação usa o cadastro novo e não a ficha antiga.
    audit='ETAPA: verificar integração de personagens. Liste problemas concretos de nome, gênero, artigos, pronomes, profissões, plurais, referências a excluídos e coerência entre campos e narrativa. Cadastro aprovado: '+json.dumps(personagens,ensure_ascii=False)+'\n'+r.ficha_texto(new,indice+1)+'\n'+(new.get('narrative') or '')
    check=r.extrair_json(ctx.gerar(r.mensagens(prompt_mestre,audit),max_tokens=2048,esquema=obj({'problemas':arr(STR)}),rotulo='verificacao_personagens')['texto'])
    if check.get('problemas')!=[]: raise ValueError('A conferência dos personagens apontou inconsistências; nenhuma revisão aplicada. Revise a proposta e tente novamente.')
    new['approved_roster']={'female':new['female_names'],'male':new['male_names'],'protagonist':new['protagonist'],'gender':new['protagonist_gender']}
    new.pop('fields_ok_signature',None)
    candidate=copy.deepcopy(projeto);candidate['sections'][indice]=new
    ctx.progresso(atual=1,total=2,descricao='Conferindo originalidade após adaptação')
    conflicts=verify(ctx,candidate,prompt_mestre,[indice+1],historico_txt)
    return {'secao':new,'assinatura':signature(secao_atual),'contexto':episode_signature(projeto),'novo_contexto':episode_signature(candidate),'conflitos':conflicts,'alteracoes':res.get('alteracoes',[]),'propostas':propostas}


def tarefa_editar_campo(ctx,projeto,indice,prompt_mestre,secao_atual,modo='voz_campo',campo='summary',instrucao='',historico_txt=''):
    if campo not in ('summary','terror','ending') or not instrucao.strip(): raise ValueError('Instrução inválida.')
    schema=obj({'texto':STR})
    pedido=('ETAPA: EDITAR SOMENTE UM CAMPO DA FICHA. Não escreva a história completa. '
            'Responda somente o novo parágrafo do campo indicado, substancial e concreto, sem mudar os outros campos. '
            'A instrução confirmada pelo usuário é a prioridade. Execute cada detalhe explicitamente pedido, preserve o restante do campo, não invente acontecimentos, não confunda nomes nem gênero e não substitua a intenção por uma alternativa. As consequências serão harmonizadas em outra etapa. '
            f'CAMPO: {campo}\nINSTRUÇÃO: {instrucao}\nFICHA: '+r.ficha_texto(secao_atual,indice+1))
    ctx.progresso(descricao='Editando somente o campo selecionado')
    res=r.extrair_json(ctx.gerar(r.mensagens(prompt_mestre,pedido),max_tokens=1800,esquema=schema,rotulo='edicao_campo')['texto'])
    texto=res.get('texto','').strip()
    if not texto:raise ValueError('Campo vazio; texto anterior preservado.')
    nova=copy.deepcopy(secao_atual);nova[campo]=texto
    nova['pending_fields']=sorted(set(nova.get('pending_fields',[]))|{campo})
    nova.pop('fields_ok_signature',None);nova['harmony_status']='Aguardando verificação de harmonia'
    return {'secao':nova,'assinatura':signature(secao_atual),'contexto':episode_signature(projeto),'conflitos':[]}


def tarefa_titulos_compacta(ctx,projeto,indice,prompt_mestre,historico_txt=''):
    secao=projeto['sections'][indice]
    usados=[s.get('title','') for s in projeto['sections']]
    pedido=('ETAPA EXCLUSIVA: proponha 8 títulos curtos, originais, em português brasileiro, estilo gótico, adequados à ficha. '
            'Não gere a narrativa, não descreva cenas adicionais. Responda somente JSON.\n'+r.ficha_texto(secao,indice+1)+'\nTítulos a evitar: '+ '; '.join(usados))
    ctx.progresso(descricao='Criando sugestões de títulos')
    res=r.extrair_json(ctx.gerar(r.mensagens(prompt_mestre,pedido),max_tokens=1800,esquema=r.ESQUEMA_TITULOS,rotulo='titulos')['texto'])
    ts=list(dict.fromkeys(t.strip() for t in res.get('titulos',[]) if isinstance(t,str) and t.strip() and t.strip().casefold() not in {u.casefold() for u in usados}))
    if not ts:raise ValueError('Nenhuma sugestão inédita retornada.')
    return {'titulos':ts}
