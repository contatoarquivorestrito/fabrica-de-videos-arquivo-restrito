# CHANGELOG — FABRICA DE VIDEOS

Este arquivo registra alterações efetivamente realizadas ou decisões formalmente atualizadas. Não registrar tarefas apenas planejadas como concluídas.

## 09/12/2026 (noite, ajuste 2) — Teleprompter redimensionável pela alça (aguardando teste do usuário)

Backup: `08_BACKUPS/ANTES_TELEPROMPTER_REDIMENSIONAVEL_20261209_214433` (app.py, verificar_interface.py, 4 documentos; SHA-256).
Modificado `01_PROGRAMA/app.py` (só dimensões do painel):
- Nova classe `ResizeGrip`: alça de três traços diagonais no canto inferior direito do teleprompter (cursor de redimensionar; arrastar = altura, largura ou as duas; duplo clique = tamanho padrão).
- `RecordingPage`: `fit_to_viewport` passa a usar a fração escolhida (padrão 0,83 = tamanho anterior); novos `_tp_limits`, `_tp_apply_size`, `_tp_apply_width`, `_tp_capture_anchor`/`_tp_restore_anchor` (mantém a palavra atual no mesmo lugar ao redimensionar), `_tp_resize_*`, `_tp_save_size`. Limites: altura entre `px(230)` (cabeçalho, setas e aviso visíveis; ≥ 2 linhas de texto) e o espaço visível (teleprompter + botões sempre cabem na tela); largura entre `px(640)` e a largura da coluna. O painel continua no mesmo lugar (borda esquerda fixa).
- Tamanho salvo em `config_audio.json` (pasta de dados do programa) como fração do espaço disponível: vale em qualquer resolução e depois de reiniciar o computador.
- Mínimo do `QTextBrowser` 260 → 110 px (o mínimo do painel é que limita). Eventos: redimensionamento da coluna reaplica a largura escolhida.
Não alterados: rolagem automática/manual (`_auto_scroll`, `move_teleprompter`, roda), destaque, Vosk, Faster-Whisper, montagem V3, cortes, gravação, continuidade.
Testes: novo `testes/test_teleprompter_redimensionavel.py` (3 resoluções, 0 falhas); `simular_latencia_app.py` com `REDIMENSIONAR=1` (32 arrastes durante a gravação real simulada); `verificar_interface.py` (tamanho padrão igual ao anterior).

## 09/12/2026 (noite, ajuste) — Teleprompter mais baixo; atraso do destaque aceito provisoriamente

Teste prático do usuário: o pequeno atraso do destaque amarelo (Motor A) ainda existe, mas foi **aceito provisoriamente pelo usuário**; manter o funcionamento atual.
Backup: `08_BACKUPS/ANTES_AJUSTE_TELEPROMPTER_20261209_213814` (SHA-256).
Modificado: `01_PROGRAMA/app.py` — só a altura: `TELEPROMPTER_FATOR_ALTURA` 0,92 → 0,83 e altura mínima `px(350)` → `px(300)` (para a redução valer também em monitor pequeno). O espaço liberado deixa visível uma parte maior do painel "Acompanhamento do Texto" com a página rolada até o teleprompter.
Validação (`verificar_interface.py`): área do texto 709 → 631 px (1920×1020, escala 1,148), 506 → 448 px (1366×768), 510 → 452 px (1366×768, escala 1,148): cerca de 11% menor. Largura, fonte, cores, botões, destaque só nas letras, caixas estáveis, medidores iguais e outras páginas sem rolagem: inalterados.
Não alterados: Vosk, Faster-Whisper, acompanhamento amarelo, montagem V3, cortes, parâmetros de reconhecimento.

## 09/12/2026 (noite) — Motores A/B/C: teleprompter por gramática do roteiro e montagem final V3 (aguardando homologação)

Backup: `08_BACKUPS/ANTES_MISSAO_MOTORES_20261209_204437` (SHA-256 verificado).
Instalado (autorizado): `vosk 0.3.45` no `venv_reconhecimento` (só pacotes novos); modelo `03_MODELOS_IA/vosk/vosk-model-small-pt-0.3` (31 MB, Apache-2.0).
Criados:
- `01_PROGRAMA/reconhecimento/acompanhador_vosk.py` — Motor A (visual, CPU, gramática do roteiro, blocos de 100 ms).
- `01_PROGRAMA/reconhecimento/alinhador_definitivo.py` — Motor C (alinhamento do áudio completo ao roteiro).
- `01_PROGRAMA/montagem_v3.py` — montagem final por seleção positiva + validação.
- `testes/test_montagem_v3.py` (12 testes de aceitação), `testes/comparar_v3.py`, `testes/verificar_montagens_ouvido.py`, `testes/medir_recursos.ps1`; `experimentos/motores/*` (avaliação das tecnologias).
Modificados:
- `01_PROGRAMA/app.py` — Motor A por padrão (reserva automática: Whisper base); envio do roteiro ao Motor A; retomada visual por frase; registro dos destaques e latência real contra o alinhamento definitivo; "Encerrar Sessão" → Motor C → montagem V3 (reserva: V2) e consolidado V3; altura do teleprompter 92%; texto de ajuda do "Acompanhamento rápido".
- `01_PROGRAMA/servicos_voz.py` — `VoskTrackerClient`, `DefinitiveAlignJob`, caminhos do Motor A/C.
- `01_PROGRAMA/alinhamento_leitura.py` — só adições: `palavras_gramatica`; parâmetro opcional `tolerar_final` em `detectar_retomada` (padrão igual ao anterior).
- `01_PROGRAMA/montagem_v2.py` — parâmetros opcionais `tol_refinado` e `tempos_precisos` em `planejar` (padrões iguais aos anteriores; V2 idêntica).
- Testes: `simular_latencia_app.py` (motor visual por variável, latência real), `simular_continuidade_app.py` (consolidado V3), `verificar_interface.py` (altura real da área de texto).
Gerados (novos, nada sobrescrito): `*.alinhamento_definitivo.json` e `*.montagem_v3.wav/.json` das 6 gravações reais; `relato_1_consolidado_v3_20261209_212004.wav/.json`.
Não alterados: `reconhecedor_tempo_real.py`, `acompanhador_rapido.py`, `compor_montagem` (V1), `app_v3_episodios.py`, gravações originais.
Testes finais: suíte unitária OK; replay ao vivo idêntico; continuidade no app OK; conferência de ouvido V1/V2/V3 (V3 sem palavras sobrando/duplicadas); 51 originais inalterados (SHA-256). `verificar_montagens_ouvido.py` passou a ler o WAV com `soundfile` (a versão do PyAV instalada é incompatível com `faster_whisper` para arquivos).
Detalhes e números: STATUS_PROJETO.md, seção 0-F.

## 09/12/2026 — Montagem inteligente V2 e correções do teleprompter (aguardando homologação)

Criados: `01_PROGRAMA/montagem_v2.py`; `testes/test_montagem_v2.py`, `testes/comparar_montagens.py`, `testes/segunda_passagem.py`, `testes/simular_latencia_app.py`.
Modificados:
- `01_PROGRAMA/app.py` — V2 em segundo plano após cada sessão (e consolidado V2); medição de latência por tentativa; limite do acompanhamento rápido relativo à posição visual; retomada visual pelo acompanhamento rápido.
- `01_PROGRAMA/servicos_voz.py` — sinal `windows_result`; bloco de captura medido.
- `01_PROGRAMA/alinhamento_leitura.py` — só adição: `detectar_retomada`.
- `01_PROGRAMA/reconhecimento/reconhecedor_tempo_real.py` — só adição: comando `trechos` (janelas curtas); fluxo ao vivo intocado (replay idêntico).
- `01_PROGRAMA/reconhecimento/acompanhador_rapido.py` — `ACOMPANHADOR_PASSO` opcional para medição (padrão 0,45 s inalterado).
Gerados (novos, nada sobrescrito): `*.montagem_v2.wav/.json` das 5 gravações reais e `relato_1_consolidado_v2_20261207_234311.wav`.
Testes: 28/28 OK; replay idêntico; detalhes em STATUS_PROJETO.md, seção 0-E.

## 07/12/2026 (2ª etapa) — Fases B–G: destaque só nas letras, acompanhamento rápido, nova tela, continuidade persistente, medidores, modos de voz (aguardando homologação)

Arquivos criados:
- `01_PROGRAMA/continuidade.py` — progresso por relato, sessões, reinício sem apagar, montagem consolidada.
- `01_PROGRAMA/reconhecimento/acompanhador_rapido.py` — motor visual rápido (Whisper base, GPU).
- `01_PROGRAMA/testes/test_replay_ao_vivo.py`, `test_continuidade.py`, `verificar_interface.py`, `simular_continuidade_app.py`.
- `01_PROGRAMA/experimentos/benchmark_acompanhador.py`, `teste_concorrencia_gpu.py`, `medir_voz_wavs.py`.

Arquivos modificados:
- `01_PROGRAMA/app.py` — destaque sem fundo; latência por palavra; integração do acompanhamento rápido; layout (menu fixo, cabeçalho rolando, painel horizontal, teleprompter largo); continuidade e botões; medidores sincronizados; alturas fixas; seletor de modo de voz e calibração.
- `01_PROGRAMA/servicos_voz.py` — cliente `FastTrackerClient`, sinal `live_metrics`, modos de detecção e calibração de ruído no `AudioEngine` (Normal = valores originais).
- `01_PROGRAMA/alinhamento_leitura.py` — só adições: `prever_detalhado` e `acompanhar_continuidade`.
- `01_PROGRAMA/reconhecimento/reconhecedor_tempo_real.py` — só campos aditivos no evento (etapa anterior); lógica intocada.

Testes: golden + continuidade 16/16 OK; replay ao vivo idêntico; simulação de continuidade OK; verificação de interface OK em duas resoluções. Detalhes em STATUS_PROJETO.md, seção 0-D.

## 07/12/2026 — Latência visual do teleprompter e destaque #FFF59D (aguardando teste do usuário)

Backup prévio: `08_BACKUPS/ANTES_LATENCIA_TELEPROMPTER_20261207_220145` (app.py, servicos_voz.py, alinhamento_leitura.py, reconhecimento/reconhecedor_tempo_real.py + SHA256.txt).

Arquivos criados:
- `01_PROGRAMA/testes/test_regressao_montagem.py` — golden da sessão aprovada, cenário erro + 2 retomadas, prévia sem efeito colateral, silêncio não avança, parâmetros ao vivo aprovados.
- `01_PROGRAMA/testes/resultados/` — resultados das execuções antes/depois.

Arquivos modificados:
- `01_PROGRAMA/app.py` — `TP_COLORS["lida"] = "#FFF59D"`; `tp_preview_unit` (posição visual separada da confirmada); `_refresh_highlight` pinta a prévia; `_words_received` calcula a prévia; novos `_live_metrics_received` e `_record_latency` (CSV de latência, aviso de fila crescente e de CPU).
- `01_PROGRAMA/alinhamento_leitura.py` — somente ADIÇÃO de `ReadingAligner.prever_detalhado` / `prever` (somente leitura). Nenhum método existente alterado.
- `01_PROGRAMA/servicos_voz.py` — sinal `RecognizerClient.live_metrics(dict)` emitido antes de `words_received` (assinatura preservada).
- `01_PROGRAMA/reconhecimento/reconhecedor_tempo_real.py` — evento `palavras` com campos ADITIVOS (`provisorias` com tempos, `inferencia_s`, `janela_s`, `pendente_s`, `fila_itens`, `fila_s`, `t_emissao`, `dispositivo`); registro do dispositivo/queda para CPU no stderr. Parâmetros, intervalo, janela e confirmação inalterados.

Não alterado: parâmetros do reconhecimento, buffer de captura (250 ms), `transcrever_audio.py`, finalização/montagem, câmera, persistência, gravações.

Testes: regressão 8/8 OK (golden idêntico antes e depois); trabalhador na GPU com o WAV aprovado: CUDA ok, sem atraso progressivo.

## 04/12/2026 (2ª etapa) — Estúdio inteligente: medidor real, reconhecimento em tempo real, teleprompter acompanhado pela voz e regravação não destrutiva

Backup prévio: `08_BACKUPS/ANTES_ESTUDIO_INTELIGENTE_20261204_222836` (app.py, servicos_voz.py, reconhecimento/transcrever_audio.py e os 4 documentos).

Arquivos criados:
- `01_PROGRAMA/alinhamento_leitura.py` — normalização (acentos, pontuação, números por extenso), alinhamento da leitura com o roteiro (`ReadingAligner`), detecção de regravação/salto/divergência, composição não destrutiva da montagem, extração de hotwords do episódio.
- `01_PROGRAMA/reconhecimento/reconhecedor_tempo_real.py` — trabalhador persistente (Python de `venv_reconhecimento`): Large-v3-Turbo carregado uma vez (CUDA float16; CPU int8 só se CUDA falhar), áudio recebido continuamente por stdin, transcrição em fluxo com confirmação por concordância local, `word_timestamps`, VAD, hotwords do episódio; passagem final sobre o arquivo completo.
- `01_PROGRAMA/logs/estudio.log` (gerado em execução; ignorado pelo Git) — log técnico.

Arquivos modificados:
- `01_PROGRAMA/servicos_voz.py` — `AudioEngine` (substitui `AudioRecorder`): uma única captura do microfone selecionado alimenta medidor, detecção de voz/silêncio, WAV e reconhecimento; estados reais; vigia de dispositivo; `RecognizerClient` (QProcess persistente); `renderizar_montagem`.
- `01_PROGRAMA/app.py` (alterações no `RecordingPage`, estilos e rodapé): monitor do microfone ativo ao abrir a página; medidor RMS a 25 quadros/s com suavização e retenção de pico; teleprompter com texto completo, destaque amarelo por palavra reconhecida, palavra atual marcada, rolagem automática suave; setas ▲/▼ rolam o conteúdo de fato (antes trocavam o índice de parágrafos); movimentação manual respeitada por 6 s; painel “Acompanhamento do Texto” à direita (estado, progresso, “Ouvindo”, ocorrências, revisão); teleprompter ~2× mais alto e ocupando a largura; painéis “Últimas Gravações” e “Transcrição da Gravação” removidos da tela (dados preservados).

Problemas corrigidos (causa):
- Medidor parado: o microfone só era aberto durante a gravação e “Configurar Microfone” apenas guardava o nome; o status “Microfone pronto” aparecia sem captura. Agora a seleção é aplicada ao `QAudioSource` e o monitor fica ativo na página.
- Escala do medidor (pico de -60 a 0 dB) inadequada ao nível real do Fifine; agora RMS relativo ao ruído de fundo medido.
- Travamento do trabalhador no Windows: leitura bloqueante do stdin em thread impedia o carregamento de DLLs (NumPy/CUDA). Leitura passou a usar `PeekNamedPipe`.
- `QAudioSource.stateChanged` inutilizável no PySide6 6.12: verificação por timer.

Testes realizados (ver STATUS, seção 0): 29/29 verificações automáticas na última execução completa.

## 04/12/2026 — Captura real de voz, gravação WAV e transcrição pós-gravação

Backup prévio: `08_BACKUPS/ANTES_CAPTURA_VOZ_20261204_220154` (app.py, ambiente_reconhecimento.py e os 4 documentos).

Arquivos criados:
- `01_PROGRAMA/servicos_voz.py` — gravador `AudioRecorder` (QAudioSource, WAV 48 kHz mono PCM 16 bits, pausa/retomada, medidor), `TranscriptionJob` (QProcess) e organização de pastas em `04_PROJETOS`.
- `01_PROGRAMA/reconhecimento/transcrever_audio.py` — módulo independente executado **somente** pelo Python de `02_FERRAMENTAS/venv_reconhecimento`. Faster-Whisper Large-v3-Turbo, CUDA, float16, `language="pt"`, `beam_size=5`, `word_timestamps=True`, `vad_filter=True`, `condition_on_previous_text=False`, `hotwords="Itapecerica, Ubirajara"`. Offline (`local_files_only`, HF offline). Reutiliza `experimentos/f0_reconhecimento/ambiente_reconhecimento.py`.

Arquivo modificado (alterações pontuais):
- `01_PROGRAMA/app.py` — `MicrophoneDialog` funcional (seleção salva em `config_audio.json` na pasta de dados; padrão: Fifine); `RecordingPage`: botões Iniciar/Pausar–Continuar/Encerrar conectados, medidor de áudio real, cronômetro, painel “Transcrição da Gravação” (texto editável, Salvar texto no projeto, Transcrever novamente), botão ✎ nas gravações de áudio, fila de transcrição; `MainWindow.closeEvent` finaliza a gravação ao fechar; rodapé atualizado; estilos `MeterGreen/Yellow/Red`. “Últimas Gravações” exibe as 8 mais recentes (histórico completo preservado no projeto).

Armazenamento:
- Áudio: `04_PROJETOS/<titulo>_<id8>/gravacoes/audio_AAAAMMDD_HHMMSS.wav` (sem projeto: `04_PROJETOS/_sem_projeto/gravacoes`).
- Transcrição automática: `<mesmo nome>.transcricao.json` (texto, segmentos e palavras com tempos).
- Texto salvo pelo usuário: `<mesmo nome>.transcricao.txt` e campo `transcript` da gravação em `projetos.json`.

Testes realizados (04/12/2026):
- `py_compile` dos três arquivos nos respectivos ambientes: OK.
- Transcrição isolada de voz real (185 s): 8,6 s na GPU RTX 2050 (carga do modelo 5 s); “Itapecerica” e “Ubirajara” reconhecidos.
- Captura real do Fifine: 0,000 s gravado durante pausa; WAV final 48000 Hz, 1 canal, 16 bits, duração correta.
- Integração da interface (dados isolados em pasta temporária, offscreen): navegação nas 7 páginas, gravar/pausar/continuar/encerrar, WAV salvo, transcrição automática em processo separado com interface responsiva, histórico no projeto, salvar texto (.txt + projeto), reabrir pelo ✎, mini-player reproduzindo o WAV, teleprompter preservado, fechar a janela durante gravação finaliza o WAV: todos OK.
- Separação de ambientes: executar o módulo com o Python do aplicativo é recusado com mensagem clara.

Problemas encontrados:
- `QAudioSource.stateChanged` não funciona no PySide6 6.12 (QAudio::State não convertido); substituído por verificação periódica do estado do microfone.

Limitações desta etapa:
- Transcrição ocorre após encerrar a gravação (não é em tempo real).
- Câmera ainda não integrada à gravação.
- Ainda não houve teste visual manual pelo usuário na interface real.

## 26/11/2026 — GitHub e organização do projeto

- Repositório público criado e configurado como remoto `origin`.
- Branch principal local padronizada como `main`.
- Primeiro commit local criado: `2335802` — `Initial commit - estrutura base da Fabrica de Videos`.
- Primeiro envio para o GitHub concluído.
- `README.md` criado, adicionado à raiz do projeto e enviado ao GitHub.
- Última conferência relatada: `git status` indicou `main` sincronizada com `origin/main` e árvore de trabalho limpa.
- Definido o GitHub como repositório central de código e documentação técnica autorizada.
- Revogada a decisão antiga de não utilizar GitHub.
- Documento privado de continuidade GPT mantido fora do repositório público.
- Definido que somente arquivos selecionados e revisados serão publicados.

## 26/11/2026 — Auditoria do código existente

- Examinado o conteúdo de `01_PROGRAMA/app.py`.
- Identificadas as classes `Card`, `RecordingPage`, `PlaceholderPage` e `MainWindow`.
- Identificados cabeçalho com imagem, menu lateral com oito opções, área central de páginas e rodapé.
- Confirmado que o menu Gravação utiliza uma estrutura visual própria.
- Confirmado que as outras opções do menu utilizam páginas provisórias (`PlaceholderPage`) no código examinado.
- Identificada a seleção inicial da página Gravação (`self.change_page(2)`).
- Examinado `01_PROGRAMA/teste_pyside6.py`, que contém um teste visual simples de abertura de janela.
- Leitura de `app.py` com `Get-Content -Encoding utf8` exibiu corretamente os caracteres acentuados.
- Não foi registrado teste funcional completo nem integração real de câmera, microfone, gravação ou IA.

## 25/11/2026 — Registros históricos da preparação

- Definida a pasta principal local: `D:\FABRICA_ARQUIVO_RESTRITO`.
- Definidos o nome do projeto, a identidade visual Cinematic e o Dashboard como tela inicial desejada.
- Definida a arquitetura de referência: Python + PySide6, FFmpeg, SQLite e Faster-Whisper.
- Preparada a estrutura inicial de documentação.
- Decisões históricas desta data devem ser interpretadas à luz das atualizações posteriores. Em particular, a decisão antiga de não utilizar GitHub foi revogada em 26/11/2026.

## DECISÕES VISUAIS E DE PRESERVAÇÃO

- Home/Dashboard é a tela inicial desejada.
- Identidade visual: Cinematic.
- Preservar mockups e referências originais fornecidos pelo usuário.
- Não substituir referências aprovadas por interfaces genéricas sem autorização.
- Não declarar uma tela ou funcionalidade como pronta sem implementação e validação.

## PRÓXIMAS ALTERAÇÕES

Registrar novas alterações com data, arquivos envolvidos, descrição e resultado dos testes.
Não registrar tarefas apenas planejadas como concluídas.
