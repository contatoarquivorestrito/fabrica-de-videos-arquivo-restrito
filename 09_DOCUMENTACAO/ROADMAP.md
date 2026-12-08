# ROADMAP — FABRICA DE VIDEOS

Este roadmap distingue preparação, código existente, implementação funcional e validação. Marcar uma tarefa como concluída somente quando houver evidência suficiente.

## ETAPA ATUAL — FASES B–G DO ESTÚDIO (07/12/2026, 2ª etapa)

- [x] B: destaque só nas letras; latência por palavra; acompanhamento rápido na GPU (com liga/desliga).
- [x] C: menu fixo, cabeçalho rolando, painel horizontal, teleprompter em largura total.
- [x] D: continuidade persistente, Continuar/Reiniciar do Zero, montagem consolidada.
- [x] E: medidores sincronizados e caixas estáveis.
- [x] F: modos Normal / Voz suave / Sussurro + calibração (só detecção).
- [x] G: esquema de mídias para vídeo (somente esquema).
- [x] Testes automáticos (golden, replay ao vivo, continuidade, interface).
- [ ] Teste real do usuário: leitura longa com erro, pausa, encerrar no meio, fechar e reabrir, continuar em 3 sessões, voz baixa e sussurro; enviar `logs/latencia_palavras_*.csv`.
- [ ] Ouvir e aprovar a montagem consolidada.
- [ ] Futuro: ganho no reconhecimento para sussurro (exige amostras e novo teste da montagem); reparo de WAV após queda de energia; integração da câmera e continuidade audiovisual; corrigir os defeitos visuais antigos ("Final" sobreposto, "Configurar Microfo").

## ETAPA ANTERIOR — LATÊNCIA DO TELEPROMPTER (07/12/2026)

- [x] Destaque `#FFF59D`.
- [x] Prévia visual pelas hipóteses provisórias (sem afetar a montagem).
- [x] Instrumentação de latência (CSV) e verificação de CUDA.
- [x] Testes de regressão da montagem (golden antes/depois idêntico).
- [ ] Teste real do usuário: leitura longa + erro proposital + 2 retomadas; conferir o CSV de latência.
- [ ] Decidir se corrige o botão "Encerrar Sessão" (passagem final nunca executada). Exige novo teste da montagem.
- [ ] Só depois disso, e se o usuário quiser: avaliar beam 1, intervalo de 0,3–0,4 s e buffer menor (afetam a fonte da montagem atual).

## FASE 0 — REPOSITÓRIO E DOCUMENTAÇÃO

- [x] Inicializar Git na pasta local.
- [x] Configurar o repositório remoto do GitHub.
- [x] Padronizar a branch principal como `main`.
- [x] Criar o primeiro commit.
- [x] Publicar a estrutura inicial no GitHub público.
- [x] Criar e publicar o `README.md`.
- [x] Definir o documento privado de continuidade fora do repositório público.
- [ ] Publicar a documentação técnica corrigida desta atualização.
- [ ] Conferir periodicamente se o repositório contém somente arquivos autorizados.

## FASE 1 — AMBIENTE E VALIDAÇÃO INICIAL

- [ ] Verificar versão do Windows e características do hardware.
- [ ] Confirmar versão do Python e ambiente virtual utilizado.
- [ ] Confirmar versão e funcionamento do PySide6.
- [ ] Executar `01_PROGRAMA/teste_pyside6.py` e registrar o resultado.
- [ ] Executar `01_PROGRAMA/app.py` e registrar o resultado.
- [ ] Verificar carregamento da imagem do cabeçalho.
- [ ] Verificar navegação entre as oito opções do menu.
- [ ] Confirmar FFmpeg e sua versão, quando instalado.
- [ ] Verificar disponibilidade de SQLite no ambiente Python.
- [ ] Confirmar situação do Faster-Whisper e seus requisitos.
- [ ] Verificar GPU, drivers e espaço em disco, se ainda necessário.

## FASE 2 — INTERFACE CINEMATIC

Código visual inicial já identificado em `app.py`:
- [x] Estrutura de janela principal (`MainWindow`) presente no código.
- [x] Cabeçalho com carregamento de imagem presente no código.
- [x] Menu lateral com oito opções presente no código.
- [x] Estrutura visual inicial do Estúdio de Gravação presente no código.
- [ ] Validar visualmente a interface em execução.
- [ ] Implementar Dashboard Cinematic como tela inicial.
- [ ] Definir e aprovar navegação e estados visuais.
- [ ] Implementar Biblioteca de Histórias.
- [ ] Implementar Novo Projeto e Meus Projetos.
- [ ] Implementar Relatos em Sequência.
- [ ] Finalizar Criar Episódio conforme referências aprovadas.
- [ ] Implementar Configurações.
- [ ] Implementar telas de Edição Automática, Cortes e Microdocumentários.

As opções que atualmente usam `PlaceholderPage` não devem ser consideradas telas funcionais.

## FASE 3 — ESTÚDIO DE GRAVAÇÃO

- [ ] Integrar câmera e pré-visualização real.
- [x] Integrar microfone e seleção de dispositivo (04/12/2026 — testado automaticamente; falta validação visual do usuário).
- [x] Implementar medidor de áudio real (04/12/2026).
- [x] Implementar gravação de áudio, pausa e encerramento — WAV 48 kHz mono 16 bits (04/12/2026).
- [ ] Gravação de vídeo da câmera sincronizada com o áudio.
- [ ] Implementar organização de etapas e relatos.
- [x] Implementar teleprompter com texto completo, setas e rolagem automática pela voz (04/12/2026 — testado com voz gravada; falta teste manual ao vivo).
- [x] Implementar leitura assistida: destaque amarelo das palavras reconhecidas (04/12/2026).
- [x] Regravação inteligente não destrutiva com montagem automática (04/12/2026).
- [x] Testar salvamento e recuperação das gravações de áudio (histórico no projeto, mini-player) (04/12/2026).
- [ ] Validação manual pelo usuário da gravação na interface real.

## FASE 4 — INTELIGÊNCIA DE NARRAÇÃO

- [x] Integrar transcrição pós-gravação (Large-v3-Turbo, CUDA float16, processo separado) (04/12/2026).
- [x] Transcrição em tempo real durante a gravação (04/12/2026; latência ~2–3 s).
- [x] Acompanhar palavras durante a leitura (04/12/2026).
- [x] Detectar erros e releituras (04/12/2026 — retomadas, saltos e divergências).
- [ ] Selecionar melhores tentativas.
- [ ] Implementar harmonização, quando especificada.
- [ ] Implementar tratamento de voz.
- [ ] Classificar pausas.
- [ ] Validar resultados com gravações reais.

## FASE 5 — PRODUÇÃO AUDIOVISUAL

- [ ] Definir modelos de produção.
- [ ] Implementar montagem automática.
- [ ] Implementar editor manual.
- [ ] Integrar processamento audiovisual com FFmpeg.
- [ ] Implementar renderização.
- [ ] Implementar exportação.
- [ ] Testar formatos e qualidade dos arquivos gerados.

## FASE 6 — CONTEÚDO VERTICAL

- [ ] Implementar fluxo para Reels.
- [ ] Implementar fluxo para Shorts.
- [ ] Implementar cortes automáticos.
- [ ] Criar e validar templates verticais.

## FASE 7 — FINALIZAÇÃO E DISTRIBUIÇÃO

- [ ] Executar testes completos.
- [ ] Corrigir erros identificados.
- [ ] Testar backup e recuperação local.
- [ ] Preparar instalador Windows.
- [ ] Validar instalação em ambiente limpo.
- [ ] Documentar procedimento de atualização.

## REGRA DE ATUALIZAÇÃO

Todos os itens futuros permanecem pendentes até implementação e validação. A existência de elementos visuais, botões ou rótulos não comprova que uma funcionalidade esteja operacional.
