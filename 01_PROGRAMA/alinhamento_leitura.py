# -*- coding: utf-8 -*-
"""
FABRICA DE VIDEOS - Alinhamento da leitura com o roteiro (Python puro).

Usado pelo aplicativo (ambiente 01_PROGRAMA\\.venv); nao depende de Qt,
NumPy nem Faster-Whisper, para poder ser testado isoladamente.

- normalizacao de palavras (acentos, pontuacao, numeros por extenso);
- ReadingAligner: acompanha as palavras reconhecidas (com tempos) sobre o
  texto de referencia, detectando continuidade, saltos, retomadas de trecho
  (regravacao) e divergencias;
- compor_montagem: escolhe a tomada valida mais recente de cada trecho
  (edicao NAO destrutiva: apenas limites de tempo sobre o WAV original).
"""

import re
import unicodedata

# --------------------------------------------------------------------------
# Normalizacao
# --------------------------------------------------------------------------

_UNIDADES = ["zero", "um", "dois", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove",
             "dez", "onze", "doze", "treze", "quatorze", "quinze", "dezesseis", "dezessete",
             "dezoito", "dezenove"]
_DEZENAS = ["", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta",
            "oitenta", "noventa"]
_CENTENAS = ["", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos",
             "seiscentos", "setecentos", "oitocentos", "novecentos"]

STOPWORDS = {
    "a", "o", "e", "as", "os", "de", "da", "do", "das", "dos", "em", "na", "no", "nas", "nos",
    "um", "uma", "uns", "umas", "que", "se", "por", "com", "para", "pra", "ao", "aos", "ela",
    "ele", "eu", "foi", "era", "mas", "ou", "nao", "sem", "seu", "sua", "lhe", "me", "te",
    "ja", "so", "mais", "muito", "isso", "isto", "esse", "essa", "este", "esta", "la", "ali",
    "como", "quando", "onde", "entao", "tao", "ate", "pelo", "pela", "num", "numa",
}


def _ate_999(n):
    if n < 20:
        return [_UNIDADES[n]]
    if n < 100:
        d, u = divmod(n, 10)
        return [_DEZENAS[d]] + (["e", _UNIDADES[u]] if u else [])
    if n == 100:
        return ["cem"]
    c, resto = divmod(n, 100)
    return [_CENTENAS[c]] + (["e"] + _ate_999(resto) if resto else [])


def numero_por_extenso(n):
    """Inteiro (0 a 999999) por extenso em portugues, como lista de palavras."""
    if n < 1000:
        return _ate_999(n)
    milhar, resto = divmod(n, 1000)
    partes = (["mil"] if milhar == 1 else _ate_999(milhar) + ["mil"])
    if resto:
        if resto < 100 or resto % 100 == 0:
            partes += ["e"]
        partes += _ate_999(resto)
    return partes


def normalizar(texto):
    """Lista de unidades normalizadas (minusculas, sem acento/pontuacao)."""
    texto = unicodedata.normalize("NFD", (texto or "").lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    texto = re.sub(r"[^\w\s]", " ", texto).replace("_", " ")
    unidades = []
    for parte in texto.split():
        if parte.isdigit() and len(parte) <= 6:
            unidades.extend(numero_por_extenso(int(parte)))
        else:
            unidades.extend(re.findall(r"[a-z]+|\d+", parte) or [parte])
    return unidades


def _levenshtein(a, b):
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    anterior = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        atual = [i]
        for j, cb in enumerate(b, 1):
            atual.append(min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + (ca != cb)))
        anterior = atual
    return anterior[-1]


def similaridade(hip, ref):
    """1.0 igual; 0.8 pronuncia parecida; 0.7 palavra interrompida; 0 diferente."""
    if hip == ref:
        return 1.0
    if len(hip) < 3 or len(ref) < 3:
        return 0.0
    if len(hip) >= 3 and ref.startswith(hip) and len(ref) - len(hip) <= 5:
        return 0.7
    maior = max(len(hip), len(ref))
    if maior >= 4 and 1 - _levenshtein(hip, ref) / maior >= 0.75:
        return 0.8
    return 0.0


# --------------------------------------------------------------------------
# Texto de referencia
# --------------------------------------------------------------------------

def preparar_referencia(paragrafos):
    """Monta o texto exibido e suas palavras.

    Retorna (texto, tokens, unidades):
      texto   = paragrafos unidos por '\\n' (espacos colapsados)
      tokens  = [{"inicio", "fim", "texto", "paragrafo"}] posicoes no texto
      unidades= [{"n": palavra normalizada, "token": indice do token}]
    """
    limpos = [re.sub(r"\s+", " ", p).strip() for p in paragrafos if p and p.strip()]
    texto = "\n".join(limpos)
    tokens, unidades = [], []
    deslocamento = 0
    for indice_par, paragrafo in enumerate(limpos):
        for m in re.finditer(r"\S+", paragrafo):
            normas = normalizar(m.group())
            if not normas:
                continue
            indice = len(tokens)
            tokens.append({
                "inicio": deslocamento + m.start(),
                "fim": deslocamento + m.end(),
                "texto": m.group(),
                "paragrafo": indice_par,
            })
            for n in normas:
                unidades.append({"n": n, "token": indice})
        deslocamento += len(paragrafo) + 1
    return texto, tokens, unidades


def palavras_gramatica(tokens, unidades):
    """Palavra de cada unidade como o reconhecimento por gramatica (Vosk) a
    conhece: minuscula, COM acentos, sem pontuacao (uma por unidade, mesma
    ordem). Numeros e palavras compostas usam a forma normalizada da unidade."""
    por_token = {}
    for u in unidades:
        por_token[u["token"]] = por_token.get(u["token"], 0) + 1
    saida = []
    posicao = {}
    for u in unidades:
        texto = tokens[u["token"]]["texto"].lower()
        # palavras compostas (terça-feira): cada parte com seus acentos
        partes = [p for p in re.split(r"[^\w]+", texto) if p and "_" not in p]
        k = posicao.get(u["token"], 0)
        posicao[u["token"]] = k + 1
        candidata = partes[k] if len(partes) == por_token[u["token"]] and k < len(partes) else ""
        if candidata and not any(c.isdigit() for c in candidata) and normalizar(candidata) == [u["n"]]:
            saida.append(candidata)
        else:
            saida.append(u["n"])
    return saida


def expandir_hipotese(palavras):
    """Palavras do reconhecedor -> unidades normalizadas com tempos."""
    unidades = []
    for w in palavras:
        normas = normalizar(w.get("w", ""))
        if not normas:
            continue
        s, e = float(w.get("s", 0)), float(w.get("e", 0))
        passo = (e - s) / len(normas)
        for i, n in enumerate(normas):
            unidades.append({"n": n, "s": s + i * passo, "e": s + (i + 1) * passo,
                             "p": float(w.get("p", 1.0)), "w": w.get("w", "")})
    return unidades


def extrair_hotwords(projeto, secao=None, limite=30):
    """Nomes proprios e termos do episodio para orientar o reconhecimento."""
    termos = []

    def adicionar(valor):
        valor = (valor or "").strip(" .,;:!?\"'()[]—-")
        if len(valor) >= 3 and valor.lower() not in (t.lower() for t in termos):
            termos.append(valor)

    secoes = [secao] if secao else (projeto or {}).get("sections", [])
    for s in secoes:
        adicionar(s.get("protagonist", ""))
        for nome in (s.get("female_names") or []) + (s.get("male_names") or []):
            adicionar(nome)
    for s in secoes:
        for campo in ("summary", "terror", "ending", "text"):
            for frase in re.split(r"(?<=[.!?…])\s+|\n+", s.get(campo, "") or ""):
                palavras = frase.split()
                for palavra in palavras[1:]:  # ignora inicio de frase
                    limpa = palavra.strip(" .,;:!?\"'()[]—-")
                    if (limpa[:1].isupper() and len(limpa) >= 3
                            and normalizar(limpa) and normalizar(limpa)[0] not in STOPWORDS):
                        adicionar(limpa)
    return ", ".join(termos[:limite])


# --------------------------------------------------------------------------
# Acompanhamento da leitura
# --------------------------------------------------------------------------

class ReadingAligner:
    """Acompanha a leitura em tempo real.

    Cada palavra reconhecida so e decidida quando ha duas seguintes
    (lookahead), salvo em finalizar(). Saltos (para tras = regravacao,
    para frente = trecho pulado) exigem tres palavras seguidas em
    concordancia com o roteiro; uma palavra isolada nunca move a leitura
    para longe.
    """

    LOOKAHEAD = 2
    JANELA_TRAS = 150
    JANELA_FRENTE = 60
    AVANCO_CONTINUO = 3

    def __init__(self, unidades):
        self.ref = [u["n"] for u in unidades]
        self.token_de = [u["token"] for u in unidades]
        self.n = len(self.ref)
        self.cursor = 0
        self.max_cursor = 0
        self.pendentes = []
        self.lidas = [[] for _ in range(self.n)]   # [(tomada, s, e, p)]
        self.implicitas = set()                    # unidades puladas pelo reconhecedor dentro da continuidade
        self.puladas = set()
        self.tomadas = []
        self.eventos = []
        self.extras = []                           # palavras fora do roteiro
        self.sequencia_divergente = 0
        self.regravacao_aberta = None
        self.iniciou = False
        self._nova_tomada("inicial", 0, None)

    # -- tomadas -------------------------------------------------------------
    def _nova_tomada(self, tipo, unidade, tempo):
        if self.tomadas:
            atual = self.tomadas[-1]
            if atual["unidades"] == 0 and atual["tipo"] != "regravacao":
                self.tomadas.pop()  # tomada vazia: substitui
        self.tomadas.append({
            "id": len(self.tomadas) + 1 if not self.tomadas else self.tomadas[-1]["id"] + 1,
            "tipo": tipo, "unidade_inicial": unidade, "unidade_final": unidade,
            "inicio": tempo, "fim": tempo, "unidades": 0, "soma_prob": 0.0,
            "alcance_anterior": self.max_cursor,
        })
        return self.tomadas[-1]

    @property
    def tomada(self):
        return self.tomadas[-1]

    def marcar_retomada(self, tempo):
        """Chamado ao continuar apos uma pausa."""
        self._nova_tomada("retomada", self.cursor, tempo)
        self.eventos.append({"tipo": "retomada", "tempo": tempo, "unidade": self.cursor})

    def marcar_pausa(self, tempo):
        self.eventos.append({"tipo": "pausa", "tempo": tempo, "unidade": self.cursor})

    # -- pontuacao -------------------------------------------------------------
    def _pontuar(self, p, seq):
        if p < 0 or p >= self.n:
            return 0.0, []
        s0 = similaridade(seq[0]["n"], self.ref[p])
        if s0 == 0:
            return 0.0, []
        total, caminho, j = s0, [(p, s0)], p + 1
        for h in seq[1:]:
            achou = None
            for k in range(j, min(j + 3, self.n)):
                sk = similaridade(h["n"], self.ref[k])
                if sk > 0:
                    achou = (k, sk)
                    break
            if achou:
                total += achou[1]
                caminho.append(achou)
                j = achou[0] + 1
            else:
                caminho.append((None, 0.0))
        return total, caminho

    def _tem_conteudo(self, caminho):
        return any(p is not None and s >= 0.8 and self.ref[p] not in STOPWORDS and len(self.ref[p]) >= 4
                   for p, s in caminho)

    # -- processamento -------------------------------------------------------
    def alimentar(self, palavras, final=False):
        """Recebe palavras do reconhecedor ({w, s, e, p}). Retorna eventos novos."""
        inicio_eventos = len(self.eventos)
        self.pendentes.extend(expandir_hipotese(palavras))
        while self.pendentes and (len(self.pendentes) > self.LOOKAHEAD or final):
            self._decidir()
        return self.eventos[inicio_eventos:]

    def finalizar(self):
        return self.alimentar([], final=True)

    def _decidir(self):
        seq = self.pendentes[: self.LOOKAHEAD + 1]
        h = seq[0]
        tamanho = len(seq)

        melhor_cont = (0.0, None, None)
        for d in range(self.AVANCO_CONTINUO + 1):
            p = self.cursor + d
            score, caminho = self._pontuar(p, seq)
            score -= 0.15 * d
            if score > melhor_cont[0]:
                melhor_cont = (score, p, caminho)

        limiar = 2.4 if tamanho >= 3 else (1.7 if tamanho == 2 else 99)
        melhor_salto = (0.0, None, None)
        inicio = max(0, self.cursor - self.JANELA_TRAS)
        # antes da primeira palavra lida, a leitura pode começar em qualquer
        # ponto do texto (ex.: continuar um relato em outra sessão)
        fim = self.n if not self.iniciou else min(self.n, self.cursor + self.JANELA_FRENTE)
        for p in range(inicio, fim):
            if self.cursor <= p <= self.cursor + self.AVANCO_CONTINUO:
                continue
            score, caminho = self._pontuar(p, seq)
            if score < limiar:
                continue
            if not self._tem_conteudo(caminho):
                # Retomada curta so com palavras comuns ("Foi entao que..."):
                # aceita apenas recuo proximo, identico, logo apos hesitacao.
                identico = tamanho >= 3 and all(c[0] is not None and c[1] == 1.0 for c in caminho)
                if not (identico and p < self.cursor and self.cursor - p <= 15
                        and self.sequencia_divergente >= 1):
                    continue
            if any(c[0] is None for c in caminho[:2]):
                continue  # salto exige as primeiras palavras em sequencia
            distancia = abs(p - self.cursor) + (0 if p < self.cursor else 5)
            atual = melhor_salto
            if score > atual[0] + 0.05 or (abs(score - atual[0]) <= 0.05 and atual[1] is not None
                                            and distancia < abs(atual[1] - self.cursor) + (0 if atual[1] < self.cursor else 5)):
                melhor_salto = (score, p, caminho)

        sc, pc, _ = melhor_cont
        ss, ps, _ = melhor_salto
        aceita_cont = pc is not None and (
            sc >= 1.5 or (sc >= 0.55 and (pc - self.cursor <= 1 or h["n"] not in STOPWORDS)))
        if aceita_cont and ps is not None and ss >= 2.4 and sc < 1.8:
            aceita_cont = False  # a sequencia completa aponta para outro trecho

        self.pendentes.pop(0)
        if aceita_cont:
            self._aceitar(pc, h, "continuidade")
        elif ps is not None:
            self._aceitar(ps, h, "salto")
        else:
            self._divergente(h)

    def _aceitar(self, p, h, modo):
        if modo == "salto" and p < self.cursor:
            self._fechar_regravacao_se_preciso()
            tomada = self._nova_tomada("regravacao", p, h["s"])
            tomada["alcance_anterior"] = self.max_cursor
            self.regravacao_aberta = {"de": p, "ate": self.max_cursor, "tomada": tomada["id"], "tempo": h["s"]}
            self.eventos.append({"tipo": "regravacao", "tempo": h["s"], "unidade": p,
                                 "cursor_anterior": self.cursor, "tomada": tomada["id"]})
        elif modo == "salto" and p > self.cursor and not self.iniciou:
            self.eventos.append({"tipo": "inicio_leitura", "tempo": h["s"], "unidade": p})
        elif modo == "salto" and p > self.cursor:
            for u in range(self.cursor, p):
                self.puladas.add(u)
            self.eventos.append({"tipo": "salto", "tempo": h["s"], "unidade": p, "de": self.cursor})
        elif p > self.cursor:
            for u in range(self.cursor, p):
                if not self.lidas[u]:
                    self.implicitas.add(u)

        self.iniciou = True
        tomada = self.tomada
        if tomada["inicio"] is None:
            tomada["inicio"] = h["s"]
            tomada["unidade_inicial"] = p
        self.lidas[p].append((tomada["id"], h["s"], h["e"], h["p"]))
        self.puladas.discard(p)
        tomada["fim"] = h["e"]
        tomada["unidade_final"] = max(tomada["unidade_final"], p)
        tomada["unidades"] += 1
        tomada["soma_prob"] += h["p"]
        self.cursor = p + 1
        self.max_cursor = max(self.max_cursor, self.cursor)
        self.sequencia_divergente = 0
        if self.regravacao_aberta and self.cursor >= self.regravacao_aberta["ate"]:
            self.eventos.append({"tipo": "regravacao_concluida", "tempo": h["e"],
                                 "unidade": self.cursor, "tomada": self.regravacao_aberta["tomada"]})
            self.regravacao_aberta = None

    def _fechar_regravacao_se_preciso(self):
        if self.regravacao_aberta:
            self.eventos.append({"tipo": "regravacao_incompleta", "tempo": self.tomada["fim"],
                                 "unidade": self.cursor, "tomada": self.regravacao_aberta["tomada"]})
            self.regravacao_aberta = None

    def _divergente(self, h):
        self.extras.append({"w": h["w"], "s": h["s"], "e": h["e"], "unidade": self.cursor,
                            "tomada": self.tomada["id"]})
        self.sequencia_divergente += 1
        if self.sequencia_divergente == 3:
            self.eventos.append({"tipo": "divergencia", "tempo": h["s"], "unidade": self.cursor})

    # -- previa visual (somente leitura) -------------------------------------
    def prever_detalhado(self, provisorias, max_avanco=8, prob_min=0.5):
        """Posicao VISUAL antecipada da leitura, sem alterar NENHUM estado.

        Usa as palavras ja confirmadas mas retidas pelo lookahead
        (self.pendentes) e as hipoteses provisorias do reconhecedor. So
        considera continuidade a partir do cursor (nunca saltos/regravacoes)
        e para na primeira palavra que nao confere com o roteiro.
        Retorna (unidade, fim_em_segundos) ou (None, None).
        """
        if self.n == 0:
            return None, None
        seq = list(self.pendentes) + [
            u for u in expandir_hipotese([w for w in (provisorias or [])
                                          if float(w.get("p", 0.0)) >= prob_min])]
        c, fim = self.cursor, None
        for h in seq:
            achou = None
            for k in range(c, min(c + 2, self.n)):
                sk = similaridade(h["n"], self.ref[k])
                # palavras comuns so contam na posicao exata
                if sk >= 0.7 and (k == c or (h["n"] not in STOPWORDS and sk >= 0.8)):
                    achou = k
                    break
            if achou is None or achou + 1 - self.cursor > max_avanco:
                break
            c, fim = achou + 1, h["e"]
        if c <= self.cursor:
            return None, None
        return c, fim

    def prever(self, provisorias, max_avanco=8, prob_min=0.5):
        return self.prever_detalhado(provisorias, max_avanco, prob_min)[0]

    # -- consultas para a interface -----------------------------------------
    def estado_unidade(self, u):
        if self.lidas[u] or u in self.implicitas:
            if self.regravacao_aberta and self.regravacao_aberta["de"] <= u < self.regravacao_aberta["ate"]:
                lidas_nova = [x for x in self.lidas[u] if x[0] == self.regravacao_aberta["tomada"]]
                return "lida" if lidas_nova else "regravando"
            return "lida"
        if u in self.puladas:
            return "pulada"
        return "nao_lida"

    def estados_tokens(self):
        """Estado de cada token (palavra exibida)."""
        estados = {}
        prioridade = {"nao_lida": 0, "pulada": 1, "regravando": 2, "lida": 3}
        for u in range(self.n):
            token = self.token_de[u]
            e = self.estado_unidade(u)
            if token not in estados or prioridade[e] < prioridade[estados[token]]:
                estados[token] = e
        return estados

    def token_atual(self):
        if self.n == 0:
            return None
        return self.token_de[min(self.cursor, self.n - 1)]

    def progresso(self):
        lidas = sum(1 for u in range(self.n) if self.lidas[u] or u in self.implicitas)
        return lidas, self.n

    def exportar(self):
        return {
            "cursor": self.cursor,
            "max_cursor": self.max_cursor,
            "tomadas": self.tomadas,
            "eventos": self.eventos,
            "extras": self.extras,
            "puladas": sorted(self.puladas),
            "lidas": [[list(x) for x in l] for l in self.lidas],
        }


# --------------------------------------------------------------------------
# Acompanhamento visual rapido (somente exibicao; nao participa da montagem)
# --------------------------------------------------------------------------

def acompanhar_continuidade(ref, cursor, palavras, recuo=6, avanco=12, prob_min=0.4):
    """Posicao visual a partir de hipoteses de uma janela curta de audio.

    ref: lista de unidades normalizadas do roteiro; cursor: proxima unidade
    ainda nao destacada; palavras: [{w, s, e, p}] da janela (pode repetir
    trechos ja lidos). Procura a hipotese em continuidade com o roteiro entre
    cursor-recuo e cursor+2, exigindo duas unidades seguidas em concordancia
    (ou uma palavra de conteudo exata na posicao do cursor). Nunca salta.
    Retorna (nova_posicao, {unidade: fim_em_segundos}) ou (cursor, {}).
    """
    hip = expandir_hipotese([w for w in palavras if float(w.get("p", 0.0)) >= prob_min])
    n = len(ref)
    melhor = (cursor, {})
    if not hip or cursor >= n:
        return melhor
    for inicio_h in range(len(hip)):
        for p0 in range(max(0, cursor - recuo), min(n, cursor + 3)):
            if similaridade(hip[inicio_h]["n"], ref[p0]) < 0.8:
                continue
            caminho, j = [(p0, hip[inicio_h]["e"])], p0 + 1
            for h in hip[inicio_h + 1:]:
                achou = None
                for k in range(j, min(j + 2, n)):
                    if similaridade(h["n"], ref[k]) >= 0.7 and (k == j or h["n"] not in STOPWORDS):
                        achou = k
                        break
                if achou is None:
                    break
                caminho.append((achou, h["e"]))
                j = achou + 1
            ancora_unica = (len(caminho) == 1 and p0 == cursor and ref[p0] not in STOPWORDS
                            and len(ref[p0]) >= 5 and hip[inicio_h]["n"] == ref[p0])
            if len(caminho) < 2 and not ancora_unica:
                continue
            fim = min(caminho[-1][0] + 1, cursor + avanco)
            if fim > melhor[0]:
                melhor = (fim, {u: e for u, e in caminho if cursor <= u < fim})
    return melhor


def detectar_retomada(ref, posicao, palavras, recuo=30, minimo=3, prob_min=0.5, tolerar_final=True):
    """Retomada vista pelo acompanhamento rapido (somente visual): as palavras
    MAIS RECENTES da janela repetem, em sequencia, um trecho do roteiro que fica
    claramente ATRAS da posicao visual. Exige `minimo` unidades seguidas
    (similaridade >= 0.8) terminando na palavra mais recente (tolera 1 palavra
    final incompleta; tolerar_final=False exige terminar na ultima palavra,
    para motores que so entregam palavras inteiras) e pelo menos uma palavra de conteudo. Retorna
    (inicio, fim, {unidade: fim_s}) ou None. Nao altera nenhum alinhador."""
    hip = expandir_hipotese([w for w in palavras if float(w.get("p", 0.0)) >= prob_min])
    cauda = hip[-8:]
    melhor = None
    for i in range(len(cauda)):
        for p0 in range(max(0, posicao - recuo), max(0, posicao - minimo)):
            k = 0
            while i + k < len(cauda) and p0 + k < len(ref) and similaridade(cauda[i + k]["n"], ref[p0 + k]) >= 0.8:
                k += 1
            if k < minimo or i + k < len(cauda) - (1 if tolerar_final else 0) or p0 + k > posicao - 2:
                continue
            if not any(ref[u] not in STOPWORDS and len(ref[u]) >= 4 for u in range(p0, p0 + k)):
                continue
            if melhor is None or k > melhor[1] - melhor[0]:
                melhor = (p0, p0 + k, {p0 + j: cauda[i + j]["e"] for j in range(k)})
    return melhor


# --------------------------------------------------------------------------
# Montagem nao destrutiva
# --------------------------------------------------------------------------

PRE_ROLL = 0.10
POS_ROLL = 0.14
CROSSFADE = 0.02


def avaliar_tomadas(alinhador):
    """Confiabilidade de cada tomada (para decidir substituicoes)."""
    resultado = {}
    for t in alinhador.tomadas:
        if t["unidades"] == 0:
            resultado[t["id"]] = {"confiavel": False, "motivo": "sem palavras reconhecidas"}
            continue
        prob = t["soma_prob"] / t["unidades"]
        extensao = max(1, t["unidade_final"] - t["unidade_inicial"] + 1)
        cobertura = t["unidades"] / extensao
        confiavel = prob >= 0.45 and cobertura >= 0.6 and (t["tipo"] != "regravacao" or t["unidades"] >= 3)
        motivo = "" if confiavel else (
            f"confiança baixa (prob. média {prob:.2f}, cobertura {cobertura:.0%})")
        resultado[t["id"]] = {"confiavel": confiavel, "prob_media": round(prob, 3),
                              "cobertura": round(cobertura, 3), "motivo": motivo}
    return resultado


def compor_montagem(alinhador, duracao):
    """Lista de segmentos [inicio, fim] do WAV original para a montagem final,
    usando a tomada valida mais recente de cada trecho."""
    qualidade = avaliar_tomadas(alinhador)
    revisao = []
    escolhidas = []
    for u in range(alinhador.n):
        entradas = alinhador.lidas[u]
        if not entradas:
            continue
        confiaveis = [x for x in entradas if qualidade[x[0]]["confiavel"]]
        if confiaveis:
            escolha = confiaveis[-1]
        else:
            escolha = entradas[-1]
        if len(entradas) > 1 and escolha is not entradas[-1]:
            revisao.append({"tipo": "regravacao_nao_aplicada", "unidade": u, "tomada": entradas[-1][0],
                            "motivo": qualidade[entradas[-1][0]]["motivo"]})
        escolhidas.append((u, escolha))

    segmentos = []
    for u, (tomada, s, e, p) in escolhidas:
        atual = segmentos[-1] if segmentos else None
        if atual and atual["tomada"] == tomada and s >= atual["_ultimo_fim"] - 0.05:
            atual["unidade_final"] = u
            atual["_ultimo_fim"] = max(atual["_ultimo_fim"], e)
        else:
            segmentos.append({"tomada": tomada, "unidade_inicial": u, "unidade_final": u,
                              "_primeiro_inicio": s, "_ultimo_fim": e})
    for seg in segmentos:
        seg["inicio"] = round(max(0.0, seg.pop("_primeiro_inicio") - PRE_ROLL), 3)
        seg["fim"] = round(min(duracao, seg.pop("_ultimo_fim") + POS_ROLL), 3)
    # evita sobreposicao entre segmentos consecutivos da mesma regiao de tempo
    for a, b in zip(segmentos, segmentos[1:]):
        if a["fim"] > b["inicio"] and a["inicio"] < b["inicio"]:
            meio = round((a["fim"] + b["inicio"]) / 2, 3)
            a["fim"], b["inicio"] = meio, meio

    # agrupa revisoes por tomada
    vistos = set()
    unicas = []
    for r in revisao:
        if r["tomada"] not in vistos:
            vistos.add(r["tomada"])
            unicas.append(r)
    faixa = None
    for p in sorted(alinhador.puladas):
        if faixa and p == faixa["unidade_final"] + 1:
            faixa["unidade_final"] = p
        else:
            faixa = {"tipo": "trecho_nao_lido", "unidade": p, "unidade_final": p}
            unicas.append(faixa)
    return {"segmentos": segmentos, "revisao": unicas, "qualidade_tomadas": qualidade,
            "crossfade_s": CROSSFADE}
