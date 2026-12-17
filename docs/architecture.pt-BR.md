# Arquitetura

🇺🇸 [English](architecture.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

## Arquitetura

```
changelog_watcher/
  sources/      fontes de releases (github, gitlab, helm, dockerhub, quay, ghcr, changelog, página web)
  prometheus.py detecção da versão em uso via kube_pod_container_info
  kube.py       detecção via API do Kubernetes (imagem do workload, Argo CD, Flux)
  versioning.py parsing de versões e classificação bugfix/minor/major
  analysis.py   status por implantação, resumos, comparação entre ambientes
  refresh.py    pipeline: detecção → releases → EOL → snapshot diário → alertas
  eol.py        fim de suporte via endoflife.date
  report.py     relatório (dados + Markdown)
  i18n.py       idioma (inglês/português) e catálogo de mensagens do backend
  webhooks.py   formatos Slack/Teams/Discord/Google Chat/genérico
  alerts.py     alertas imediatos após cada atualização (major, segurança, atraso)
  metrics.py    collector Prometheus
  auth.py       Basic Auth, login OIDC e cookie de sessão
  api.py        API REST (FastAPI)
frontend/       imagem nginx que serve a UI e faz proxy da API
  static/       UI (HTML/JS/CSS, sem build; textos em i18n.js)
charts/
  changelog-watcher/        chart Helm (dashboard do Grafana em dashboards/)
```

Um snapshot diário por ambiente alimenta os gráficos de evolução da UI; no
Grafana o histórico vem do próprio Prometheus.

## Limitações conhecidas

- **Docker Hub** e **Quay.io** não informam a data de publicação original da tag, só
  a do último push — imagens reconstruídas (ex.: correções de CVE) podem ter datas
  mais recentes. Sem `tag_pattern`, só tags de versão "puras" são consideradas
  (variações como `-alpine` são ignoradas; a versão em uso `1.25.3-alpine` vira
  `1.25.3`).
- No **Quay.io**, só repositórios públicos são suportados (sem token).
- **ghcr.io** (fonte `ghcr`): só imagens públicas (pull anônimo; o `GITHUB_TOKEN` não é enviado).
  `repository` é `org/app` ou aninhado (`org/repo/imagem`), com ou sem `ghcr.io/`. O registry não
  informa a data das tags nem as ordena das mais novas para as mais antigas: todas as tags são
  lidas (até 30 páginas de 1000, não `MAX_RELEASE_PAGES`; o corte é registrado nos logs como
  WARNING), e cada atualização data até 25 das versões mais novas sem data pelo campo `created`
  da imagem (builds reproduzíveis podem não ter). Sem `tag_pattern`, só tags de versão "puras"
  são consideradas, como acima.
- A API do GitHub sem token permite 60 requisições/hora — configure `GITHUB_TOKEN`.
- Fontes paginadas (`MAX_RELEASE_PAGES`) só olham as N×100 versões mais recentes.
  Versões em uso muito antigas podem ficar sem data (libyears não calculado).
- As migrações de banco só adicionam colunas novas; não há remoção/renomeação.
