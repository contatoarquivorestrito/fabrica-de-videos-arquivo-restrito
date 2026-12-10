# Testes offline: sem microfone, credencial ou solicitações externas.
import ast,copy,io,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ia import revisao_editor as rev
from ia.motor_gemini import MotorGemini
from ia.motor_local import ErroMotor
import refino_dados as rd

class Ctx:
    def __init__(self,data):self.data=data;self.messages=None
    def progresso(self,**kw):pass
    def gerar(self,mensagens,**kw):self.messages=mensagens;return {'texto':json.dumps(self.data)}

class Tests(unittest.TestCase):
    def test_voce_so_campo(self):
        sec={'id':'1','title':'A Fábrica','summary':'Vigia noturno.','terror':'Uma perseguição.','ending':'Ele fugiu.','narrative':'Eu fugi.','protagonist':'Carlos','age':'42'};p={'sections':[sec,{'title':'Outra'}]};original=copy.deepcopy(p)
        ctx=Ctx({'texto':'Caiu e quebrou o pé.'})
        res=rev.tarefa_editar_campo(ctx,p,0,'MASTER',sec,campo='terror',instrucao='Quebre o pé.')
        self.assertEqual(res['secao']['terror'],'Caiu e quebrou o pé.')
        self.assertEqual(res['secao']['summary'],sec['summary']);self.assertEqual(res['secao']['ending'],sec['ending']);self.assertEqual(res['secao']['narrative'],sec['narrative']);self.assertEqual(p,original);self.assertEqual(res['secao']['pending_fields'],['terror']);self.assertEqual(ctx.messages[0]['content'],'MASTER')
    def test_campo_vazio_nao_aplica(self):
        sec={'summary':'Original'}
        with self.assertRaises(ValueError):rev.tarefa_editar_campo(Ctx({'texto':' '}),{'sections':[sec]},0,'MASTER',sec,instrucao='Mude')
        self.assertEqual(sec['summary'],'Original')
    def test_titulos_sem_repeticao(self):
        p={'sections':[{'title':'Velho','summary':'Vigia','terror':'Medo','ending':'Saiu'},{'title':'Outro'}]}
        r=rev.tarefa_titulos_compacta(Ctx({'titulos':['Velho','O Tear','O Tear','OUTRO','A Noite']}),p,0,'MASTER')
        self.assertEqual(r['titulos'],['O Tear','A Noite']);self.assertEqual(p['sections'][0]['title'],'Velho')
    def test_sse_503_transitorio_sem_credencial(self):
        class Resp(io.BytesIO): status=200
        motor=MotorGemini({'modelo':'gemini-3.5-flash-lite'},'chave-ficticia-123');motor.iniciar()
        with patch('ia.motor_gemini.http.client.HTTPSConnection') as factory:
            factory.return_value.getresponse.return_value=Resp(b'data: {"error":{"code":503,"message":"nao revelar"}}\r\n\r\n')
            with self.assertRaises(ErroMotor) as e:motor.gerar([{'role':'system','content':'M'},{'role':'user','content':'T'}])
            self.assertEqual(e.exception.http_status,503);self.assertTrue(e.exception.transient);self.assertNotIn('nao revelar',str(e.exception))
    def test_metadados(self):
        tree=ast.parse((Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8'));names={'numeric_meta','titulo_projeto'}
        env={};exec(compile(ast.Module(body=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in names],type_ignores=[]),'meta','exec'),env)
        self.assertEqual(env['titulo_projeto']({'title':'TRABALHADORES','volume':3,'episode_number':75}),'TRABALHADORES [VOLUME 3] [EP. 75]')
        self.assertEqual(env['titulo_projeto']({'title':'ANTIGO'}),'ANTIGO');self.assertEqual(env['numeric_meta']('75'),75);self.assertIsNone(env['numeric_meta'](''))
        with self.assertRaises(ValueError):env['numeric_meta']('-3')
    def test_data_metadados(self):
        p={'title':'Teste','sections':[],'episode_number':75,'volume':3,'category':'Relatos de Terror'};q=dict(p,volume=4)
        rd.atualizar_datas(q,p,'AGORA');self.assertEqual(q['last_edited_at'],'AGORA')
if __name__=='__main__':unittest.main(verbosity=2)
