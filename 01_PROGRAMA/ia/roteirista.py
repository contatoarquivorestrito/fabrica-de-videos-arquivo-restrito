# -*- coding: utf-8 -*-
"""
Tarefas textuais da Fabrica (sem Qt). Cada tarefa recebe um "contexto" que
oferece: gerar(...), progresso(...), checkpoint(...), retomada, cancelado().

O PROMPT MESTRE do usuario e enviado INTEGRAL e IDENTICO como primeira
mensagem de todas as chamadas (nunca resumido, nunca fixado no codigo). As
instrucoes da aplicacao vem depois e so definem a ETAPA do fluxo do Prompt
Mestre e o FORMATO de entrega exigido pelos campos da tela.
"""

import hashlib
import json
import math
import re
import unicodedata

VERSAO_TAREFAS = "1.0"

CABECALHO_APP = (
    "INSTRUÇÕES DA APLICAÇÃO — FÁBRICA DE VÍDEOS (ARQUIVO RESTRITO)\n"
    "O texto anterior é o PROMPT MESTRE do usuário, integral. Ele prevalece sobre qualquer outra orientação "
    "de estilo, conteúdo e regras. Esta mensagem apenas informa a ETAPA atual do fluxo previsto no Prompt "
    "Mestre e o FORMATO de entrega exigido pelo aplicativo para preencher os campos da tela.\n"
    "- Não há acesso à internet nesta execução: não alegue pesquisa realizada.\n"
    "- O único histórico disponível é o informado abaixo: não alegue verificações além dele.\n"
    "- Responda somente com o conteúdo pedido, sem comentários, títulos extras ou notas técnicas.\n"
    "- Português do Brasil, com vocabulário e regência brasileiros (trem, ônibus, celular, geladeira; "
    "nunca formas de Portugal como comboio, autocarro, telemóvel, frigorífico).\n"
)


# ----------------------------------------------------------------------
# Utilidades puras
# ----------------------------------------------------------------------
def sha_prompt(texto):
    return hashlib.sha256((texto or "").encode("utf-8")).hexdigest()[:16]


def contar_palavras(texto):
    return len(re.findall(r"\w+(?:[-']\w+)*", texto or "", flags=re.UNICODE))


def distribuir_minutos(total_min, quantidade):
    """Duracao do EPISODIO COMPLETO dividida entre os relatos. O primeiro
    recebe mais espaco para o gancho (referencia do Prompt Mestre: 40 min em
    3 relatos = 15, 12 e 13)."""
    quantidade = max(1, int(quantidade))
    if quantidade == 1:
        return [int(total_min)]
    pesos = [1.2] + [1.0] * (quantidade - 1)
    soma = sum(pesos)
    brutos = [total_min * p / soma for p in pesos]
    minutos = [max(1, int(math.floor(b))) for b in brutos]
    restos = sorted(range(quantidade), key=lambda i: brutos[i] - minutos[i], reverse=True)
    for i in restos[: int(total_min) - sum(minutos)]:
        minutos[i] += 1
    # O arredondamento pode anular a prioridade do primeiro relato (ex.: 10 min
    # em 2 = 5 + 5). Nesse caso ele recebe 1 minuto do maior dos demais.
    maior = max(range(1, quantidade), key=lambda i: minutos[i])
    if minutos[0] <= minutos[maior] and minutos[maior] > 1:
        minutos[maior] -= 1
        minutos[0] += 1
    return minutos


def calibrar_ppm(sessoes):
    """Palavras por minuto do narrador a partir de sessoes gravadas
    (lista de dicts com 'palavras' e 'segundos_fala'). None se insuficiente."""
    palavras = sum(s.get("palavras", 0) for s in sessoes)
    segundos = sum(s.get("segundos_fala", 0) for s in sessoes)
    if palavras < 150 or segundos < 60:
        return None
    return round(palavras / (segundos / 60.0))


# Mais-que-perfeito simples (proibido pelo Prompt Mestre): formas frequentes
# na 1a/3a pessoa do singular e qualquer 1a pessoa do plural em -áramos etc.
_MQP_SINGULAR = set("""
olhara trouxera estivera fizera dissera percebera erguera ouvira sentira caminhara pusera permanecera
tornara falara tivera pudera quisera soubera abrira ficara deixara chegara voltara entrara saíra morrera
acontecera conseguira começara encontrara perdera esquecera lembrara chamara passara levara pedira vivera
dormira acordara correra gritara chorara sorrira pensara decidira tentara prometera escondera descobrira
aparecera desaparecera parara notara vira dera fugira subira descera crescera nascera bebera comera
""".split())
_MQP_PLURAL = re.compile(r"\b\w+(?:áramos|êramos|éramos|íramos)\b", re.IGNORECASE)


def detectar_mais_que_perfeito(texto):
    achados = []
    for m in re.finditer(r"\b\w+\b", texto or ""):
        palavra = m.group(0)
        if palavra.lower() in _MQP_SINGULAR:
            achados.append(palavra)
    for m in _MQP_PLURAL.finditer(texto or ""):
        if m.group(0).lower() != "éramos":
            achados.append(m.group(0))
    return sorted(set(achados), key=str.lower)


def _sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def substituir_nomes(texto, mapa):
    """Troca nomes inteiros (e o primeiro nome isolado de nomes compostos),
    respeitando limites de palavra. mapa: {antigo: novo}."""
    if not texto:
        return texto
    pares = []
    for antigo, novo in mapa.items():
        antigo, novo = antigo.strip(), novo.strip()
        if not antigo or not novo or antigo == novo:
            continue
        pares.append((antigo, novo))
        a, n = antigo.split(), novo.split()
        if len(a) > 1 and a[0] not in mapa:
            pares.append((a[0], n[0]))
    pares.sort(key=lambda p: len(p[0]), reverse=True)
    marcadores = {}
    for i, (antigo, novo) in enumerate(pares):
        marca = f"\u0000{i}\u0000"
        padrao = re.compile(r"(?<![\w])" + re.escape(antigo) + r"(?![\w])")
        texto, n = padrao.subn(marca, texto)
        if n:
            marcadores[marca] = novo
    for marca, novo in marcadores.items():
        texto = texto.replace(marca, novo)
    return texto


def extrair_json(texto):
    """Le JSON da resposta (o motor usa esquema; tolera cercas ```json)."""
    texto = (texto or "").strip()
    if texto.startswith("```"):
        texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto)
    inicio = min([i for i in (texto.find("{"), texto.find("[")) if i >= 0] or [0])
    return json.loads(texto[inicio:])


# ----------------------------------------------------------------------
# Esquemas de saida (o motor local restringe a resposta a eles)
# ----------------------------------------------------------------------
GENERO = {"type": "string", "enum": ["Feminino", "Masculino"]}

ESQUEMA_MATRIZ = {
    "type": "object", "required": ["relatos"],
    "properties": {"relatos": {"type": "array", "items": {
        "type": "object",
        "required": ["numero", "natureza_terror", "contem_entidade", "cenario", "contexto_humano",
                     "genero_protagonista", "mecanismos_exclusivos", "tipo_desfecho"],
        "properties": {
            "numero": {"type": "integer"},
            "natureza_terror": {"type": "string"},
            "contem_entidade": {"type": "boolean"},
            "cenario": {"type": "string"},
            "contexto_humano": {"type": "string"},
            "genero_protagonista": GENERO,
            "mecanismos_exclusivos": {"type": "array", "items": {"type": "string"}},
            "tipo_desfecho": {"type": "string"}}}}}}

ESQUEMA_FICHA = {
    "type": "object",
    "required": ["titulo", "protagonista", "personagens", "bloco1_introducao", "bloco2_terror", "bloco3_desfecho"],
    "properties": {
        "titulo": {"type": "string"},
        "protagonista": {"type": "object", "required": ["nome", "genero", "idade"],
                         "properties": {"nome": {"type": "string"}, "genero": GENERO,
                                        "idade": {"type": "integer"}}},
        "personagens": {"type": "array", "items": {
            "type": "object", "required": ["nome", "genero", "funcao"],
            "properties": {"nome": {"type": "string"}, "genero": GENERO, "funcao": {"type": "string"}}}},
        "assunto_card": {"type": "string"},
        "bloco1_introducao": {"type": "string"},
        "bloco2_terror": {"type": "string"},
        "bloco3_desfecho": {"type": "string"}}}

ESQUEMA_ROTEIRO_CENAS = {
    "type": "object", "required": ["cenas"],
    "properties": {"cenas": {"type": "array", "items": {
        "type": "object", "required": ["resumo", "palavras"],
        "properties": {"resumo": {"type": "string"}, "palavras": {"type": "integer"}}}}}}

ESQUEMA_TITULOS = {"type": "object", "required": ["titulos"],
                   "properties": {"titulos": {"type": "array", "items": {"type": "string"}}}}

ESQUEMA_NOMES = {"type": "object", "required": ["substituicoes"],
                 "properties": {"substituicoes": {"type": "array", "items": {
                     "type": "object", "required": ["atual", "novo", "genero"],
                     "properties": {"atual": {"type": "string"}, "novo": {"type": "string"},
                                    "genero": GENERO}}}}}

ESQUEMA_HARMONIA = {
    "type": "object",
    "required": ["alteracoes", "titulo", "bloco1_introducao", "bloco2_terror", "bloco3_desfecho"],
    "properties": {
        "alteracoes": {"type": "array", "items": {
            "type": "object", "required": ["campo", "motivo"],
            "properties": {"campo": {"type": "string"}, "motivo": {"type": "string"}}}},
        "titulo": {"type": "string"},
        "bloco1_introducao": {"type": "string"},
        "bloco2_terror": {"type": "string"},
        "bloco3_desfecho": {"type": "string"}}}

ESQUEMA_REVISAO = {"type": "object", "required": ["problemas"],
                   "properties": {"problemas": {"type": "array", "items": {
                       "type": "object", "required": ["tipo", "trecho", "explicacao"],
                       "properties": {"tipo": {"type": "string"}, "trecho": {"type": "string"},
                                      "explicacao": {"type": "string"}}}}}}

ESQUEMA_ABERTURA = {"type": "object", "required": ["abertura", "encerramento"],
                    "properties": {"abertura": {"type": "string"}, "encerramento": {"type": "string"}}}


# ----------------------------------------------------------------------
# Montagem das mensagens
# ----------------------------------------------------------------------
def mensagens(prompt_mestre, conteudo):
    """Prompt Mestre integral e identico em 1o lugar (reaproveitado pelo motor)."""
    return [{"role": "system", "content": prompt_mestre},
            {"role": "user", "content": CABECALHO_APP + "\n" + conteudo}]


def bloco_episodio(projeto, minutos, ppm):
    linhas = [f"TEMA DO EPISÓDIO: {projeto.get('theme', '')}",
              f"QUANTIDADE DE RELATOS: {len(projeto.get('sections', []))}",
              f"DURAÇÃO TOTAL DO EPISÓDIO COMPLETO: {projeto.get('duration', '')} "
              f"({projeto.get('duration_minutes', 0)} minutos; a duração é do episódio inteiro, não de cada relato)",
              f"VELOCIDADE DE NARRAÇÃO CONSIDERADA: {ppm} palavras por minuto",
              "DISTRIBUIÇÃO DA DURAÇÃO: " + ", ".join(f"relato {i + 1}: {m} min" for i, m in enumerate(minutos))]
    return "\n".join(linhas)


def ficha_texto(secao, numero=None):
    n = f"HISTÓRIA {numero:02d} — " if numero else ""
    personagens = secao.get("characters") or [
        {"nome": x, "genero": "Feminino", "funcao": ""} for x in secao.get("female_names", [])] + [
        {"nome": x, "genero": "Masculino", "funcao": ""} for x in secao.get("male_names", [])]
    pers = "; ".join(f"{p.get('nome')} ({p.get('genero', '')}{', ' + p['funcao'] if p.get('funcao') else ''})"
                     for p in personagens if p.get("nome"))
    return (f"{n}{secao.get('title', '')}\n"
            f"Protagonista: {secao.get('protagonist', '')}, {secao.get('protagonist_gender', '')}, "
            f"{secao.get('age', '')} anos.\n"
            f"Personagens: {pers or '—'}\n"
            f"BLOCO 1 — INTRODUÇÃO: {secao.get('summary', '')}\n"
            f"BLOCO 2 — TERROR: {secao.get('terror', '')}\n"
            f"BLOCO 3 — DESFECHO: {secao.get('ending', '')}")


def matriz_texto(metas):
    linhas = []
    for m in metas:
        if not m:
            continue
        linhas.append(f"Relato {m.get('numero')}: natureza = {m.get('natureza_terror')}; "
                      f"entidade = {'sim' if m.get('contem_entidade') else 'não'}; cenário = {m.get('cenario')}; "
                      f"contexto = {m.get('contexto_humano')}; protagonista {m.get('genero_protagonista')}; "
                      f"mecanismos exclusivos = {', '.join(m.get('mecanismos_exclusivos') or [])}; "
                      f"desfecho = {m.get('tipo_desfecho')}")
    return "\n".join(linhas)


def _limpar_narrativa(texto):
    texto = (texto or "").strip()
    texto = re.sub(r"^\s*(?:Bloco|BLOCO)\s+\d+\s+de\s+\d+\s*[:\-—]?\s*", "", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    return texto.strip()


_FRASES = re.compile(r"(?<=[.!?…])[\"”»]?\s+")


def _norm_frase(frase):
    s = unicodedata.normalize("NFKD", frase.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def remover_repeticao(anterior, novo, minimo_palavras=6, semelhanca=0.92):
    """Modelos locais as vezes "ecoam" o trecho de memoria recebido antes de
    continuar. Remove do texto NOVO as frases (com pelo menos 6 palavras) que
    ja existem no texto anterior (identicas ou quase identicas). Devolve
    (texto_limpo, frases_removidas). O texto anterior nunca e alterado."""
    from difflib import SequenceMatcher
    frases_ant = [_norm_frase(f) for f in _FRASES.split(anterior or "") if f.strip()]
    conjunto = set(frases_ant)
    recentes = frases_ant[-80:]
    removidas = 0
    paragrafos = []
    for paragrafo in re.split(r"\n", novo or ""):
        mantidas = []
        for frase in _FRASES.split(paragrafo.strip()):
            n = _norm_frase(frase)
            if not n:
                continue
            if len(n.split()) >= minimo_palavras and (
                    n in conjunto or any(SequenceMatcher(None, n, r).ratio() >= semelhanca for r in recentes)):
                removidas += 1
                continue
            mantidas.append(frase.strip())
        if mantidas:
            paragrafos.append(" ".join(mantidas))
    return "\n\n".join(paragrafos), removidas


# ----------------------------------------------------------------------
# Tarefas
# ----------------------------------------------------------------------
def tarefa_criar_relatos(ctx, projeto, prompt_mestre, ppm, historico_txt, indices=None):
    """Etapa 2 do Prompt Mestre: matriz de exclusividade + uma ficha por
    relato (tres blocos), nomes provisorios e contagem de nomes (etapa 3).
    indices: relatos a (re)criar; os demais sao preservados e usados como
    referencia de exclusividade."""
    secoes = projeto.get("sections", [])
    total = len(secoes)
    indices = list(range(total)) if indices is None else list(indices)
    minutos = distribuir_minutos(int(projeto.get("duration_minutes", 90)), total)
    episodio = bloco_episodio(projeto, minutos, ppm)
    estado = ctx.retomada or {}
    metas = estado.get("metas")
    fichas = {int(k): v for k, v in (estado.get("fichas") or {}).items()}
    etapas = len(indices) + 1
    preservados = [i for i in range(total) if i not in indices]
    existentes = "\n\n".join(ficha_texto(secoes[i], i + 1) for i in preservados
                             if (secoes[i].get("summary") or "").strip())

    if metas is None:
        ctx.progresso(atual=0, total=etapas, descricao="Planejando a matriz de exclusividade dos relatos")
        pedido = (
            f"{episodio}\n\n"
            f"HISTÓRICO RESUMIDO DE EPISÓDIOS ANTERIORES (não repetir entidades, mecanismos, nomes, cenários "
            f"nem desfechos):\n{historico_txt or 'Nenhum histórico disponível.'}\n\n"
            + (f"RELATOS JÁ EXISTENTES NESTE EPISÓDIO (preservar; os novos devem ser exclusivos frente a eles):\n"
               f"{existentes}\n\n" if existentes else "")
            + "ETAPA ATUAL: antes de escrever os resumos, monte a MATRIZ INTERNA DE CONTINUIDADE prevista no "
            f"Prompt Mestre para os relatos {', '.join(str(i + 1) for i in indices)}: para cada um, atribua uma "
            "natureza de terror, se contém entidade (no máximo UM relato do conjunto inteiro pode conter), "
            "cenário, contexto humano, gênero do protagonista (alternando homem e mulher, salvo instrução do "
            "Prompt Mestre) e um inventário de mecanismos exclusivos, além do tipo de desfecho (variado). "
            "Nenhum mecanismo pode se repetir entre relatos nem com o histórico.\n"
            "FORMATO: JSON conforme o esquema, com um item por relato pedido, campo 'numero' = número do relato.")
        r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=2500, esquema=ESQUEMA_MATRIZ,
                      rotulo="matriz")
        lista = extrair_json(r["texto"]).get("relatos", [])
        metas = {}
        for pos, idx in enumerate(indices):
            item = next((x for x in lista if int(x.get("numero", -1)) == idx + 1), None)
            metas[idx] = item or (lista[pos] if pos < len(lista) else {})
            metas[idx]["numero"] = idx + 1
        metas = {str(k): v for k, v in metas.items()}
        ctx.checkpoint({"metas": metas, "fichas": {}})

    metas = {int(k): v for k, v in metas.items()}
    for passo, idx in enumerate(indices, start=1):
        if idx in fichas:
            continue
        ctx.progresso(atual=passo, total=etapas, relato=idx + 1,
                      descricao=f"Escrevendo a ficha do relato {idx + 1} de {total}")
        ja_escritas = "\n\n".join(_ficha_dict_texto(fichas[i], i + 1) for i in sorted(fichas))
        pedido = (
            f"{episodio}\n\n"
            f"HISTÓRICO RESUMIDO DE EPISÓDIOS ANTERIORES:\n{historico_txt or 'Nenhum histórico disponível.'}\n\n"
            f"MATRIZ DE EXCLUSIVIDADE DO CONJUNTO:\n{matriz_texto([metas.get(i) for i in sorted(metas)])}\n\n"
            + (f"RELATOS PRESERVADOS DO EPISÓDIO:\n{existentes}\n\n" if existentes else "")
            + (f"FICHAS JÁ ENTREGUES NESTA GERAÇÃO:\n{ja_escritas}\n\n" if ja_escritas else "")
            + f"ETAPA ATUAL: Etapa 2 do Prompt Mestre — entregue SOMENTE a ficha da HISTÓRIA {idx + 1:02d}, com "
            f"duração estimada de {minutos[idx]} minutos, seguindo a matriz acima e todas as regras do Prompt "
            "Mestre (cada bloco deve ser um parágrafo substancial, de aproximadamente 65 a 100 palavras, "
            "concreto e suficiente para avaliar os acontecimentos, sem começar a narrativa completa. "
            "Terror: descreva as principais manifestações, escalada e confronto. Desfecho: resolução e consequências). "
            "Inclua 'assunto_card' com 4 a 10 palavras sobre a premissa concreta, cenário e/ou profissão, não uma abertura narrativa. "
            "Use nomes provisórios para os personagens humanos nomeados, sem repetir nomes do histórico ou de "
            "outros relatos.\n"
            "FORMATO: JSON conforme o esquema. 'titulo' = título próprio e marcante; 'personagens' = SOMENTE seres "
            "humanos nomeados relevantes com função (inclua o protagonista; entidades, vozes e criaturas não "
            "entram nesta lista); 'bloco1_introducao', 'bloco2_terror' e "
            "'bloco3_desfecho' = o parágrafo de cada bloco da ficha.")
        r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=2200, esquema=ESQUEMA_FICHA,
                      rotulo=f"ficha_{idx + 1}")
        ficha = extrair_json(r["texto"])
        ficha["duracao_minutos"] = minutos[idx]
        ficha["meta"] = metas.get(idx, {})
        fichas[idx] = ficha
        ctx.checkpoint({"metas": {str(k): v for k, v in metas.items()},
                        "fichas": {str(k): v for k, v in fichas.items()}})
    ctx.progresso(atual=etapas, total=etapas, descricao="Fichas concluídas")
    return {"fichas": {str(k): v for k, v in fichas.items()}, "minutos": minutos}


def _ficha_dict_texto(f, numero):
    p = f.get("protagonista") or {}
    pers = "; ".join(f"{x.get('nome')} ({x.get('genero')}, {x.get('funcao', '')})" for x in f.get("personagens", []))
    return (f"HISTÓRIA {numero:02d} — {f.get('titulo', '')}\nProtagonista: {p.get('nome')}, {p.get('genero')}, "
            f"{p.get('idade')} anos.\nPersonagens: {pers}\nBLOCO 1 — INTRODUÇÃO: {f.get('bloco1_introducao', '')}\n"
            f"BLOCO 2 — TERROR: {f.get('bloco2_terror', '')}\nBLOCO 3 — DESFECHO: {f.get('bloco3_desfecho', '')}")


def ficha_para_secao(ficha, secao):
    """Aplica uma ficha gerada aos campos existentes do relato."""
    p = ficha.get("protagonista") or {}
    personagens = [x for x in ficha.get("personagens", []) if x.get("nome")]
    if p.get("nome") and not any(x["nome"] == p["nome"] for x in personagens):
        personagens.insert(0, {"nome": p["nome"], "genero": p.get("genero", "Feminino"), "funcao": "protagonista"})
    nova = dict(secao)
    nova.update({
        "title": ficha.get("titulo", "").strip() or secao.get("title", ""),
        "summary": ficha.get("bloco1_introducao", "").strip(),
        "terror": ficha.get("bloco2_terror", "").strip(),
        "ending": ficha.get("bloco3_desfecho", "").strip(),
        "protagonist": p.get("nome", "").strip(),
        "age": str(p.get("idade", "")),
        "protagonist_gender": p.get("genero", "Feminino"),
        "female_names": [x["nome"] for x in personagens if x.get("genero") == "Feminino"],
        "male_names": [x["nome"] for x in personagens if x.get("genero") == "Masculino"],
        "characters": personagens,
        "target_minutes": ficha.get("duracao_minutos"),
        "ia_meta": ficha.get("meta", {}),
    })
    if ficha.get("assunto_card"):
        from refino_dados import assinatura_ficha
        nova["card_topic"]=ficha["assunto_card"].strip()[:180]
        nova["card_topic_source"]=assinatura_ficha(nova)
    nova["harmony_status"]="Aguardando verificação de harmonia"
    nova.pop("originality_signature",None)
    return nova


def contagem_nomes(secoes):
    """Etapa 3 do Prompt Mestre: relacao de nomes humanos necessarios."""
    m = f = 0
    for s in secoes:
        m += len(s.get("male_names", []))
        f += len(s.get("female_names", []))
    return {"masculinos": m, "femininos": f, "total": m + f}


def pedir_palavras(alvos_grupo, g, alvo_total, escritas, medida, rendimento_inicial=0.85):
    """Quantas palavras pedir no bloco g para a historia terminar perto do alvo:
    a meta restante e repartida pelos blocos restantes (proporcional ao plano
    de cenas) e dividida pelo rendimento medido do modelo (palavras entregues /
    pedidas). Limites: 0,6x a 1,8x o bloco planejado."""
    planejado = alvos_grupo[g]
    restante_plano = sum(alvos_grupo[g:]) or planejado
    base = planejado * max(0, alvo_total - escritas) / restante_plano
    rendimento = (medida["entregues"] / medida["pedidas"]) if medida.get("pedidas") else rendimento_inicial
    rendimento = min(1.1, max(0.5, rendimento))
    return int(round(min(planejado * 1.8, max(planejado * 0.6, base / rendimento))))


def tarefa_historia(ctx, projeto, indice, prompt_mestre, ppm, palavras_por_bloco=650, historico_txt=""):
    """Etapa 5 do Prompt Mestre: narrativa completa de UM relato, em blocos,
    com roteiro de cenas, memoria narrativa e revisao final."""
    secao = projeto["sections"][indice]
    total_rel = len(projeto.get("sections", []))
    minutos = secao.get("target_minutes") or distribuir_minutos(
        int(projeto.get("duration_minutes", 90)), total_rel)[indice]
    alvo = int(minutos * ppm)
    ficha = ficha_texto(secao, indice + 1)
    estado = ctx.retomada or {}
    cenas = estado.get("cenas")
    blocos = list(estado.get("blocos") or [])
    n_blocos = max(1, round(alvo / max(300, palavras_por_bloco)))
    etapas = n_blocos + 2

    # historias longas (ate 2h30): no maximo 40 cenas, resumo curto, para o plano caber numa resposta
    n_cenas = min(40, max(4, n_blocos * 3))
    if cenas is None:
        ctx.progresso(atual=0, total=etapas, relato=indice + 1, palavras=0, palavras_alvo=alvo,
                      descricao=f"Planejando as cenas do relato {indice + 1}")
        pedido = (
            f"FICHA APROVADA DO RELATO (preserve nomes, papéis, premissa e desfecho):\n{ficha}\n\n"
            f"EXTENSÃO: {minutos} minutos de narração ≈ {alvo} palavras ({ppm} palavras por minuto).\n\n"
            "ETAPA ATUAL: antes de escrever, estabeleça internamente a linha do tempo exigida pelo Prompt Mestre: "
            f"divida a narrativa completa em cerca de {n_cenas} cenas em ordem cronológica estrita "
            "(abertura in medias res, contexto integrado à ação, primeiros sinais, escalada, confronto, clímax, "
            "resolução concreta e consequências), cada uma com um resumo de uma ou duas frases (o que acontece, "
            "onde, com quem e por quê) e a "
            f"quantidade de palavras prevista. A soma das palavras deve ser próxima de {alvo}.\n"
            "FORMATO: JSON conforme o esquema.")
        r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=400 + n_cenas * 130, esquema=ESQUEMA_ROTEIRO_CENAS,
                      rotulo="cenas")
        cenas = extrair_json(r["texto"]).get("cenas", [])
        soma = sum(max(1, int(c.get("palavras", 1))) for c in cenas) or 1
        for c in cenas:  # reescala para o alvo real
            c["palavras"] = max(80, int(round(int(c.get("palavras", 1)) * alvo / soma)))
        ctx.checkpoint({"cenas": cenas, "blocos": []})

    grupos, atual, soma = [], [], 0
    for i, c in enumerate(cenas):
        atual.append(i)
        soma += c["palavras"]
        if soma >= palavras_por_bloco * 0.85:
            grupos.append(atual)
            atual, soma = [], 0
    if atual:
        if grupos and soma < palavras_por_bloco * 0.4:
            grupos[-1].extend(atual)
        else:
            grupos.append(atual)
    etapas = len(grupos) + 2
    roteiro = "\n".join(f"Cena {i + 1}: {c['resumo']} (≈ {c['palavras']} palavras)" for i, c in enumerate(cenas))

    ecos = list(estado.get("ecos") or [])
    # controle adaptativo de extensao: mede quanto o modelo entrega por pedido
    # e redistribui a diferenca entre os blocos restantes
    medida = dict(estado.get("medida") or {"pedidas": 0, "entregues": 0})
    alvos_grupo = [sum(cenas[i]["palavras"] for i in grupo) for grupo in grupos]
    for g, grupo in enumerate(grupos):
        if g < len(blocos):
            continue
        texto_ate_agora = "\n\n".join(blocos)
        escritas = contar_palavras(texto_ate_agora)
        alvo_bloco = pedir_palavras(alvos_grupo, g, alvo, escritas, medida)
        ultimo = g == len(grupos) - 1
        ctx.progresso(atual=g + 1, total=etapas, relato=indice + 1, palavras=escritas, palavras_alvo=alvo,
                      descricao=f"Escrevendo o relato {indice + 1}: bloco {g + 1} de {len(grupos)}")
        cauda = " ".join(texto_ate_agora.split()[-750:])
        pedido = (
            f"FICHA APROVADA DO RELATO (preserve nomes, papéis, premissa e desfecho):\n{ficha}\n\n"
            f"LINHA DO TEMPO DAS CENAS:\n{roteiro}\n\n"
            + (f"MEMÓRIA — FINAL DO TEXTO JÁ ESCRITO (este trecho JÁ ESTÁ na história: NÃO o copie, não o "
               f"reescreva e não o resuma; serve só para você saber onde a narrativa parou):\n"
               f"<<<\n…{cauda}\n>>>\n\n" if cauda else "")
            + f"OPERAÇÃO ATUAL: ESCRITA COMPLETA — escreva narrativa integral, nunca uma sinopse ou ficha. Bloco {g + 1} de "
            f"{len(grupos)}: SOMENTE as cenas {', '.join(str(i + 1) for i in grupo)}, com cerca de {alvo_bloco} "
            "palavras, em primeira pessoa, seguindo integralmente o Prompt Mestre (identidade gótica em 100% das "
            "frases, português brasileiro contemporâneo, sem mais-que-perfeito simples, diálogos com função, "
            "números e horas por extenso). "
            + ("Este é o ÚLTIMO bloco: conclua com o desfecho concreto da ficha e as consequências, sem susto "
               "final artificial. " if ultimo else "Não conclua a história neste bloco. ")
            + ("Sua resposta deve começar pela PRIMEIRA FRASE NOVA, logo depois do fim da memória. " if cauda else "")
            + "Entregue apenas o texto narrativo, sem rótulos de bloco, títulos ou comentários.")
        r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=int(alvo_bloco * 2.6) + 400,
                      rotulo=f"bloco_{g + 1}", palavras_base=escritas, palavras_alvo=alvo)
        texto, eco = remover_repeticao(texto_ate_agora, _limpar_narrativa(r["texto"]))
        medida["pedidas"] += alvo_bloco
        medida["entregues"] += contar_palavras(texto)
        if not ultimo and contar_palavras(texto) < alvo_bloco * 0.55:
            # muito curto: continua as mesmas cenas uma vez (controle de extensao)
            pedido2 = (pedido + f"\n\nTEXTO DESTE BLOCO ATÉ AGORA (já está na história, não copie):\n<<<\n{texto}\n>>>"
                       "\n\nContinue a partir da frase seguinte ao fim deste texto.")
            r2 = ctx.gerar(mensagens(prompt_mestre, pedido2), max_tokens=int(alvo_bloco * 2.0) + 300,
                           rotulo=f"bloco_{g + 1}_cont", palavras_base=escritas + contar_palavras(texto),
                           palavras_alvo=alvo)
            extra, eco2 = remover_repeticao((texto_ate_agora + "\n\n" + texto).strip(),
                                            _limpar_narrativa(r2["texto"]))
            texto, eco = (texto + "\n\n" + extra).strip(), eco + eco2
        if eco:
            ecos.append({"bloco": g + 1, "frases": eco})
        blocos.append(texto)
        ctx.checkpoint({"cenas": cenas, "blocos": blocos, "ecos": ecos, "medida": medida})

    narrativa = "\n\n".join(blocos)
    ctx.progresso(atual=etapas - 1, total=etapas, relato=indice + 1, palavras=contar_palavras(narrativa),
                  palavras_alvo=alvo, descricao=f"Revisando a coerência do relato {indice + 1}")
    revisao, revisao_parcial = [], False
    palavras_txt = narrativa.split()
    trecho = narrativa
    if len(palavras_txt) > 7000:  # limite de contexto: revisa o final e declara
        trecho, revisao_parcial = " ".join(palavras_txt[-7000:]), True
    try:
        pedido = (
            f"FICHA APROVADA DO RELATO:\n{ficha}\n\nNARRATIVA ESCRITA:\n{trecho}\n\n"
            "ETAPA ATUAL: protocolo de revisão da seção 11 do Prompt Mestre. Liste SOMENTE problemas reais e "
            "concretos encontrados no texto: contradições, lacunas de causa e consequência, erros de "
            "cronologia, objetos sem origem plausível, mudança inexplicável de personagens, protagonista "
            "dizendo o próprio nome, mais-que-perfeito simples, desvio da ficha. Se não houver, devolva lista vazia.\n"
            "FORMATO: JSON conforme o esquema ('trecho' = citação curta do texto).")
        r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=1500, esquema=ESQUEMA_REVISAO, rotulo="revisao")
        revisao = extrair_json(r["texto"]).get("problemas", [])
    except (ValueError, KeyError):
        revisao = [{"tipo": "revisão", "trecho": "", "explicacao": "A revisão automática não pôde ser lida."}]
    for e in ecos:
        revisao.append({"tipo": "repetição removida automaticamente (verificação local)", "trecho": "",
                        "explicacao": f"O modelo repetiu {e['frases']} frase(s) já escritas no início do bloco "
                                      f"{e['bloco']}; as cópias foram retiradas antes de salvar."})
    mqp = detectar_mais_que_perfeito(narrativa)
    if mqp:
        revisao.append({"tipo": "mais-que-perfeito simples (verificação local)", "trecho": ", ".join(mqp),
                        "explicacao": "Formas proibidas pelo Prompt Mestre."})
    if contar_palavras(narrativa) < alvo * 0.9:
        revisao.append({"tipo": "duração abaixo da meta", "trecho": "",
                        "explicacao": f"{contar_palavras(narrativa)} de {alvo} palavras. Revise a extensão antes de aprovar."})
    ctx.progresso(atual=etapas, total=etapas, relato=indice + 1, palavras=contar_palavras(narrativa),
                  palavras_alvo=alvo, descricao="História concluída")
    return {"narrativa": narrativa, "palavras": contar_palavras(narrativa), "palavras_alvo": alvo,
            "minutos_alvo": minutos, "cenas": cenas, "revisao": revisao, "revisao_parcial": revisao_parcial}


def tarefa_titulos(ctx, projeto, indice, prompt_mestre, historico_txt=""):
    secao = projeto["sections"][indice]
    outros = [s.get("title", "") for i, s in enumerate(projeto["sections"]) if i != indice]
    ctx.progresso(atual=0, total=1, relato=indice + 1, descricao=f"Criando títulos para o relato {indice + 1}")
    pedido = (
        f"TEMA DO EPISÓDIO: {projeto.get('theme', '')}\n\nFICHA DO RELATO:\n{ficha_texto(secao, indice + 1)}\n\n"
        f"TÍTULOS JÁ USADOS (não repetir): {'; '.join(t for t in outros if t)}\n{historico_txt}\n\n"
        "ETAPA ATUAL: sugira 8 títulos próprios e marcantes para este relato, sem alterar a história.\n"
        "FORMATO: JSON conforme o esquema.")
    r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=700, esquema=ESQUEMA_TITULOS, rotulo="titulos")
    ctx.progresso(atual=1, total=1, descricao="Títulos prontos")
    return {"titulos": [t.strip() for t in extrair_json(r["texto"]).get("titulos", []) if t.strip()]}


def tarefa_nomes(ctx, projeto, indice, prompt_mestre, nomes_evitar):
    secao = projeto["sections"][indice]
    personagens = secao.get("characters") or (
        [{"nome": n, "genero": "Feminino", "funcao": ""} for n in secao.get("female_names", [])]
        + [{"nome": n, "genero": "Masculino", "funcao": ""} for n in secao.get("male_names", [])])
    lista = "\n".join(f"- {p['nome']} ({p.get('genero')}; {p.get('funcao') or 'função conforme a ficha'})"
                      for p in personagens if p.get("nome"))
    ctx.progresso(atual=0, total=1, relato=indice + 1, descricao=f"Criando novos nomes para o relato {indice + 1}")
    pedido = (
        f"FICHA DO RELATO:\n{ficha_texto(secao, indice + 1)}\n\nPERSONAGENS HUMANOS NOMEADOS:\n{lista}\n\n"
        f"NOMES PROIBIDOS (já usados neste episódio ou em episódios anteriores): {', '.join(sorted(nomes_evitar))}\n\n"
        "ETAPA ATUAL: proponha um NOVO nome brasileiro para cada personagem listado, preservando gênero, papel, "
        "relações e características. Não repita nomes entre si nem com a lista proibida.\n"
        "FORMATO: JSON conforme o esquema ('atual' = nome atual exato).")
    r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=700, esquema=ESQUEMA_NOMES, rotulo="nomes")
    atuais = {p["nome"] for p in personagens}
    subs = [s for s in extrair_json(r["texto"]).get("substituicoes", [])
            if s.get("atual") in atuais and s.get("novo", "").strip() and s["novo"].strip() not in nomes_evitar]
    ctx.progresso(atual=1, total=1, descricao="Nomes prontos")
    return {"substituicoes": subs}


def tarefa_harmonia(ctx, projeto, indice, prompt_mestre, secao_atual, campo_referencia):
    rotulos = {"title": "TÍTULO", "summary": "BLOCO 1 — INTRODUÇÃO", "terror": "BLOCO 2 — TERROR",
               "ending": "BLOCO 3 — DESFECHO", "protagonist": "PROTAGONISTA", "age": "IDADE",
               "protagonist_gender": "GÊNERO DO PROTAGONISTA", "characters": "PERSONAGENS",
               "narrative": "HISTÓRIA COMPLETA"}
    ctx.progresso(atual=0, total=1, relato=indice + 1, descricao=f"Harmonizando o relato {indice + 1}")
    pedido = (
        f"TEMA DO EPISÓDIO: {projeto.get('theme', '')}\n\nFICHA ATUAL DO RELATO (editada pelo usuário):\n"
        f"{ficha_texto(secao_atual, indice + 1)}\n\n"
        f"CAMPO EDITADO MAIS RECENTEMENTE PELO USUÁRIO (referência prioritária, não altere): "
        f"{rotulos.get(campo_referencia, campo_referencia)}\n\n"
        "ETAPA ATUAL: verifique contradições e inconsistências entre todos os campos. Adapte SOMENTE os "
        "elementos dos outros campos que precisarem mudar para combinar com o campo de referência, preservando "
        "a intenção criativa do usuário, nomes, papéis e tudo o que já está coerente. Mantenha cada bloco como "
        "um parágrafo. Se nada precisar mudar, devolva os campos idênticos e a lista de alterações vazia.\n"
        "FORMATO: JSON conforme o esquema ('alteracoes' explica cada mudança feita).")
    r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=2200, esquema=ESQUEMA_HARMONIA, rotulo="harmonia")
    ctx.progresso(atual=1, total=1, descricao="Harmonia pronta para revisão")
    return extrair_json(r["texto"])


def tarefa_abertura(ctx, projeto, prompt_mestre):
    fichas = "\n\n".join(ficha_texto(s, i + 1) for i, s in enumerate(projeto.get("sections", [])))
    ctx.progresso(atual=0, total=1, descricao="Criando abertura e encerramento do episódio")
    pedido = (
        f"TEMA DO EPISÓDIO: {projeto.get('theme', '')}\n\nRELATOS DO EPISÓDIO:\n{fichas}\n\n"
        "ETAPA ATUAL: escreva a ABERTURA do episódio completo (um parágrafo de 60 a 110 palavras que prende o "
        "ouvinte e anuncia a atmosfera do conjunto, sem revelar os desfechos) e o ENCERRAMENTO do episódio (um "
        "parágrafo de 50 a 90 palavras), ambos com a identidade literária do Prompt Mestre e prontos para "
        "leitura em voz alta. Não invente nome de canal, pedidos de inscrição ou dados que o usuário não forneceu.\n"
        "FORMATO: JSON conforme o esquema.")
    r = ctx.gerar(mensagens(prompt_mestre, pedido), max_tokens=900, esquema=ESQUEMA_ABERTURA, rotulo="abertura")
    ctx.progresso(atual=1, total=1, descricao="Abertura e encerramento prontos")
    return extrair_json(r["texto"])
