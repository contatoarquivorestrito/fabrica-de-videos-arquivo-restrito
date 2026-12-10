# -*- coding: utf-8 -*-
"""Teste real de widgets Qt, com projetos sintéticos, sem serviços de áudio/IA."""
import os,sys,time,tempfile
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QLabel,QPushButton,QComboBox
from PySide6.QtCore import QSettings,QPoint
import app as a
q=QApplication([]);q.setOrganizationName('ArquivoRestritoTesteR31');q.setApplicationName('TesteR31')
def settle(win):
    end=time.monotonic()+.45
    while time.monotonic()<end:
        q.processEvents();time.sleep(.01)
    win._fit_active_layout();q.processEvents();win._fit_active_layout();q.processEvents()
def geometry(win):
    scroll=win.main_scroll; page=win.pages.currentWidget(); vp=scroll.viewport()
    assert win.pages.layout().count()==1,'Mais de uma página no layout ativo'
    assert page.y()<=2,'Página ativa deslocada verticalmente'
    assert win.pages.y()<=win.header.height()+2,'Vão após banner'
    expected=max(0,scroll.widget().height()-vp.height())
    assert abs(scroll.verticalScrollBar().maximum()-expected)<=2,'Range da barra não corresponde ao conteúdo'
    assert scroll.widget().height()<=max(vp.height(),win.header.height()+win.pages.height())+2,'Altura sobrando depois da página'
    print('LAYOUT:',page.__class__.__name__,'viewport',vp.height(),'conteudo',scroll.widget().height(),'rolagem',scroll.verticalScrollBar().maximum(),flush=True)
with tempfile.TemporaryDirectory(prefix='fabrica_r31_') as tmp:
    QSettings.setDefaultFormat(QSettings.Format.IniFormat);QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,tmp)
    a.configure_ui_scale();q.setStyleSheet(a.scaled_stylesheet(a.STYLESHEET+a.refinement_styles()))
    store=a.ProjectStore.__new__(a.ProjectStore);store.directory=Path(tmp);store.file_path=Path(tmp)/'projetos.json'
    p=store.new_project();p.update(title='Galpão Teste',theme='Galpão Teste',category='Relatos de Terror',volume=3,episode_number=75);p=store.save(p)
    class Studio(QWidget):
        def __init__(self,store):
            super().__init__();self.current_project=None;self.session=None
            l=QVBoxLayout(self);l.addWidget(QLabel('Estúdio teste'));self.big=QLabel('Painel grande');self.big.setFixedHeight(1400);l.addWidget(self.big);self.last=QPushButton('Último botão');l.addWidget(self.last)
        def fit_to_viewport(self,*x):pass
        def shutdown(self):pass
        def set_project(self,p):self.current_project=p
    a.RecordingPage=Studio;a.IA_DISPONIVEL=False
    win=a.MainWindow(store);win.resize(1400,900);win.show();settle(win);geometry(win)
    filt=win.home_page.category_filter
    assert filt.isVisible() and filt.width()>50
    assert [filt.itemText(i) for i in range(filt.count())]==['Todos',*a.CATEGORIAS_EPISODIO]
    filt.setCurrentText('Histórias de Terror');settle(win)
    assert not any(isinstance(win.home_page.content_layout.itemAt(i).widget(),a.ProjectCard) for i in range(win.home_page.content_layout.count()))
    win.show_home();settle(win);assert filt.currentText()=='Todos'
    win.navigate('Gravação');settle(win);geometry(win)
    assert win.main_scroll.verticalScrollBar().maximum()>0
    win.main_scroll.verticalScrollBar().setValue(win.main_scroll.verticalScrollBar().maximum());q.processEvents()
    last=win.recording_page.last; bottom=last.mapTo(win.main_scroll.widget(),QPoint(0,last.height())).y()
    assert win.main_scroll.widget().height()-bottom<=a.px(30),'Rolagem passa do último botão'
    win.new_project();settle(win);geometry(win)
    for w in win.episode_page.setup_meta.values():assert w.isVisible() and w.width()>20,'Metadado não visível'
    assert win.episode_page.setup_meta['category'].count()==4
    for _ in range(2):
        win.toggle_sidebar();settle(win);geometry(win)
        assert win.episode_page.setup_meta['category'].isVisible()
    win.resize(1100,700);settle(win);geometry(win)
    win.open_project(p['id']);settle(win);geometry(win)
    page=win.episode_page;page.edit_meta['volume'].setText('4');page.edit_meta['episode_number'].setText('76');page.edit_meta['category'].setCurrentText('Histórias de Terror');page.edit_episode_details();settle(win)
    saved=store.get(p['id']);assert saved['volume']==4 and saved['episode_number']==76 and saved['category']=='Histórias de Terror'
    win.show_home();settle(win);geometry(win);assert filt.currentText()=='Todos'
    win.close();q.processEvents()
print('R3.2 QT: categorias visíveis, metadados salvos, troca de páginas e menu, fim real da rolagem: OK.',flush=True)
