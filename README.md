# TechMind Wealth

Automação local em Python e FFmpeg para vídeos verticais. O perfil **TechMind Wealth** usa o fluxo narrado em 02_Videos/. O perfil **Despertar pela Palavra** usa 03_Videos_Biblicos/ e aciona o fluxo musical quando o manifest define "modo": "musical". O preset de renderização usa 1080 × 1920 a 24 fps.

## Diretórios

| Caminho | Conteúdo |
|---|---|
| Automacao/ | Motores, utilitários, configuração global e configurações de imagens e trilhas. |
| Automacao/perfis/ | Sobrescritas JSON por nome de perfil. |
| Automacao/biblioteca_musical/ | Catálogo e arquivos locais de trilhas. |
| 02_Videos/ e 03_Videos_Biblicos/ | Projetos por canal. Cada projeto usa manifest.json e, conforme o fluxo, 02_Cenas/, 03_Audio/, _temporarios/ e 06_Exportacao_Final/. |
| 01_Identidade_Visual/, Banco_Visual/ e Galeria_PIV001_Pixabay/ | Identidade e referências visuais, banco de mídia e galeria de candidatas. |
| techmind_testes/ | Casos de teste do otimizador e relatório local. |
| backup_antes_cadencia_global/ | Cópias históricas de código, configuração e manifest para consulta. |

Os caches obsoletos de imagens das versões 1 a 5 foram arquivados na Área de Trabalho em TechMind_Wealth_Arquivo_Etapa_01/. O cache v6 e o histórico de imagens reprovadas permanecem em Automacao/_temporarios/.

## Módulos Python

| Módulo | Responsabilidade |
|---|---|
| configuracao.py | Carrega configuração e perfil, combina propriedades aninhadas e resolve canais e projetos com validação de caminhos. |
| motor_video.py | Entrada de renderização, seleção de fluxo, narração ElevenLabs ou Edge TTS, montagem, legendas ASS e exportação. |
| motor_musical.py | Montagem musical, enquadramento, textos ASS, transições e exportação. |
| motor_capa.py | Extrai um quadro do MP4 final para capa.jpg. |
| plano_visual.py | Planeja itens visuais por cena e distribui suas durações. |
| sincronizador_musical.py | Detecta ataques da trilha e planeja pontos de corte quando a sincronização está ativa. |
| motor_trilhas.py | Pesquisa e prepara trilhas, gerencia catálogo local e revisão de candidatas. |
| motor_imagens.py | Pesquisa, pontua, registra e revisa imagens por cena, com o perfil selecionado. |
| validador_visual.py | Calcula similaridade entre imagem e texto com CLIP. |
| pesquisador_visual.py | Monta consultas e links de pesquisa visual. |
| pixabay_visual.py e pexels_visual.py | Consultam os respectivos provedores e geram galerias de candidatas. |
| automatico_visual.py | Fluxo experimental de seleção e download via Pixabay conforme o plano visual. |
| baixador_visual.py | Prepara imagens de uma seleção para organizar nas cenas. |
| baixador_clipes.py | Obtém clipes Pexels para as cenas do projeto. |
| seletor_clipes.py | Analisa métricas técnicas dos clipes e grava um relatório para revisão. |
| otimizador_roteiro.py | Apresenta sugestões locais, registra propostas e exporta manifest otimizado separado. |
| teste_vozes.py, teste_prosodia.py e teste_t084_t100.py | Listagem ou amostras de voz e comparações de prosódia. Sínteses podem consumir créditos. |
| analisador_desempenho copy.py | CLI auxiliar para registrar, resumir e exportar métricas de vídeo. |
| techmind_testes/testar_otimizador.py | Executa casos do otimizador e grava o relatório de teste local. |

## Configuração e prioridades

Automacao/config_global.json fornece os valores base. Automacao/perfis/<perfil>.json sobrescreve as propriedades correspondentes de forma recursiva. Assim, um perfil pode alterar apenas capa.tempo_segundos ou capa.ativada e herdar o restante. Os perfis atuais são techmind_wealth e despertar_palavra.

No fluxo narrado, o manifest fornece dados por cena, inclusive enquadramento quando definido. Argumentos explícitos como --transicao-segundos substituem o padrão correspondente. No musical, para as propriedades concorrentes, a prioridade é o bloco musical explícito do manifest, o ajuste por vídeo e, por fim, a seção musical do perfil combinado com a base. Modos experimentais podem ajustar valores de execução. A resolução de projeto usa o nome da pasta, que pode diferir do ID "video" do manifest.

A capa usa o MP4 final e preserva suas dimensões. O padrão é 0,5 s e o arquivo fica em 06_Exportacao_Final/capa.jpg. Os testes de voz e os modos musicais de prévia de abertura, quantidade, deslocamento, teste combinado ou sem música pulam a extração. A miniatura selecionada no TikTok é uma etapa separada.

No motor musical, musical.fade_video_inicio_segundos controla o fade de entrada. Zero omite o filtro. Um valor positivo ativa o fade pelo tempo indicado. O perfil despertar_palavra usa zero. O fade de saída é aplicado separadamente.

## Pesquisa visual e trilha

O motor de imagens aceita --perfil e mantém o alias legado --canal. Seu padrão é despertar_palavra. Priorize consultas em inglês e fotografias coerentes com a cena. O fluxo de Pixabay prefere a resolução original de 1080 × 1920 ou superior, com alternativa de 800 × 1280 e ampliação proporcional Lanczos quando aplicável. Preserve os identificadores, a origem e a resolução para revisão. Respeite o cache de 24 horas, os limites e os termos da API. Similaridade CLIP e seleção automática ajudam na triagem. A aprovação visual e a revisão de licenças de imagens e áudio são manuais.

O musical usa o arquivo indicado na configuração do projeto, normalmente 03_Audio/trilha_sonora.mp3. Quando habilitado e com trilha, o sincronizador detecta ataques no áudio e planeja a troca de imagens dentro das janelas configuradas. Os ajustes experimentais de abertura, deslocamento, combinação e quantidade precisam de avaliação visual.

## PowerShell

Execute na raiz do repositório. Verifique primeiro as ferramentas e a sintaxe dos argumentos.

```powershell
python --version
ffmpeg -version
ffprobe -version
python -B .\Automacao\motor_video.py --help
python -B .\Automacao\motor_imagens.py --help
```

Renderização e preparação independentes:

```powershell
python -B .\Automacao\motor_video.py --perfil techmind_wealth --video V001_3_Tecnologias_Trabalho
python -B .\Automacao\motor_video.py --perfil despertar_palavra --video B003_O_Caminho_do_Perdao
python -B .\Automacao\motor_imagens.py --perfil despertar_palavra --video B003_O_Caminho_do_Perdao
python -B .\Automacao\baixador_clipes.py --perfil techmind_wealth --video V003_Profissoes_IA --cena 2
python -B .\Automacao\seletor_clipes.py --perfil techmind_wealth --video V003_Profissoes_IA
python -B .\Automacao\otimizador_roteiro.py --perfil techmind_wealth --video V001_3_Tecnologias_Trabalho
python -B .\Automacao\motor_trilhas.py --perfil despertar_palavra --video B003_O_Caminho_do_Perdao --listar
```

O motor de trilhas também aceita o comando antigo sem --perfil. Nesse caso procura nos dois canais atuais e rejeita resultados ambíguos. O seletor preserva --raiz e --saida. Execute pesquisas e renderizações com os insumos locais e permissões correspondentes.

### Produção modular no modo musical

Use um tema musical já preparado com imagens e, para o completo, a trilha definida no manifesto.

```powershell
python -u Automacao/motor_video.py --perfil despertar_palavra --video B004_O_Despertar_Espiritual --producao ambos
python -u Automacao/motor_video.py --perfil despertar_palavra --video B004_O_Despertar_Espiritual --producao curtos
python -u Automacao/motor_video.py --perfil despertar_palavra --video B004_O_Despertar_Espiritual --producao completo
python -u Automacao/motor_video.py --perfil despertar_palavra --video B004_O_Despertar_Espiritual --producao curtos --cena 3
```

A opção ambos exporta os curtos e depois o completo, sequencialmente. Cada curto usa as
imagens da cena original, dura 11 segundos por padrão e sai sem fluxo de áudio em
06_Exportacao_Final/curtos. Ajuste producao_modular.duracao_curto_segundos na
configuração efetiva. Publicação individual opcional fica em cenas[].publicacao.
O completo usa os tempos e a trilha do manifesto e fica em 06_Exportacao_Final.
A produção inicia o próximo vídeo automaticamente, sem confirmações intermediárias.
O percentual de preparação visual indica imagens prontas para o vídeo atual.
O progresso geral indica os vídeos concluídos na sequência. A codificação FFmpeg
é anunciada separadamente e não recebe estimativa percentual.
A produção para na primeira falha e preserva os vídeos concluídos. Sem --producao,
continua disponível a execução legada, inclusive a prévia --sem-musica.

## Ambiente, testes e credenciais

- Use Python 3.10 ou posterior compatível com as dependências do fluxo, e FFmpeg e FFprobe no PATH. Para legendas ASS, use um FFmpeg com suporte a libass e as fontes configuradas.
- Dependências Python por recurso: edge-tts e aiohttp para o motor de vídeo, Pillow para imagens, NumPy para sincronização, PyTorch e Transformers para CLIP. Whisper é opcional para conferir a transcrição. O primeiro carregamento do CLIP pode baixar o modelo.
- Antes de testar um fluxo de ponta a ponta, confira a sintaxe Python com compile() em memória, carregue os JSON com a biblioteca padrão e verifique os comandos com --help. Use git diff --check para conferir o patch.
- Valide os dois perfis, ausência de projeto, travessia e links externos. Confira as referências de cena nos manifests e o tamanho dos resultados com ffprobe. Para abertura, inspecione o quadro em 0 s com o filtro blackframe. Confira também áudio, legendas, assinatura, duração e a capa.
- Os testes de voz com ElevenLabs podem consumir créditos. Separe resultados locais, simulados, chamadas reais de API e aprovação visual.
- Use variáveis de ambiente como ELEVENLABS_API_KEY, PEXELS_API_KEY e PIXABAY_API_KEY. Use Automacao/.env apenas nos scripts que o leem. Nunca anexe esse arquivo, credenciais ou logs com valores secretos. Antes de compartilhar um diff ou pacote, revise arquivos não rastreados e regras de ignore.

## Estado das funcionalidades

| Estado | Funcionalidades |
|---|---|
| Implementadas | Perfis multicanal, renderização narrada e musical, sincronização configurável, controle do fade inicial, extração local da capa e utilitários de preparação. |
| Experimentais | Modos musicais de comparação e otimização, classificação CLIP, seleção automática via Pixabay e relatórios técnicos como apoio à revisão. |
| Pendentes de validação | Aprovação visual por vídeo, conferência das licenças para publicação e avaliação de APIs externas e modelos nos fluxos que os utilizam. |

## Desenvolvimento e sincronização entre ChatGPT e Codex

O AGENTS.md da raiz rege o projeto. Trabalhe em português brasileiro. Antes de editar, inspecione em modo somente leitura e apresente diagnóstico, arquivos, impactos e testes. Aguarde o fa explícito da proposta atual. Preserve as mudanças locais, os IDs de cenas, a identidade de cada perfil, as legendas, a assinatura e a sincronização aprovada. Alterações de escopo exigem nova proposta. Git, publicação e envio externo exigem autorização específica.

Ao transferir o trabalho entre ChatGPT e Codex:

1. No workspace, registre branch, commit de referência e estado com git status --short e git log -1 --oneline.
2. Compartilhe apenas o contexto necessário, o diff revisado e os resultados reais dos testes. Inclua os nomes dos arquivos não rastreados pertinentes, pois o git diff padrão não os inclui. Remova credenciais e mídias do material compartilhado.
3. No Codex, confirme o estado local, compare com a referência e proponha o escopo antes de aplicar alterações. Preserve mudanças do usuário.
4. Registre o que foi aplicado, o que foi validado e o que ficou pendente. Ao retomar no ChatGPT, utilize esse registro. A transferência de contexto não grava alterações no workspace.
