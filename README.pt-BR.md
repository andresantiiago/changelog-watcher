# Changelog Watcher

🇺🇸 [English](README.md) · 🇧🇷 Português

> [!NOTE]
> **Criado inteiramente por IA.** O Changelog Watcher foi criado inteiramente por uma IA, o
> [Claude](https://claude.ai) (Anthropic): código, testes, chart Helm, dashboard do Grafana e
> documentação. Leve isso em conta ao utilizá-lo e revise-o antes de colocá-lo em produção.

Acompanha os changelogs/releases de uma lista de aplicações, compara com a versão
que está rodando em cada ambiente e avisa o que precisa ser atualizado.

- **Fontes de releases**: GitHub Releases/Tags, GitLab Releases/Tags, repositórios
  Helm (`index.yaml`), Docker Hub, Quay.io e ghcr.io (repositórios públicos), arquivos
  `CHANGELOG.md` ou qualquer **página web** que liste as versões.
- **Versão em uso** informada manualmente ou **descoberta pelo Prometheus**
  (imagem do Deployment/StatefulSet/DaemonSet via kube-state-metrics), inclusive
  agrupando **todos os workloads de um release Helm** como uma única aplicação.
- **Descoberta no cluster**: lista o que roda num namespace agrupado por release
  Helm (com os releases criados por operadores ligados ao release pai) e cria uma
  aplicação por imagem com um clique (modo `workload`, com o nome do seu
  Deployment/StatefulSet/DaemonSet), apontando para o repositório ou site de releases.
- **Vários ambientes** (dev, homologação, produção…), cada um com seu Prometheus,
  e **comparação de versões entre ambientes**.
- Para cada aplicação/ambiente: **bugfix** mais recente da linha em uso
  (estou na 1.1.3 e existe a 1.1.7), **minor** e **major** mais recentes.
- **Dashboard web**: % do ambiente atualizado, quantas aplicações estão atrás por
  bugfix/minor/major, há quanto tempo, libyears e a evolução ao longo do tempo.
- **Fim de suporte (EOL)** do ciclo em uso, consultado no [endoflife.date](https://endoflife.date),
  com aviso quando falta pouco (90 dias por padrão).
- **Relatório semanal** enviado por webhook (Slack, Microsoft Teams, Discord,
  Google Chat ou JSON genérico), e **alertas imediatos** para nova major, correção de
  segurança ou atraso longo.
- **Métricas Prometheus** em `/metrics`, **dashboard do Grafana** e **chart Helm**
  inclusos.
- Interface, relatórios e webhooks em **inglês** (padrão) ou **português** (ver [Idioma](docs/configuration.pt-BR.md#idioma)).

![Dashboard: % atualizado, pendências por bugfix/minor/major, atraso e evolução por ambiente](docs/pt-BR/dashboard.png)

## Início rápido

**Kubernetes (Helm)**, com o chart em [`charts/changelog-watcher`](charts/changelog-watcher):

```bash
helm install changelog-watcher charts/changelog-watcher -n changelog-watcher --create-namespace -f my-values.yaml
```

As notas do `helm install` mostram a URL e como ler a senha do Basic Auth gerada. Sem Ingress,
faça port-forward do frontend:
`kubectl -n changelog-watcher port-forward svc/changelog-watcher-frontend 8080:80`. Veja
[Instalação](docs/installation.pt-BR.md#kubernetes-helm) para um `my-values.yaml` completo.

**Docker Compose** (UI em http://localhost:8080, backend direto em http://localhost:8081):

```bash
AUTH_PASSWORD=change-me docker compose up --build   # user admin
```

## Documentação

A documentação completa (instalação, configuração, detecção, versões, webhooks, métricas,
autenticação, arquitetura, desenvolvimento) está em [`docs/`](docs/README.pt-BR.md).
