# FABRICA DE VIDEOS — ARQUIVO RESTRITO
# STATUS OFICIAL DO PROJETO

Atualizado em: 09/12/2026 (seções 0-F e 0-E); 07/12/2026 (0-D, 0-C); demais seções de 26/11/2026.

## 0-H. TELEPROMPTER REDIMENSIONÁVEL PELA ALÇA (09/12/2026, noite) — AGUARDANDO TESTE DO USUÁRIO

- Alça (três traços diagonais) no canto inferior direito do teleprompter: arrastar muda altura, largura ou as duas, em tempo real; duplo clique volta ao padrão. Só o painel muda de tamanho (não a janela); ele continua no mesmo lugar.
- Tamanho memorizado em `config_audio.json` (pasta de dados do programa, `%LOCALAPPDATA%`), como fração do espaço disponível.
- Limites: altura mínima `px(230)` (texto ≥ 2 linhas, cabeçalho e setas visíveis), máxima = espaço visível (botões nunca saem da tela); largura de `px(640)` até a coluna inteira.
- Resultados (`test_teleprompter_redimensionavel.py`, 1366×768 escala 1,0 e 1,148; 1920×1020 escala 1,148): 0 falhas. Vertical, horizontal e diagonal medidos ao pixel; borda esquerda fixa; palavra atual sempre visível; cores do destaque, posição da leitura e fonte idênticas; roda do mouse e setas rolam; rolagem automática leva a palavra a 1/3; janela redimensionada mantém a proporção; mesmo tamanho após fechar e reabrir; duplo clique = padrão. Reduzindo a altura, o painel "Acompanhamento do Texto" visível com a página rolada até o fim passa de ~106 para ~256 px (1366×768).
- Durante a gravação (simulação no app real, Vosk + Large-v3-Turbo, gravação 09/12 20:33, 32 arrastes a cada 1,5 s): 0 sessões reiniciadas, 0 motores parados, 0 alterações na leitura pelo arraste, palavra atual visível em 31/31 verificações, 69 palavras lidas (igual à referência sem arraste), montagem V3 idêntica à referência. Latência: mediana 0,335 s (referência 0,32 s), P90 0,65 (0,63); máx. 2,7 s (variação já vista antes na hesitação "E… Mas…").
- Tamanho padrão igual ao anterior (área do texto 452 px em 1366×768 escala 1,148; 631 px em 1920×1020).

## 0-G. AJUSTE 09/12/2026 (noite) — TELEPROMPTER MAIS BAIXO; ATRASO DO DESTAQUE ACEITO PROVISORIAMENTE

- Teste prático do usuário: o pequeno atraso do destaque amarelo ainda existe, mas foi **aceito provisoriamente pelo usuário**. Funcionamento atual preservado (Vosk, Faster-Whisper, Motor A, montagem V3, cortes e parâmetros de reconhecimento sem alteração).
- Teleprompter: `TELEPROMPTER_FATOR_ALTURA` 0,92 → 0,83 e altura mínima `px(350)` → `px(300)` em `app.py`. Área do texto medida: 709 → 631 px (1920×1020, escala 1,148), 506 → 448 px (1366×768), 510 → 452 px (1366×768, escala 1,148) — cerca de 11% menor. Largura, fonte, cores, botões, rolagem automática e manual inalterados; destaque só nas letras, caixas estáveis, medidores iguais, outras páginas sem rolagem.
- Com a página rolada até o teleprompter (1366×768), aparecem cerca de 106 px do painel "Acompanhamento do Texto" (antes ~48 px).
- Backup: `08_BACKUPS/ANTES_AJUSTE_TELEPROMPTER_20261209_213814` (SHA-256).

## 0-F. ATUALIZAÇÃO 09/12/2026 (noite) — MOTORES A/B/C: TELEPROMPTER POR GRAMÁTICA E MONTAGEM FINAL V3 (AGUARDANDO HOMOLOGAÇÃO)

A gravação real `audio_20261209_203314` REPROVOU a V2: a montagem dizia "…disponível. O | O imóvel era antigo…" (o "O" da tentativa abandonada + o "O" da tentativa nova) e o destaque continuava lento. Backup antes de qualquer alteração: `08_BACKUPS/ANTES_MISSAO_MOTORES_20261209_204437` (21 arquivos, SHA-256 verificado; inclui `pip_freeze_venv_reconhecimento_antes.txt`).

Causas comprovadas:
- O reconhecimento ao vivo (Whisper) **não transcreve sílabas soltas e hesitações** e estica o início das palavras sobre a pausa anterior ("O" 21,57–22,85 s; o som real do "O" está em 22,77 s). A V2 dependia desses tempos para decidir onde cada tentativa começa → enxertou o "O" antigo.
- O acompanhador visual Whisper base decodifica uma janela de 3 s a cada 0,45 s na GPU: pinta as palavras em pares e disputa a placa com o reconhecedor principal (inferência do principal 0,72 → 0,95 s com ele ligado).
- Retomada visual: a regra exigia que o trecho relido terminasse 2 palavras atrás do destaque (proteção necessária para as janelas repetidas do Whisper) → "O imóvel era antigo" relido logo antes do destaque não voltava.

Tecnologias avaliadas (mesmas gravações reais; nenhuma API externa; nada enviado para fora):
- Whisper base (atual): mediana real 0,86 s, P90 1,82 s.
- Vosk/Kaldi pt pequeno (31 MB, Apache-2.0, alphacephei.com) **sem gramática**: mediana 0,56 s, mas só ~70% das palavras → descartado.
- Vosk com palavras parciais com tempo (`SetPartialWords`): tempos chegam ~1,5 s atrasados → descartado.
- **Vosk com gramática do roteiro** (sequências de até 4 palavras do texto, com acentos): mediana 0,33–0,35 s, P90 0,55–0,58 s, ~95% das palavras, <1 ms de CPU por bloco de 100 ms, sem GPU → **escolhido para o Motor A**. O mesmo, offline sobre o áudio completo, dá início/fim de cada palavra com ~30 ms de precisão e não cria palavras para fragmentos/comentários → **escolhido para o Motor C**.
- wav2vec2/torch para alinhamento forçado: não instalado (vários GB, sem necessidade após o resultado acima).

Arquitetura por responsabilidade:
- **Motor A — acompanhamento visual** (`reconhecimento/acompanhador_vosk.py`, CPU): fluxo restrito ao roteiro do relato (o app envia o roteiro ao iniciar e ao trocar de relato). Texto parcial a cada 100 ms; fala fora do roteiro não vira palavra (não avança). Retomada visual: a frase em curso que relê um trecho destacado antes dela volta o destaque (qualquer distância); a retomada precisa terminar na palavra mais recente (evita falsa retomada quando o narrador omite uma palavra); depois da retomada, palavras da tentativa anterior ainda na janela são ignoradas. Reserva automática: se o Vosk falhar, volta o Whisper base. **Nunca decide cortes.**
- **Motor B — reconhecimento e tentativas ao vivo**: reconhecedor principal Large-v3-Turbo **inalterado** + alinhador de leitura aprovado (tentativas, regravações, saltos, continuidade).
- **Motor C — análise definitiva ao clicar "Encerrar Sessão"** (`reconhecimento/alinhador_definitivo.py`, processo separado): alinha o áudio ORIGINAL COMPLETO ao roteiro por gramática → `<audio>.alinhamento_definitivo.json`. Em seguida `montagem_v3.py`: as palavras definitivas (+ palavras do roteiro ouvidas ao vivo onde o alinhamento ficou sem palavra, ex.: "aloguei") passam pelo mesmo alinhador aprovado; o planejador acústico da V2 escolhe a última tentativa válida com tolerância de 0,10 s (medido: início da palavra × início do som, mediana 0,00 s, p90 0,06 s); **seleção positiva**: som entre duas palavras consecutivas do roteiro que não é palavra do roteiro é retirado; se faltar palavra entre elas, o som é mantido e sinalizado; respiração fraca preservada; validação final (corte com som, palavra duplicada). Gera `<audio>.montagem_v3.wav/.json` e `relato_N_consolidado_v3_<data>.wav` (nunca sobrescreve). Se o Motor C falhar, a V2 é gerada como reserva. A V1 continua sendo gerada como antes.
- Latência REAL: o app registra o instante de cada destaque; depois do Motor C grava `logs/latencia_definitiva_<sessão>.csv` (destaque − fim preciso da palavra) e o resumo no log.

Teleprompter: altura do painel reduzida para 92% do espaço visível (mínimo 380 → 350 px). Altura REAL da área de texto medida: 1920×1020 834 → 761 px (−8,75%); 1600×900 714 → 651 px (−8,8%); 1366×768 582 → 529 px (−9,1%). Largura, fonte, cores, rolagem e controles inalterados.

Resultados (09/12/2026):
- Montagem nas 6 gravações reais, mesmo juiz para V1/V2/V3 (alinhamento definitivo + ilhas de som): V3 com **0 cortes com som, 0 palavras de tentativa antiga, 0 palavras duplicadas e 0 sons sem palavra do roteiro em todas**. Gravação reprovada: V1 e V2 tinham "O" duplicado (V1 também 2 cortes com som e 1 som sem palavra); V3: "…disponível. | O imóvel era antigo, mas…" inteiro da última tentativa. Sinalizados para revisão (fala colada, sem pausa para cortar): "em" no lugar de "e" (2 gravações), "e" acrescentado, "onde" omitido.
- 12 testes de aceitação V3 (casos 1–8 do pedido + hesitação interna retirada + respiração mantida + palavra não reconhecida mantida + nunca sobrescrever): OK. Suíte completa (golden V1, continuidade, V2, V3): OK.
- Latência de ponta a ponta no app real (gravação reprovada, tempo real, contra o fim preciso da palavra): antes média 1,00 / mediana 0,86 / P90 1,82 / P95 2,49 / máx. 3,38 s → **depois média 0,35 / mediana 0,32 / P90 0,58 / P95 0,73 / máx. 2,81 s** (o máximo é uma hesitação "E... Mas..."). Segunda gravação (09/12 18:20, 76 s, 6 retomadas): Whisper média 0,80 / mediana 0,73 / P90 1,38 / P95 1,53 / máx. 3,54 s → **Vosk média 0,37 / mediana 0,35 / P90 0,62 / P95 0,82 / máx. 1,55 s**.
- Retomadas (replay das mensagens do Motor A): 07/12 23:41 → 7 de 7 detectadas, 1,0–1,3 s após o início da retomada, sem falsas; 09/12 20:33 → 2 de 2; 09/12 18:20 → 6 de 7 (a não detectada relia só 2 palavras: fica com o principal).
- Recursos (12 núcleos, RTX 2050 4 GB): Motor A 0,3% da CPU total (máx. 3,8%), ~65 MB RAM, sem GPU; Motor C 2–4 s por sessão, ~4% CPU, até 152 MB; reconhecedor principal 377 MB RAM; GPU média 39%, VRAM média 1,3 GB (pico 2,3 GB de 4 GB).
- Gravações originais e montagens anteriores: 51 arquivos conferidos por SHA-256 depois de gerar as V3 e de novo ao final de todos os testes (inalterados).
- Conferência independente "de ouvido" (`testes/verificar_montagens_ouvido.py`: Large-v3-Turbo transcreve cada montagem e compara com o roteiro): V3 com **0 palavras sobrando ou duplicadas nas 6 gravações**; únicos desvios são da própria fala ("onde" omitido em 07/12 23:41; "aluguei" mal pronunciado em 09/12 20:33). Na gravação reprovada, a V1 tinha "O imóvel" sobrando (duplicação). Resultado: `testes/resultados/verificacao_ouvido_v1_v2_v3.json`.
- Replay determinístico do reconhecedor principal (`test_replay_ao_vivo.py`): **idêntico** à referência (62 palavras, GPU). Continuidade no app (`simular_continuidade_app.py`): Iniciar → Continuar após encerrar incompleto e após reabrir, posição salva, consolidado V3 gerado com as 2 sessões sem sobreposição.

Instalado (autorizado pelo usuário; fontes oficiais; disco D): pacote `vosk 0.3.45` (PyPI, Apache-2.0) no `venv_reconhecimento` — só acrescentou `vosk`, `srt`, `websockets`, `requests`, `urllib3`, `certifi`, `charset-normalizer` (nenhum pacote existente alterado); modelo `03_MODELOS_IA/vosk/vosk-model-small-pt-0.3` (31 MB). Nenhum dos dois vai para o GitHub (`03_MODELOS_IA/` está no .gitignore).

Limitações e pendências:
- Palavras que o narrador pronuncia muito diferente do roteiro ou números colados a letras ("23h") não entram na gramática: o Motor A não as destaca na hora (o principal confirma) e o Motor C usa o tempo do reconhecimento ao vivo.
- Fala colada sem nenhum vale de energia entre fragmento e palavra: o corte vai para o início preciso da palavra e o ponto é SINALIZADO.
- Retomadas de menos de 3 palavras não voltam o destaque pelo Motor A.
- Homologação pelo usuário: ouvir as `*.montagem_v3.wav` e fazer nova gravação real.

## 0-E. ATUALIZAÇÃO 09/12/2026 — MONTAGEM V2 E CORREÇÕES DO TELEPROMPTER (AGUARDANDO HOMOLOGAÇÃO)

O teste real de 09/12 (`audio_20261209_182011`) REPROVOU a versão anterior (mistura de tentativas, cortes no meio de palavras, destaque atrasado). Backup: `08_BACKUPS/ANTES_MONTAGEM_V2_20261209_182810` (SHA-256 verificado).

Causas comprovadas:
- **Montagem V1** escolhe a tentativa PALAVRA POR PALAVRA: palavra ausente na tentativa nova é buscada numa tentativa antiga (ex.: "vida" da tentativa errada inserida na correta; unidades 11 e 51 do teste de 09/12).
- Cortes por **margens fixas** (0,10/0,14 s) sobre tempos do reconhecimento ao vivo, que erram 0,1–1 s (o Whisper inclui a pausa anterior no início da palavra: "O" 32,86–34,08 s com o som em 34,01 s). V1: 22 cortes com som em 5 gravações.
- Palavra solta de frase errada ("para…") tratada como retomada.
- Segunda passagem do arquivo inteiro "limpa" as tentativas abandonadas (31 palavras contra 62 ao vivo): serve só como prova de que uma palavra foi falada, não para achar retomadas.
- **Medição de latência**: em releituras comparava a nova pintura com a PRIMEIRA leitura (atrasos falsos de 8–19 s).
- **Destaque congelado** quando o reconhecedor principal demora: o limite de 12 palavras era contado a partir da posição confirmada.
- **Travamentos do reconhecedor principal** (4–9 s) acontecem também com o acompanhamento rápido DESLIGADO (provável decodificação longa no silêncio final). Não corrigido (afeta a fonte da V1).

Implementado:
- `01_PROGRAMA/montagem_v2.py` (novo): escolha por trecho coerente (a última tentativa vale por inteiro), descarte de fragmentos isolados, cortes no silêncio medido no áudio (envelope de 10 ms, limiar 40 dB abaixo da fala), refino dos tempos nas emendas por transcrição de janelas curtas (comando novo e aditivo `trechos` do reconhecedor principal), pausas pela pontuação, respiração preservada, crossfade 12 ms no silêncio. Classifica palavras ausentes: "falada, não detectada ao vivo" / "possível omissão" / "troca". Sinaliza "emenda sem pausa", "fala fora do roteiro". Nunca inventa palavras. Gera `<audio>.montagem_v2.wav/.json`, `<audio>.segunda_passagem.json` e `relato_N_consolidado_v2_<data>.wav` (nunca sobrescreve).
- App: ao encerrar, a V1 é gerada como antes; a V2 roda em segundo plano (segunda passagem + refino) e o resultado aparece em "Para revisar".
- Teleprompter: medição por tentativa (coluna `tentativa`); bloco de captura MEDIDO no log; limite de 12 palavras relativo à posição visual; retomada detectada também pelo acompanhamento rápido (volta do destaque sem esperar o principal; desfaz em 5 s se não confirmada).

Testes (09/12/2026):
- 28 testes OK: golden V1 idêntico, continuidade, 12 testes V2 sintéticos (retomada após silêncio, imediata/colada, 3+ tentativas, palavra interrompida, fora do roteiro, não reconhecida falada x omitida, troca, respiração, início do Whisper com pausa absorvida, fragmento isolado, continuidade entre sessões, nunca sobrescrever).
- Replay do reconhecedor ao vivo idêntico à referência; interface estável; compilação nos dois venvs.
- Gravações reais (V1 → V2): cortes com som 1→0, 1→0, 3→0, 8→0, 9→0; palavras de tentativa antiga 0, 0, 0, 1→0, 2→0. Originais e montagens antigas conferidos por SHA-256 (inalterados).
- Latência (simulação de ponta a ponta no app real, gravação real em tempo real, medição corrigida): teste 09/12 com rápido ligado mediana 0,63 s, P90 1,61, P95 2,01, máx. 3,82; desligado mediana 0,78 s (só 41 palavras mensuráveis). Palavra mais recente de cada atualização: mediana 0,41 s. Meta < 0,5 s NÃO atingida para todas as palavras; passo 0,30 s rejeitado (principal 0,73→1,08 s, 4 travamentos).

Pendências: homologação pelo usuário (ouvir as V2); medir o bloco real de captura no próximo teste; travamentos do principal; "Encerrar Sessão" ainda pula a passagem final da V1 (decisão do usuário).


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
