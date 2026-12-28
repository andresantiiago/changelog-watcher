# Classificação de versões

🇺🇸 [English](versioning.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

## Como as versões são classificadas

Para cada implantação (aplicação × ambiente) o watcher pega todas as versões
publicadas (pre-releases ignoradas, a menos que habilitado) e calcula:

| Campo | Significado | Exemplo (em uso 1.1.3) |
|---|---|---|
| **bugfix** | maior versão com o mesmo `major.minor` | 1.1.7 |
| **minor** | maior versão com o mesmo `major` e `minor` maior | 1.3.1 |
| **major** | maior versão com `major` maior | 2.0.0 |
| **status** | o maior salto disponível: `up_to_date`, `tolerated`, `patch`, `minor`, `major` ou `unknown` | `major` |
| **atrasada há** | dias desde a publicação da primeira versão mais nova que a em uso | 200 dias |
| **libyears** | anos entre a publicação da versão em uso e a da mais recente ([libyear](https://libyear.com)) | 1,1 |

Por ambiente, o dashboard, o relatório e o Grafana mostram a **média** de libyears por implantação
(só as que têm libyears calculado), para que ambientes com mais aplicações não pareçam mais antigos só
por terem mais itens. A soma continua exposta em `environment_libyears_total`.

Versões maiores muito mais antigas que outra menor são ignoradas (em todo lugar: status,
métricas, comparação entre ambientes e lista de versões): uma versão sai quando todas as versões
iguais ou maiores que ela foram publicadas mais de 2 anos antes de alguma versão menor. Ex.: o
CoreDNS tem a tag `11.0.0` de 2016, enquanto a linha atual é a 1.15 (2026); ela não aparece como
major. Linhas antigas ainda mantidas (PostgreSQL 13 com patches depois do 14.0) continuam valendo,
porque há versões maiores recentes.

O status é exclusivo (cada implantação conta uma vez, pelo maior salto), mas o
dashboard também mostra quantas implantações têm *algum* bugfix/minor/major
pendente — uma app em `major` pode ter também um bugfix na sua linha.

Tags como `v1.2.3`, `release-1.2.3`, `chart-1.2.3` e imagens como
`1.25.3-alpine` são normalizadas. Número único com zero à esquerda (`v011`, `007`) não é
versão: é contador de build (as tags de 2016 do CoreDNS) e seria lido como major 11. Use **padrão de tag** (regex) para filtrar
tags de monorepos e **esquema de versão `major.bugfix`** para projetos como o
PostgreSQL, em que `16.2 → 16.9` é bugfix.

Sem padrão de tag, tags que nomeiam um chart Helm (`helm-chart-4.15.1`) são ignoradas quando o
repositório também tem outras tags de versão (`controller-v1.15.1`); um repositório só de chart as mantém.

### Tolerância de desatualização

Manter tudo na última versão raramente é viável. Uma implantação atrás só por bugfix ou minor, e
dentro de **todos** os limites definidos, fica com status `tolerated` ("dentro da tolerância") e
não é contada como desatualizada (dashboard, relatório, webhooks, métricas de atraso). Um major
pendente é sempre desatualização. Cada critério é opcional (`off` na variável, ou campo vazio na
página Configurações, desativa):

| Critério | Comparado com | Variável | Padrão |
|---|---|---|---|
| máx. de dias desatualizada | dias desde a primeira versão mais nova | `TOLERANCE_DAYS` | `60` |
| máx. de minors atrás | linhas minor mais novas no mesmo major (`1.1 → 1.3` = 2) | `TOLERANCE_MINORS` | `1` |
| máx. de bugfixes atrás | versões de bugfix mais novas no mesmo `major.minor` | `TOLERANCE_BUGFIXES` | `3` |

As variáveis são o padrão, editável na página Configurações (Helm: `config.tolerance`). Cada
aplicação pode ter seus próprios limites; campo vazio usa o valor global. Sem nenhum critério
definido a tolerância fica desligada. `app_update_level` mantém a atualização pendente (1 bugfix,
2 minor), enquanto `app_info{status="tolerated"}` e `environment_apps{status="tolerated"}` marcam as
toleradas; `environment_up_to_date_ratio` continua contando só `up_to_date`.

## Fim de suporte (EOL)

A cada atualização o watcher consulta o [endoflife.date](https://endoflife.date) e avisa quando o
ciclo da versão em uso já perdeu suporte (**EOL atingido**) ou perde em até `EOL_WARNING_DAYS`
dias (**EOL próximo**, 90 por padrão ≈ 3 meses).

- **Produto**: campo *Produto no endoflife.date* da aplicação (`eol_product` no seed), o
  identificador usado na URL do site (`postgresql`, `kubernetes`, `redis`, `nodejs`…). Vazio, com
  `EOL_AUTO_MATCH=true`, procura o nome da aplicação e o nome do repositório/imagem/chart na lista
  de produtos (com alguns apelidos: `postgres` → `postgresql`, `node` → `nodejs`, `k8s` →
  `kubernetes`…). `none` desativa a verificação para a aplicação.
- **Ciclo**: o ciclo mais específico que é prefixo da versão em uso (`1.29.3` → `1.29`,
  PostgreSQL `13.4` → `13`). Versão sem ciclo correspondente fica sem informação de EOL.
- Fontes `helm_index` sem *Comparar pelo appVersion* não entram na busca automática: a versão do
  chart não é a do produto (informe o produto só se as versões coincidirem).
- Onde aparece: tabela "Fim de suporte (EOL)" no dashboard, selo **EOL próximo/atingido** na lista
  de aplicações (com filtro), linha "Fim de suporte" no detalhe, seção no relatório semanal e nas
  mensagens dos webhooks (que passam a contar como "algo desatualizado" para `only_outdated`),
  métricas `app_eol_*` / `environment_apps_eol`, painel no Grafana e alertas
  `ChangelogWatcherEndOfLifeSoon` / `ChangelogWatcherEndOfLifeReached` no PrometheusRule.

Com NetworkPolicies, o endoflife.date precisa do egress para a internet
(`networkPolicy.internet.enabled`); sem acesso, a aplicação continua funcionando e o erro aparece
no detalhe da aplicação.
