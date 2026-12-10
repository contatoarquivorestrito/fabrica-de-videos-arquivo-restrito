# -*- coding: utf-8 -*-
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ia import credenciais_gemini as c

KEY='chave-ficticia-para-testes-sem-uso-real-123456'
SENHA='Senha-de-teste-privada-123456'

class TesteCofre(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name)/'cofre'
    def test_chave_invalida(self):
        for s in ('', 'x'*29, 'x'*30+' y', 'x'*30+'\nX'):
            with self.assertRaises(c.ErroCredencial): c.validar(s)
    def test_cofre_ausente(self):
        self.assertEqual(c.carregar(self.p),'')
    def test_cofre_mock(self):
        # Simula apenas a API do SO; o teste real abaixo usa DPAPI no Windows.
        def falso(dados, proteger):
            return b'fake-blob' if proteger else KEY.encode()
        with patch.object(c,'_dpapi',side_effect=falso):
            c.salvar(KEY,self.p)
            self.assertNotIn(KEY.encode(),self.p.read_bytes())
            self.assertEqual(c.carregar(self.p),KEY)
            c.excluir(self.p)
            self.assertFalse(self.p.exists())
    @unittest.skipUnless(os.name=='nt','DPAPI real exige Windows')
    def test_dpapi_real(self):
        c.salvar(KEY,self.p)
        self.assertNotIn(KEY.encode(),self.p.read_bytes())
        self.assertEqual(c.carregar(self.p),KEY)
        c.excluir(self.p)
        self.assertFalse(self.p.exists())
    def test_portatil(self):
        c.exportar(KEY,SENHA,self.p)
        self.assertNotIn(KEY.encode(),self.p.read_bytes())
        self.assertNotIn(SENHA.encode(),self.p.read_bytes())
        self.assertEqual(c.importar(SENHA,self.p),KEY)
        with self.assertRaises(c.ErroCredencial): c.importar('outra-senha-de-teste',self.p)
    def test_arquivo_alterado(self):
        import json,base64
        c.exportar(KEY,SENHA,self.p)
        d=json.loads(self.p.read_text()); x=bytearray(base64.b64decode(d['cifra']));x[0]^=1
        d['cifra']=base64.b64encode(x).decode();self.p.write_text(json.dumps(d))
        with self.assertRaises(c.ErroCredencial): c.importar(SENHA,self.p)
    def test_senha_curta(self):
        with self.assertRaises(c.ErroCredencial): c.exportar(KEY,'curta',self.p)
        self.assertFalse(self.p.exists())

if __name__=='__main__': unittest.main(verbosity=2)
