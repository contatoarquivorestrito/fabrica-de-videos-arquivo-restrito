# -*- coding: utf-8 -*-
"""Smoke test offline no Qt do usuário, com dados sintéticos e sem instanciar motor de áudio."""
import os,sys,tempfile,time
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QWidget,QScrollArea,QMessageBox,QProgressBar
from PySide6.QtCore import QSettings
import app as a
import refino_dados as d
from refino_ui import IconButton,icon
from ia import interface

q=QApplication([]);q.setOrganizationName('ArquivoRestritoTesteRefino');q.setApplicationName('TesteRefino')
with tempfile.TemporaryDirectory(prefix='fabrica_refino_teste_') as tmp:
    QSettings.setDefaultFormat(QSettings.Format.IniFormat); QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,tmp)
    a.configure_ui_scale();q.setStyleSheet(a.scaled_stylesheet(a.STYLESHEET+a.refinement_styles()))
    store=a.ProjectStore.__new__(a.ProjectStore);store.directory=Path(tmp);store.file_path=Path(tmp)/'projetos.json'
    p=store.new_project();p.update(title='Galpão Teste',theme='Galpão Teste',duration='40 minutos',duration_minutes=40)
    s=p['sections'][0];s.update(title='Vigia',summary='Daniel vigia um galpão.',terror='Uma cadeira se moveu.',ending='Daniel saiu.',narrative='Daniel saiu.',protagonist='Daniel',protagonist_gender='Masculino',male_names=['Daniel','Silas'],characters=[{'nome':'Daniel','genero':'Masculino','funcao':'protagonista'},{'nome':'Silas','genero':'Masculino','funcao':'colega'}]);p=store.save(p)
    # Real editor; no external service or actual project data.
    editor=a.ReportEditor(p['sections'][0],1,'Tema','Master',lambda *x:None,lambda *x:None,lambda:None)
    editor.resize(1050,900);editor.show();q.processEvents()
    assert len(editor.edit_mics)==3 and all(not b.icon().isNull() for b in editor.edit_mics)
    old=editor.section_data();editor.recreate_names();assert editor.has_pending_names() and editor.section_data()['protagonist']==old['protagonist']
    editor.approve_names();assert not editor.has_pending_names();new=editor.section_data();assert new['protagonist']!='Daniel' and new['protagonist'] in new['narrative'];assert new['characters'][0]['funcao']=='protagonista'
    editor.harmony_status.setText('O RELATO ESTÁ HARMONIOSO');editor.update_harmony();assert editor.harmony_button.property('ok')
    editor.summary_edit.setPlainText('Outro texto');assert not editor.harmony_button.property('ok')
    button=IconButton('Ⅱ  Pausar Gravação');assert button._refino_icon=='pause';button.setText('▶  Continuar Gravação');assert button._refino_icon=='play'
    assert len(editor.alter_buttons)==3
    assert all(b.text()=='ALTERAR' for b in editor.alter_buttons.values())
    editor.add_character('Feminino');assert editor.has_pending_names() and editor.approve_names_button.isEnabled()
    editor.add_character('Feminino');assert len(editor.female_rows)==2
    assert all(label.text()=='Aguardando' for _,label in editor.voice_controls.values())
    editor.close()
    # Real layouts with studio stub; never open microphone or cofre.
    class Studio(QWidget):
        def __init__(self,store):super().__init__();self.current_project=None;self.session=None
        def fit_to_viewport(self,*x):pass
        def shutdown(self):pass
        def set_project(self,p):self.current_project=p
    a.RecordingPage=Studio;a.IA_DISPONIVEL=False
    win=a.MainWindow(store);win.resize(1400,900);win.show();q.processEvents()
    assert not win.home_page.findChildren(QScrollArea)
    assert not win.episode_page.editor_page.findChildren(QScrollArea)
    win.toggle_sidebar();end=time.monotonic()+.4
    while time.monotonic()<end:q.processEvents();time.sleep(.01)
    assert win.sidebar_compact and win.sidebar.width()<=a.px(65)
    win.open_project(p['id']);q.processEvents();assert len(win.episode_page.report_editors)==1
    win.episode_page.report_editors[0].summary_edit.setPlainText('Daniel agora vigia uma casa abandonada.');win.show_home();q.processEvents()
    assert 'casa abandonada' in store.get(p['id'])['sections'][0]['summary']
    assert d.assunto(store.get(p['id'])['sections'][0]).find('casa abandonada')>=0
    win.home_page.refresh();q.processEvents()
    assert isinstance(win.pages,a.CurrentStack)
    assert win.home_page.findChildren(a.ProjectCard)
    win.open_project(p['id']);q.processEvents()
    page=win.episode_page;page.edit_meta['episode_number'].setText('75');page.edit_meta['volume'].setText('3');page.edit_meta['category'].setCurrentText('Relatos de Terror')
    assert page.apply_meta_button.isEnabled();page.edit_episode_details();q.processEvents()
    saved=store.get(p['id']);assert saved['episode_number']==75 and saved['volume']==3 and saved['category']=='Relatos de Terror'
    assert not page.apply_meta_button.isEnabled()
    ed=page.report_editors[0];before=ed.narrative_edit.toPlainText();ed.terror_edit.setPlainText('Nova ameaça');assert ed.alter_buttons['terror'].property('dirty');assert ed.narrative_edit.toPlainText()==before
    win.show_home();q.processEvents();assert win.home_page.category_filter.currentText()=='Todos'
    win.home_page.category_filter.setCurrentText('Histórias de Terror');q.processEvents();assert not any(isinstance(win.home_page.content_layout.itemAt(i).widget(),a.ProjectCard) for i in range(win.home_page.content_layout.count()))
    win.show_home();q.processEvents();assert win.home_page.category_filter.currentText()=='Todos'
    win.new_project();win.resize(1600,900);q.processEvents();win._fit_active_layout();q.processEvents()
    # On a short synthetic page, a hidden large page must not force a scroll range.
    assert win.main_scroll.verticalScrollBar().maximum()==0, 'Criar Episódio com rolagem artificial'
    win.show_home();q.processEvents();win._fit_active_layout();q.processEvents()
    assert win.main_scroll.verticalScrollBar().maximum()==0, 'Home com rolagem artificial'
    cards=win.home_page.findChildren(a.ProjectCard)
    assert any(b.toolTip()=='Excluir Projeto' for b in cards[-1].findChildren(IconButton))
    win.close();q.processEvents()
print('TESTE QT OFFLINE RODADA 3: categorias, metadados, campos, Home e layout aprovados.')
