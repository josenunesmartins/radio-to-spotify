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

# 2. Criar os ficheiros de configuração a partir dos exemplos
cp config.example.yaml config.yaml
cp .env.example .env
```

3. **Criar a app no Spotify** em <https://developer.spotify.com/dashboard>
   (Redirect URI: `http://127.0.0.1:8888/callback`, API: *Web API*) e copiar o
   **Client ID** e o **Client Secret** para o ficheiro `.env`.
   → Passo a passo completo em [docs/spotify-app.md](docs/spotify-app.md).

```bash
# 4. Autorizar o acesso à tua conta Spotify (só uma vez)
python -m radio2spotify login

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
| `login` | Autoriza o acesso à tua conta Spotify e guarda o token (uma vez) |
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
cp .env.example .env
```

### 1. Criar a app no Spotify (uma vez)

📄 **Guia completo, campo a campo, com as permissões pedidas e a resolução de problemas:
[docs/spotify-app.md](docs/spotify-app.md)**

Resumo:

1. Vai a <https://developer.spotify.com/dashboard> e entra com a tua conta.
2. **Create app** — nome à escolha (ex.: *radio-to-spotify*).
3. Em **Redirect URIs** põe exatamente: `http://127.0.0.1:8888/callback`
4. Em **APIs used** escolhe **Web API**.
5. Copia o **Client ID** e o **Client Secret** para o `.env`.

### 2. Fazer login (uma vez)

```bash
python -m radio2spotify login
```

Aparece um endereço: abre-o no browser (pode ser noutro computador ou no telemóvel),
autoriza, e cola aqui o endereço da página para onde foste reencaminhado (a página
`127.0.0.1` não abre — é normal). O token fica guardado em `data/spotify-token.json`
e renova-se sozinho; não voltas a fazer login.

> O token dá acesso às tuas playlists. Não o partilhes nem o ponhas no Git
> (o `.gitignore` já exclui a pasta `data/`).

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
do ambiente / `.env`.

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

```bash
python -m radio2spotify login    # fazer o login primeiro, fora do Docker, cria data/spotify-token.json
docker compose up -d --build
docker compose logs -f
```

(Ou faz o login dentro do contentor: `docker compose run --rm radio2spotify login`.)

### Opção B — systemd (Linux / Raspberry Pi)

```bash
sudo cp deploy/radio2spotify.service /etc/systemd/system/
sudo nano /etc/systemd/system/radio2spotify.service   # ajustar User e caminhos
sudo systemctl daemon-reload
sudo systemctl enable --now radio2spotify
journalctl -u radio2spotify -f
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
