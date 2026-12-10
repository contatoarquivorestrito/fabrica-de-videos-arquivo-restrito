# -*- coding: utf-8 -*-
"""
Servico Qt da Central de IA: uma tarefa por vez em segundo plano (a interface
nunca congela), progresso REAL (etapas concluidas, palavras e tokens gerados),
cancelamento seguro, recuperacao por checkpoint e gestao de recursos:

- o modelo so e carregado quando ha tarefa e e descarregado apos ociosidade;
- durante uma gravacao ativa do Estudio, nenhuma tarefa comeca e uma tarefa em
  andamento e interrompida (retomavel) e o modelo e descarregado;
- motor local em 127.0.0.1 ou Gemini via HTTPS, após consentimento.
"""

import threading
import time
import traceback
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal

from . import catalogo, roteirista, credenciais_gemini
from .motor_local import Cancelado, ErroMotor
from .motor_gemini import MotorGemini
from .tarefas import RegistroTarefas


class _Contexto:
    def __init__(self, servico, tarefa):
        self.servico = servico
        self.tarefa = tarefa
        self.retomada = tarefa.get("checkpoint")
        self._ultimo = {}

    def cancelado(self):
        return self.servico._cancelar.is_set()

    def progresso(self, **info):
        self._ultimo.update(info)
        self.servico._emitir_progresso(dict(self._ultimo))

    def checkpoint(self, dados):
        self.servico.registro.atualizar(self.tarefa["id"], checkpoint=dados)

    def gerar(self, mensagens, max_tokens=2048, esquema=None, rotulo="", palavras_base=None, palavras_alvo=None):
        if self.cancelado():
            raise Cancelado("cancelado")
        base = dict(self._ultimo)

        def ao_receber(info):
            extra = {"tokens": info["tokens"], "fase": info["fase"]}
            if palavras_base is not None:
                extra["palavras"] = palavras_base + roteirista.contar_palavras(info["texto_parcial"])
                if palavras_alvo:
                    extra["palavras_alvo"] = palavras_alvo
            self.servico._emitir_progresso({**base, **extra})

        from ia.retentativas import gerar_com_retentativas
        def chamada():
            return self.servico.motor.gerar(mensagens, max_tokens=max_tokens, esquema=esquema,
                                           cancelado=self.cancelado, ao_receber=ao_receber)
        def espera(tentativa, segundos):
            self.servico._emitir_progresso({**base, "fase":"reconectando", "descricao":f"Gemini temporariamente indisponível. Nova tentativa {tentativa} em {segundos}s. Você pode cancelar."})
        r = gerar_com_retentativas(chamada,self.cancelado,espera) if self.servico.online else chamada()
        info = {k: r.get(k) for k in ("tokens", "prompt_tokens", "prompt_cache", "tempo_prompt_s",
                                      "tokens_por_s", "primeiro_token_s", "tempo_total_s", "fim")}
        info.update({"rotulo": rotulo, "quando": datetime.now().isoformat(timespec="seconds"),
                     "modelo": self.servico.config["modelo"]})
        self.servico.registro.registrar_chamada(self.tarefa["id"], info)
        self.servico._estatisticas.append(info)
        if r.get("fim") == "length" and esquema is not None:
            raise ErroMotor("A resposta estruturada ultrapassou o limite de extensão. Tente novamente.")
        return r


class ServicoIA(QObject):
    estado_mudou = Signal(dict)
    progresso = Signal(dict)
    concluida = Signal(str, dict, dict)      # tipo, resultado, tarefa
    falhou = Signal(str, str, dict)          # tipo, mensagem, tarefa

    def __init__(self, pasta_dados, gravacao_ativa=lambda: False, parent=None):
        super().__init__(parent)
        self.pasta_dados = pasta_dados
        self.config = catalogo.carregar_config(pasta_dados)
        self.registro = RegistroTarefas(pasta_dados)
        self.gravacao_ativa = gravacao_ativa
        self._erro_cofre = False
        chave = self.chave_salva() if self.online else ""
        self.motor = self._novo_motor(chave)
        self._cancelar = threading.Event()
        self._thread = None
        self._tarefa = None
        self._inicio = None
        self._estatisticas = []
        self._mensagens_log = []
        self.estado = {"estado": "desligado", "texto": ("Gemini: chave salva; pronto para gerar" if chave else "Configure a chave Gemini") if self.online else "IA local desligada (carrega quando necessário)",
                       "modelo": catalogo.MODELOS[self.config["modelo"]]["nome"]}
        self._ocioso = QTimer(self)
        self._ocioso.setSingleShot(True)
        self._ocioso.timeout.connect(self._descarregar_por_ociosidade)
        self._vigia = QTimer(self)
        self._vigia.setInterval(1000)
        self._vigia.timeout.connect(self._vigiar_gravacao)
        self._vigia.start()

    # ------------------------------------------------------------------
    @property
    def ocupado(self):
        return self._thread is not None and self._thread.is_alive()

    @property
    def online(self):
        return catalogo.e_online(self.config["modelo"])

    def _novo_motor(self, chave=""):
        return MotorGemini(self.config, chave, log=self._log)

    def chave_salva(self):
        try:
            chave = credenciais_gemini.carregar()
            self._erro_cofre = False
            return chave
        except (OSError, credenciais_gemini.ErroCredencial):
            self._erro_cofre = True
            return ""

    def esquecer_chave_salva(self):
        if self.ocupado or self.gravacao_ativa():
            return False, "Encerre a tarefa ou a gravação antes de remover a chave."
        try:
            credenciais_gemini.excluir()
        except (OSError, credenciais_gemini.ErroCredencial):
            return False, "Não foi possível remover a chave do cofre Windows."
        if self.online:
            self.motor.esquecer_chave()
            self._definir_estado("desligado", "Chave removida; configure o Gemini")
        return True, "Chave removida deste Windows."

    def disponibilidade(self):
        if self.online:
            if not self.motor._chave:
                return False, "Clique em Configurar IA e informe ou importe a chave Gemini."
            return True, "Gemini configurado; conexão confirmada na primeira geração."
        return catalogo.verificar_instalacao(self.config["modelo"])

    def configurar_motor(self, modelo, chave=""):
        if self.ocupado or self.gravacao_ativa():
            return False, "Encerre a geração ou a gravação antes de trocar o motor."
        if modelo not in catalogo.MODELOS:
            return False, "Modelo desconhecido."
        online = catalogo.e_online(modelo)
        if online:
            try:
                chave = credenciais_gemini.validar(chave or self.chave_salva())
                credenciais_gemini.salvar(chave)
            except (OSError, credenciais_gemini.ErroCredencial):
                return False, "Chave inválida ou falha ao protegê-la no cofre Windows."
        nova = dict(self.config, modelo=modelo)
        try:
            catalogo.salvar_config(self.pasta_dados, nova)
        except OSError:
            return False, "Não foi possível salvar a seleção do modelo. Se online, a chave já está protegida no cofre."
        self._ocioso.stop()
        if isinstance(self.motor, MotorGemini):
            self.motor.esquecer_chave()
        else:
            self.motor.parar()
        self.config = nova
        self.motor = self._novo_motor(chave)
        self._definir_estado("desligado", "Gemini selecionado; chave salva com proteção Windows" if self.online else "Motor local selecionado")
        return True, "Configuração atualizada."

    def _log(self, texto):
        self._mensagens_log.append(f"{datetime.now():%H:%M:%S} {texto}")

    def _definir_estado(self, estado, texto):
        self.estado = {"estado": estado, "texto": texto,
                       "modelo": catalogo.MODELOS[self.config["modelo"]]["nome"], "plano": self.motor.plano}
        self.estado_mudou.emit(dict(self.estado))

    def _emitir_progresso(self, info):
        info = dict(info)
        info["decorrido_s"] = round(time.monotonic() - self._inicio, 1) if self._inicio else 0
        info["tipo"] = (self._tarefa or {}).get("tipo", "")
        self.progresso.emit(info)

    # ------------------------------------------------------------------
    def executar(self, tipo, funcao, argumentos, projeto_id="", secao_ids=(), prompt_info=None, tarefa=None):
        """Inicia uma tarefa (nova ou retomada). Retorna (ok, mensagem)."""
        if self.ocupado:
            return False, "A IA já está trabalhando em outra tarefa. Aguarde ou cancele."
        if self.gravacao_ativa():
            return False, ("Há uma gravação em andamento no Estúdio Inteligente. Para não disputar processador, "
                           "memória e placa de vídeo com o reconhecimento de voz, a IA só trabalha fora da gravação.")
        ok, msg = self.disponibilidade()
        if not ok:
            return False, msg
        if tarefa is None:
            tarefa = self.registro.criar(tipo, projeto_id, secao_ids,
                                         {k: v for k, v in argumentos.items() if k not in ("prompt_mestre", "projeto")},
                                         prompt_info or {})
        else:
            tarefa = self.registro.atualizar(tarefa["id"], estado="em_andamento") or tarefa
        self._tarefa = tarefa
        self._cancelar.clear()
        self._ocioso.stop()
        self._inicio = time.monotonic()
        self._estatisticas = []
        self._thread = threading.Thread(target=self._rodar, args=(tipo, funcao, argumentos, tarefa), daemon=True)
        self._thread.start()
        return True, tarefa["id"]

    def _rodar(self, tipo, funcao, argumentos, tarefa):
        try:
            if not self.motor.ativo:
                self._definir_estado("carregando", "Preparando Gemini online…" if self.online else "Carregando o modelo local…")
                self.motor.iniciar(self.config["modelo"], cancelado=lambda: self._cancelar.is_set(),
                                   progresso=lambda t: self._emitir_progresso({"descricao": t, "fase": "carregando"}))
            self._definir_estado("gerando", "Gerando")
            ctx = _Contexto(self, tarefa)
            resultado = funcao(ctx, **argumentos)
            meta = self.registro.atualizar(tarefa["id"], estado="concluida",
                                           duracao_s=round(time.monotonic() - self._inicio, 1),
                                           modelo=self.config["modelo"]) or tarefa
            meta["estatisticas"] = list(self._estatisticas)
            meta["modelo"] = self.config["modelo"]
            self._definir_estado("pronto", "Gemini: geração concluída" if self.online else "Modelo carregado e pronto")
            self.concluida.emit(tipo, resultado, meta)
        except Cancelado:
            interrompida = self.gravacao_ativa()
            self.registro.atualizar(tarefa["id"], estado="interrompida" if interrompida else "cancelada")
            self._definir_estado("pronto" if self.motor.ativo else "desligado",
                                 "Interrompida pela gravação" if interrompida else "Geração cancelada")
            self.falhou.emit(tipo, "interrompida_gravacao" if interrompida else "cancelada", tarefa)
        except Exception as erro:  # noqa: BLE001
            detalhe = f"{erro}"
            self._log(traceback.format_exc())
            self.registro.atualizar(tarefa["id"], estado="erro", erro=detalhe[:2000])
            if not self.motor.ativo:
                self._definir_estado("desligado", "Motor parado")
            else:
                self._definir_estado("pronto", "Gemini: confira a mensagem de erro" if self.online else "Modelo carregado")
            self.falhou.emit(tipo, detalhe, tarefa)
        finally:
            self._inicio = None
            QTimer.singleShot(0, self._agendar_ociosidade)

    def _agendar_ociosidade(self):
        minutos = float(self.config.get("ociosidade_minutos", 10))
        if self.motor.ativo and not self.ocupado:
            self._ocioso.start(int(minutos * 60 * 1000))

    def _descarregar_por_ociosidade(self):
        if not self.ocupado:
            self.desligar("Modelo descarregado por ociosidade (memória liberada)")

    def cancelar(self):
        self._cancelar.set()

    def desligar(self, motivo="IA desligada"):
        self._cancelar.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=20)
        self.motor.parar()
        self._definir_estado("desligado", motivo)

    def _vigiar_gravacao(self):
        """Gravacao ativa no Estudio: interrompe a IA e libera os recursos."""
        if not self.gravacao_ativa():
            return
        if self.ocupado:
            self._cancelar.set()
        elif self.motor.ativo:
            self.motor.parar()
            self._definir_estado("desligado", "IA descarregada: gravação em andamento no Estúdio")

    def encerrar(self):
        self._vigia.stop()
        self._ocioso.stop()
        self.desligar("Programa encerrado")
        if isinstance(self.motor, MotorGemini):
            self.motor.esquecer_chave()
