# -*- coding: utf-8 -*-
import unittest,copy,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import refino_dados as d
from ia import revisao_editor as r
from ia import roteirista

S={'id':'a','title':'Galpão','summary':'Ana Clara estava no galpão.', 'terror':'Uma cadeira se moveu.', 'ending':'Ana saiu.', 'narrative':'Ana Clara correu.\n\nChegou em casa.', 'protagonist':'Ana Clara','age':'30','protagonist_gender':'Feminino','female_names':['Ana Clara'],'male_names':['Pedro'],'characters':[{'nome':'Ana Clara','genero':'Feminino','funcao':'protagonista'}],'saved_at':'10/12/2026 10:00'}
class Ctx:
    def __init__(self,res):self.res=list(res);self.calls=[]
    def progresso(self,**kw):pass
    def gerar(self,msg,**kw):self.calls.append(msg); return {'texto':json.dumps(self.res.pop(0),ensure_ascii=False)}
class Tests(unittest.TestCase):
    def test_progress(self):
        p={'sections':[S,dict(S,saved_at='')],'status':'Em desenvolvimento'};self.assertEqual(d.progresso(p),50)
        p['sections']=[S];self.assertEqual(d.progresso(p),99);p['status']='Pronto para gravar';self.assertEqual(d.progresso(p),100)
    def test_creation_and_recording_independent(self):
        p={'sections':[S],'status':'Pronto para gravar','created_at':'10/12/2026 10:00','updated_at':'10/12/2026 10:00','last_edited_at':'10/12/2026 10:00','creation_finalized_at':'10/12/2026 10:00'}
        n=copy.deepcopy(p);n['recordings']=[{'path':'a.wav'}];d.atualizar_datas(n,p,'10/12/2026 11:00');self.assertEqual(n['last_edited_at'],p['last_edited_at']);self.assertEqual(n['creation_finalized_at'],p['creation_finalized_at'])
    def test_topic_refresh(self):
        s=dict(S,card_topic='Vigia de galpão');s['card_topic_source']=d.assinatura_ficha(s);self.assertEqual(d.assunto(s),'Vigia de galpão');s.update(title='Casa',summary='Ana trabalha numa casa abandonada.');self.assertIn('casa abandonada',d.assunto(s));self.assertNotIn('Vigia de galpão',d.assunto(s));self.assertNotIn('correu',d.assunto(s))
    def test_map_swap(self):self.assertEqual(d.substituir('Ana e Bia, Mariana.',{'Ana':'Bia','Bia':'Ana'}),'Bia e Ana, Mariana.')
    def test_map_compound(self):self.assertEqual(d.substituir('Ana Clara e Ana.',{'Ana Clara':'Maria Luísa'}),'Maria Luísa e Maria.')
    def test_duplicate(self):
        with self.assertRaises(ValueError): d.mapa_seguro([('Ana','João'),('Bia','Joao')])
    def test_preserve_roles(self):
        n=d.aplicar_nomes(S,{'Ana Clara':'Maria Luísa','Pedro':'Lucas'});self.assertEqual(n['protagonist'],'Maria Luísa');self.assertEqual(n['characters'][0]['funcao'],'protagonista');self.assertIn('Maria Luísa',n['narrative']);self.assertEqual(S['protagonist'],'Ana Clara')
    def test_paragraph_order(self):
        res={'summary':S['summary'],'terror':S['terror'],'ending':S['ending'],'edicoes':[{'paragrafo':2,'texto':'Ela chegou em casa.'}],'ordem':[1,2]};self.assertEqual(r.apply_revision(S,res)['narrative'],'Ana Clara correu.\n\nEla chegou em casa.');self.assertEqual(r.apply_revision(S,dict(res,edicoes=[],ordem=[2,1]))['narrative'],'Chegou em casa.\n\nAna Clara correu.')
        with self.assertRaises(ValueError):r.apply_revision(S,dict(res,ordem=[1,1]))
    def test_context_changes(self):
        a={'sections':[S,dict(S,id='b')]};b=copy.deepcopy(a);b['sections'][1]['terror']='Outro evento';self.assertNotEqual(r.episode_signature(a),r.episode_signature(b))
    def test_conflicts_and_master(self):
        other=dict(S,id='b',title='Casa',terror='Uma mesa se moveu sozinha.');p={'sections':[S,other]};ctx=Ctx([{'conflitos':[{'relato':1,'outro_relato':2,'elemento':'Objetos se movem','explicacao':'Cadeira e mesa.'}],'assuntos':[{'relato':1,'assunto':'Vigia no galpão'}]}]);res=r.tarefa_auditar(ctx,p,0,'MASTER INTEGRAL','');self.assertEqual(len(res['conflitos']),1);self.assertEqual(res['assunto_card'],'Vigia no galpão');self.assertEqual(ctx.calls[0][0]['content'],'MASTER INTEGRAL');self.assertIn('Uma mesa se moveu',ctx.calls[0][1]['content'])
    def test_revision_does_not_change_other(self):
        other=dict(S,id='b');p={'sections':[S,other]};res={'summary':S['summary'],'terror':'Outro susto.','ending':S['ending'],'assunto_card':'Galpão','edicoes':[],'ordem':[],'alteracoes':['Terror']};ctx=Ctx([res,{'conflitos':[]}]);x=r.tarefa_revisar(ctx,p,0,'MASTER',S,'voz','terror','Mude a cadeira','');self.assertEqual(x['secao']['terror'],'Outro susto.');self.assertEqual(p['sections'][1],other);self.assertEqual(x['secao']['narrative'],S['narrative'])
if __name__=='__main__':unittest.main(verbosity=2)
