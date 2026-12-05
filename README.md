# radio-to-spotify 📻 → 🎵

Ouve uma ou várias rádios online, deteta que música está a tocar e adiciona-a
automaticamente a uma playlist do Spotify — uma playlist por rádio.

Começou com a **Rádio Voz de Alenquer**, mas qualquer rádio com stream online serve:
basta acrescentar uma entrada ao `config.yaml`.

## Como usar (guia rápido)

Em 10 minutos, num Mac, Linux ou Raspberry Pi:

```bash
# 1. Descarregar o projeto e instalar
git clone https://github.com/josenunesmartins/radio-to-spotify.git
cd radio-to-spotify
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Criar a configuração das rádios a partir do exemplo
cp config.example.yaml config.yaml
```

3. **Criar a app no Spotify** em <https://developer.spotify.com/dashboard>
   (Redirect URI: `http://127.0.0.1:8888/callback`, API: *Web API*) e definir o
   **Client ID** e o **Client Secret** como variáveis de ambiente.
   → Passo a passo completo em [docs/spotify-app.md](docs/spotify-app.md).

```bash
export SPOTIFY_CLIENT_ID='...'
export SPOTIFY_CLIENT_SECRET='...'

# 4. Autorizar o acesso à tua conta Spotify (só uma vez).
#    No fim mostra o SPOTIFY_REFRESH_TOKEN, que defines também como variável:
python -m radio2spotify login
export SPOTIFY_REFRESH_TOKEN='...'

# 5. Confirmar que a rádio responde e ver o que está a tocar
python -m radio2spotify check

# 6. Ensaio: deteta e procura no Spotify, mas não adiciona nada
python -m radio2spotify run --once --dry-run

# 7. Arrancar a sério (Ctrl+C para parar)
python -m radio2spotify run

# Ver as últimas músicas detetadas
python -m radio2spotify history
```

8. **Deixar a correr sempre:** ver [Pôr a correr 24h por dia](#pôr-a-correr-24h-por-dia)
   (Docker ou serviço systemd).

### Comandos

| Comando | O que faz |
|---|---|
| `login` | Autoriza o acesso à tua conta Spotify e mostra o `SPOTIFY_REFRESH_TOKEN` (uma vez) |
| `check` | Testa os streams e mostra o que está a tocar em cada rádio |
| `run` | Arranca o serviço para todas as rádios ativas |
| `run --once` | Faz um único ciclo e sai |
| `run --dry-run` | Procura as músicas no Spotify mas não as adiciona |
| `run --no-spotify` | Só deteta e regista o que toca, sem usar o Spotify |
| `run -s "Nome"` | Corre só uma rádio (pode repetir-se) |
| `history [-n 50]` | Mostra as últimas músicas detetadas e o que lhes aconteceu |
| `-v` | Mais detalhe nos logs (vai antes do comando: `-v run`) |
| `-c ficheiro.yaml` | Usa outro ficheiro de configuração |

No histórico, o estado de cada música é: `added` (adicionada), `already_in_playlist`
(já lá estava), `not_found` (não encontrada no Spotify) ou `dry_run` (ensaio).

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

Para cada rádio, de X em X segundos:

1. **Deteta a música.** Primeiro tenta ler o título que a rádio envia no próprio stream
   (metadados ICY, `"ARTISTA - TÍTULO"`). É instantâneo e gratuito. Se a rádio não enviar
   título, grava um excerto com o `ffmpeg` e reconhece-o com o **Shazam** (gratuito, via
   [shazamio](https://github.com/shazamio/ShazamIO)) ou com o **AudD** (pago, com chave).
2. **Ignora o que não é música** (jingles, publicidade, nome da rádio) com expressões
   regulares configuráveis, e ignora a música se for a mesma da última vez.
3. **Procura no Spotify** e só aceita o resultado se for parecido com o que foi detetado
   (`min_match_score`), para não adicionar músicas erradas.
4. **Adiciona à playlist**, a não ser que já lá esteja.
5. **Regista tudo** num histórico SQLite (`radio2spotify history`).

Cada rádio corre na sua própria thread; um erro numa rádio não afeta as outras.

## Requisitos

- Python 3.10+
- `ffmpeg` (só necessário para o reconhecimento de áudio)
- Uma conta **Spotify Premium** — desde fevereiro de 2026, as apps em
  *Development Mode* exigem que o dono da app tenha Premium.

## Instalação

```bash
git clone https://github.com/josenunesmartins/radio-to-spotify.git
cd radio-to-spotify
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml
```

### Credenciais: só variáveis de ambiente

As credenciais **nunca** ficam guardadas em ficheiros do projeto — nem `.env`, nem
`config.yaml`, nem um ficheiro de token. O programa só as lê do ambiente:

| Variável | Obrigatória | O que é |
|---|---|---|
| `SPOTIFY_CLIENT_ID` | sim | Identificador da tua app no Spotify |
| `SPOTIFY_CLIENT_SECRET` | sim | Chave secreta da app |
| `SPOTIFY_REFRESH_TOKEN` | sim, para `run` | Autorização para mexer nas tuas playlists (dada pelo `login`) |
| `SPOTIFY_REDIRECT_URI` | não | Por omissão `http://127.0.0.1:8888/callback` |
| `AUDD_API_TOKEN` | só com `recognizer: audd` | Chave da API do AudD |
| `R2S_DATA_DIR` | não | Pasta do histórico (por omissão `./data`) |

Durante a execução, o access token do Spotify (válido ~1 hora) vive só em memória e é
renovado automaticamente a partir do `SPOTIFY_REFRESH_TOKEN`.

`python -m radio2spotify check` diz-te que variáveis estão definidas e quais faltam.

### 1. Criar a app no Spotify (uma vez)

📄 **Guia completo, campo a campo, com as permissões pedidas e a resolução de problemas:
[docs/spotify-app.md](docs/spotify-app.md)**

Resumo:

1. Vai a <https://developer.spotify.com/dashboard> e entra com a tua conta.
2. **Create app** — nome à escolha (ex.: *radio-to-spotify*).
3. Em **Redirect URIs** põe exatamente: `http://127.0.0.1:8888/callback`
4. Em **APIs used** escolhe **Web API**.
5. Define o **Client ID** e o **Client Secret** como variáveis de ambiente:
   `export SPOTIFY_CLIENT_ID='...'` e `export SPOTIFY_CLIENT_SECRET='...'`.

### 2. Fazer login (uma vez)

```bash
python -m radio2spotify login
```

Aparece um endereço: abre-o no browser (pode ser noutro computador ou no telemóvel),
autoriza, e cola aqui o endereço da página para onde foste reencaminhado (a página
`127.0.0.1` não abre — é normal). No fim, o comando mostra o refresh token — **não o
guarda em lado nenhum**. Define-o como variável de ambiente:

```bash
export SPOTIFY_REFRESH_TOKEN='...'
```

O refresh token não expira com o tempo: só precisas de repetir o `login` se revogares o
acesso, mudares o Client Secret ou o programa avisar que o Spotify emitiu um novo.

> O refresh token dá acesso às tuas playlists. Trata-o como uma palavra-passe.

Para não teres de fazer `export` sempre que abres um terminal, guarda as variáveis
no gestor de segredos que já usas (por exemplo, o Keychain do macOS:
`export SPOTIFY_CLIENT_SECRET="$(security find-generic-password -s radio2spotify-secret -w)"`)
ou no ambiente do serviço (Docker ou systemd, abaixo) — nunca num ficheiro do projeto.

### 3. Configurar as rádios

Edita o `config.yaml`. Cada rádio tem:

| Campo | O que é |
|---|---|
| `name` | Nome da rádio (único) |
| `stream_url` | Endereço do stream (procura em [dir.xiph.org](https://dir.xiph.org) ou no site da rádio) |
| `playlist` | ID da playlist, link `open.spotify.com/playlist/...`, ou **nome** (criada se não existir) |
| `source` | `auto` (título do stream, senão áudio), `metadata` ou `audio` |
| `interval_seconds` | De quanto em quanto tempo verifica (mín. 15) |
| `recognizer` | `shazam` ou `audd` |
| `ignore_patterns` | Expressões regulares de títulos a ignorar |
| `enabled` | `false` para desligar uma rádio sem a apagar |

Qualquer campo em `defaults:` aplica-se a todas as rádios. Valores `${VARIAVEL}` são lidos
de variáveis de ambiente.

### 4. Testar e arrancar

```bash
python -m radio2spotify check                 # testa streams e mostra o que está a tocar
python -m radio2spotify run --once --dry-run  # um ciclo, procura no Spotify mas não adiciona
python -m radio2spotify run                   # arranca a sério (Ctrl+C para parar)
python -m radio2spotify history               # últimas músicas detetadas
```

Opções úteis: `-s "Rádio Voz de Alenquer"` para correr só uma rádio, `-v` para mais detalhe,
`--no-spotify` para só registar o que toca, sem Spotify.

## Pôr a correr 24h por dia

Precisas de uma máquina sempre ligada: um Raspberry Pi, um mini-PC, um NAS ou uma VM
pequena na cloud. O consumo é mínimo (no modo `metadata` é praticamente zero).

### Opção A — Docker

O `docker-compose.yml` passa as variáveis do teu ambiente para o contentor, sem as
escrever em nenhum ficheiro:

```bash
export SPOTIFY_CLIENT_ID='...' SPOTIFY_CLIENT_SECRET='...' SPOTIFY_REFRESH_TOKEN='...'
docker compose up -d --build
docker compose logs -f
```

(O `login` também pode ser feito no contentor: `docker compose run --rm radio2spotify login`.)

### Opção B — systemd (Linux / Raspberry Pi)

```bash
sudo cp deploy/radio2spotify.service /etc/systemd/system/
sudo nano /etc/systemd/system/radio2spotify.service   # ajustar User e caminhos
sudo systemctl edit radio2spotify                       # definir as variáveis (ver abaixo)
sudo systemctl daemon-reload
sudo systemctl enable --now radio2spotify
journalctl -u radio2spotify -f
```

No editor do `systemctl edit` escreve as variáveis do serviço (o override fica em
`/etc/systemd/system/`, legível só pelo root, fora do projeto):

```ini
[Service]
Environment=SPOTIFY_CLIENT_ID=...
Environment=SPOTIFY_CLIENT_SECRET=...
Environment=SPOTIFY_REFRESH_TOKEN=...
```

## Adicionar uma rádio

1. Encontra o stream: [dir.xiph.org](https://dir.xiph.org), [radio-browser.info](https://www.radio-browser.info)
   ou o leitor do site da rádio (o endereço costuma acabar em `/stream`, `.mp3` ou `.aac`).
2. Acrescenta-a ao `config.yaml`.
3. `python -m radio2spotify check -s "Nome da rádio"` para confirmar.
4. Reinicia o serviço.

## Notas

- **Shazam:** o shazamio usa um serviço não oficial do Shazam. Funciona bem para uso
  pessoal, mas pode deixar de funcionar se o Shazam mudar alguma coisa; nesse caso usa
  `recognizer: audd` ou rádios com título no stream.
- **Spotify:** as apps em *Development Mode* só funcionam para até 5 utilizadores
  registados na app — chega bem para uso pessoal.
- Respeita os termos de utilização de cada rádio. Este projeto só ouve o stream público
  e não grava nem redistribui áudio (os excertos são apagados logo a seguir).

## Desenvolvimento

```bash
pip install -r requirements-dev.txt
pytest
```

## Licença

MIT
