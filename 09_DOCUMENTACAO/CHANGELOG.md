# CHANGELOG — FABRICA DE VIDEOS

Este arquivo registra alterações efetivamente realizadas ou decisões formalmente atualizadas. Não registrar tarefas apenas planejadas como concluídas.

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
