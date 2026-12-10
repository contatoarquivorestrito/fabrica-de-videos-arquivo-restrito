# -*- coding: utf-8 -*-
"""Adaptador Gemini REST: mesma interface do motor local; chave só em memória."""
import http.client
import json
import time
from collections import deque
from . import catalogo
from .motor_local import Cancelado, ErroMotor

HOST = 'generativelanguage.googleapis.com'


def corpo_gemini(mensagens, max_tokens, esquema=None, amostragem=None):
    sistema, conteudo = [], []
    for msg in mensagens:
        papel, texto = msg['role'], msg['content']
        if not isinstance(texto, str):
            raise ErroMotor('O motor Gemini desta versão recebe somente texto.')
        if papel == 'system':
            sistema.append(texto)
        elif papel in ('user', 'assistant'):
            conteudo.append({'role': 'user' if papel == 'user' else 'model', 'parts': [{'text': texto}]})
        else:
            raise ErroMotor('Papel de mensagem não suportado.')
    config = {'maxOutputTokens': int(max_tokens), 'temperature': 0.7 if esquema else 0.9}
    if amostragem:
        for k, destino in [('temperature','temperature'), ('top_p','topP'), ('top_k','topK')]:
            if k in amostragem:
                config[destino] = amostragem[k]
    if esquema is not None:
        config.update(responseMimeType='application/json', responseJsonSchema=esquema)
    corpo = {'contents': conteudo, 'generationConfig': config}
    if sistema:
        corpo['systemInstruction'] = {'parts': [{'text': t} for t in sistema]}
    return corpo


def validar_esquema(dado, esquema, caminho='$'):
    tipo = esquema.get('type')
    tipos = {'object': dict, 'array': list, 'string': str, 'integer': int, 'boolean': bool}
    if tipo in tipos and type(dado) is not tipos[tipo]:
        raise ErroMotor(f'Resposta estruturada inválida em {caminho}.')
    if 'enum' in esquema and dado not in esquema['enum']:
        raise ErroMotor(f'Valor fora do esquema em {caminho}.')
    if tipo == 'object':
        for k in esquema.get('required', []):
            if k not in dado:
                raise ErroMotor(f'Campo ausente na resposta: {caminho}.{k}.')
        for k, s in esquema.get('properties', {}).items():
            if k in dado:
                validar_esquema(dado[k], s, caminho + '.' + k)
    elif tipo == 'array':
        for i, item in enumerate(dado):
            validar_esquema(item, esquema.get('items', {}), f'{caminho}[{i}]')


class MotorGemini:
    def __init__(self, config, chave, log=None):
        self.config = dict(config)
        self._chave = chave.strip()
        self.log = log or (lambda *_: None)
        self.modelo_id = None
        self.ativo = False
        self.plano = 'Online · Google'
        self.chamadas = 0
        self.tokens_entrada = 0
        self.tokens_saida = 0
        self._horarios = deque()

    def iniciar(self, modelo_id=None, cancelado=lambda: False, progresso=lambda _t: None):
        if cancelado():
            raise Cancelado('cancelado')
        mid = modelo_id or self.config['modelo']
        if mid not in catalogo.MODELOS or not catalogo.e_online(mid):
            raise ErroMotor('Modelo online não autorizado nesta versão.')
        if not self._chave:
            raise ErroMotor('Configure a chave Gemini na Central de IA.')
        self.modelo_id = mid
        self.ativo = True  # disponibilidade da chave; primeira requisição confirma a conexão

    def parar(self):
        self.ativo = False

    def esquecer_chave(self):
        self._chave = ''
        self.parar()

    def _limitar(self, cancelado, ao_receber):
        # Margem conservadora para a franquia observada de 15 RPM; Google é a autoridade.
        while True:
            if cancelado():
                raise Cancelado('cancelado')
            agora = time.monotonic()
            while self._horarios and agora - self._horarios[0] >= 60:
                self._horarios.popleft()
            if len(self._horarios) < 12:
                self._horarios.append(agora)
                return
            ao_receber({'tokens': 0, 'texto_parcial': '', 'fase': 'limite_api'})
            time.sleep(0.25)

    def gerar(self, mensagens, max_tokens=2048, esquema=None, amostragem=None,
              cancelado=lambda: False, ao_receber=lambda _info: None):
        if not self.ativo:
            raise ErroMotor('O motor Gemini não está ativo.')
        if cancelado():
            raise Cancelado('cancelado')
        self._limitar(cancelado, ao_receber)
        corpo = corpo_gemini(mensagens, max_tokens, esquema, amostragem)
        caminho = f'/v1beta/models/{self.modelo_id}:streamGenerateContent?alt=sse'
        conn = http.client.HTTPSConnection(HOST, timeout=30)
        partes, uso, fim, primeiro = [], {}, None, None
        inicio = time.monotonic()
        ao_receber({'tokens': 0, 'texto_parcial': '', 'fase': 'lendo_prompt'})
        self.chamadas += 1
        resp = None
        try:
            conn.request('POST', caminho, body=json.dumps(corpo, ensure_ascii=False).encode('utf-8'),
                         headers={'Content-Type': 'application/json; charset=utf-8',
                                  'x-goog-api-key': self._chave, 'Accept': 'text/event-stream'})
            resp = conn.getresponse()
            if resp.status != 200:
                # Não ecoar resposta bruta: pode conter dados privados ou credenciais.
                mensagens_erro = {
                    400: 'Requisição rejeitada (400). Confira modelo, formato e tamanho da entrada.',
                    401: 'Chave Gemini não autorizada (401).', 403: 'Acesso ao Gemini negado (403). Confira a chave e o projeto.',
                    404: 'Modelo Gemini indisponível (404).',
                    429: 'Limite ou capacidade da API atingido (429). Confira os limites do projeto no AI Studio. Nenhuma troca de conta ou API paga foi tentada.',
                    500: 'Falha temporária no Google (500).', 503: 'Gemini temporariamente indisponível (503).'}
                erro = ErroMotor(mensagens_erro.get(resp.status, f'Gemini respondeu HTTP {resp.status}.'))
                erro.http_status = resp.status
                erro.retry_after = resp.getheader('Retry-After') if hasattr(resp,'getheader') else None
                raise erro
            eventos = []
            while True:
                if cancelado():
                    raise Cancelado('cancelado pelo usuário')
                bruto = resp.readline()
                linha = ''
                if bruto:
                    linha = bruto.decode('utf-8', errors='strict').rstrip('\r\n')
                    if linha.startswith('data:'):
                        eventos.append(linha[5:].lstrip())
                        continue
                    if linha or not eventos:
                        continue
                if eventos:
                    payload = '\n'.join(eventos)
                    eventos.clear()
                    if payload == '[DONE]':
                        break
                    evento = json.loads(payload)
                    if evento.get('error'):
                        err=evento['error']
                        code=err.get('code') if isinstance(err,dict) else None
                        status=err.get('status','') if isinstance(err,dict) else ''
                        if not isinstance(code,int):code={'UNAVAILABLE':503,'INTERNAL':500,'DEADLINE_EXCEEDED':504,'RESOURCE_EXHAUSTED':429,'UNAUTHENTICATED':401,'PERMISSION_DENIED':403}.get(status)
                        failure=ErroMotor('O Google encerrou a geração com erro'+(f' (HTTP {code})' if code else ' sem código')+'. Nenhum texto parcial será aplicado.')
                        failure.http_status=code
                        failure.transient=code in (500,502,503,504)
                        raise failure
                    if evento.get('promptFeedback', {}).get('blockReason'):
                        raise ErroMotor('O Google bloqueou a solicitação. Revise o conteúdo ou use o motor local.')
                    uso.update(evento.get('usageMetadata') or {})
                    for candidato in evento.get('candidates', []):
                        if candidato.get('index', 0) != 0:
                            continue
                        for p in candidato.get('content', {}).get('parts', []):
                            if p.get('text') and not p.get('thought', False):
                                if primeiro is None:
                                    primeiro = time.monotonic() - inicio
                                partes.append(p['text'])
                        fim = candidato.get('finishReason') or fim
                    ao_receber({'tokens': uso.get('candidatesTokenCount', 0), 'texto_parcial': ''.join(partes), 'fase': 'escrevendo'})
                if not bruto:
                    break
            if cancelado():
                raise Cancelado('cancelado pelo usuário')
        except (OSError, http.client.HTTPException, ValueError) as erro:
            if cancelado():
                raise Cancelado('cancelado pelo usuário') from None
            failure=ErroMotor(f'Conexão Gemini interrompida ({type(erro).__name__}). Retome a tarefa pelo último checkpoint.')
            failure.transient=isinstance(erro,(OSError,http.client.HTTPException))
            raise failure from None
        finally:
            if resp is not None:
                resp.close()
            conn.close()
        if cancelado():
            raise Cancelado('cancelado pelo usuário')
        texto = ''.join(partes)
        if fim not in ('STOP', 'MAX_TOKENS') or not texto.strip():
            raise ErroMotor('Gemini não concluiu a resposta (' + str(fim or 'fluxo incompleto') + '). Nada parcial será aplicado.')
        if fim == 'MAX_TOKENS':
            raise ErroMotor('Gemini atingiu o limite de saída. Retome a tarefa; a resposta truncada não foi aplicada.')
        if esquema is not None:
            try:
                validar_esquema(json.loads(texto), esquema)
            except ValueError:
                raise ErroMotor('Gemini retornou JSON inválido. Retome a tarefa.') from None
        total = time.monotonic() - inicio
        tokens = int(uso.get('candidatesTokenCount', 0) or 0)
        self.tokens_saida += tokens
        self.tokens_entrada += int(uso.get('promptTokenCount', 0) or 0)
        ao_receber({'tokens': tokens, 'texto_parcial': texto, 'fase': 'concluido'})
        return {'texto': texto, 'tokens': tokens, 'prompt_tokens': uso.get('promptTokenCount'),
                'prompt_cache': uso.get('cachedContentTokenCount'), 'tempo_prompt_s': None,
                'tokens_por_s': round(tokens / total, 2) if total else None,
                'primeiro_token_s': round(primeiro, 2) if primeiro is not None else None,
                'tempo_total_s': round(total, 2), 'fim': 'stop'}
