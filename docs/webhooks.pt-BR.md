# Webhooks, alertas e relatório

🇺🇸 [English](webhooks.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

## Webhooks

| Tipo | Formato enviado |
|---|---|
| `slack` | `{"text": …}` com mrkdwn |
| `teams` | Adaptive Card (Workflows / Power Automate) |
| `discord` | `{"content": …}`, quebrado em mensagens de até 2000 caracteres |
| `google_chat` | `{"text": …}` |
| `generic` | `{"event": "changelog_watcher.report", "markdown": …, "report": {…}}` com todos os dados |

Cada webhook pode ser limitado a alguns ambientes e configurado para só enviar
quando houver aplicações desatualizadas. O relatório contém: resumo por
ambiente, novas versões da semana (marcadas pelo impacto em relação ao que está
implantado), aplicações desatualizadas com bugfix/minor/major disponíveis,
fim de suporte (EOL), aplicações sem versão identificada e diferenças entre ambientes. Relatórios
ficam salvos e podem ser baixados em Markdown.

### Alertas imediatos

Além do relatório semanal, cada webhook pode ativar alertas verificados ao fim de cada
atualização (todos desligados por padrão):

| Campo | Alerta quando |
|---|---|
| `alert_major` | existe uma nova versão major para o que está implantado |
| `alert_security` | uma versão mais nova que a implantada menciona `security`, `CVE-…` ou `vulnerab…` no título ou nas notas |
| `alert_overdue_days` | a aplicação está desatualizada (bugfix/minor/major, fora da tolerância) há mais de N dias |

Cada alerta é enviado uma vez por webhook, implantação (aplicação × ambiente) e versão: uma nova
major ou uma versão mais recente alerta de novo. Os alertas de uma mesma atualização vão numa
única mensagem; uma entrega com falha é repetida na atualização seguinte. O tipo `generic` recebe
`{"event": "changelog_watcher.alert", "markdown": …, "alerts": [{"rule", "project", "environment",
"current_version", "version", "url", …}]}`. A regra de segurança procura palavras-chave nas notas
da versão, então depende de o projeto escrevê-las.
