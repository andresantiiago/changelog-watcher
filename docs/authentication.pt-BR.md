# Autenticação

🇺🇸 [English](authentication.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

## Login SSO (OIDC / Dex)

Além do Basic Auth, a UI pode autenticar pelo provedor OIDC (Authorization Code com PKCE).
Testado com o [Dex](https://dexidp.io); qualquer provedor com
`/.well-known/openid-configuration` deve funcionar.

- Abrir a UI sem sessão redireciona para o provedor; chamadas à API sem sessão recebem `401`
  (sem redirect). A sessão é um cookie assinado (`HttpOnly`, `Secure`, `SameSite=Lax`) válido
  por `SESSION_MAX_AGE_HOURS`, então a UI precisa ser servida por HTTPS.
- Membros de `OIDC_EDITOR_GROUPS` podem alterar tudo; membros de `OIDC_VIEWER_GROUPS` só leem
  (qualquer método além de `GET`/`HEAD`/`OPTIONS` recebe `403`, e a UI esconde os botões de
  edição). Os demais são recusados após o login.
- *Sair* (barra superior) encerra a sessão local e, se o provedor publicar um
  `end_session_endpoint`, a dele também (o Dex não tem: só a sessão local termina). Esse
  redirect envia `client_id`, não `id_token_hint` (provedores que exigem mantêm a sessão deles).
- A sessão é um cookie assinado sem estado: sair não revoga cópias já emitidas, que valem até
  `SESSION_MAX_AGE_HOURS`. Trocar o `SESSION_SECRET` encerra todas as sessões.
- O Basic Auth continua valendo junto com o OIDC para scripts e clientes da API (envie as
  credenciais direto: com OIDC ligado não há desafio Basic). `/healthz`, `/readyz` e `/metrics`
  se comportam como antes (`/metrics` só verifica o `METRICS_TOKEN`).

Client estático na config do Dex (`redirectURIs` = `PUBLIC_URL` + `/auth/callback`):

```yaml
staticClients:
  - id: changelog-watcher
    name: Changelog Watcher
    secret: <segredo aleatório longo>   # o mesmo em OIDC_CLIENT_SECRET
    redirectURIs:
      - https://changelog.example.com/auth/callback
```

Os grupos vêm do connector do Dex (ex.: GitHub `org:time`, grupos LDAP); as senhas estáticas
do Dex não têm grupos. No Helm, o Basic Auth continua sendo o padrão e o `values.yaml` traz o
bloco `auth.oidc` comentado: descomente e preencha:

```yaml
config:
  publicUrl: https://changelog.example.com
auth:
  enabled: false                 # true mantém o Basic Auth também (para clientes da API)
  oidc:
    enabled: true
    issuerUrl: https://dex.example.com/dex
    clientId: changelog-watcher
    existingSecret: changelog-watcher-oidc   # chaves OIDC_CLIENT_SECRET e SESSION_SECRET
    editorGroups: ["minha-org:plataforma"]
    viewerGroups: ["minha-org:devs"]
```

Sem `existingSecret`, informe `auth.oidc.clientSecret`; o chart guarda no Secret dele e gera o
`SESSION_SECRET` (mantido nos upgrades via `lookup`). Com Argo CD/GitOps ou `helm template`, o
`lookup` vem vazio e esse `SESSION_SECRET` muda a cada sync (derrubando todas as sessões): use
`existingSecret`, obrigatório também com `secrets.create=false` ou `secrets.existingSecret`. O
pod precisa alcançar o `issuerUrl`: com `networkPolicy.internet` ligada, um Dex dentro do
cluster (IP privado) fica bloqueado.

## Criando os tokens

Forneça os tokens por variáveis de ambiente ou por um Secret do Kubernetes. Para usar
`${NOME}` como token do Prometheus na interface ou no seed, vincule a variável à origem
HTTPS do Prometheus. [Configuração das integrações](configuration.pt-BR.md#integrações-de-saída)

**`GITHUB_TOKEN`** — evita o limite de 60 requisições/hora da API e permite ler repositórios privados.

1. GitHub → *Settings* → *Developer settings* → *Personal access tokens* → *Fine-grained tokens* → *Generate new token*.
2. Defina uma validade e, em *Repository access*, escolha *Public repositories (read-only)*. Para
   repositórios privados, selecione-os e conceda a permissão *Contents: Read-only*.
3. Copie o token (`github_pat_…`) e exporte `GITHUB_TOKEN`. Um token *classic* sem nenhum escopo
   também funciona para repositórios públicos (para privados, use o escopo `repo`).
4. GitHub Enterprise: gere o token na sua instância e configure também `GITHUB_API_URL` (o token só
   vai para essa URL; o `source_url` de uma aplicação nunca recebe o token).

**`GITLAB_TOKEN`** — GitLab → *Preferences* → *Access Tokens* (ou *Settings → Access Tokens* de um
projeto/grupo) com o escopo `read_api`. Para instalações próprias, configure `GITLAB_URL`.

**Token do Prometheus** (campo *token* de um ambiente com autenticação `bearer`) — só é necessário se o
Prometheus/Thanos estiver atrás de autenticação. Use um token de leitura da sua infraestrutura, por exemplo:

- Prometheus exposto por um proxy com ServiceAccount (OpenShift, oauth2-proxy):
  `kubectl create token <serviceaccount> -n <namespace> --duration=8760h`, com permissão apenas de leitura/consulta.
- Serviços gerenciados (Grafana Cloud, Thanos/Mimir com gateway): o API token de leitura do próprio serviço.

Um Prometheus sem autenticação (ex.: kube-prometheus-stack acessado dentro do cluster) usa `none` e não precisa de token.
