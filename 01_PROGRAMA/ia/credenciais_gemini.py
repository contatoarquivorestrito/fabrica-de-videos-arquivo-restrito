# -*- coding: utf-8 -*-
"""Cofre de chave Gemini: DPAPI do usuário Windows e transferência AES-GCM.
Nunca escreve a chave em texto puro, configuração de projeto ou logs.
"""
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile


class ErroCredencial(Exception):
    pass


def validar(chave):
    chave = chave.strip()
    if not 30 <= len(chave) <= 1024 or not chave.isascii() or any(not 33 <= ord(c) <= 126 for c in chave):
        raise ErroCredencial('Chave Gemini vazia, incompleta ou inválida.')
    return chave


def caminho_cofre():
    base = os.environ.get('LOCALAPPDATA')
    if not base or os.name != 'nt':
        raise ErroCredencial('O cofre local exige um perfil Windows.')
    return Path(base) / 'ArquivoRestrito' / 'Credenciais' / 'gemini.dpapi'


class _Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(dados, proteger):
    if os.name != 'nt':
        raise ErroCredencial('DPAPI disponível somente no Windows.')
    cr = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    ponteiro = ctypes.POINTER(_Blob)
    argumentos = [ponteiro, ctypes.c_void_p, ponteiro, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ponteiro]
    funcao = cr.CryptProtectData if proteger else cr.CryptUnprotectData
    funcao.argtypes = argumentos
    funcao.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = (ctypes.c_ubyte * len(dados)).from_buffer_copy(dados)
    entrada = _Blob(len(dados), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    saida = _Blob()
    try:
        if not funcao(ctypes.byref(entrada), None, None, None, None, 1, ctypes.byref(saida)):
            raise ErroCredencial('Não foi possível proteger ou abrir a chave neste perfil Windows.')
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.memset(buf, 0, len(dados))
        if saida.pbData:
            if not proteger:
                ctypes.memset(saida.pbData, 0, saida.cbData)
            kernel.LocalFree(ctypes.cast(saida.pbData, ctypes.c_void_p))


def _gravar(caminho, dados):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=caminho.parent, prefix='.cofre_', delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(dados)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(caminho)
    finally:
        temp.unlink(missing_ok=True)


def _ler(caminho):
    with Path(caminho).open('rb') as f:
        dados = f.read(65537)
    if not dados or len(dados) > 65536:
        raise ErroCredencial('Arquivo de credencial inválido.')
    return dados


def salvar(chave, caminho=None):
    chave = validar(chave)
    destino = caminho_cofre() if caminho is None else Path(caminho)
    _gravar(destino, _dpapi(chave.encode('utf-8'), True))


def carregar(caminho=None):
    destino = caminho_cofre() if caminho is None else Path(caminho)
    try:
        dados = _ler(destino)
    except FileNotFoundError:
        return ''
    try:
        return validar(_dpapi(dados, False).decode('utf-8'))
    except UnicodeError:
        raise ErroCredencial('Cofre de credenciais inválido.') from None


def excluir(caminho=None):
    destino = caminho_cofre() if caminho is None else Path(caminho)
    destino.unlink(missing_ok=True)


_AAD = b'ArquivoRestrito/Gemini/backup/v1'
_ITERACOES = 600_000


def _aes(senha, salt):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise ErroCredencial('O recurso de transferência precisa do pacote cryptography no ambiente da Fábrica.') from None
    if len(senha) < 12 or len(senha) > 1024:
        raise ErroCredencial('Use uma senha de transferência com pelo menos 12 caracteres.')
    return AESGCM(hashlib.pbkdf2_hmac('sha256', senha.encode('utf-8'), salt, _ITERACOES, dklen=32))


def exportar(chave, senha, destino):
    chave = validar(chave)
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    cifra = _aes(senha, salt).encrypt(nonce, chave.encode('utf-8'), _AAD)
    b64 = lambda b: base64.b64encode(b).decode('ascii')
    dados = {'versao': 1, 'tipo': 'ArquivoRestrito/Gemini', 'salt': b64(salt), 'nonce': b64(nonce), 'cifra': b64(cifra)}
    _gravar(destino, json.dumps(dados, ensure_ascii=True).encode('ascii'))


def importar(senha, origem):
    try:
        dados = json.loads(_ler(origem))
        if dados['versao'] != 1 or dados['tipo'] != 'ArquivoRestrito/Gemini':
            raise ValueError()
        dec = lambda k: base64.b64decode(dados[k], validate=True)
        salt, nonce, cifra = dec('salt'), dec('nonce'), dec('cifra')
        if len(salt) != 16 or len(nonce) != 12 or not 46 <= len(cifra) <= 1040:
            raise ValueError()
        return validar(_aes(senha, salt).decrypt(nonce, cifra, _AAD).decode('utf-8'))
    except ErroCredencial:
        raise
    except Exception:
        raise ErroCredencial('Senha incorreta, arquivo inválido ou backup danificado.') from None
