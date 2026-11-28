# Teleprompter em Legenda Inteligente (HUD)

Um teleprompter discreto em formato de **legenda estilo karaokê**, fixado no topo central da tela (logo abaixo da lente da webcam), desenvolvido em Python + PyQt5 para apresentações online naturais.

Compartilhando apenas a janela ou aba dos slides na reunião (Google Meet, Zoom, Teams, Discord, OBS, etc.), o overlay fica visível **somente para você**, mantendo o seu olhar alinhado com a câmera sem exigir um segundo monitor.

---

## Principais Funcionalidades

### 1. Três Modos de Acompanhamento em Tempo Real

- **`Híbrido IA (PT-BR)` (Recomendado — 100% offline)**
  Usa o motor de reconhecimento de fala **Vosk** (`vosk-model-small-pt-0.3`) rodando localmente em baixa latência (~60 ms por atualização parcial), combinado com **Alinhamento Elástico Assimétrico**:
  - **Filtro de vícios de linguagem (cacos)**: palavras espontâneas como *"né"*, *"tipo"*, *"então"*, *"sabe"*, *"assim"*, *"enfim"*, *"bom"*, *"bem"*, entre outras, são ignoradas sem deslocar o texto quando ditas fora do roteiro.
  - **Tolerância fonética e palavras divididas**: reconhece variações fonéticas (`p/b`, `f/v`, `t/d`, `s/z/ç`, `k/g/q`, `m/n`, `l/r`) e junta automaticamente palavras longas/compostas que o reconhecedor divide em duas (ex.: *"foto" + "voltaica"* $\to$ *fotovoltaica*).
  - **Números por extenso e siglas técnicas**: entende números falados por extenso (*"cem"*, *"duzentos e cinquenta e seis"*, *"vinte e cinco"*) contra dígitos do texto (`100`, `256`, `25`) e termos/unidades técnicas (`Hz`, `ms`, `µs`, `V`, `CAN`, `ESP32`, `RP2040`, etc.).
  - **Crédito dinâmico de destrave**: se o reconhecedor errar uma palavra inédita ou difícil, basta seguir lendo a próxima palavra do roteiro — o cursor destrava imediatamente sem você precisar repetir nada.
  - **Destrave por persistência de voz + trava em improviso**: enquanto você lê continuamente um trecho que o STT não transcreveu, avança 1 palavra por vez no ritmo da fala; porém, se você falar 4 ou mais palavras seguidas totalmente fora do roteiro (um comentário livre), ele pausa o avanço automático esperando você voltar ao texto.

- **`Ritmo da Voz` (Zero downloads)**
  Funciona imediatamente sem baixar nenhum modelo de IA: analisa energia vocal (RMS), taxa de cruzamento por zero (ZCR), pulsos silábicos e pausas de respiração em português, respeitando o peso de pontuação e desacelerando quando você fala muitas sílabas seguidas sem pausa.

- **`Manual`**
  Desativa o avanço automático por áudio; você navega livremente pela **roda do mouse** sobre a janela ou pelas **setas do teclado**.

---

### 2. Visualização Confortável (`4 Linhas` / `2 Linhas`)

- **Modo `4 Linhas` (Padrão)**: exibe **1 linha anterior** (em cinza suave, caso precise concluir o olhar), **1 linha ativa central** estilo karaokê (palavra atual destacada e próxima em foco antecipado) e **2 linhas seguintes** como prévia.
- **Modo `2 Linhas`**: clique no botão **`4 Linhas`** na barra superior para alternar para uma faixa mais compacta com apenas a linha ativa e a próxima linha.
- **Preservação de ênfases**: trechos em `**negrito**` e `*itálico*` no roteiro aparecem destacados em âmbar/itálico na legenda para guiar sua entonação, sem exibir asteriscos literais.
- **Indicador `▲ WEBCAM ▲`**: marcador centralizado no topo do HUD para lembrar exatamente onde fica o centro da câmera.

---

### 3. Modo Improviso (`Improviso` / Tecla `I`)

Vai responder a uma pergunta ou abrir um parêntese fora do texto? Pressione **`I`** (ou clique em **Improviso**) para **congelar** a legenda no ponto exato em que parou. Pressione **`I`** ou **`Espaço`** novamente para retomar da mesma palavra.

---

### 4. Modo Fantasma / Click-Through (`Fantasma` / Tecla `G`)

Torna toda a janela do teleprompter atravessável por cliques do mouse (`Qt.WindowTransparentForInput`), evitando cliques acidentais quando você precisa interagir com controles logo atrás do topo da tela. Uma pequena pílula flutuante (**Destravar HUD**) permanece clicável no canto superior direito para restaurar os controles quando quiser.

---

### 5. Seletor de Slides e Editor Integrado (`Roteiro`)

- **Pular por slide**: o menu suspenso na barra superior lista todos os cabeçalhos (`## Slide X: ...`) do seu texto e sincroniza automaticamente conforme você avança.
- **Editor ao vivo**: clique em **Roteiro** para abrir arquivos `.md` ou `.txt`, escolher roteiros salvos na pasta do projeto (ou em `roteiros/`) ou colar/editar o texto na hora.
- **Último roteiro salvo automaticamente**: sempre que você aplica um roteiro ou fecha o programa, o último texto usado é salvo automaticamente (`~/.config/teleprompter-legenda/` no Linux e `%LOCALAPPDATA%\TeleprompterLegenda\` no Windows) e restaurado na próxima vez que abrir.

#### Formato recomendado de roteiro (`.md`)

```markdown
## Slide 1: Capa
> Bom dia a todos! Hoje vou apresentar o projeto sobre **sistemas embarcados** em tempo real.
>
> De forma geral, veremos como a arquitetura funciona na prática.

## Slide 2: Resultados
> Nos testes experimentais, obtivemos **98% de precisão** com latência abaixo de 10 ms.
```

> **Dica:** se você salvar um arquivo chamado `roteiro.md` na raiz da pasta do programa (ele é ignorado pelo `.gitignore`), o teleprompter já o carrega automaticamente ao abrir. Caso contrário, inicia com uma tela limpa de boas-vindas.

---

### 6. Ajustes Finos e Controles Rápidos

- **Escutar / Pausar (`Espaço`) + Medidor de Voz (VU Meter)**: barra visual ao vivo mostrando o nível captado pelo microfone e rodapé exibindo o que está sendo ouvido em tempo real ou vícios ignorados.
- **Velocidade (`-` / `+`)**: ajusta o multiplicador de ritmo entre `0.6x` e `1.6x`.
- **Tamanho da fonte (`A-` / `A+`)**: aumenta ou reduz a fonte com requebra automática das linhas, mantendo seu ponto de leitura atual.
- **Painel `Ajustes`**:
  - **Opacidade** (`35%` a `95%`)
  - **Tolerância a cacos** (amortecedor para o modo `Ritmo da Voz`)
  - **Sensibilidade do Microfone** (`0.5x` a `1.8x`)
  - **Filtro Ruído (`Ventilador (Moderado)` / `Ambiente Ruidoso (Forte)` / `Desligado`)**: supressor em tempo real sem dependências externas pesadas (< 0,3 ms por bloco) com filtro passa-altas IIR anti-vento (`~120–170 Hz`), estimativa automática de ruído estacionário (ex.: ventilador constante), gate suave que preserva ataques vocais para o Vosk e gatilho duplo (energia **ou** modulação de voz) para evitar travamentos ao falar.
  - **Calibrar Ambiente**: fique 1 segundo em silêncio com o ventilador/ruído ligado e clique neste botão para travar o piso de ruído exato da sala.
  - **Baixar Voz PT-BR (~31 MB)**: instala o pacote `vosk` e baixa o modelo compacto offline em 1 clique.

---

### 7. Atalhos de Teclado e Mouse

| Ação | Atalho / Controle |
| :--- | :--- |
| Iniciar / Pausar escuta | `Espaço` |
| Congelar / Retomar para improviso | `I` |
| Ativar / Desativar Modo Fantasma | `G` |
| Avançar / Voltar 1 palavra | `Seta Direita` / `Seta Esquerda` ou `Roda do Mouse` |
| Avançar / Voltar 1 linha | `Seta Baixo` / `Seta Cima` ou `Shift + Roda do Mouse` |
| Próximo slide / Slide anterior | `Page Down` / `Page Up` |
| Mover a janela do HUD | Arrastar com o botão esquerdo do mouse |
| Sair do Modo Fantasma ou Fechar | `Esc` |

---

## Guia de Instalação

### Instalação Rápida via Instaladores (`.deb` e `.exe`)

Se você quer apenas instalar e usar sem clonar código nem configurar ambiente virtual:

- **Windows (`.exe`)**:
  1. Baixe o arquivo **`TeleprompterLegenda.exe`** na página de [Releases](https://github.com/calebe-sucupira/teleprompter-legenda/releases/latest) (compilado automaticamente pelo GitHub Actions).
  2. Dê um duplo clique para abrir (não precisa ter Python instalado).
  3. Na primeira vez que usar o modo **Híbrido IA (PT-BR)**, clique em **Ajustes $\to$ Baixar Voz PT-BR (~31 MB)** — o modelo offline será salvo em `%LOCALAPPDATA%\TeleprompterLegenda\models`.

- **Linux Ubuntu / Debian / Mint / Pop!_OS (`.deb`)**:
  1. Baixe o pacote **`teleprompter-legenda_1.0.0_all.deb`** direto da pasta [`dist/`](dist/teleprompter-legenda_1.0.0_all.deb) deste repositório ou da página de [Releases](https://github.com/calebe-sucupira/teleprompter-legenda/releases/latest).
  2. Instale pelo terminal (ele já resolve `python3-pyqt5` e o áudio automaticamente):
     ```bash
     sudo apt update
     sudo apt install ./teleprompter-legenda_1.0.0_all.deb
     ```
  3. Depois de instalado, abra pelo menu de aplicativos (**Teleprompter em Legenda**) ou rodando `teleprompter-legenda` no terminal.
  4. *(Opcional para o modo Híbrido IA)*: clique em **Ajustes $\to$ Baixar Voz PT-BR (~31 MB)** ou instale via `pip install --user vosk`.

---

### Requisitos Gerais (Instalação a partir do Código-Fonte)
- **Python 3.9+** (`3.10`, `3.11` ou `3.12` recomendados)
- Microfone conectado e configurado como entrada padrão no sistema
- Conexão com a internet apenas na primeira instalação (depois tudo roda **100% offline**)

---

### Instalação no Linux (Ubuntu / Debian / Mint / Fedora / Arch)

#### 1. Instale as dependências de sistema (Qt5 e PortAudio)

**Ubuntu / Debian / Pop!_OS / Linux Mint:**
```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip python3-pyqt5 portaudio19-dev pulseaudio-utils
```

**Fedora:**
```bash
sudo dnf install -y python3 python3-virtualenv python3-qt5 portaudio-devel pulseaudio-utils
```

**Arch Linux / Manjaro:**
```bash
sudo pacman -S --needed python python-pip python-pyqt5 portaudio pulseaudio
```

#### 2. Clone o repositório e crie o ambiente virtual
```bash
git clone https://github.com/calebe-sucupira/teleprompter-legenda.git
cd teleprompter-legenda

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

*(Opcional: se você já usa `python3-pyqt5` do sistema e tiver problemas para compilar `PyAudio` no `pip`, use `python3 -m venv --system-site-packages .venv` e instale `sudo apt install python3-pyaudio`.)*

#### 3. Baixe o modelo offline de voz PT-BR (~31 MB)
Você pode baixar pela interface clicando em **Ajustes $\to$ Baixar Voz PT-BR (~31 MB)** ou diretamente pelo terminal:
```bash
python3 teleprompter_hud.py --install-vosk
```

#### 4. Execute o teleprompter
```bash
./iniciar_teleprompter.sh
```
Ou passando um arquivo de roteiro específico:
```bash
./iniciar_teleprompter.sh /caminho/do/seu/roteiro.md
```

---

### Instalação no Windows (Windows 10 e Windows 11)

#### 1. Instale o Python
1. Baixe o instalador oficial em [python.org/downloads](https://www.python.org/downloads/).
2. Durante a instalação, marque obrigatoriamente a opção **"Add Python to PATH"**.

#### 2. Baixe o projeto e instale as dependências
Abra o **Prompt de Comando (cmd)** ou **PowerShell** na pasta onde deseja salvar o projeto:

```powershell
git clone https://github.com/calebe-sucupira/teleprompter-legenda.git
cd teleprompter-legenda

python -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> **Nota sobre `PyAudio` no Windows:** nas versões recentes do `pip` para Python 3.10–3.12, o `PyAudio` já possui *wheels* pré-compilados. Se ocorrer algum erro ao instalar o `PyAudio`, execute:
> ```powershell
> pip install pipwin
> pipwin install pyaudio
> ```
> *(Ou garanta que está usando Python 3.10 / 3.11 / 3.12 de 64 bits).*

#### 3. Baixe o modelo offline de voz PT-BR (~31 MB)
```powershell
python teleprompter_hud.py --install-vosk
```
*(Ou clique em **Ajustes $\to$ Baixar Voz PT-BR (~31 MB)** depois de abrir o programa).*

#### 4. Execute o teleprompter
Dê um duplo clique em **`iniciar_teleprompter.bat`** ou rode no terminal:
```powershell
.\iniciar_teleprompter.bat
```
Você também pode arrastar um arquivo `.md` ou `.txt` para cima do `iniciar_teleprompter.bat`, ou passar o caminho via linha de comando:
```powershell
python teleprompter_hud.py C:\caminho\do\seu\roteiro.md
```

---

## Executando os Testes Automatizados

Para validar o motor de processamento, alinhamento de fala e inicialização headless da interface:

**Linux:**
```bash
QT_QPA_PLATFORM=offscreen python3 test_engine.py
```

**Windows (PowerShell):**
```powershell
$env:QT_QPA_PLATFORM="offscreen"; python test_engine.py
```

---

## Estrutura do Projeto

- `teleprompter_hud.py` — Interface gráfica PyQt5 (HUD flutuante, karaokê, modos, ajustes e editor de roteiro)
- `core_engine.py` — Parser Markdown, estimador silábico e alinhamento elástico assimétrico de fala
- `audio_tracker.py` — Captura de microfone (`PyAudio` / fallback `parecord` / `arecord`), VAD silábico e Vosk PT-BR
- `test_engine.py` — Suíte de testes automatizados (sem necessidade de microfone físico)
- `iniciar_teleprompter.sh` / `iniciar_teleprompter.bat` — Scripts de inicialização para Linux e Windows
- `packaging/` — Scripts de geração do pacote `.deb` (`build_deb.sh`) e executável Windows (`build_exe_windows.bat`)
- `dist/teleprompter-legenda_1.0.0_all.deb` — Instalador pronto para Linux Debian/Ubuntu
- `requirements.txt` — Dependências Python
