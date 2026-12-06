# Criar a app no Spotify

O radio-to-spotify precisa de autorização para mexer nas tuas playlists. O Spotify
dá essa autorização a "apps" registadas no portal de programadores. É gratuito, faz-se
uma única vez e demora uns 5 minutos.

No fim vais ter três valores — o **Client ID**, o **Client Secret** e o **refresh
token** — que defines como **variáveis de ambiente**. O programa não lê credenciais de
nenhum ficheiro (nem `.env`, nem `config.yaml`) e não grava o token em disco.

## Antes de começar

- **Precisas de Spotify Premium.** Desde fevereiro de 2026, as apps em
  *Development Mode* (o modo em que fica uma app pessoal) só funcionam se o dono da
  app tiver uma subscrição Premium ativa. Se a subscrição terminar, a app deixa de
  funcionar até voltares a subscrever.
- Usa a **mesma conta** onde queres que as playlists fiquem.

## Passo a passo

### 1. Entrar no portal de programadores

1. Abre <https://developer.spotify.com/dashboard>.
2. Entra com a tua conta Spotify.
3. Se for a primeira vez, aceita os *Spotify Developer Terms* e confirma o email
   se o Spotify o pedir (sem email confirmado não é possível criar apps).

### 2. Criar a app

Clica em **Create app** e preenche:

| Campo | O que pôr |
|---|---|
| **App name** | `radio-to-spotify` (ou outro nome qualquer) |
| **App description** | Por exemplo: `Adiciona a playlists as músicas que tocam na rádio` |
| **Website** | Pode ficar vazio |
| **Redirect URIs** | `http://127.0.0.1:8888/callback` — escreve-o exatamente assim e clica em **Add** |
| **Which API/SDKs are you planning to use?** | Marca **Web API** |

Aceita os termos e clica em **Save**.

> **Atenção ao Redirect URI.** Tem de ser exatamente igual ao que o programa usa
> (por omissão `http://127.0.0.1:8888/callback`, ou o da variável
> `SPOTIFY_REDIRECT_URI` se a definires), incluindo `http`, a porta `8888` e o `/callback` sem barra
> no fim. O Spotify já não aceita `localhost`: usa `127.0.0.1`.
> Esse endereço não precisa de existir nem de ter nada a correr — serve apenas para o
> Spotify te devolver o código de autorização no passo de login.

### 3. Copiar o Client ID e o Client Secret

1. Na página da app, abre **Settings**.
2. Copia o **Client ID**.
3. Clica em **View client secret** e copia o **Client Secret**.

> O **Client Secret** é uma palavra-passe. Não o escrevas em ficheiros do projeto nem o
> publiques. Se achares que ficou exposto, em **Settings** podes gerar um novo
> (**Rotate client secret**) e repetir o passo seguinte.

### 4. Definir as credenciais e fazer o login

No terminal — na pasta do projeto ou, se instalaste com `--install` /
`--install-system`, em qualquer pasta:

```bash
eval "$(./radio2spotify --env)"      # instalado: eval "$(radio2spotify --env)"
```

O programa pergunta cada valor **sem o mostrar no ecrã**:

1. `SPOTIFY_CLIENT_ID` — cola o Client ID.
2. `SPOTIFY_CLIENT_SECRET` — cola o Client Secret.
3. `SPOTIFY_REFRESH_TOKEN` — na primeira vez **deixa em branco e carrega Enter**, para
   fazer o login:
   - aparece um endereço: abre-o no browser — pode ser noutro computador ou no
     telemóvel;
   - entra no Spotify (se ainda não estiveres) e clica em **Agree** para autorizar o
     acesso às playlists;
   - o browser vai tentar abrir `http://127.0.0.1:8888/callback?code=...` e mostrar um
     erro de página não encontrada. **É normal;**
   - copia o endereço completo dessa página (a barra de endereço inteira) e cola-o no
     terminal.

No fim aparece `Login feito como: <o teu nome>` e as três variáveis ficam **definidas
neste terminal**. Nada é guardado em ficheiros e no histórico do terminal fica só a linha
`eval "$(radio2spotify --env)"`, sem os valores.

> **Porquê o `eval`?** Um programa não consegue alterar as variáveis do terminal que o
> chamou. O `--env` faz as perguntas e entrega os valores ao `eval`, que os define no
> terminal atual (bash ou zsh). Sem o `eval`, o programa recusa-se a mostrar os valores.

Se correres `radio2spotify login` ou `radio2spotify run` sem as variáveis definidas, o
programa também as pergunta, mas aí valem **só para essa execução**.

Guarda o refresh token num sítio seguro (gestor de palavras-passe): nas próximas vezes
basta colá-lo quando for pedido, sem repetir o login.

#### Alternativa: definir as variáveis à mão

Se preferires usar `export`, **começa por desligar o histórico do terminal**, para que
os valores não fiquem gravados em texto simples no `~/.bash_history` / `~/.zsh_history`:

**bash** (Linux, Raspberry Pi):

```bash
set +o history                                  # 1. desliga o histórico
export SPOTIFY_CLIENT_ID='o_teu_client_id'
export SPOTIFY_CLIENT_SECRET='o_teu_client_secret'
export SPOTIFY_REFRESH_TOKEN='o_teu_refresh_token'
set -o history                                  # 2. volta a ligá-lo
```

**zsh** (terminal por omissão do macOS):

```zsh
fc -p                                           # 1. histórico temporário, só em memória
export SPOTIFY_CLIENT_ID='o_teu_client_id'
export SPOTIFY_CLIENT_SECRET='o_teu_client_secret'
export SPOTIFY_REFRESH_TOKEN='o_teu_refresh_token'
fc -P                                           # 2. descarta-o e volta ao normal
```

Depois confirma com `history | tail -5` que as linhas com os valores não aparecem.

> Não uses `HISTSIZE=0` para isto: no bash apaga também o histórico da sessão e, ao
> fechar o terminal, pode deixar o `~/.bash_history` vazio. `set +o history` (bash) e
> `fc -p` (zsh) só pausam a gravação.

#### Como funciona a autenticação

| Valor | Para que serve | Onde vive |
|---|---|---|
| Client ID + Client Secret | Identificam a app perante o Spotify | Variáveis de ambiente |
| Refresh token | Autorização permanente para mexer nas tuas playlists | Variável de ambiente `SPOTIFY_REFRESH_TOKEN` |
| Access token | Usado em cada pedido; expira ao fim de ~1 hora | Só em memória, renovado sozinho |

O refresh token não expira com o tempo. Só precisas de repetir o `login` se revogares o
acesso, mudares o Client Secret, ou se o programa avisar nos logs que o Spotify emitiu
um refresh token novo.

#### Onde pôr as variáveis para não as escrever sempre

Nunca num ficheiro do projeto. Algumas opções:

- **Docker:** exporta-as no terminal antes de `docker compose up`; o
  `docker-compose.yml` passa-as ao contentor.
- **Serviço** (depois de `--install` ou `--install-system`):
  `radio2spotify --enable-service` pede as três variáveis sem as mostrar e guarda-as
  num ficheiro com permissões 600 que só o systemd lê ao arrancar o serviço. Para as
  mudar: `radio2spotify --service-credentials`.
- **macOS:** guarda-as no Keychain e lê-as quando precisas. Com `-w` no fim e sem
  valor, o `security` pede o segredo sem o mostrar, por isso ele nunca chega ao
  histórico:

  ```zsh
  # guardar (uma vez por variável; pede o valor)
  security add-generic-password -a "$USER" -s radio2spotify-client-id -w
  security add-generic-password -a "$USER" -s radio2spotify-client-secret -w
  security add-generic-password -a "$USER" -s radio2spotify-refresh-token -w

  # carregar no terminal (estas linhas não têm segredos, podem ficar no histórico)
  export SPOTIFY_CLIENT_ID="$(security find-generic-password -s radio2spotify-client-id -w)"
  export SPOTIFY_CLIENT_SECRET="$(security find-generic-password -s radio2spotify-client-secret -w)"
  export SPOTIFY_REFRESH_TOKEN="$(security find-generic-password -s radio2spotify-refresh-token -w)"
  ```

- **Gestor de palavras-passe com CLI** (1Password `op`, Bitwarden `bw`, etc.):
  `export SPOTIFY_CLIENT_SECRET="$(op read 'op://Pessoal/radio2spotify/secret')"`.

Para confirmar o que está definido: `radio2spotify check`.

### 5. Confirmar

```bash
radio2spotify run --once --dry-run
```

Deves ver a música que está a tocar e a indicação de que *seria adicionada*. Se
aparecer, está tudo ligado.

## Permissões pedidas

A app pede apenas acesso às playlists:

| Permissão | Para quê |
|---|---|
| `playlist-read-private` | Encontrar a playlist pelo nome e ver o que já lá está (para não duplicar) |
| `playlist-modify-public` | Adicionar músicas a playlists públicas |
| `playlist-modify-private` | Adicionar músicas a playlists privadas e criar a playlist se não existir |

Não tem acesso ao teu histórico, aos teus dados de pagamento nem ao que estás a ouvir.
Podes revogar o acesso a qualquer momento em
<https://www.spotify.com/account/apps/>.

## Usar com outra conta Spotify

Em *Development Mode*, só o dono da app e até **5 utilizadores** registados podem usá-la.
Para outra pessoa usar a tua app:

1. Na página da app, abre **User Management**.
2. Adiciona o nome e o **email da conta Spotify** dessa pessoa.
3. Essa pessoa faz o seu próprio `login` e usa o seu próprio `SPOTIFY_REFRESH_TOKEN`
   (por exemplo, com a sua própria instalação `--install`).

Em alternativa, cada pessoa cria a sua própria app seguindo este guia.

## Problemas comuns

| Mensagem | Causa e solução |
|---|---|
| `INVALID_CLIENT: Invalid redirect URI` | O Redirect URI registado na app não é `http://127.0.0.1:8888/callback` (ou o valor de `SPOTIFY_REDIRECT_URI`). Confirma os dois, carácter a carácter. |
| `INVALID_CLIENT: Invalid client` | `SPOTIFY_CLIENT_ID` errado ou com espaços a mais. |
| `invalid_client` ao trocar o código | `SPOTIFY_CLIENT_SECRET` errado, ou foi renovado no portal. Copia-o de novo. |
| `O SPOTIFY_REFRESH_TOKEN não é válido` | O acesso foi revogado ou o Client Secret mudou. Abre um terminal novo e corre `eval "$(radio2spotify --env)"` com o token em branco. |
| `403` ao adicionar músicas ou criar a playlist | A conta dona da app não tem Premium ativo, ou estás a usar uma conta que não está em **User Management**. |
| `faltam variáveis de ambiente do Spotify (e não há terminal para as perguntar)` | O programa correu sem terminal (serviço, cron, Docker) e sem as variáveis. No serviço: `radio2spotify --service-credentials`; no Docker: define-as antes do `docker compose up`. |
| `Falta a variável de ambiente ...` | A variável não está definida. Num terminal, `eval "$(radio2spotify --env)"` pergunta-a. `check` mostra as que faltam. |
| Falta `SPOTIFY_REFRESH_TOKEN` | Corre `eval "$(radio2spotify --env)"` e deixa o token em branco para fazer o login. |
| `429` / `QUOTA_EXCEEDED` | Demasiados pedidos. Aumenta o `interval_seconds` no `config.yaml`. |

## Ligações úteis

- Painel de apps: <https://developer.spotify.com/dashboard>
- Documentação da Web API: <https://developer.spotify.com/documentation/web-api>
- Alterações de fevereiro de 2026 (Premium obrigatório em Development Mode):
  <https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide>
- Gerir as apps com acesso à tua conta: <https://www.spotify.com/account/apps/>
