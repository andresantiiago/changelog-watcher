# Configuração

🇺🇸 [English](configuration.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

Tudo pode ser gerenciado pela interface. O arquivo YAML de seed
([`config.example.yaml`](../config.example.yaml)) é opcional e serve para GitOps:
por padrão ele só cria o que ainda não existe; com `SEED_OVERWRITE=true` ele
sobrescreve os campos que declara.

### Integrações de saída

Guarde os segredos em variáveis de ambiente e use `${NOME_DA_VARIAVEL}` como o campo inteiro
na interface ou no seed. O operador vincula cada referência a uma integração e a uma origem HTTPS
(esquema, host e porta). Use `prometheus` para token, usuário ou senha do Prometheus,
`prometheus_url` para a URL dele e `webhook` para URLs de webhook. Defina cada variável referenciada.

Na atualização, mantenha as referências `${NOME_DA_VARIAVEL}` e adicione os vínculos em
`OUTBOUND_SECRET_BINDINGS`. A forma `${VAR:-default}` também exige vínculo. Guarde valores
sensíveis em variáveis de ambiente ou Secrets do Kubernetes e use apenas valores públicos como
padrão. No Helm, use os valores abaixo.

```yaml
config:
  outboundSecretBindings:
    prometheus:
      PROM_PROD_TOKEN: https://thanos.example.com
    webhook:
      SLACK_WEBHOOK_URL: https://hooks.slack.com
  outboundPrivateOrigins:
    - http://prometheus-dev.monitoring:9090
    - https://thanos.example.com
```

Adicione as origens privadas aprovadas a `OUTBOUND_PRIVATE_ORIGINS` com esquema, host e porta exatos.
O backend resolve e valida os endereços ao estabelecer cada conexão, inclusive após redirecionamentos.
Endereços de loopback, link-local e outros endereços especiais são bloqueados. Esses clientes se
conectam diretamente mesmo na presença de variáveis de proxy. Webhooks e consultas autenticadas
ao Prometheus exigem HTTPS, e consultas autenticadas sempre verificam o certificado TLS. Se precisar
de uma CA interna, use `SSL_CERT_FILE` ou `SSL_CERT_DIR`. Ao trocar a URL do Prometheus na interface,
informe novamente o token ou a senha armazenados diretamente e exibidos com máscara.

| Variável | Padrão | Descrição |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/changelog-watcher.db` | banco SQLite (único suportado); `sqlite:///:memory:` = em memória, dados perdidos ao reiniciar |
| `CONFIG_FILE` | — | YAML de seed |
| `SEED_OVERWRITE` | `false` | seed sobrescreve alterações feitas pela UI |
| `OUTBOUND_PRIVATE_ORIGINS` | — | origens HTTP(S) separadas por vírgulas com acesso a endereços privados |
| `OUTBOUND_SECRET_BINDINGS` | — | objeto JSON que vincula tipo de integração e variável de ambiente à origem HTTPS autorizada |
| `GITHUB_TOKEN` / `GITHUB_API_URL` | — / `https://api.github.com` | token e API (GitHub Enterprise); o token só é enviado a essa API (e a `raw.githubusercontent.com`), nunca ao `source_url` de uma aplicação |
| `GITLAB_TOKEN` / `GITLAB_URL` | — / `https://gitlab.com` | token e URL do GitLab; o token só é enviado a essa URL |
| `REFRESH_INTERVAL_MINUTES` | `360` | intervalo da busca automática (0 desativa); padrão, editável na página Configuração |
| `REFRESH_ON_STARTUP` | `true` | busca ao iniciar |
| `REPORT_CRON` | `0 9 * * mon` | cron do relatório semanal; padrão, editável na página Configuração |
| `REPORT_DAYS` | `7` | janela de "novas versões" do relatório |
| `REPORT_SEND_ENABLED` | `true` | envia o relatório agendado aos webhooks |
| `TZ` | `UTC` | fuso do agendador |
| `PUBLIC_URL` | — | link para a UI incluído no relatório; com OIDC, base do redirect URI (obrigatório, `https` exceto em localhost) |
| `APP_LANGUAGE` | `en` | idioma da interface, relatórios e webhooks (`en` ou `pt-BR`); padrão, editável na página Configuração |
| `MAX_RELEASE_PAGES` | `3` | páginas de 100 releases/tags buscadas por fonte |
| `EOL_ENABLED` | `true` | consulta o fim de suporte (EOL) no endoflife.date a cada atualização |
| `EOL_API_URL` | `https://endoflife.date/api` | API do endoflife.date (ou um espelho) |
| `EOL_WARNING_DAYS` | `90` | avisa "EOL próximo" quando faltam até N dias |
| `EOL_AUTO_MATCH` | `true` | sem produto informado, procura pelo nome/repositório da aplicação |
| `TOLERANCE_DAYS` / `TOLERANCE_MINORS` / `TOLERANCE_BUGFIXES` | `60` / `1` / `3` | [tolerância de desatualização](versioning.pt-BR.md#tolerância-de-desatualização); `off` desativa o critério; editável na página Configurações |
| `AUTH_USERNAME` / `AUTH_PASSWORD` | — | basic auth na UI/API (`/healthz` e `/readyz` ficam abertos); sem elas e sem OIDC a aplicação não sobe |
| `AUTH_DISABLED` | `false` | `true` roda sem autenticação quando nem Basic Auth nem OIDC estão configurados (só para testes locais) |
| `OIDC_ISSUER_URL` | — | [login SSO](authentication.pt-BR.md#login-sso-oidc--dex): issuer do provedor OIDC, exatamente como no documento de descoberta (`https`); qualquer `OIDC_*` liga o OIDC e torna obrigatórias as variáveis abaixo |
| `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | — | client OIDC registrado no provedor |
| `OIDC_SCOPES` | `openid email profile groups` | scopes pedidos, `openid` obrigatório (o Dex só envia `groups` quando pedido) |
| `OIDC_EDITOR_GROUPS` / `OIDC_VIEWER_GROUPS` | — | grupos separados por vírgula (claim `groups`) que podem editar / só ler; pelo menos um é obrigatório, quem não está em nenhum recebe 403 |
| `SESSION_SECRET` | — | chave (≥ 32 caracteres) que assina o cookie de sessão; obrigatória com OIDC |
| `SESSION_MAX_AGE_HOURS` | `12` | duração da sessão; os grupos são lidos de novo no próximo login |
| `METRICS_TOKEN` | — | bearer token exigido em `/metrics`; vazio = aberto |
| `SCHEDULER_ENABLED` | `true` | desativa o agendador interno |
| `METRICS_CACHE_SECONDS` | `30` | cache das métricas calculadas |

## Idioma

A interface, o relatório semanal, as mensagens dos webhooks e as mensagens de erro da API
estão em **inglês** (padrão) e **português do Brasil**:

- padrão da instalação: variável `APP_LANGUAGE` (`en` ou `pt-BR`; no Helm, `config.language`);
- a página **Configuração** permite trocar o idioma pela UI (o valor fica salvo no banco e tem
  prioridade sobre a variável).

Os textos do próprio chart Helm (dashboard do Grafana, notas do `helm install` e alertas do
PrometheusRule) são só em inglês. Relatórios já gerados ficam no idioma em que foram criados;
logs e descrições das métricas são sempre em inglês.
