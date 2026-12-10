# -*- coding: utf-8 -*-
"""Testes offline; nenhuma solicitação real nem chave necessária."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ia.motor_gemini import MotorGemini, corpo_gemini, HOST
from ia.motor_local import ErroMotor, Cancelado
from ia import catalogo, roteirista

MID = 'gemini-3.5-flash-lite'
MSG = [{'role':'system','content':'Mestre integral: ação e terror'}, {'role':'user','content':'Escreva a narrativa completa.'}]
KEY = 'chave-ficticia-usada-apenas-no-teste-123'

def evento(texto='', fim=None, uso=None, thought=False):
    cand = {'content':{'parts':[{'text':texto, 'thought':thought}]}}
    if fim: cand['finishReason'] = fim
    e = {'candidates':[cand]}
    if uso: e['usageMetadata'] = uso
    return b'data: ' + json.dumps(e, ensure_ascii=False).encode() + b'\r\n\r\n'

class Resposta(io.BytesIO):
    def __init__(self, corpo, status=200):
        super().__init__(corpo); self.status=status

class TesteGemini(unittest.TestCase):
    def setUp(self):
        self.motor = MotorGemini({'modelo':MID}, KEY)
        self.motor.iniciar()
    def chamada(self, corpo, status=200, **kw):
        with patch('ia.motor_gemini.http.client.HTTPSConnection') as fabrica:
            conn=fabrica.return_value
            conn.getresponse.return_value=Resposta(corpo,status)
            r=self.motor.gerar(MSG, **kw)
            args, kwargs=conn.request.call_args
            self.assertEqual(args[0], 'POST')
            self.assertIn(MID+':streamGenerateContent', args[1])
            self.assertEqual(kwargs['headers']['x-goog-api-key'], KEY)
            self.assertNotIn(KEY, args[1])
            self.assertEqual(fabrica.call_args.args[0],HOST)
            return r
    def test_prompt_integral(self):
        c=corpo_gemini(MSG,1200)
        self.assertEqual(c['systemInstruction']['parts'][0]['text'],MSG[0]['content'])
        self.assertEqual(c['contents'][0]['parts'][0]['text'],MSG[1]['content'])
        self.assertNotIn('responseJsonSchema', c['generationConfig'])
    def test_json_schema(self):
        s=roteirista.ESQUEMA_TITULOS
        c=corpo_gemini(MSG,700,s)
        self.assertEqual(c['generationConfig']['responseJsonSchema'],s)
        r=self.chamada(evento('{"titulos":["A Casa"]}', 'STOP'), esquema=s)
        self.assertEqual(json.loads(r['texto'])['titulos'],['A Casa'])
    def test_stream(self):
        chunks=evento('pensamento oculto',thought=True)+evento('Primeira frase. ')+evento('Segunda frase.', 'STOP', {'promptTokenCount':100,'candidatesTokenCount':12})
        r=self.chamada(chunks)
        self.assertEqual(r['texto'],'Primeira frase. Segunda frase.')
        self.assertEqual(r['tokens'],12)
        self.assertEqual(self.motor.tokens_entrada,100)
        self.assertEqual(r['fim'],'stop')
    def test_erro_cota_sem_vazamento(self):
        with self.assertRaisesRegex(ErroMotor,'429') as erro:
            self.chamada(KEY.encode(),429)
        self.assertNotIn(KEY,str(erro.exception))
    def test_truncamento(self):
        with self.assertRaisesRegex(ErroMotor,'limite de saída'):
            self.chamada(evento('texto parcial','MAX_TOKENS'))
    def test_incompleto(self):
        with self.assertRaisesRegex(ErroMotor,'fluxo incompleto'):
            self.chamada(evento('texto parcial'))
    def test_cancelado(self):
        with self.assertRaises(Cancelado):
            self.chamada(b'',cancelado=lambda:True)
    def test_json_invalido(self):
        with self.assertRaises(ErroMotor):
            self.chamada(evento('{"titulos":[1]}','STOP'), esquema=roteirista.ESQUEMA_TITULOS)
    def test_catalogo_local(self):
        self.assertFalse(catalogo.e_online('gemma-4-26b-a4b'))
        self.assertFalse(catalogo.e_online('qwen3.6-35b-a3b'))
        self.assertTrue(catalogo.e_online(MID))
        self.assertNotIn(MID,catalogo.modelos_instalados())
    def test_chave_nao_persistida(self):
        self.assertNotIn(KEY,json.dumps(self.motor.config))
        self.motor.esquecer_chave(); self.assertFalse(self.motor.ativo)
        self.assertFalse(self.motor._chave)

if __name__=='__main__': unittest.main(verbosity=2)
