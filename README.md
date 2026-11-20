# TechMind Wealth

Automação local para produzir vídeos verticais sobre tecnologia, com narração por inteligência artificial, legendas sincronizadas e renderização via FFmpeg.

> **Estado documentado em 20/11/2026.** Este README reúne o trabalho realizado e as decisões tomadas até esta data. A configuração descrita foi conferida na cópia de `config_global.json` e as funcionalidades do motor foram verificadas na cópia disponível de `motor_video.py`. O estado exato dos arquivos locais e do Git deve ser confirmado antes do commit.

## 1. Objetivo e vídeo piloto

O projeto **TechMind Wealth** utiliza um fluxo reutilizável para transformar roteiros e clipes em vídeos narrados para plataformas de formato vertical.

O vídeo piloto é **V001 — 3 Tecnologias que Transformam o Trabalho**, no diretório `02_Videos/V001_3_Tecnologias_Trabalho/`. O roteiro aborda inteligência artificial, robótica e computação em nuvem, com uma cena de abertura e três cenas temáticas. O `manifest.json` contém os clipes e as narrações em `pt-BR` e `en-US`; a configuração atual do motor prioriza `pt-BR`.

## 2. Estrutura principal

```text
TechMind_Wealth/
├── Automacao/
│   ├── motor_video.py           # Síntese, legendas e renderização
│   ├── config_global.json       # Parâmetros globais
│   ├── teste_vozes.py           # Listagem e testes de vozes (quando presente)
│   ├── teste_prosodia.py        # Comparações A/B de narração
│   ├── .env                     # Chave local; NÃO versionar
│   └── amostras_prosodia/       # MP3 e comparacao.json gerados
├── 02_Videos/
│   └── V001_3_Tecnologias_Trabalho/
│       ├── manifest.json        # Roteiro e configuração por cena
│       ├── 02_Cenas/            # Vídeos de origem organizados por cena
│       ├── _temporarios/        # Cache, legendas.ass e arquivos intermediários
│       └── 06_Exportacao_Final/ # MP4 final
├── LEIA_PRIMEIRO.txt
└── README.md
```

Alguns caminhos podem variar conforme a versão local do projeto. A pasta `_temporarios/Antonio/` foi utilizada em testes anteriores e não deve ser confundida com a renderização atual de Brian.

## 3. Evolução realizada

### 3.1 Renderização e enquadramento

- Motor Python com **FFmpeg/FFprobe** para processar cenas, concatenar vídeo/áudio e exportar MP4.
- Saída vertical padrão **1080 × 1920**, com **24 fps** por padrão no comando do motor.
- Modos de enquadramento `crop`, `blur` e `hybrid`.
- Modo híbrido com fundo desfocado, imagem principal ampliada e suavização das bordas.
- Zoom progressivo discreto, configurável globalmente, para reduzir a sensação de cena estática.
- Indicador de progresso no terminal durante a renderização.

### 3.2 Narração

- Os testes iniciais utilizaram o serviço Edge TTS, com a voz `pt-BR-AntonioNeural`.
- Foi tentada a voz Donato, mas o teste retornou erro de síntese (`NoAudioReceived`).
- A narração principal passou a utilizar **ElevenLabs**, com voz masculina **Brian**.
- A chave da API é lida localmente do arquivo `.env` (`ELEVENLABS_API_KEY`).
- A síntese ElevenLabs usa o endpoint com **timestamps/alinhamento** para gerar áudio e os tempos das palavras.
- O motor dispõe de cache de áudio por cena; a assinatura considera texto, provedor, voz, modelo, parâmetros de voz, velocidade e volume. Mudanças nesses itens devem invalidar o cache correspondente.

### 3.3 Legendas

- Legendas produzidas no formato **ASS**, com texto branco e fundo azul arredondado (`#123B70`).
- Alinhamento dos blocos com os tempos de palavras retornados pela síntese.
- Prevenção de sobreposição temporal entre blocos.
- Divisão semântica para reduzir quebras inadequadas, como separar uma preposição de seu complemento ou misturar o final de uma frase com o começo de outra.
- Remoção de **pontos finais apenas no texto exibido**, preservando a pontuação gramatical do roteiro enviado à ElevenLabs.
- Parâmetros visuais configuráveis: tamanho da fonte, posição, limite de palavras, largura máxima e escala mínima.

### 3.4 Testes e análise de áudio

- Testes com vozes masculinas da ElevenLabs, incluindo **Brian, Daniel e Liam**.
- Escolha de Brian para o padrão do projeto.
- Comparação de velocidade: de **1,05×** para **1,15×**.
- Conferências com **Whisper** (`--word_timestamps True`) e arquivo `legendas.ass` para identificar divergências, pausas e sobreposições.
- Testes A/B com três construções de frase e diferentes valores de `stability`.
- Testes adicionais de `stability` **0,50 / 0,55 / 0,58** com frases representativas do roteiro.
- Decisão aprovada: **`stability: 0.55` como padrão global**, com exceções por trecho apenas quando justificadas e testadas.

## 4. Configuração global aprovada

Os valores abaixo correspondem ao `config_global.json` conferido:

| Parâmetro | Valor |
|---|---|
| Provedor | ElevenLabs |
| Voz | Brian |
| ID da voz | `nPczCjzI2devNBz1zQrb` |
| Modelo | `eleven_multilingual_v2` |
| Velocidade | **1,15×** |
| Stability | **0,55** |
| Similarity boost | **0,75** |
| Pausa entre cenas | **0,40 s** |
| Volume de narração | 1,0 |
| Legendas | Ativadas |
| Cor da faixa | `#123B70` |
| Fonte | Arial, tamanho 62 |
| Máximo de palavras por bloco | 7 |
| Remover ponto final da legenda | Sim |
| Divisão semântica | Sim |
| Zoom progressivo | Ativado, máximo 1,025 (2,5%) |
| Duração da rampa de zoom | 8 s |

O valor `0.55` foi aprovado após testes comparativos; não significa que a entonação será idêntica em todos os textos.

## 5. Como preparar o ambiente

### Requisitos

- Windows com **PowerShell**.
- Python com as dependências utilizadas pelos scripts.
- **FFmpeg** e **FFprobe** disponíveis no `PATH`.
- Acesso à API da ElevenLabs e créditos para síntese.
- **Whisper** instalado para verificações opcionais.

> O projeto não tem, nos arquivos examinados, um inventário de dependências suficiente para declarar uma instalação única e reproduzível. Antes de publicar instruções de instalação definitiva, conferir as dependências Python da versão local.

### Chave ElevenLabs

Criar `Automacao/.env` com o conteúdo abaixo, substituindo o valor localmente:

```dotenv
ELEVENLABS_API_KEY=SUA_CHAVE_PRIVADA
```

**Nunca enviar a chave para GitHub, commits, capturas de tela ou mensagens.** A permissão `Voices: Read` é necessária para listar vozes; `Text to Speech: Access` para sintetizar áudio.

## 6. Execução no PowerShell

Na raiz do projeto:

```powershell
cd "C:\Users\ricar\Desktop\TechMind_Wealth\Automacao"
```

### Renderizar V001

```powershell
python -u .\motor_video.py --video V001_3_Tecnologias_Trabalho
```

Saída esperada:

```text
02_Videos/V001_3_Tecnologias_Trabalho/06_Exportacao_Final/
  TechMind_Wealth_V001_legendado_1080x1920.mp4
```

### Listar vozes ElevenLabs

```powershell
python .\teste_vozes.py --listar
```

### Gerar testes A/B de narração

```powershell
python .\teste_prosodia.py
```

Os arquivos são gerados em `Automacao/amostras_prosodia/`, junto ao relatório `comparacao.json`. **Cada nova síntese pode consumir créditos da ElevenLabs.**

Para testar uma frase sem modificar o `manifest.json`:

```powershell
python .\teste_prosodia.py --texto "Ao mesmo tempo, transforma as habilidades que as empresas exigem." --stability 0.50 0.55 0.58
```

### Validar com Whisper

A partir da raiz `TechMind_Wealth`:

```powershell
cd "C:\Users\ricar\Desktop\TechMind_Wealth"
python -m whisper "02_Videos\V001_3_Tecnologias_Trabalho\06_Exportacao_Final\TechMind_Wealth_V001_legendado_1080x1920.mp4" --model small --language Portuguese --word_timestamps True --output_format json --output_dir "Automacao" --fp16 False
```

Comparar o JSON gerado com `02_Videos/V001_3_Tecnologias_Trabalho/_temporarios/legendas.ass`. O reconhecimento automático pode interpretar incorretamente pontuação e termos técnicos; ele não substitui a escuta.

## 7. Edição do roteiro e comportamento do cache

O roteiro de cada cena fica em:

```text
02_Videos/V001_3_Tecnologias_Trabalho/manifest.json
```

Uma reformulação avaliada durante os testes foi:

- Antes: `Ao mesmo tempo, transforma as habilidades exigidas pelas empresas.`
- Alternativa: `Ao mesmo tempo, transforma as habilidades que as empresas exigem.`

Essa é uma **alteração específica do V001**, não uma regra de substituição para todos os vídeos. O `manifest.json` local deve ser consultado para confirmar qual redação foi salva.

O cache da implementação examinada calcula uma assinatura que inclui o texto e as configurações de síntese. Alterar o roteiro ou `stability` deve provocar nova geração do áudio da cena afetada, com novos tempos de legenda.

## 8. Decisões de qualidade

- Preservar a **voz Brian**, com velocidade **1,15×** e `stability` **0,55**.
- Manter a pontuação correta no **roteiro narrado**; remover pontos finais somente das **legendas visuais**.
- Não inserir vírgulas automaticamente em locais gramaticalmente inadequados para forçar pausas.
- Preferir reformulações pontuais de frases, aprovadas após escuta A/B, em vez de alterar o motor inteiro para um problema isolado.
- Não tratar tempos do Whisper como prova absoluta de entonação.
- Manter a análise de pronúncia, pausas e sincronização como etapa de revisão antes da publicação.
- As marcas-d'água de clipes de teste foram conscientemente deixadas para tratamento posterior. **Verificar as licenças e substituir materiais não autorizados antes de publicar.**

## 9. Próxima melhoria planejada — ainda NÃO implementada

### Otimizador linguístico de roteiro

Foi aprovada a **proposta** de um módulo independente, `Automacao/otimizador_roteiro.py`, mas ele **não consta no `git status` informado** e não deve ser anunciado como implementado ou versionado até existir e ser testado.

Escopo aprovado para a futura implementação:

1. Examinar frases e identificar construções potencialmente pouco naturais para a narração.
2. Sugerir reformulações sem alterar automaticamente o significado, os termos técnicos ou o `manifest.json` original.
3. Registrar sugestões e exigir aprovação antes de usar outro texto na síntese.
4. Permitir ativação/desativação global e manter o `motor_video.py` estável.
5. Após aprovação, gerar novos tempos de palavras e reconstruir as legendas ASS.

A solução global é o **mecanismo de revisão reutilizável**, não uma coleção de substituições fixas do vídeo piloto.

## 10. Git e preparação do push

No último `git status` compartilhado, a branch era `main`, atualizada em relação a `origin/main`, com modificações em:

```text
02_Videos/V001_3_Tecnologias_Trabalho/manifest.json
Automacao/config_global.json
Automacao/motor_video.py
LEIA_PRIMEIRO.txt
```

Também estavam sem rastreamento `Automacao/teste_prosodia.py`, `Automacao/teste_vozes.py`, saídas do Whisper, `Automacao/amostras_prosodia/` e `backup_antes_cadencia_global/`.

**Antes do push:**

1. Copiar este `README.md` para a raiz do projeto.
2. Conferir `git status` e `git diff`.
3. Adicionar apenas código, configuração sem segredos, documentação e os manifests aprovados.
4. Excluir `.env`, arquivos temporários, áudios de teste, resultados Whisper e backups do commit.
5. Confirmar que o módulo `otimizador_roteiro.py` ainda é **planejado**, não implementado.

Comandos de preparação, a executar **depois de revisar as alterações locais**:

```powershell
cd "C:\Users\ricar\Desktop\TechMind_Wealth"
git status
git add README.md LEIA_PRIMEIRO.txt Automacao/motor_video.py Automacao/config_global.json Automacao/teste_prosodia.py Automacao/teste_vozes.py 02_Videos/V001_3_Tecnologias_Trabalho/manifest.json
git diff --cached --stat
git diff --cached --check
git status
```

Após verificar os arquivos staged e confirmar ausência de segredos:

```powershell
git commit -m "feat: integra ElevenLabs e aprimora narracao e legendas"
git push origin main
```

O push **não foi executado por este README**.

---

**Resumo:** o projeto possui um motor de renderização vertical com ElevenLabs, voz Brian aprovada, legendas ASS sincronizadas, tratamento semântico de blocos, zoom progressivo e ferramentas de comparação A/B. A otimização automática de redação é a próxima etapa, em modo de revisão e aprovação humana.
