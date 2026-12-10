import json,sys,tempfile,unittest,uuid,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ia.retentativas import gerar_com_retentativas
from ia.motor_local import ErroMotor,Cancelado
from ia.revisao_editor import tarefa_personagens,signature
import projetos_refino2 as p,refino_dados as d

def err(n,after=None):
    e=ErroMotor(str(n));e.http_status=n;e.retry_after=after;return e
class FakeClock:
    def __init__(self):self.t=0
    def clock(self):return self.t
    def sleep(self,x):self.t+=x
class Ctx:
    def __init__(self,x):self.x=x
    def progresso(self,**kw):pass
    def gerar(self,*a,**kw):return {'texto':json.dumps(self.x)}
class Tests(unittest.TestCase):
    def test_retry_503(self):
        c=FakeClock();items=[err(503),err(500),'OK']; events=[]
        def call():
            x=items.pop(0)
            if isinstance(x,Exception):raise x
            return x
        self.assertEqual(gerar_com_retentativas(call,lambda:False,lambda a,b:events.append((a,b)),c.sleep,c.clock),'OK'); self.assertEqual(c.t,6);self.assertIn((2,4),events)
    def test_429_no_retry(self):
        c=FakeClock()
        def call():raise err(429)
        with self.assertRaises(ErroMotor):gerar_com_retentativas(call,lambda:False,lambda *x:None,c.sleep,c.clock)
        self.assertEqual(c.t,0)
    def test_cancel_wait(self):
        c=FakeClock()
        def call():raise err(503,20)
        with self.assertRaises(Cancelado):gerar_com_retentativas(call,lambda:c.t>=2,lambda *x:None,c.sleep,c.clock)
        self.assertEqual(c.t,2)
    def test_retry_after(self):
        c=FakeClock();items=[err(503,'7'),'ok']
        def call():
            x=items.pop(0)
            if isinstance(x,Exception):raise x
            return x
        self.assertEqual(gerar_com_retentativas(call,lambda:False,lambda *x:None,c.sleep,c.clock),'ok');self.assertEqual(c.t,7)
    def test_order(self):
        self.assertEqual(p.reorder(['a','b','c'],'a','c',True),['b','c','a']);self.assertEqual(p.reorder(['a','b','c'],'c','a'),['c','a','b'])
    def test_delete_exclusive(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);proj=root/'04_PROJETOS';proj.mkdir();a,b=str(uuid.uuid4()),str(uuid.uuid4());folder=proj/('teste_'+a[:8]);folder.mkdir();(folder/'audio.wav').write_bytes(b'a');other=proj/('teste_'+b[:8]);other.mkdir();(other/'video.mp4').write_bytes(b'b');primary=root/'primarios';primary.mkdir();song=primary/'trilha.mp3';song.write_bytes(b'c');db=root/'projetos.json';p.atomic_json(db,[{'id':a,'recordings':[{'path':str(song)}]},{'id':b}]);tasks=root/'tarefas_ia';tasks.mkdir();p.atomic_json(tasks/'a.json',{'projeto_id':a});p.atomic_json(tasks/'b.json',{'projeto_id':b});p.atomic_json(root/'fila_visual.json',[{'projeto_id':a},{'projeto_id':b}]);self.assertEqual(p.delete_owned_project(db,proj,a),[]);self.assertFalse(folder.exists());self.assertTrue(other.exists());self.assertTrue(song.exists());self.assertFalse((tasks/'a.json').exists());self.assertTrue((tasks/'b.json').exists());self.assertEqual(p.read_json(db),[{'id':b}]);self.assertEqual(p.read_json(root/'fila_visual.json'),[{'projeto_id':b}])
    def test_shared_reference_block(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);proj=root/'04_PROJETOS';proj.mkdir();a,b=str(uuid.uuid4()),str(uuid.uuid4());folder=proj/('teste_'+a[:8]);folder.mkdir();f=folder/'shared.wav';f.write_bytes(b'a');db=root/'projetos.json';p.atomic_json(db,[{'id':a},{'id':b,'recordings':[{'path':str(f)}]}]);
            with self.assertRaises(ValueError):p.delete_owned_project(db,proj,a)
            self.assertTrue(f.exists());self.assertEqual(len(p.read_json(db)),2)
    def test_topic(self):
        s={'title':'Título','summary':'Um vigilante noturno trabalha na fábrica.','terror':'A','ending':'B','card_topic':'Vigilante noturno enfrenta teares em fábrica'};s['card_topic_source']=d.assinatura_ficha(s);self.assertEqual(d.assunto_compacto(s),'VIGILANTE NOTURNO');s['summary']='Uma casa abandonada.';self.assertEqual(d.assunto_compacto(s),'CASA ABANDONADA')
    def test_new_character(self):
        sec={'title':'Vigia','summary':'Daniel vigia.','terror':'O ruído.','ending':'Saiu.','narrative':'Ouvi o ruído.','protagonist':'Daniel','protagonist_gender':'Masculino','male_names':['Daniel'],'female_names':['Tereza'],'characters':[{'nome':'Daniel','genero':'Masculino','funcao':'protagonista'},{'nome':'Tereza','genero':'Feminino','funcao':''}]};p0={'sections':[sec]};before={'female':[],'male':['Daniel'],'protagonist':'Daniel','gender':'Masculino'};out={'summary':'Daniel e Tereza, enfermeira, vigiam.','terror':'O ruído.','ending':'Saíram.','assunto_card':'Vigia no hospital','edicoes':[{'paragrafo':1,'texto':'Ouvi o ruído e Tereza, a enfermeira, me chamou.'}],'ordem':[],'alteracoes':['Tereza'],'personagens':[{'nome':'Daniel','genero':'Masculino','funcao':'protagonista'},{'nome':'Tereza','genero':'Feminino','funcao':'enfermeira'}]};res=tarefa_personagens(Ctx(out),p0,0,'MASTER',sec,sec,before,[['Daniel','Daniel'],['Tereza','Tereza']]);self.assertIn('Tereza',res['secao']['narrative']);self.assertEqual(res['secao']['characters'][1]['funcao'],'enfermeira');self.assertEqual(res['assinatura'],signature(sec));self.assertEqual(sec['narrative'],'Ouvi o ruído.')
        out['edicoes']=[]
        with self.assertRaises(ValueError):tarefa_personagens(Ctx(out),p0,0,'MASTER',sec,sec,before,[])
if __name__=='__main__':unittest.main(verbosity=2)
