# radio-to-spotify 📻 → 🎵

Ouve uma ou várias rádios online, deteta que música está a tocar e adiciona-a
automaticamente a uma playlist do Spotify — uma playlist por rádio.

Começou com a **Rádio Voz de Alenquer**, mas qualquer rádio com stream online serve:
basta acrescentar uma entrada à configuração.

## Três formas de usar

| | **Local** | **`--install`** (utilizador) | **`--install-system`** (sistema) |
|---|---|---|---|
| Para quê | Experimentar, ou correr à mão | Uso pessoal, só o teu utilizador | Servidor, para todos os utilizadores |
| Comando | `./radio2spotify` (na pasta do projeto) | `radio2spotify` (`~/.local/bin`) | `radio2spotify` (`/usr/local/bin`) |
| Programa + Python | pasta do projeto (`.venv/`) | `~/.local/share/radio2spotify` | `/usr/local/lib/radio2spotify` |
| Configuração | `./config.yaml` | `~/.config/radio2spotify/config.yaml` | `/usr/local/etc/radio2spotify/config.yaml` |
| Histórico | `./data/` | `~/.local/state/radio2spotify` | `/usr/local/var/lib/radio2spotify` |
| Serviço | — | `~/.config/systemd/user/` | `/usr/local/lib/systemd/system/` |
| Corre como | tu | tu | utilizador de sistema `radio2spotify` |
| Precisa de sudo | não | não | sim |

O projeto pode ser clonado para **qualquer pasta**. Nenhum ficheiro do repositório tem
caminhos ou nomes de utilizador: o modo local usa a pasta onde o `radio2spotify` está, e as
instalações usam as pastas-padrão de cada modo. `radio2spotify --paths` mostra onde fica
cada coisa.

## Requisitos

- Linux ou macOS, com `bash`
- Python 3.9+ com o módulo `venv` (Debian/Ubuntu: `sudo apt install python3 python3-venv`)
- `git` para descarregar o projeto
- `ffmpeg` — só para o reconhecimento de áudio (rádios que não enviam o título no stream)
- Uma conta **Spotify Premium** — desde fevereiro de 2026, as apps em
  *Development Mode* exigem que o dono da app tenha Premium

## Guia rápido

1. **Descarregar o projeto**, para a pasta que quiseres (ex.: ~/src)
```bash
git clone https://github.com/josenunesmartins/radio-to-spotify.git
cd radio-to-spotify
```

2. **Testar localmente**: na primeira vez cria o .venv e o config.yaml sozinho
```bash
./radio2spotify check
```

O `check` mostra a música que está a tocar em cada rádio. Depois:

3. **Cria a app no Spotify** — passo a passo em [docs/spotify-app.md](docs/spotify-app.md).
4. **Define as credenciais e faz o login** — o programa pergunta-as, sem as mostrar, e
   deixa-as definidas neste terminal:

   ```bash
   eval "$(./radio2spotify --env)"
   ```

   Pede o `SPOTIFY_CLIENT_ID` e o `SPOTIFY_CLIENT_SECRET`; no `SPOTIFY_REFRESH_TOKEN`,
   deixa em branco e carrega Enter para fazer o login no Spotify ali mesmo
   ([mais detalhes](#credenciais-só-variáveis-de-ambiente)).

5. **Ensaio** — procura no Spotify mas não adiciona nada:

   ```bash
   ./radio2spotify run --once --dry-run
   ```

6. **Escolhe como o deixar a correr:**
   - à mão, na pasta do projeto, durante um tempo: `./radio2spotify run --minutes 60`
     (ou `--forever` para correr até carregares em Ctrl+C);
   - instalado para ti, como serviço: `./radio2spotify --install` e depois
     `radio2spotify --enable-service`;
   - instalado no sistema, como serviço: `./radio2spotify --install-system` e depois
     `radio2spotify --enable-service`.

## Comandos

Em modo local escreve `./radio2spotify`; depois de instalado, só `radio2spotify`.

| Comando | O que faz |
|---|---|
| `check` | Testa os streams, mostra o que está a tocar e que credenciais faltam |
| `login` | Autoriza o acesso à tua conta Spotify e mostra o `SPOTIFY_REFRESH_TOKEN` (uma vez) |
| `eval "$(radio2spotify --env)"` | Pergunta as credenciais em falta (e faz o login se preciso) e deixa-as definidas no terminal |
| `run --once` | Uma verificação por rádio e sai (= `--runs 1`) |
| `run --runs N` | N verificações por rádio (uma a cada `interval_seconds`) e sai |
| `run --minutes M` | Corre durante M minutos e sai |
| `run --forever` | Corre sem fim, até Ctrl+C ou até o serviço ser parado |
| `run --dry-run` | Procura as músicas no Spotify mas não as adiciona |
| `run --no-spotify` | Só deteta e regista o que toca, sem Spotify |
| `run -s "Nome"` | Só essa rádio (pode repetir-se) |

O `run` exige sempre um limite: `--once`, `--runs N`, `--minutes M` ou `--forever`. Sem
nenhum deles não arranca, para nunca ficar a correr sem fim por engano. O serviço
(`--enable-service`) usa `--forever`.
| `history [-n 50] [-p]` | Últimas músicas detetadas, o programa e o que lhes aconteceu (`-p`: também a playlist) |
| `-v` | Mais detalhe nos logs (ver [Ver o que o programa está a fazer](#ver-o-que-o-programa-está-a-fazer--v)) — antes ou depois do comando: `-v run` ou `run -v` |
| `-c ficheiro.yaml` | Usa outro ficheiro de configuração |

No histórico, o estado de cada música é `added` (adicionada), `already_in_playlist`
(já lá estava), `not_found` (não encontrada no Spotify), `dry_run` (ensaio),
`no_playlist` (nenhum programa corresponde e a rádio não tem playlist por omissão) ou
`error` (o Spotify não respondeu; a música fica pendente e é tentada outra vez na
verificação seguinte, e quando entrar aparece uma nova linha `added`).

### Ver o que o programa está a fazer (`-v`)

Sem `-v`, cada música nova dá uma linha `A tocar: ...` e outra com o resultado:
`Adicionada à playlist '...'` ou `Não adicionada: <motivo>`.

Com `-v` (por exemplo `radio2spotify run -v`), cada linha diz de que rádio é e aparece
também:

- **o que veio no stream:** os cabeçalhos (`icy-name`, `icy-metaint`), o bloco de
  metadados ICY tal como chegou (`StreamTitle='...'`) e como foi interpretado
  (artista e título); se a rádio não envia título, diz isso;
- **o reconhecimento de áudio**, quando é usado: quantos segundos gravou e o que o
  Shazam/AudD devolveu;
- **a pesquisa no Spotify:** cada pesquisa feita, cada resultado com a sua semelhança
  (0 a 1) e qual foi escolhido;
- **a playlist:** nome, id e a faixa adicionada.

Motivos possíveis para uma música não ser adicionada:

| Motivo | Quando |
|---|---|
| `ignorado pelo padrão '...'` | o título corresponde a um dos `ignore_patterns` (jingles, publicidade) — só com `-v` |
| `é a mesma música da verificação anterior` | a música ainda está a tocar — só com `-v` |
| `a pesquisa no Spotify não devolveu resultados` | a música não existe no Spotify (ou o título vem muito diferente) |
| `o resultado mais parecido foi ... com semelhança X, abaixo do mínimo Y` | o Spotify encontrou algo, mas pouco parecido; podes baixar o `min_match_score` |
| `... já está na playlist '...'` | já tinha sido adicionada antes (`skip_if_in_playlist`) |
| `Não adicionada (por agora): o Spotify não respondeu ...` | falha de rede ou do Spotify que continuou depois de 4 tentativas (2, 5 e 15 s de espera); a música fica pendente e é tentada na verificação seguinte |
| `modo --dry-run` / `modo --no-spotify` | ensaio, nada é adicionado |

Exemplo com `-v`:

```
00:13:26 DEBUG [radio-voz-de-alenquer] Metadados ICY recebidos: "StreamTitle='SUSANA FÉLIX - MAIS OLHOS QUE BARRIGA';"
00:13:26 DEBUG [radio-voz-de-alenquer] Detetado: artista='SUSANA FÉLIX', título='MAIS OLHOS QUE BARRIGA' (via metadata)
00:13:26 INFO  [radio-voz-de-alenquer] A tocar: SUSANA FÉLIX - MAIS OLHOS QUE BARRIGA  [metadata]
00:13:26 DEBUG [radio-voz-de-alenquer] Pesquisa no Spotify: track:"MAIS OLHOS QUE BARRIGA" artist:"SUSANA FÉLIX" -> 2 resultado(s)
00:13:26 DEBUG [radio-voz-de-alenquer]     1.00  Susana Félix - Mais Olhos Que Barriga  (spotify:track:1…)
00:13:26 DEBUG [radio-voz-de-alenquer]     0.94  Susana Félix - Mais Olhos Que Barriga - Ao Vivo  (spotify:track:2…)
00:13:26 INFO  [radio-voz-de-alenquer]   Adicionada à playlist 'Rádio Voz de Alenquer — o que tocou': Susana Félix - Mais Olhos Que Barriga
```

Para o serviço correr com `-v`, edita a linha `ExecStart` do serviço (`radio2spotify --paths`
mostra onde está) para `... -v run --forever` e reinicia-o; os detalhes aparecem no `journalctl`.

Opções de instalação e serviço:

| Opção | O que faz |
|---|---|
| `--env` | Pergunta as credenciais em falta e escreve-as para o `eval` (ver acima) |
| `--install [--with-audio]` | Instala para o utilizador atual (sem sudo) |
| `--install-system [--with-audio]` | Instala para o sistema, em `/usr/local` (pede sudo) |
| `--uninstall` / `--uninstall-system` | Remove a instalação (mantém configuração e histórico) |
| `--enable-service` | Ativa o serviço: arranca sozinho e corre sempre |
| `--disable-service` | Para e desativa o serviço |
| `--service-credentials` | (Re)define as credenciais do serviço |
| `--paths` | Mostra onde fica cada coisa |
| `--help-install` | Ajuda das opções de instalação |

`--with-audio` instala também o reconhecimento de áudio com o Shazam (precisa de Python
3.10+). Também funciona em modo local, na primeira utilização.

## Credenciais: só variáveis de ambiente

As credenciais **nunca** ficam em ficheiros do projeto (nem `.env`, nem `config.yaml`,
nem um ficheiro de token). O programa só as lê do ambiente:

| Variável | Obrigatória | O que é |
|---|---|---|
| `SPOTIFY_CLIENT_ID` | sim | Identificador da tua app no Spotify |
| `SPOTIFY_CLIENT_SECRET` | sim | Chave secreta da app |
| `SPOTIFY_REFRESH_TOKEN` | sim, para `run` | Autorização para mexer nas tuas playlists (dada pelo `login`) |
| `SPOTIFY_REDIRECT_URI` | não | Por omissão `http://127.0.0.1:8888/callback` |
| `AUDD_API_TOKEN` | só com `recognizer: audd` | Chave da API do AudD |
| `R2S_CONFIG` / `R2S_DATA_DIR` | não | Outro ficheiro de configuração / outra pasta de histórico |

O access token do Spotify (válido ~1 hora) vive só em memória e é renovado
automaticamente a partir do `SPOTIFY_REFRESH_TOKEN`. O refresh token não expira com o
tempo; só precisas de repetir o `login` se revogares o acesso, mudares o Client Secret, ou
o programa avisar nos logs que o Spotify emitiu um novo.

### O programa pergunta o que faltar

Quando uma variável não está definida, o programa pergunta-a no terminal, **sem mostrar
o que escreves** — e por isso o valor também não fica no histórico do terminal:

- `login` pergunta o `SPOTIFY_CLIENT_ID` e o `SPOTIFY_CLIENT_SECRET`;
- `run` pergunta os três; se deixares o `SPOTIFY_REFRESH_TOKEN` em branco, faz o login
  e usa o token que ele devolver.

Assim, os valores valem **só para essa execução**: um programa não consegue alterar as
variáveis do terminal que o chamou. Para que **fiquem definidas no terminal**, usa:

```bash
eval "$(radio2spotify --env)"          # em modo local: eval "$(./radio2spotify --env)"
```

O `--env` faz as mesmas perguntas (e o login, se preciso) e entrega os valores ao `eval`,
que os define no terminal atual — em bash e em zsh. No histórico fica só a linha
`eval "$(radio2spotify --env)"`, nunca os valores. Se correres `radio2spotify --env` sem o
`eval`, o programa recusa-se a mostrar os valores e explica como usar.

Sem terminal (por exemplo, no serviço) não há perguntas: se faltar uma variável, o
programa para com uma mensagem a dizer qual.

### Definir as variáveis à mão, sem as deixar no histórico do terminal

Se preferires definir as variáveis tu próprio:

Um `export` escrito no terminal fica gravado no histórico (`~/.bash_history` ou
`~/.zsh_history`), em texto simples. Por isso, **começa sempre por desligar o
histórico** e volta a ligá-lo no fim.

**bash** (Linux, Raspberry Pi):

```bash
set +o history                                  # 1. histórico desligado
export SPOTIFY_CLIENT_ID='o_teu_client_id'
export SPOTIFY_CLIENT_SECRET='o_teu_client_secret'
export SPOTIFY_REFRESH_TOKEN='o_teu_refresh_token'
set -o history                                  # 2. histórico ligado de novo
```

**zsh** (terminal por omissão do macOS) — `fc -p` abre um histórico temporário, só em
memória, e `fc -P` descarta-o e volta ao normal:

```zsh
fc -p                                           # 1. histórico temporário, não gravado
export SPOTIFY_CLIENT_ID='o_teu_client_id'
export SPOTIFY_CLIENT_SECRET='o_teu_client_secret'
export SPOTIFY_REFRESH_TOKEN='o_teu_refresh_token'
fc -P                                           # 2. volta ao histórico normal
```

Confirma com `history | tail -5` que as linhas com os segredos não aparecem.

> Porque não `HISTSIZE=0`? No bash, isso apaga também o histórico da sessão e, ao
> fechar o terminal, pode deixar o `~/.bash_history` vazio. `set +o history` só pausa
> a gravação.

As variáveis valem apenas para esse terminal. Para o serviço, usa
`radio2spotify --service-credentials` (abaixo). Outras opções — Keychain do macOS,
gestor de palavras-passe — em
[docs/spotify-app.md](docs/spotify-app.md#onde-pôr-as-variáveis-para-não-as-escrever-sempre).

## Criar a app no Spotify

📄 **Guia completo, campo a campo, com as permissões pedidas e a resolução de problemas:
[docs/spotify-app.md](docs/spotify-app.md)**

Resumo:

1. Vai a <https://developer.spotify.com/dashboard> e entra com a tua conta.
2. **Create app** — nome à escolha (ex.: *radio-to-spotify*).
3. Em **Redirect URIs** põe exatamente: `http://127.0.0.1:8888/callback`
4. Em **APIs used** escolhe **Web API**.
5. Corre `eval "$(radio2spotify --env)"`: pede o **Client ID** e o **Client Secret**, faz
   o login e deixa as três variáveis definidas no terminal.

## Configurar as rádios

Edita o ficheiro de configuração (o caminho depende do modo — `radio2spotify --paths`).
Cada rádio tem:

| Campo | O que é |
|---|---|
| `name` | Nome da rádio (único) |
| `stream_url` | Endereço do stream (procura em [dir.xiph.org](https://dir.xiph.org) ou no site da rádio) |
| `playlist` | Playlist por omissão: ID, link `open.spotify.com/playlist/...`, ou **nome** (criada se não existir). Opcional se houver `programs` |
| `programs` | Programas da rádio, cada um com a sua playlist — ver [Uma playlist por programa](#uma-playlist-por-programa) |
| `timezone` | Fuso horário da grelha dos programas (ex.: `Europe/Lisbon`); por omissão, o do sistema |
| `preroll_seconds` | Segundos de publicidade que a rádio põe no início de cada ligação (ex.: 10 na Voz de Alenquer); esse áudio é ignorado. Por omissão 0 |
| `source` | `auto` (título do stream, senão áudio), `metadata` ou `audio` |
| `interval_seconds` | De quanto em quanto tempo verifica, em segundos (por omissão 120; mín. 15) |
| `recognizer` | `shazam` ou `audd` |
| `ignore_patterns` | Expressões regulares de títulos a ignorar |
| `enabled` | `false` para desligar uma rádio sem a apagar |

Qualquer campo em `defaults:` aplica-se a todas as rádios. Valores `${VARIAVEL}` são lidos
de variáveis de ambiente.

Para acrescentar uma rádio: encontra o stream ([dir.xiph.org](https://dir.xiph.org),
[radio-browser.info](https://www.radio-browser.info) ou o leitor do site da rádio — o
endereço costuma acabar em `/stream`, `.mp3` ou `.aac`), junta-a à configuração, confirma
com `radio2spotify check -s "Nome da rádio"` e reinicia o serviço.

## Uma playlist por programa

Dentro de cada rádio podes indicar programas, cada um com a sua playlist. A rádio
continua a ter uma só ligação ao stream; a playlist é escolhida no momento em que cada
música é adicionada:

```yaml
  - name: RUC
    stream_url: https://stream.ruc.pt/high
    source: audio
    playlist: RUC — o que tocou          # por omissão (opcional)
    programs:
      - name: Mel e Tal
        match: "^mel e tal"              # pelo nome que a rádio envia no stream
        playlist: RUC — Mel e Tal
      - name: Santos da Casa
        schedule:                        # ou pela grelha
          - days: todos
            hours: "19:00-20:00"
        playlist: RUC — Santos da Casa
        also_default: true               # também para a playlist por omissão
```

Como cada programa é identificado (basta uma das formas corresponder):

| Campo | Como funciona |
|---|---|
| `match` | Expressão regular comparada com o nome do programa que a rádio envia no stream, sem distinguir maiúsculas nem acentos. Apanha automaticamente as repetições e as mudanças de horário. Funciona com rádios que enviam o nome do programa: a RUC (no título do stream) e as rádios Bauer, como a Smooth FM (`<SHOW_NAME>`). |
| `schedule` | Grelha: lista de `days` (`mon`..`sun` ou `seg`..`dom`, `todos`, `weekdays`, `weekend`) e `hours` (`"HH:MM-HH:MM"`; um intervalo que passa a meia-noite, como `"23:00-01:00"`, pertence ao dia em que começa). Para rádios que não enviam o nome do programa. As horas são as do sistema, ou as de `timezone:` na rádio (ex.: `Europe/Lisbon`). |

Para onde vai cada música:

| Situação | Playlist |
|---|---|
| Corresponde a um programa | a do programa (e também a da rádio, se o programa tiver `also_default: true`) |
| Não corresponde a nenhum programa | a da rádio (`playlist`) |
| Não corresponde e a rádio não tem `playlist` | nenhuma: a música **não é adicionada** e fica no histórico com o estado `no_playlist` |

Os programas são avaliados pela ordem da lista: ganha o primeiro que corresponda. O nome
do programa que vem no stream mantém-se durante a publicidade e as músicas, até a rádio
enviar outro.

O histórico regista o programa de cada música (`radio2spotify history`; com `-p` mostra
também a playlist). O `check` mostra os programas configurados, o programa que vem no
stream e para que playlist iria uma música nesse momento. Com `-v`, cada música mostra o
programa e como foi identificado.

## Serviço (correr sempre)

Depois de `--install` ou `--install-system`:

```bash
radio2spotify --enable-service
```

1. Se as credenciais do serviço ainda não existirem, pede o `SPOTIFY_CLIENT_ID`, o
   `SPOTIFY_CLIENT_SECRET` e o `SPOTIFY_REFRESH_TOKEN` **sem os mostrar no ecrã** (não
   ficam no histórico do terminal).
2. Guarda-os em `credentials.env`, na pasta de configuração do modo, com permissões
   `600`. Esse ficheiro é lido só pelo systemd ao arrancar o serviço — o programa em si
   nunca lê ficheiros de credenciais.
3. Ativa e arranca o serviço, que volta a arrancar sozinho quando o computador liga.

| | `--install` | `--install-system` |
|---|---|---|
| Tipo | serviço do utilizador (`systemctl --user`) | serviço do sistema |
| Credenciais | `~/.config/radio2spotify/credentials.env` (teu, 600) | `/usr/local/etc/radio2spotify/credentials.env` (root, 600) |
| Logs | `journalctl --user -u radio2spotify -f` | `journalctl -u radio2spotify -f` |
| Notas | ativa o *linger* para correr mesmo sem sessão iniciada | corre como o utilizador `radio2spotify`, com acesso de escrita só ao histórico |

Se as três variáveis já estiverem definidas no terminal (por exemplo, depois do
`eval "$(radio2spotify --env)"`), o `--enable-service` e o `--service-credentials` usam-nas
em vez de as perguntar.

Na instalação de sistema, `radio2spotify run` chamado por outro utilizador corre
automaticamente como `radio2spotify` (via `sudo`), porque é esse utilizador quem escreve o
histórico. `radio2spotify history` funciona para qualquer utilizador, só em leitura.

Mudar credenciais: `radio2spotify --service-credentials` (reinicia o serviço se estiver
ativo). Parar: `radio2spotify --disable-service`.

## Atualizar

Vai buscar a versão nova à pasta do projeto clonado:

```bash
cd <pasta do projeto>          # ex.: ~/src/radio-to-spotify
git pull
```

- **Modo local:** basta o `git pull`. Na próxima vez que correres `./radio2spotify`,
  já usa a versão nova.
- **Se já tinhas instalado com `--install` ou `--install-system`**, corre essa opção
  outra vez depois do `git pull`, para atualizar a cópia instalada:

  ```bash
  ./radio2spotify --install          # ou: ./radio2spotify --install-system
  ```

  O `git pull` só atualiza a pasta do projeto; a cópia instalada (em `~/.local` ou
  `/usr/local`) só muda quando voltas a instalar. A reinstalação substitui o programa,
  atualiza as dependências e reinicia o serviço se estiver a correr. A configuração, as
  credenciais e o histórico ficam como estavam.

Para confirmar que versão está a correr: `radio2spotify --version`.

## Docker

O `docker-compose.yml` passa as variáveis do teu ambiente para o contentor, sem as
escrever em nenhum ficheiro:

```bash
cp config.example.yaml config.yaml
set +o history          # zsh: fc -p
export SPOTIFY_CLIENT_ID='...' SPOTIFY_CLIENT_SECRET='...' SPOTIFY_REFRESH_TOKEN='...'
set -o history          # zsh: fc -P
docker compose up -d --build
docker compose logs -f
```

O `login` também pode ser feito no contentor: `docker compose run --rm radio2spotify login`.

## Como funciona

```
 ┌────────────┐   título no stream (ICY)   ┌──────────────┐   pesquisa    ┌──────────────┐
 │  Rádio     │ ─────────────────────────▶ │  "Artista -  │ ────────────▶ │   Spotify    │
 │  (stream)  │                            │   Título"    │               │   playlist   │
 └────────────┘ ── ou excerto de áudio ──▶ └──────────────┘  ◀── adiciona └──────────────┘
                   (ffmpeg + Shazam/AudD)          │
                                                   ▼
                                         histórico (SQLite): evita repetidos
```

Para cada rádio, o programa mantém **uma ligação contínua** ao stream, como um ouvinte
normal, enquanto estiver a correr:

1. **Deteta a música.** Lê o título que a rádio envia no próprio stream (metadados ICY) à
   medida que chega: no formato `"ARTISTA - TÍTULO"` ou em XML com etiquetas de artista e
   título, como fazem as rádios da Bauer Media (Smooth FM e outras). Uma música que vem
   nos metadados é tratada logo, sem esperar pela verificação seguinte. Se a rádio não
   enviar o título da música, de `interval_seconds` em `interval_seconds` reconhece os
   últimos segundos de áudio da ligação com o **Shazam** (gratuito, via
   [shazamio](https://github.com/shazamio/ShazamIO)) ou com o **AudD** (pago).
2. **Ignora a publicidade.** O áudio dos primeiros `preroll_seconds` de cada ligação e o que
   a rádio marca como publicidade nos metadados (`adw_ad`) não é usado no reconhecimento.
   Como a ligação fica aberta, a publicidade do início só passa uma vez (e de novo se a
   ligação cair e o programa voltar a ligar).
3. **Ignora o que não é música** (jingles, publicidade, nome da rádio) com expressões
   regulares configuráveis, e ignora a música se for a mesma da última vez.
4. **Procura no Spotify** e só aceita o resultado se for parecido com o que foi detetado
   (`min_match_score`), para não adicionar músicas erradas.
5. **Adiciona à playlist** (a do programa ou a por omissão), a não ser que já lá esteja.
6. **Regista tudo** num histórico SQLite (`radio2spotify history`).

A ligação contínua recebe o stream inteiro enquanto o programa corre: a 128 kbps são cerca
de 1,4 GB por dia, por rádio (o dobro a 256 kbps). Formatos que não se podem guardar aos
bocados (Ogg, HLS) continuam a ser gravados à parte em cada reconhecimento.

Cada rádio corre na sua própria thread; um erro numa rádio não afeta as outras.

## O que o servidor da rádio vê

Quando o programa se liga a um stream, o servidor da rádio recebe o mesmo que de qualquer
leitor de rádio:

- o **endereço IP** de onde vem a ligação, a hora e quanto tempo ficou ligado;
- um pedido HTTP com `User-Agent: radio-to-spotify/1.0 (+https://github.com/)`,
  `Icy-MetaData: 1` (pede os títulos no stream) e os cabeçalhos habituais (`Accept`,
  `Accept-Encoding`, `Connection`). Nos formatos gravados à parte (Ogg, HLS) quem liga é o
  `ffmpeg`, com o mesmo `User-Agent`.

Não envia contas, cookies nem nada do Spotify. Para o servidor, é um ouvinte com o nome
`radio-to-spotify` no `User-Agent` (aparece assim nas estatísticas da rádio).

## Notas

- **Reconhecimento de áudio é opcional.** Por omissão instala-se só o necessário para
  rádios que enviam o título no stream, como a Voz de Alenquer. Para rádios que não o
  enviam, usa `--with-audio` (Python 3.10+) ou `recognizer: audd`. Sem nenhum dos dois, o
  programa avisa e usa só o título do stream.
- **Shazam:** o shazamio usa um serviço não oficial do Shazam. Funciona bem para uso
  pessoal, mas pode deixar de funcionar se o Shazam mudar alguma coisa.
- **Spotify:** as apps em *Development Mode* só funcionam para até 5 utilizadores
  registados na app — chega bem para uso pessoal.
- Respeita os termos de utilização de cada rádio. Este projeto só ouve o stream público
  e não grava nem redistribui áudio (os excertos são apagados logo a seguir).

## Desenvolvimento

O código Python está em `radio_to_spotify/`; o `radio2spotify` na raiz é o lançador em
bash (modo local, instalação e serviço).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

## Licença

MIT
