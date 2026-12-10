# LEIA ANTES DE CONTINUAR
# FABRICA DE VIDEOS — ARQUIVO RESTRITO

Você está continuando um projeto existente de aplicação desktop para Windows chamado **Fábrica de Vídeos — Arquivo Restrito**.

## 0. SITUAÇÃO EM 09/12/2026 (NOITE) — LEIA PRIMEIRO

- Arquitetura por responsabilidade (STATUS, seção 0-F): **Motor A** visual = `reconhecimento/acompanhador_vosk.py` (Vosk, gramática do roteiro, CPU; nunca decide cortes); **Motor B** = reconhecedor principal Large-v3-Turbo + alinhador aprovado (INALTERADOS); **Motor C** = `reconhecimento/alinhador_definitivo.py` + `montagem_v3.py`, rodando depois de "Encerrar Sessão".
- Teste prático do usuário (09/12, noite): o pequeno atraso do destaque amarelo foi **aceito provisoriamente** — não mexer no Motor A sem novo pedido. Teleprompter reduzido para 83% do espaço visível (`TELEPROMPTER_FATOR_ALTURA` em `app.py`), a pedido, por causa do monitor pequeno.
- Teleprompter redimensionável pela alça do canto inferior direito (STATUS, seção 0-H). O tamanho escolhido fica em `config_audio.json` (`teleprompter_altura_frac`, `teleprompter_largura_frac`). Teste: `.venv\Scripts\python.exe testes\test_teleprompter_redimensionavel.py 1366 768 1.148` (usa cópia temporária dos dados).
- Tudo AGUARDA A HOMOLOGAÇÃO do usuário (ouvir as `*.montagem_v3.wav` e nova gravação real). V1 e V2 continuam sendo geradas/preservadas para comparação.
- Dependências novas (só no `venv_reconhecimento`): `vosk`; modelo em `03_MODELOS_IA/vosk/vosk-model-small-pt-0.3`. Sem eles, o app volta sozinho ao Whisper base (visual) e à V2 (montagem).
- Antes de mexer em montagem, reconhecimento ou teleprompter, rodar (dentro de `01_PROGRAMA`):
  `.venv\Scripts\python.exe -m unittest testes\test_regressao_montagem.py testes\test_continuidade.py testes\test_montagem_v2.py testes\test_montagem_v3.py`
  `.venv\Scripts\python.exe testes\comparar_v3.py` (V1 × V2 × V3 nas gravações reais, sem gravar arquivos)
  `set MOTOR_VISUAL=vosk` + `.venv\Scripts\python.exe testes\simular_latencia_app.py <wav> 1 10 <rotulo>` (latência real de ponta a ponta)
  `.venv\Scripts\python.exe -m unittest testes\test_replay_ao_vivo.py` (reconhecedor principal idêntico; usa a GPU)
  `..\02_FERRAMENTAS\venv_reconhecimento\Scripts\python.exe testes\verificar_montagens_ouvido.py` (conferência de ouvido V1/V2/V3; usa a GPU)
- Próxima tarefa: o usuário ouve `audio_20261209_203314.montagem_v3.wav` e faz uma nova gravação real; enviar o `01_PROGRAMA/logs/latencia_definitiva_*.csv` gerado ao encerrar.

## 0-ANTERIOR-2. SITUAÇÃO EM 09/12/2026 (TARDE)

- A **montagem V2** (`01_PROGRAMA/montagem_v2.py`) foi implementada ao lado da V1 e AGUARDA A AUDIÇÃO DO USUÁRIO. A V1 (`compor_montagem`) continua intocada e é gerada sempre.
- Antes de mexer em montagem, reconhecimento ou teleprompter, rodar (dentro de `01_PROGRAMA`):
  `.venv\Scripts\python.exe -m unittest testes\test_regressao_montagem.py testes\test_continuidade.py testes\test_montagem_v2.py`
  `.venv\Scripts\python.exe testes\test_replay_ao_vivo.py`
  `.venv\Scripts\python.exe testes\comparar_montagens.py` (V1 × V2 nas gravações reais, sem gravar arquivos)
  `.venv\Scripts\python.exe testes\simular_latencia_app.py <wav> 1` (latência de ponta a ponta)
- Detalhes, causas e números: STATUS_PROJETO.md, seção 0-E.

## 0-ANTERIOR. SITUAÇÃO EM 07/12/2026

- A montagem automática aprovada usa as palavras do RECONHECIMENTO AO VIVO, porque o botão "Encerrar Sessão" pula a passagem final (ver STATUS, seção 0-C). Não alterar os parâmetros ao vivo (beam 5, intervalo 0,8 s, janela 12 s) sem nova aprovação e novo teste da montagem.
- As Fases B–G (STATUS, seção 0-D) foram implementadas e testadas automaticamente, mas AGUARDAM A HOMOLOGAÇÃO do usuário.
- O acompanhamento rápido (Whisper base na GPU) é SÓ VISUAL; a montagem continua vindo do reconhecedor principal. Os modos de voz alteram só a detecção.
- O progresso de cada relato fica em `04_PROJETOS/<projeto>/continuidade.json` (não apagar).
- Antes de qualquer alteração no alinhamento, no reconhecimento ou na gravação, rodar (dentro de `01_PROGRAMA`):
  `.venv\Scripts\python.exe -m unittest testes\test_regressao_montagem.py testes\test_continuidade.py`
  `.venv\Scripts\python.exe testes\test_replay_ao_vivo.py`
- Próxima tarefa: o usuário faz o teste real (ver ROADMAP, etapa atual) e envia o `01_PROGRAMA/logs/latencia_palavras_*.csv` mais recente.

## 1. REPOSITÓRIO OFICIAL

GitHub público:
https://github.com/contatoarquivorestrito/fabrica-de-videos-arquivo-restrito

Branch principal: `main`.

O repositório é público. Qualquer pessoa pode visualizar e baixar os arquivos publicados. Nunca presumir que o GitHub contém a cópia integral do computador do usuário.

A antiga decisão “Sem GitHub” foi REVOGADA. O GitHub é o repositório central do código e da documentação técnica autorizada.

## 2. PRIMEIRO PASSO EM UM NOVO CHAT

Leia, nesta ordem:

1. `README.md`.
2. `CLAUDE.md`.
3. `09_DOCUMENTACAO/LEIA_ANTES_DE_CONTINUAR.md`.
4. `09_DOCUMENTACAO/STATUS_PROJETO.md`.
5. `09_DOCUMENTACAO/CHANGELOG.md`.
6. `09_DOCUMENTACAO/ROADMAP.md`.

O usuário poderá anexar um Documento Mestre/Documento de Continuidade privado. Quando fornecido, leia-o integralmente. Esse documento fica fora do repositório público e não deve ser solicitado para publicação no GitHub.

Examine os arquivos reais antes de afirmar que uma funcionalidade existe ou está concluída.

## 3. ESTADO TÉCNICO CONHECIDO

- Aplicação desktop planejada para Windows.
- Python e PySide6 aparecem no código existente.
- `01_PROGRAMA/app.py` contém `Card`, `RecordingPage`, `PlaceholderPage` e `MainWindow`.
- O código examinado contém cabeçalho com imagem, menu lateral com oito opções, rodapé e uma estrutura visual do Estúdio de Gravação.
- O menu Gravação usa `RecordingPage`; as outras opções examinadas usam `PlaceholderPage`.
- A aplicação seleciona inicialmente a página de Gravação por meio de `self.change_page(2)`.
- `01_PROGRAMA/teste_pyside6.py` contém um teste visual simples de janela.
- Não há comprovação registrada de teste funcional completo.
- Não há comprovação registrada de integração real com câmera, microfone, gravação, teleprompter ou IA.
- FFmpeg, SQLite e Faster-Whisper são tecnologias previstas; não presumir integração concluída.
- O código de `app.py` foi lido corretamente em UTF-8 com `Get-Content -Encoding utf8`.

Atualização 04/12/2026 (prevalece sobre os itens acima sobre microfone, gravação e IA):
- Gravação real de voz (WAV 48 kHz mono 16 bits) com pausa/retomada e transcrição pós-gravação estão implementadas e testadas automaticamente; ver `STATUS_PROJETO.md`, seção 0.
- Dois ambientes Python que NÃO devem ser misturados:
  - Aplicativo: `01_PROGRAMA\.venv\Scripts\python.exe` (PySide6). Executa `app.py` e `servicos_voz.py`.
  - Reconhecimento: `02_FERRAMENTAS\venv_reconhecimento\Scripts\python.exe` (Faster-Whisper/CUDA). Executa `01_PROGRAMA\reconhecimento\transcrever_audio.py`, chamado pelo app via `QProcess`.
- Modelos são usados offline em `03_MODELOS_IA\whisper`; não baixar modelos.
- Iniciar o aplicativo: `01_PROGRAMA\.venv\Scripts\python.exe 01_PROGRAMA\app.py` (a partir de `D:\FABRICA_ARQUIVO_RESTRITO`).
- Gravações ficam em `04_PROJETOS` (local, ignorado pelo Git; nunca publicar).

Atualização 04/12/2026 (2ª etapa): estúdio inteligente implementado — ver `STATUS_PROJETO.md`, seção 0-B.
- Módulos: `servicos_voz.py` (captura/cliente), `alinhamento_leitura.py` (acompanhamento e montagem), `reconhecimento/reconhecedor_tempo_real.py` (trabalhador persistente no venv_reconhecimento).
- No Windows, o trabalhador NÃO pode usar leitura bloqueante do stdin em thread (trava o carregamento de DLLs); usa `PeekNamedPipe`.
- Log técnico: `01_PROGRAMA/logs/estudio.log`.
- Pendente: teste manual do usuário falando ao microfone; integração da câmera.

Use `STATUS_PROJETO.md` e `ROADMAP.md` para o estado mais atualizado. Não transforme estruturas visuais em funcionalidades concluídas.

## 4. ORGANIZAÇÃO E FERRAMENTAS

- Pasta local conhecida: `D:\FABRICA_ARQUIVO_RESTRITO`.
- VS Code: ambiente local de edição e execução.
- Git: controle de versões local.
- GitHub: repositório remoto público.
- ChatGPT: planejamento, análise, revisão, documentação e preparação de código.
- Claude Code: ferramenta auxiliar prevista; o usuário ainda não confirmou assinatura, instalação ou configuração. Não presumir que esteja disponível.

O projeto deve continuar executável localmente no Windows. O GitHub não executa a aplicação desktop.

## 5. FLUXO DE TRABALHO COM GIT

O VS Code e as ferramentas de programação devem trabalhar nos mesmos arquivos locais.

Fluxo recomendado:

1. Editar e salvar os arquivos localmente.
2. Executar a aplicação e testar.
3. Conferir alterações com `git status`.
4. Adicionar somente arquivos revisados e autorizados com `git add`.
5. Conferir a seleção com `git diff --cached --name-only`.
6. Conferir formatação com `git diff --cached --check`.
7. Criar commit com mensagem descritiva.
8. Enviar ao GitHub com `git push`.

Para obter atualizações publicadas remotamente, usar `git pull` após verificar que não há alterações locais conflitantes.

O GitHub não sincroniza automaticamente com a pasta local. Não executar `commit`, `push`, `pull`, rebase ou operações destrutivas sem explicar o efeito e obter autorização do usuário quando a ação não tiver sido previamente autorizada.

## 6. SEGURANÇA — REPOSITÓRIO PÚBLICO

Nunca publicar:

- Senhas, tokens, chaves de API ou credenciais.
- Arquivos `.env` com segredos.
- Certificados ou chaves privadas.
- Documento privado de continuidade GPT.
- Backups ZIP completos.
- Modelos pesados de IA.
- Vídeos, áudios e mídias privadas.
- Arquivos pessoais ou dados sensíveis.

O `.gitignore` ajuda, mas não substitui a revisão manual de cada envio. Conferir `git status` e `git diff --cached --name-only` antes de publicar. Se uma credencial for publicada, tratá-la como exposta e substituí-la/revogá-la; apagar em commit posterior não basta.

Arquivos locais não publicados podem ser anexados pelo usuário diretamente à conversa quando necessários.

## 7. REGRAS DE DESENVOLVIMENTO

1. Trabalhar na pasta local existente, quando houver acesso ao computador do usuário.
2. Não criar outro projeto em outra pasta sem autorização.
3. Não apagar arquivos sem autorização.
4. Não substituir arquivos importantes sem backup.
5. Preservar mockups e referências originais aprovados pelo usuário.
6. Não alterar decisões aprovadas sem autorização.
7. Não instalar ferramentas nem modificar configurações sem autorização.
8. Explicar procedimentos em português brasileiro, de forma simples e uma etapa por vez.
9. Não declarar funcionalidades como prontas sem implementação e testes reais.
10. Distinguir claramente código existente, interface provisória, funcionalidade implementada, testada e aprovada.

## 8. DOCUMENTAÇÃO AO FINAL DE CADA ETAPA

Atualizar, conforme aplicável:

- `STATUS_PROJETO.md`.
- `CHANGELOG.md`.
- `ROADMAP.md`.
- `LEIA_ANTES_DE_CONTINUAR.md`.

Registrar arquivos criados/modificados, decisões, testes e resultados, problemas encontrados e próxima tarefa exata.

Quando o usuário encerrar uma conversa e solicitar, preparar um Documento de Continuidade privado para ser guardado fora do repositório público. Incluir o link do GitHub e instruções para o próximo chat. Não colocar esse documento privado no repositório.

## 9. FORMA DE TRABALHO COM O USUÁRIO

O usuário não é programador. Orientar com comandos completos, explicar onde colar e pedir um resultado por vez. Evitar instruções que dependam de conhecimento técnico não explicado.

Priorizar segurança, preservação do projeto, pequenas etapas verificáveis e aprovação do usuário antes de alterações importantes.
