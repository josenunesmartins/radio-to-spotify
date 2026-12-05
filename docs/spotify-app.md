# Criar a app no Spotify

O radio-to-spotify precisa de autorização para mexer nas tuas playlists. O Spotify
dá essa autorização a "apps" registadas no portal de programadores. É gratuito, faz-se
uma única vez e demora uns 5 minutos.

No fim vais ter dois valores — o **Client ID** e o **Client Secret** — que ficam no
ficheiro `.env` do projeto.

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

> **Atenção ao Redirect URI.** Tem de ser exatamente igual ao do ficheiro `.env`
> (`SPOTIFY_REDIRECT_URI`), incluindo `http`, a porta `8888` e o `/callback` sem barra
> no fim. O Spotify já não aceita `localhost`: usa `127.0.0.1`.
> Esse endereço não precisa de existir nem de ter nada a correr — serve apenas para o
> Spotify te devolver o código de autorização no passo de login.

### 3. Copiar o Client ID e o Client Secret

1. Na página da app, abre **Settings**.
2. Copia o **Client ID**.
3. Clica em **View client secret** e copia o **Client Secret**.
4. Cola os dois no ficheiro `.env` do projeto:

```dotenv
SPOTIFY_CLIENT_ID=o_teu_client_id
SPOTIFY_CLIENT_SECRET=o_teu_client_secret
SPOTIFY_REDIRECT_URI=http://127.0.0.1:8888/callback
```

> O **Client Secret** é uma palavra-passe. Não o publiques, não o ponhas no
> `config.yaml` e não faças commit do `.env` (o `.gitignore` do projeto já o exclui).
> Se achares que ficou exposto, em **Settings** podes gerar um novo
> (**Rotate client secret**) e atualizar o `.env`.

### 4. Fazer o login

No terminal, dentro da pasta do projeto:

```bash
python -m radio2spotify login
```

1. O comando mostra um endereço. Abre-o no browser — pode ser noutro computador ou
   no telemóvel.
2. Entra no Spotify (se ainda não estiveres) e clica em **Agree** para autorizar o
   acesso às playlists.
3. O browser vai tentar abrir `http://127.0.0.1:8888/callback?code=...` e mostrar um
   erro de página não encontrada. **É normal.**
4. Copia o endereço completo dessa página (a barra de endereço inteira) e cola-o no
   terminal.

Se correr bem, aparece `Login feito como: <o teu nome>`. O token fica guardado em
`data/spotify-token.json` e renova-se automaticamente — não precisas de repetir este
passo, a não ser que apagues esse ficheiro ou revogues o acesso.

### 5. Confirmar

```bash
python -m radio2spotify run --once --dry-run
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
3. Essa pessoa faz o seu próprio `login` (com um `.env` e uma pasta `data/` próprios).

Em alternativa, cada pessoa cria a sua própria app seguindo este guia.

## Problemas comuns

| Mensagem | Causa e solução |
|---|---|
| `INVALID_CLIENT: Invalid redirect URI` | O Redirect URI no `.env` não é igual ao registado na app. Confirma os dois, carácter a carácter. |
| `INVALID_CLIENT: Invalid client` | Client ID errado ou com espaços a mais no `.env`. |
| `invalid_client` ao trocar o código | Client Secret errado, ou foi renovado no portal. Copia-o de novo. |
| `403` ao adicionar músicas ou criar a playlist | A conta dona da app não tem Premium ativo, ou estás a usar uma conta que não está em **User Management**. |
| `Faltam SPOTIFY_CLIENT_ID e SPOTIFY_CLIENT_SECRET` | O ficheiro `.env` não existe ou não está na pasta do projeto. Faz `cp .env.example .env` e preenche-o. |
| `Ainda não há login no Spotify` | Corre `python -m radio2spotify login`. |
| `429` / `QUOTA_EXCEEDED` | Demasiados pedidos. Aumenta o `interval_seconds` no `config.yaml`. |

## Ligações úteis

- Painel de apps: <https://developer.spotify.com/dashboard>
- Documentação da Web API: <https://developer.spotify.com/documentation/web-api>
- Alterações de fevereiro de 2026 (Premium obrigatório em Development Mode):
  <https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide>
- Gerir as apps com acesso à tua conta: <https://www.spotify.com/account/apps/>
