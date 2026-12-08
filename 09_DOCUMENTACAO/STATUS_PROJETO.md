# FABRICA DE VIDEOS — ARQUIVO RESTRITO
# STATUS OFICIAL DO PROJETO

Atualizado em: 07/12/2026 (seções 0-D e 0-C); demais seções de 26/11/2026.

## 0-D. ATUALIZAÇÃO 07/12/2026 (2ª etapa) — FASES B–G (AGUARDANDO HOMOLOGAÇÃO DO USUÁRIO)

O teste real da etapa 0-C NÃO homologou a etapa (latência percebida igual, destaque como caixa, botão voltando a "Iniciar", medidores diferentes, caixas mexendo). Esta etapa corrige esses pontos. **Nada abaixo está homologado**: tudo depende do teste real ao microfone.

Backups: `08_BACKUPS/ANTES_FASES_B_G_20261207_225225` e `08_BACKUPS/ANTES_FASE_F_20261207_233400` (com SHA-256).

Implementado:
- **B — Teleprompter**: destaque só na cor das letras (`#FFF59D`), sem fundo/caixa (fundo transparente em todos os estados). Medição de latência POR PALAVRA (`logs/latencia_palavras_*.csv`; mediana, p90, p95 e máximo gravados no log ao encerrar). Novo **acompanhamento rápido** (`reconhecimento/acompanhador_rapido.py`): Whisper `base` na GPU (float16, beam 1, janela 3 s, passo 0,45 s), só visual, avança no máximo 12 palavras à frente da posição confirmada, só em continuidade e só com voz detectada. Caixa "Acompanhamento rápido" no teleprompter liga/desliga (ligado por padrão). Não entra na sessão, no alinhador, na continuidade nem na montagem.
  - Benchmark: `base` na CPU 0,54–1,83 s (CPU já 51% ocupada) → reprovado; na GPU 0,087 s → escolhido pelo usuário.
  - Concorrência na GPU: inferência do reconhecedor principal subiu de ~0,71 s para ~1,05–1,24 s; tomadas e unidades da montagem idênticas; cortes iguais ou a até 40 ms (sem o motor os cortes já variam 0,84 s entre execuções em tempo real).
- **C — Tela**: menu lateral fixo desde o topo; cabeçalho rola junto com a página; uma única rolagem geral; "Acompanhamento do Texto" horizontal acima do teleprompter (todos os componentes preservados); teleprompter em largura total; roda do mouse independente no teleprompter e nas ocorrências.
- **D — Continuidade persistente** (`01_PROGRAMA/continuidade.py`, arquivo `04_PROJETOS/<projeto>/continuidade.json`, gravação atômica + `.bak`): botões Iniciar / Pausar / Continuar Gravação; após encerrar sessão incompleta ou reabrir o programa o botão mostra "Continuar Gravação" e o teleprompter mostra o já lido em amarelo e posiciona na próxima palavra; "↺ Reiniciar do Zero" com confirmação (marca sessões como descartadas, não apaga arquivos); aviso de roteiro alterado; várias sessões; **montagem consolidada** `relato_N_consolidado_<data>.wav` (a sessão mais recente vale nas unidades repetidas; recortes em limites de palavra; nenhum WAV original alterado). Posição salva a cada 10 s, na pausa, ao continuar, ao trocar de relato e ao encerrar — sempre a posição CONFIRMADA (nunca a prévia).
- **E — Medidores**: as duas colunas mostram o mesmo sinal mono (mesmo nível e mesmo marcador de pico); rótulos com altura fixa (nenhuma caixa muda de tamanho).
- **F — Voz suave / Sussurro**: seletor Normal / Voz suave / Sussurro e botão "Calibrar" no painel Áudio. Alteram SOMENTE a detecção "voz/silêncio" e a escala do medidor (Normal = valores originais 14 dB / -66 dBFS). Não alteram o áudio gravado nem o enviado ao reconhecimento. Ganho no reconhecimento: NÃO implementado (mudaria a fonte da montagem).
- **G — Audiovisual**: somente o esquema `midias {audio, video, offset_video_s}` em cada sessão do `continuidade.json`. A câmera não está integrada; continuidade audiovisual NÃO está pronta.

Testes realizados (07/12/2026):
- `testes/test_regressao_montagem.py` + `testes/test_continuidade.py`: 16/16 OK após as fases D e F (golden da sessão aprovada idêntico).
- `testes/test_replay_ao_vivo.py`: replay determinístico do reconhecedor ao vivo idêntico à referência (62 palavras, cuda).
- `testes/simular_continuidade_app.py` (pasta temporária; gravação aprovada só lida): sessão 1 encerrada no meio → botão "Continuar Gravação", próxima palavra 31; app fechado e reaberto → mesmo botão e posição, 30 palavras em amarelo; sessão 2 → montagem consolidada com as mesmas unidades da montagem aprovada.
- `testes/verificar_interface.py` em 1920×1020 (escala 1,148) e 1366×728: nenhuma palavra com fundo; nenhuma caixa mudou de geometria em 200 quadros; medidores sempre iguais; outras páginas sem rolagem.
- `experimentos/medir_voz_wavs.py` (somente leitura): ruído de fundo ≈ -97 dBFS, fala normal p90 ≈ -36 dBFS. Não há gravação de sussurro para medir.
- Compilação OK nos dois ambientes (`.venv` e `venv_reconhecimento`).

Problemas conhecidos / pendências:
- Botão "Encerrar Sessão" continua pulando a passagem final (ver 0-C) — mantido por decisão do usuário.
- Já existiam antes desta etapa (não tocados): sobreposição do rótulo "Final" no painel "Estrutura da Gravação" e texto "Configurar Microfo" cortado.
- Se o computador desligar à força durante a gravação, o cabeçalho do WAV fica incompleto (reparo não implementado).
- Modos Voz suave/Sussurro sem calibração com amostras reais de sussurro.

## 0-C. ATUALIZAÇÃO 07/12/2026 — LATÊNCIA VISUAL DO TELEPROMPTER (AGUARDANDO TESTE DO USUÁRIO)

Versão aprovada de referência: commit `edfc49a` / backup `08_BACKUPS/VERSAO_APROVADA_VOZ_20261207_214728`.
Backup antes desta etapa: `08_BACKUPS/ANTES_LATENCIA_TELEPROMPTER_20261207_220145` (com SHA-256).

Implementado (NÃO homologado — depende do teste real do usuário ao microfone):
- Destaque das palavras lidas em amarelo-claro `#FFF59D` (antes `#FFD84A`). Fontes, layout e demais cores inalterados.
- Prévia visual: o destaque avança com as hipóteses provisórias do reconhecedor e com as 2 palavras retidas pelo alinhador (`ReadingAligner.prever`), apenas em continuidade, no máximo 8 palavras à frente, probabilidade ≥ 0,5, parando na primeira divergência. Não altera o alinhador, a confirmação nem a montagem. Sem provisórias (silêncio/pausa) o destaque volta à posição confirmada.
- Instrumentação: `01_PROGRAMA/logs/latencia_AAAAMMDD_HHMMSS.csv` por sessão (inferência, janela, fila de áudio, atraso IPC, atraso de confirmação, atraso visual MEDIDO e atraso do buffer Qt ESTIMADO em colunas separadas); aviso na interface se a fila crescer em 5 eventos seguidos (>2 s) ou se o reconhecimento cair para CPU.

Decisão do usuário: o reconhecimento ao vivo ficou INTOCADO (beam 5, intervalo 0,8 s, janela 12 s, VAD, hotwords). Motivo: descobriu-se que a montagem aprovada foi gerada com as palavras do reconhecimento ao vivo (ver "Problema conhecido").

Testes realizados:
- Regressão `01_PROGRAMA/testes/test_regressao_montagem.py`: 8/8 OK. O golden da sessão aprovada `audio_20261207_213424` foi executado ANTES e DEPOIS das alterações: alinhamento, tomadas, segmentos e revisão idênticos aos salvos (`testes/resultados/golden_antes_*.json` e `golden_depois_*.json`).
- Trabalhador na GPU com o WAV aprovado em ritmo real: CUDA float16 confirmado; inferência 0,6–1,17 s por decodificação (beam 5); fila estável 0,5–1,2 s durante 41 s, sem crescimento progressivo.

Estimativa (a confirmar pelo CSV no teste real): a prévia antecipa o destaque em cerca de uma decodificação (~0,9 s) mais as 2 palavras retidas. Com beam 5 ao vivo, a meta de < 500 ms NÃO é atingível: só a inferência leva 0,6–1,2 s.

Problema conhecido (não corrigido, por decisão do usuário): o botão "Encerrar Sessão" (`app.py`, `finish.clicked.connect(self.finish_recording)`) recebe `checked=False` como `transcribe`, então a passagem final sobre o arquivo completo nunca é executada e a montagem usa as palavras ao vivo (`fonte_palavras = "reconhecimento em tempo real"`).

## 0-B. ATUALIZAÇÃO 04/12/2026 (2ª etapa) — ESTÚDIO INTELIGENTE

Prevalece sobre a seção 0 abaixo.

Implementado e testado automaticamente (falta teste manual do usuário falando ao microfone):
- Captura contínua do microfone selecionado (Fifine) ao abrir a página Gravação; medidor RMS real; estados: desconectado, selecionado, aguardando sinal, detectando voz, capturando, erro (com causa provável).
- Gravação WAV 48 kHz mono 16 bits com Pausar/Continuar/Encerrar; encerramento fecha o WAV imediatamente.
- Reconhecimento em tempo real em processo separado (modelo mantido carregado); latência medida por palavra: mediana ~2,0 s, p90 ~2,7 s.
- Teleprompter acompanhado pela voz: palavras reconhecidas em amarelo, rolagem automática suave, posição preservada nas pausas, setas ▲/▼ funcionais.
- Regravação inteligente não destrutiva: retomadas detectadas por sequência de palavras; `audio_*.sessao.json` guarda tomadas e limites; `audio_*.montagem.wav` usa a tomada válida mais recente com crossfade de 20 ms; original nunca é alterado; tomadas de baixa confiança não substituem e são sinalizadas para revisão.

Arquivos por gravação em `04_PROJETOS/<projeto>/gravacoes/`: `audio_*.wav` (original), `.montagem.wav`, `.sessao.json`, `.transcricao.json`, `.transcricao.txt`.

Testes (voz real do usuário injetada no caminho de captura em ritmo de tempo real, pois o teste automático não pode falar ao microfone): 29/29 verificações — Fifine aplicado e entregando PCM real; troca efetiva de dispositivo; medidor proporcional; setas; pausa/retomada; WAV válido; reconhecimento com Itapecerica/Ubirajara; destaque 154/154; rolagem suave; 2 regravações reais detectadas e aplicadas na montagem (127 s de 185 s); interface sem congelar (maior bloqueio 295 ms); processos encerrados ao fechar.

Observação: em 04/12/2026 às 23h o Fifine entregava sinal quase nulo (~-97 dBFS em silêncio, pico -63 dBFS), indício de ganho baixo ou mudo no próprio microfone.

## 0. ATUALIZAÇÃO 04/12/2026 — VOZ, GRAVAÇÃO E TRANSCRIÇÃO

Esta seção prevalece sobre as informações anteriores sobre microfone, gravação e IA.

Implementado e testado automaticamente (ainda sem validação visual manual do usuário):
- Captura real do microfone na página Gravação (`QAudioSource`), padrão: Microfone (fifine Microphone).
- Seleção funcional do microfone em “Configurar Microfone”, salva em `config_audio.json` na pasta de dados local do app.
- Botões Iniciar Gravação, Pausar/Continuar e Encerrar Sessão conectados; medidor de áudio e cronômetro reais.
- WAV 48 kHz, mono, PCM 16 bits salvo em `04_PROJETOS/<titulo>_<id8>/gravacoes/` (local, ignorado pelo Git); histórico registrado em `recordings` do projeto.
- Transcrição automática após encerrar, em processo separado (`QProcess`) com o Python de `02_FERRAMENTAS/venv_reconhecimento`: módulo `01_PROGRAMA/reconhecimento/transcrever_audio.py`, Large-v3-Turbo, CUDA, float16, português, hotwords “Itapecerica, Ubirajara”, offline.
- Painel “Transcrição da Gravação”: texto editável, “Salvar texto no projeto” (.txt + `projetos.json`), “Transcrever novamente”, botão ✎ por gravação.
- Fechar a janela durante a gravação finaliza o WAV com segurança.

Arquivos: `01_PROGRAMA/servicos_voz.py` (novo), `01_PROGRAMA/reconhecimento/transcrever_audio.py` (novo), `01_PROGRAMA/app.py` (modificado).

Resultados de referência (F0, voz real): Large-v3-Turbo WER 23,4% sem contexto, 20,6% com hotwords, 7 de 8 verificações. Desempenho medido: 185 s de áudio transcritos em 8,6 s (RTX 2050).

Não implementado: transcrição em tempo real, gravação de vídeo da câmera, acompanhamento do teleprompter pela voz.

## 1. ESTADO ATUAL

Fase: fundação técnica, documentação e estrutura inicial da interface.

- Aplicação desktop para Windows.
- Nome: Fábrica de Vídeos — Arquivo Restrito.
- Pasta principal local: `D:\FABRICA_ARQUIVO_RESTRITO`.
- Linguagem utilizada no código existente: Python.
- Interface utilizada no código existente: PySide6.
- Identidade visual definida: Cinematic.
- Tela inicial planejada: Dashboard.
- Repositório oficial: GitHub público.
- Branch principal: `main`.
- Repositório: https://github.com/contatoarquivorestrito/fabrica-de-videos-arquivo-restrito
- VS Code é utilizado para editar e executar os arquivos locais.
- O ambiente virtual Python permanece no computador e não é publicado.
- Claude Code está previsto como ferramenta auxiliar, mas ainda não foi confirmado como instalado ou configurado.

O GitHub contém somente os arquivos selecionados para publicação. Ele não é uma cópia integral das pastas, ferramentas, modelos, mídias e backups locais.

## 2. ESTADO DO CONTROLE DE VERSÃO

- Git inicializado localmente.
- Repositório remoto `origin` configurado.
- Branch local principal: `main`.
- Primeiro commit criado: `2335802` — `Initial commit - estrutura base da Fabrica de Videos`.
- Primeiro envio ao GitHub realizado com sucesso.
- `README.md` adicionado e enviado posteriormente.
- Última conferência relatada: `git status` indicou branch `main` atualizada com `origin/main` e árvore de trabalho limpa.
- Repositório público: qualquer pessoa pode visualizar e baixar os arquivos publicados.

Arquivos rastreados na última conferência:

- `.gitignore`
- `01_PROGRAMA/app.py`
- `01_PROGRAMA/assets/header_arquivo_restrito.png`
- `01_PROGRAMA/teste_pyside6.py`
- `09_DOCUMENTACAO/CHANGELOG.md`
- `09_DOCUMENTACAO/LEIA_ANTES_DE_CONTINUAR.md`
- `09_DOCUMENTACAO/ROADMAP.md`
- `09_DOCUMENTACAO/STATUS_PROJETO.md`
- `CLAUDE.md`
- `README.md`

A lista deve ser conferida com `git ls-files` se houver dúvida sobre o estado atual.

## 3. CÓDIGO EXISTENTE E AUDITADO

### 3.1 Arquivo principal

Arquivo: `01_PROGRAMA/app.py`

O código examinado contém:

- Classe `Card` para organizar cartões da interface.
- Classe `RecordingPage` com estrutura visual do Estúdio de Gravação.
- Classe `PlaceholderPage` para páginas ainda sem implementação específica.
- Classe `MainWindow` para a janela principal.
- Cabeçalho que carrega `01_PROGRAMA/assets/header_arquivo_restrito.png`.
- Menu lateral com oito opções.
- Área central baseada em `QStackedWidget`.
- Rodapé de status.
- Folha de estilos com identidade visual escura e detalhes em vermelho.

### 3.2 Menu identificado no código

1. Home.
2. Biblioteca de Histórias.
3. Gravação.
4. Edição Automática.
5. Cortes (Reels/Shorts).
6. Microdocumentários.
7. Projetos.
8. Configurações.

No código examinado, somente a opção Gravação cria uma `RecordingPage`. As demais opções criam `PlaceholderPage`, ou seja, páginas provisórias.

O código chama `self.change_page(2)` ao iniciar a janela. Portanto, a tela selecionada inicialmente é Gravação, não Home/Dashboard. Isso deverá ser ajustado quando o Dashboard for implementado e aprovado.

### 3.3 Estúdio de Gravação

O código contém elementos visuais para:

- Pré-visualização de câmera com mensagem de espera.
- Indicador visual de áudio.
- Área de histórias da sessão.
- Botões de etapas: Início, Relato 1, Relato 2, Adicionar Relato e Final.
- Área de leitura assistida.
- Área de monitoramento da narração por IA.
- Botões Iniciar Gravação, Pausar e Encerrar Sessão.

Esses elementos comprovam a existência de uma estrutura visual no código, mas não comprovam integração funcional com câmera, microfone, gravação, teleprompter ou inteligência artificial. As ações dos botões e as integrações reais ainda precisam ser implementadas e testadas.

### 3.4 Arquivo de teste

Arquivo: `01_PROGRAMA/teste_pyside6.py`

O arquivo contém um teste visual simples que cria uma janela PySide6 com título e textos. Não é uma suíte automatizada abrangente e não valida as funcionalidades da aplicação principal.

## 4. TESTES E VALIDAÇÕES

- O conteúdo de `app.py` foi consultado usando leitura UTF-8.
- A leitura com `Get-Content -Encoding utf8` exibiu corretamente caracteres acentuados. A exibição incorreta anterior ocorreu na leitura padrão do PowerShell; não há evidência suficiente para afirmar que o arquivo precise de conversão.
- Não há, neste registro, comprovação de teste funcional completo da aplicação.
- Não há comprovação de integração real com câmera, microfone, FFmpeg, SQLite ou Faster-Whisper.
- Não declarar funcionalidades como concluídas sem executar e registrar testes reais.

## 5. DECISÕES APROVADAS E ATUAIS

- Aplicação desktop para Windows.
- Nome: Fábrica de Vídeos — Arquivo Restrito.
- Identidade visual: Cinematic.
- Dashboard como tela inicial desejada.
- Python + PySide6 como base da aplicação.
- Processamento local como prioridade.
- FFmpeg previsto para processamento audiovisual.
- SQLite previsto para armazenamento local.
- Faster-Whisper previsto para transcrição.
- GitHub público como repositório central do código e documentação técnica autorizada.
- VS Code como ambiente local de edição e execução.
- ChatGPT para planejamento, análise, revisão e preparação de código.
- Claude Code como ferramenta auxiliar futura, quando instalado/configurado e quando seu uso for conveniente.
- Backups completos, modelos de IA, mídias, arquivos privados e ambiente virtual permanecem locais.
- Documento Mestre/Documento de Continuidade GPT fica fora do repositório público e é fornecido pelo usuário ao iniciar uma nova conversa, quando necessário.

A antiga decisão “Sem GitHub” está REVOGADA e não deve ser seguida.

## 6. ORGANIZAÇÃO DOS ARQUIVOS

### Publicados no GitHub
Somente arquivos selecionados, revisados e autorizados, como código-fonte, documentação técnica e recursos leves necessários à aplicação.

### Mantidos localmente
- Ambiente virtual `.venv`.
- Ferramentas e instalações locais.
- Modelos de inteligência artificial.
- Vídeos, áudios e mídias de produção.
- Projetos, exportações e arquivos temporários.
- Backups ZIP.
- Documento privado de continuidade GPT.
- Credenciais, tokens, senhas e arquivos `.env`.

O `.gitignore` contém regras para excluir ambientes virtuais, segredos, modelos pesados, arquivos compactados e pastas locais específicas. Mesmo com essas regras, revisar sempre `git status` e `git diff --cached --name-only` antes de publicar.

## 7. PRÓXIMAS ETAPAS PRIORITÁRIAS

Próxima tarefa imediata (04/12/2026): o usuário testar manualmente na interface real a gravação (iniciar, pausar, continuar, encerrar), conferir o WAV em `04_PROJETOS` e a transcrição; depois decidir entre integrar a câmera à gravação ou iniciar o acompanhamento do teleprompter pela voz.

Lista anterior (26/11/2026):

1. Atualizar e publicar esta documentação corrigida.
2. Executar `app.py` no ambiente local e registrar o resultado.
3. Executar `teste_pyside6.py` e registrar o resultado.
4. Verificar visualmente o cabeçalho, menu, navegação e Estúdio de Gravação.
5. Confirmar dependências instaladas e versões do Python/PySide6.
6. Verificar ambiente Windows, hardware, GPU, drivers e espaço em disco, se ainda necessário.
7. Definir e implementar o Dashboard Cinematic, respeitando as referências visuais aprovadas.
8. Desenvolver os módulos gradualmente, com aprovação do usuário e testes por etapa.

## 8. REGRA DE CONFIABILIDADE

Distinguir sempre:
- Planejado.
- Código existente.
- Interface visual provisória.
- Implementado.
- Testado.
- Aprovado pelo usuário.

Não transformar uma tarefa planejada em funcionalidade concluída apenas porque existe um botão, rótulo ou tela provisória.
