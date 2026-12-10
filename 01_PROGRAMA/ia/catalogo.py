# -*- coding: utf-8 -*-
"""Catalogo de modelos textuais locais, motor de execucao e configuracao da IA."""

import json
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ = PROGRAMA.parent
PASTA_MODELOS = RAIZ / "03_MODELOS_IA" / "llm"
PASTA_MOTOR = RAIZ / "02_FERRAMENTAS" / "llama.cpp"
VERSAO_MOTOR = "b13132"
SERVIDOR = PASTA_MOTOR / VERSAO_MOTOR / "llama-server.exe"
PASTA_LOGS = PROGRAMA / "logs" / "ia"

# Apenas Gemini está habilitado. Constantes de llama.cpp são mantidas
# para compatibilidade da arquitetura modular, sem carregar modelos locais.
MODELOS = {
    "gemini-3.5-flash-lite": {
        "nome": "Gemini 3.5 Flash Lite (Google · online)",
        "online": True,
        "origem": "https://aistudio.google.com/",
    },
}
MODELO_PADRAO = "gemini-3.5-flash-lite"


def e_online(modelo_id):
    return bool(MODELOS.get(modelo_id, {}).get("online"))

CONFIG_PADRAO = {
    "modelo": MODELO_PADRAO,
    "contexto": 32768,            # Prompt Mestre (~16 mil tokens) + memoria + texto
    "threads": 8,                 # nucleos P do i5-13420H
    "palavras_por_minuto": 140,   # Prompt Mestre: 125 a 150; calibravel pelas gravacoes
    "ociosidade_minutos": 10,     # descarrega o modelo depois de parado
    "palavras_por_bloco": 650,    # historias longas sao escritas em blocos (medido: o modelo rende 500-700 palavras por chamada)
    "porta": 0,                   # 0 = escolher porta livre em 127.0.0.1
}


def caminho_config(pasta_dados):
    return Path(pasta_dados) / "config_ia.json"


def carregar_config(pasta_dados):
    dados = dict(CONFIG_PADRAO)
    try:
        lidos = json.loads(caminho_config(pasta_dados).read_text(encoding="utf-8"))
        if isinstance(lidos, dict):
            dados.update({k: v for k, v in lidos.items() if k in CONFIG_PADRAO or k.startswith("calib")})
    except (OSError, json.JSONDecodeError):
        pass
    if dados.get("modelo") not in MODELOS:
        dados["modelo"] = MODELO_PADRAO
    return dados


def salvar_config(pasta_dados, dados):
    arquivo = caminho_config(pasta_dados)
    temporario = arquivo.with_name(arquivo.name + ".parcial")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    temporario.replace(arquivo)


def modelos_instalados():
    return [mid for mid, m in MODELOS.items() if not e_online(mid) and Path(m["arquivo"]).is_file()]


def verificar_instalacao(modelo_id):
    """(ok, mensagem) - nunca presume que algo esta instalado."""
    if e_online(modelo_id):
        return False, "Gemini exige configuração da chave na Central de IA."
    if not SERVIDOR.is_file():
        return False, f"Motor llama.cpp nao encontrado em {SERVIDOR}"
    modelo = MODELOS.get(modelo_id)
    if not modelo:
        return False, f"Modelo desconhecido: {modelo_id}"
    if not Path(modelo["arquivo"]).is_file():
        return False, f"Arquivo do modelo nao encontrado: {modelo['arquivo']}"
    return True, modelo["nome"]
