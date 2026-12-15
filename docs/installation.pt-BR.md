# Instalação

🇺🇸 [English](installation.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

## Atualização para v1.3.1

**Mudança incompatível nas integrações de saída.** Antes da atualização, autorize as origens
privadas usadas pela instalação e vincule cada referência a segredo à origem HTTPS correspondente.
Webhooks e endpoints autenticados do Prometheus passam a exigir HTTPS. O Prometheus autenticado
também exige um certificado de servidor válido. [Configuração das integrações](configuration.pt-BR.md#integrações-de-saída)

## Local

Requer Python 3.15+.

```bash
pip install -e ".[dev]"
```

```bash
AUTH_USERNAME=admin AUTH_PASSWORD=change-me CONFIG_FILE=config.example.yaml changelog-watcher serve
```

Isso sobe só o backend: a API em http://localhost:8080 e a documentação dela em `/docs`. A UI
fica na imagem do frontend (nginx, `frontend/`), que faz proxy da API para o backend.

Backend e UI com Docker (UI em http://localhost:8080, backend direto em
http://localhost:8081):

```bash
AUTH_PASSWORD=change-me docker compose up --build   # user admin
```

Comandos avulsos (úteis em CronJobs):

```bash
changelog-watcher refresh
```

```bash
changelog-watcher report --send
```

## Kubernetes (Helm)

```bash
helm install changelog-watcher charts/changelog-watcher -n changelog-watcher --create-namespace -f meus-valores.yaml
```

Exemplo de `meus-valores.yaml`:

```yaml
config:
  language: pt-BR                     # padrão: en
  publicUrl: https://changelog-watcher.empresa.com
  reportCron: "0 9 * * mon"
  timezone: America/Sao_Paulo
  outboundPrivateOrigins: [http://prometheus-dev.monitoring:9090]
  outboundSecretBindings:
    prometheus:
      PROM_PROD_TOKEN: https://thanos.empresa.com
    webhook:
      SLACK_WEBHOOK_URL: https://hooks.slack.com

ingress:
  enabled: true
  className: nginx
  hosts:
    - host: changelog-watcher.empresa.com
      paths: [{path: /, pathType: Prefix}]

secrets:
  values:
    GITHUB_TOKEN: ghp_xxx              # evita o limite de 60 req/h da API do GitHub
    PROM_PROD_TOKEN: xxx
    SLACK_WEBHOOK_URL: https://hooks.slack.com/services/...

metrics:
  serviceMonitor: {enabled: true, labels: {release: kube-prometheus-stack}}
  prometheusRule: {enabled: true}

grafana:
  dashboard: {enabled: true}           # ConfigMap para o sidecar do Grafana

seed:
  environments:
    - name: desenvolvimento
      prometheus_url: http://prometheus-dev.monitoring:9090
    - name: producao
      prometheus_url: https://thanos.empresa.com
      prometheus_auth: bearer
      prometheus_token: ${PROM_PROD_TOKEN}
  projects:
    - name: argo-cd
      repository: argoproj/argo-cd
      detection_mode: workload
      workload_namespace: argocd
      workload_name: argocd-server
      deployments: {desenvolvimento: {}, producao: {}}
  webhooks:
    - name: slack
      kind: slack
      url: ${SLACK_WEBHOOK_URL}
```

O chart cria o workload (StatefulSet ou Deployment, ver abaixo), Service, Secret, ConfigMap
do seed, o [frontend](#frontend-ui-em-deployment-próprio) e o Ingress (os dois ligados por
padrão) e, opcionalmente, ServiceMonitor, PrometheusRule, NetworkPolicies e o ConfigMap do
dashboard.

A UI/API exige Basic Auth por padrão (`auth.enabled: true`). Sem `auth.password` nem
`auth.existingSecret`, o chart gera uma senha aleatória no Secret (mantida nos upgrades); o
comando para lê-la aparece nas notas do `helm install`. Use TLS no Ingress (`ingress.tls`,
`ingress.ingressRoute.tls` ou o listener HTTPS do Gateway): a senha vai em cada requisição. Para
SSO, veja [Login SSO (OIDC / Dex)](authentication.pt-BR.md#login-sso-oidc--dex) (`auth.oidc`).

### Ingress, IngressRoute ou HTTPRoute

`ingress.type` escolhe como a UI é exposta (com `ingress.enabled: true`); `ingress.hosts`
(caminhos `Prefix` ou `Exact`) e `ingress.annotations` valem para os três:

| `ingress.type` | Recurso | Valores específicos |
|---|---|---|
| `ingress` (padrão) | Ingress `networking.k8s.io/v1` | `ingress.className`, `ingress.tls` |
| `ingressroute` | IngressRoute do Traefik `traefik.io/v1alpha1` | `ingress.ingressRoute.entryPoints`, `.middlewares`, `.tls` (ex.: `{secretName: cw-tls}` ou `{certResolver: letsencrypt}`) |
| `httproute` | HTTPRoute do Gateway API `gateway.networking.k8s.io/v1` | `ingress.httpRoute.parentRefs` (obrigatório; o TLS fica no listener do Gateway) |

```yaml
ingress:
  enabled: true
  type: httproute
  hosts:
    - host: changelog-watcher.example.com
      paths: [{path: /, pathType: Prefix}]
  httpRoute:
    parentRefs: [{name: public, namespace: gateway-system, sectionName: https}]
```

- Anotações do controlador de Ingress (`traefik.ingress.kubernetes.io/*`, `cert-manager.io/*`)
  não valem para IngressRoute nem HTTPRoute: configure entry points, TLS e middlewares em
  `ingress.ingressRoute`, e o TLS no Gateway.
- IngressRoute: defina `entryPoints` (ex.: `[websecure]`) junto com `tls`; vazio significa todos
  os entry points do Traefik, inclusive HTTP puro. O `PathPrefix` do Traefik é prefixo de texto
  (`/api` também casa `/apiary`).
- HTTPRoute: aponte `sectionName` (ou `port`) para o listener HTTPS, senão a rota também se liga
  aos listeners HTTP. Cada host ganha seu próprio HTTPRoute com seus caminhos.
- Os dois aceitam só caminhos `Prefix`/`Exact`, e hosts/caminhos não podem ter crases.

### NetworkPolicies

Para clusters que bloqueiam tráfego por padrão, há três flags independentes
(todas desligadas por padrão):

| Flag | Libera |
|---|---|
| `networkPolicy.frontend.enabled` | frontend <-> backend: ingress no backend a partir dos pods do frontend e egress do frontend para o backend (exige `frontend.enabled`) |
| `networkPolicy.prometheus.enabled` | ingress do namespace do Prometheus (scrape do `/metrics`) e egress para ele (consultas, porta `9090` por padrão) |
| `networkPolicy.internet.enabled` | egress para a internet pública (`0.0.0.0/0` menos as redes privadas (RFC 1918) e link-local/metadata da nuvem `169.254.0.0/16` em `except`): fontes de releases, webhooks e Prometheus/Thanos externos |

> **O chart não libera DNS.** As três flags restringem o egress: com qualquer uma ligada, outra
> policy do seu cluster precisa liberar o DNS, senão os nomes não resolvem (com `frontend` ligada,
> o nginx dele nem sobe). **Upgrade com qualquer uma delas já ligada:** os charts anteriores
> liberavam a porta 53, então garanta antes que essa policy exista.

```yaml
networkPolicy:
  frontend:
    enabled: true
  prometheus:
    enabled: true
    namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: monitoring}}
    allowIngressFrom:                  # quem mais acessa a UI, ex.: o ingress controller
      - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: ingress-nginx}}
  internet:
    enabled: true
```

> Com `networkPolicy.prometheus` ligada o pod do backend só aceita conexões do Prometheus, dos
> pods do frontend e de `allowIngressFrom`: com `frontend.enabled=false`, sem incluir o ingress
> controller, a API fica inacessível pelo Ingress.
>
> `networkPolicy.frontend` também restringe o ingress do backend: sozinha, ela bloqueia o scrape
> direto do `/metrics` pelo Prometheus e qualquer outro acesso direto ao backend (ex.: um Ingress
> seu apontando para ele), a menos que `networkPolicy.prometheus` ou outra policy libere.

O banco é sempre SQLite (não há suporte a banco externo) e o modo é escolhido em
`persistence.type`:

| `persistence.type` | Workload | Dados ao reiniciar o pod |
|---|---|---|
| `pvc` (padrão) | StatefulSet com PVC em `/data` (`1Gi`, StorageClass `gp3`) | **mantidos** |
| `inMemory` | Deployment sem volume | **perdidos**: o estado volta a ser só o do `seed`; o que foi feito pela UI, histórico e relatórios somem |

Use `inMemory` apenas para testes (é o que o `values-kind.yaml` usa). O PVC sobrevive a um
`helm uninstall`; o tamanho/StorageClass não muda depois de criado (o `volumeClaimTemplates`
do StatefulSet é imutável), então para crescer edite o PVC diretamente. Para usar um PVC já
existente, informe `persistence.existingClaim`.

> O agendador (atualização e relatório) e o SQLite rodam dentro do processo, por isso o
> chart sempre cria **1 réplica**.

### Frontend (UI em Deployment próprio)

A UI roda num Deployment próprio (`<release>-frontend`, nginx não-root, imagem
`ghcr.io/andresantiiago/changelog-watcher-frontend`), então uma mudança só de UI não reinicia o
backend (agendador e SQLite). Ele vem ligado por padrão; o backend serve só `/api`, `/auth`,
`/metrics` e `/docs`, então `frontend.enabled: false` deixa a API sem UI. Com o Ingress ligado,
também exige `metrics.token`, já que o `/metrics` do backend ficaria atrás do Ingress.

```yaml
frontend:
  enabled: true
  replicas: 1
```

- O nginx serve `/` e `/static/` e faz proxy de **todos os outros caminhos** (`/api`, `/docs`,
  `/openapi.json`, `/healthz`...) para o Service do backend, menos `/metrics` (404: o
  ServiceMonitor raspa o backend direto). O Ingress aponta para o
  Service do frontend e, sem Ingress, basta um port-forward para ele:
  `kubectl -n changelog-watcher port-forward svc/changelog-watcher-frontend 8080:80`. A UI chama
  a API na mesma origem, sem CORS.
- A UI pede o mesmo Basic Auth da API: o nginx confere cada requisição no backend
  (`auth_request`) antes de servir os arquivos.
- Headers: `Content-Security-Policy` (só na UI), `X-Content-Type-Options`, `X-Frame-Options` e
  `Referrer-Policy: same-origin` em todas as respostas; os arquivos da UI são revalidados a cada
  carga (`no-cache` + ETag, já que os nomes dos arquivos não têm hash). As probes usam
  `/frontend-healthz`, respondido só pelo nginx.
- A imagem do frontend sai com o chart: a tag padrão é a versão do chart (`frontend.image.tag`),
  ver [Versionamento e releases](development.pt-BR.md#versionamento-e-releases).
- O chart não restringe o ingress do frontend: qualquer pod alcança a UI/API por ele (ainda com
  autenticação). Com `networkPolicy.frontend` ou `networkPolicy.prometheus` ligada, o chart libera
  os pods do frontend até o backend, então o ingress controller só precisa alcançar o frontend.
  Com default-deny de egress, ligue `networkPolicy.frontend` (e libere o DNS com uma policy sua);
  com default-deny de ingress, crie uma policy sua para o tráfego até o frontend.

### Imagens, labels e annotations dos pods

As duas imagens vêm de `global.image` (`ghcr.io` + `andresantiiago/changelog-watcher`; o
frontend acrescenta `-frontend`). `image.registry`/`image.repository` (backend) e
`frontend.image.registry`/`frontend.image.repository` os sobrescrevem; as tags têm como padrão o
`appVersion` (backend) e a `version` (frontend) do chart. Labels e annotations dos pods ficam em
`global.*` (todos os pods) e em `backend.*`/`frontend.*`; o valor do componente prevalece na
mesma chave, e as labels de seletor (`app.kubernetes.io/name`, `app.kubernetes.io/instance`)
nunca são sobrescritas. **Breaking (upgrades):** os `podLabels`/`podAnnotations` da raiz não existem mais (use `backend.*`),
o `image.repository` não inclui mais o registry (mova-o para `image.registry`), `frontend` e
`ingress` vêm ligados por padrão, e o Ingress exige autenticação. Chaves antigas, registry dentro
do `image.repository` e Ingress sem auth falham a renderização com uma mensagem.

```yaml
global:
  image:
    registry: registry.example.com       # mirror das duas imagens
  podLabels: {team: platform}
backend:
  podAnnotations: {backup.velero.io/backup-volumes: data}
frontend:
  podLabels: {tier: web}
```

## Cluster kind local (imagem local)

Constrói as duas imagens, carrega no nó do kind e instala com
[`charts/values-kind.yaml`](../charts/values-kind.yaml) (Prometheus do próprio cluster, imagens
locais, `pullPolicy: Never`, Ingress pelo Traefik):

```bash
make build kind-load KIND_CLUSTER=lab   # nome do seu cluster kind
helm upgrade --install changelog-watcher charts/changelog-watcher \
  -n changelog-watcher --create-namespace -f charts/values-kind.yaml
kubectl -n changelog-watcher port-forward svc/changelog-watcher-frontend 8080:80   # http://localhost:8080
```

Após mudar o código: rode de novo `make build kind-load`, e reinicie com
`kubectl -n changelog-watcher rollout restart deploy/changelog-watcher` (backend) ou
`deploy/changelog-watcher-frontend` (UI).
