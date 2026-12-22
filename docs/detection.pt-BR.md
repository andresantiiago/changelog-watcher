# Detecção de versão

🇺🇸 [English](detection.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

## Detecção da versão via Prometheus

Requer [kube-state-metrics](https://github.com/kubernetes/kube-state-metrics),
que expõe `kube_pod_container_info{namespace, pod, container, image, image_spec}`.

Em referências `tag@digest`, o `image` pode vir só como `sha256:...` (ou sem a tag). Nesse
caso vale a referência declarada em `image_spec`, e o filtro de imagem dos modos `image` e
`helm` também casa com ela. Um digest sozinho nunca é reportado como versão.

| Modo | Configuração | Consulta gerada |
|---|---|---|
| `workload` | tipo, namespace, nome, container (opcional) | `kube_pod_container_info{namespace="argocd", pod=~"argocd-server-[a-z0-9]{1,10}-[a-z0-9]{5}", container="server"}` |
| `helm` | namespace e nome do release; imagem (opcional) escolhe qual imagem define a versão (só quando escolhido explicitamente; a descoberta sugere `workload`) | pods com `app.kubernetes.io/instance=<release>` (`kube_pod_labels`); sem esse label, pods `<release>-*` |
| `image` | repositório da imagem (ou regex) e namespace opcional | `kube_pod_container_info{image=~"(.*/)?quay\.io/jetstack/cert-manager-controller(:.*\|@.*)?"}` (mais o mesmo em `image_spec` quando `image` é só o digest) |
| `query` | PromQL livre; as séries precisam do label `image` (ou `version`) | `{namespace}` e `{name}` são substituídos |

A tag da imagem vira a versão (`quay.io/argoproj/argocd:v2.9.3` → `2.9.3`). Durante
um rollout vence a imagem com mais pods. Em cada ambiente é possível sobrescrever
namespace e nome do workload, e o **seletor extra** do ambiente (ex.
`cluster="prod"`) permite usar um Thanos/Mimir com vários clusters.

O botão **Testar detecção**, na página da aplicação, mostra a consulta e o
resultado sem salvar nada.

### Sem Prometheus: API do Kubernetes, Argo CD e Flux

Por ambiente, a **Origem da versão** de uma aplicação também pode ser `API do Kubernetes`, `Argo CD`
ou `Flux`. Elas leem o cluster em que o próprio app roda (token da ServiceAccount, somente leitura),
sem precisar de Prometheus; o **modo de detecção** da aplicação precisa ser `workload` (para exibir
os campos) e o **Namespace**/**nome** (sobrescrevíveis por ambiente) apontam para o objeto:

| Origem da versão | Lê | Versão |
|---|---|---|
| `kubernetes` | Deployment/StatefulSet/DaemonSet (**Tipo de workload**) | tag da imagem do **Container** (opcional se houver só um, ou um com o nome do workload) |
| `argocd` | `Application` (`argoproj.io/v1alpha1`) | primeira versão exata entre a última entrada de `status.history` (seus `revision(s)`, depois seus `source(s)[].targetRevision`, p.ex. uma tag Git), ou, sem histórico ainda, `spec.source(s)[].targetRevision`, depois `status.sync.revision(s)`; fontes de chart Helm primeiro |
| `flux` | `HelmRelease` (`helm.toolkit.fluxcd.io/v2`) | versão do chart do último release implantado (`status.history`), senão `spec.chart.spec.version` |

Faixas (`1.2.*`), branches e commits são ignorados. O regex de **Padrão de versão** também vale.
É preciso uma ServiceAccount com RBAC somente leitura: `rbac.create=true` no chart Helm (um
ClusterRole, ou Roles nos namespaces de `rbac.namespaces`). Prefira listar os namespaces: o
ClusterRole deixa o pod ler as specs dos workloads e os Helm values do Argo CD/Flux em todos os
namespaces, e eles costumam ter segredos em texto puro. Erros (não encontrado, sem permissão, fora
de um cluster...) aparecem como erro de detecção do deployment, e **Testar detecção** funciona
igual. Com NetworkPolicies ativas, libere também o egress para o API server.

### Releases Helm e descoberta no cluster

Charts que criam vários Deployments (Argo CD: server, repo-server, controller,
redis…) viram **uma aplicação** com o modo `helm`: a versão é a imagem usada pela
maioria dos pods do release, e no empate a imagem que dá nome ao release (use
**Imagem** para fixar qual delas, ex. `quay.io/argoproj/argocd`, quando o release
roda imagens de terceiros ou sidecars).

A tela **Descobrir no cluster** consulta um namespace (ou o cluster todo) e mostra
os workloads agrupados por release:

- os releases vêm dos Secrets de armazenamento do Helm (`sh.helm.release.v1.<release>.v<rev>`,
  métrica `kube_secret_info`, exportada por padrão);
- cada pod entra no release pelo label `app.kubernetes.io/instance` ou, sem ele,
  pelo prefixo do nome. Para usar o label (e ver o `helm.sh/chart`), habilite no
  kube-state-metrics:
  `--metric-labels-allowlist=pods=[app.kubernetes.io/instance,helm.sh/chart]`;
- cada **imagem** diferente do grupo pode ser monitorada como uma aplicação própria
  (ex.: o StatefulSet do Prometheus do `kube-prometheus-stack` roda `prometheus`,
  `prometheus-config-reloader` e `thanos`): a sugestão usa o modo `workload` com o nome
  e o tipo do Deployment/StatefulSet/DaemonSet que roda a imagem (nunca o nome do release,
  que pode não bater com o nome dos pods nem com os labels), fixa o **Container** quando os
  pods têm vários containers, e a tela mostra qual aplicação já monitora cada imagem
  (inclusive projetos `helm`). A imagem principal do grupo é a da maioria dos pods; no empate,
  a que dá nome ao release/workload (`kube-prometheus-stack-prometheus` → `prometheus`);
- grupos que não são um release Helm, mas pertencem a um, aparecem logo abaixo dele com
  **parte de &lt;release&gt;**: pods criados por um operador com o próprio label de
  instância (`kube-prometheus-stack-prometheus`, `…-alertmanager`) e cujo nome começa
  pelo release, ou pods com label `app.kubernetes.io/part-of`/`release` apontando para
  ele (inclua esses labels no allowlist acima para usá-los). Workloads de subcharts
  mostram o próprio `helm.sh/chart`.

![Descoberta do kube-prometheus-stack: uma linha por imagem e os releases do operator ligados ao release Helm](pt-BR/discover.png)

**Monitorar** abre o formulário já preenchido; informe de onde vêm as releases:
repositório GitHub/GitLab, CHANGELOG, repositório Helm ou a URL de uma **página
web** (fonte `webpage`: toda versão encontrada no texto vira uma release; use o
**padrão de tag** para ignorar versões de outros softwares citadas na página e a
**URL do CHANGELOG** para trazer notas e datas).

Sem repositório informado, o formulário **sugere as fontes mais prováveis** (o link
**sugerir fonte**, automático ao vir da descoberta). Clique numa delas para preencher o
formulário. As sugestões vêm, nesta ordem, de:

1. label `org.opencontainers.image.source` da imagem, lido do registry com pull anônimo:
   o repositório oficial, quando a imagem o publica. Só registries públicos são consultados
   (Docker Hub, ghcr.io, quay.io, gcr.io, registry.k8s.io, public.ecr.aws, mcr.microsoft.com,
   registry.gitlab.com, docker.elastic.co), para a API não acessar hosts da rede interna;
2. imagem de registry interno (ex.: `registry.intranet/nginx:1.30.0`): procura a imagem pública
   da qual ela é mirror, com a mesma tag (ou digest), e usa o label dela ou a imagem do Docker
   Hub / Quay.io / ghcr.io. Tenta, nesta ordem: o registry original quando ele está no caminho
   (`harbor.corp/proxy/quay.io/org/app` → `quay.io/org/app`), `ghcr.io` e Docker Hub com os
   dois últimos segmentos do caminho, e as imagens do Docker Hub com o mesmo nome que sejam
   oficiais ou tenham ao menos 100 mil pulls;
3. imagem no `ghcr.io` → repositório GitHub de mesmo nome;
4. [Artifact Hub](https://artifacthub.io): repositórios Helm com um chart de mesmo nome,
   comparando pelo `appVersion` (oficiais ou com ao menos 5 estrelas);
5. imagem no Docker Hub (fonte `dockerhub`), no quay.io (fonte `quay`) ou no ghcr.io (fonte
   `ghcr`, inclusive caminhos aninhados como `org/repo/imagem`);
6. busca no GitHub por repositórios com o mesmo nome e ao menos 50 estrelas, por estrelas (use
   `GITHUB_TOKEN` para não esbarrar no limite de 10 buscas/min sem autenticação).

Artifact Hub e GitHub são buscados pelo nome do chart (label `helm.sh/chart`), pelo nome da
imagem e pelo nome da aplicação, nesta ordem: o nome da imagem diz o que roda mesmo quando o
workload tem outro nome (`frontend` rodando `nginx`).

Cada consulta é independente e tem até 15 s: se uma falhar (sem internet, imagem privada,
limite da API), só aparecem menos sugestões, e a falha fica nos logs (WARNING). A API é
`GET /api/suggest-source?name=&image=&chart=`.
