# Desenvolvimento

🇺🇸 [English](development.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

```bash
pytest -q
pytest -q --cov    # testes com cobertura (mínimo no pyproject.toml)
ruff check . && ruff format --check . && mypy
```

```bash
helm lint charts/changelog-watcher
```

Textos novos voltados ao usuário são escritos em inglês, com a tradução pt-BR: no backend,
envolva-os em `_()` e inclua-os em `changelog_watcher/i18n.py`; na UI, use `t()` e inclua-os em
`frontend/static/i18n.js` (`tests/test_i18n.py` confere os dois catálogos). A
documentação é mantida nos dois idiomas (`README.md`/`README.pt-BR.md` e `docs/*.md`/`docs/*.pt-BR.md`).

### Versionamento e releases

A imagem da aplicação e o chart Helm têm **versões separadas**, cada uma com seu padrão de tag:

| Componente | Muda quando alterar | Tag e release | Arquivos atualizados |
|---|---|---|---|
| Imagem | `changelog_watcher/`, `Dockerfile`, `.dockerignore`, `pyproject.toml` | `vX.Y.Z` + imagem no GHCR | `version` do `pyproject.toml`, `appVersion` do `Chart.yaml` |
| Chart Helm + frontend | `charts/changelog-watcher/`, `frontend/` (com a UI) | `chart-vX.Y.Z` + imagem do frontend `vX.Y.Z` no GHCR | `version` do `Chart.yaml` |

Uma nova imagem muda o `appVersion` (a imagem padrão do chart), então também gera uma versão
do chart: patch, se o chart em si não mudou. A UI sai com o chart, na imagem do frontend com a
versão do chart como tag: uma mudança só de UI gera versão do chart e imagem do frontend, nunca
imagem do backend, então o upgrade do chart reinicia só os pods do frontend. Documentação,
testes e CI **não geram versão**:
as mudanças dos READMEs e de `docs/` esperam a próxima release de imagem ou chart e entram nas
notas dela. As tags `vX.Y.Z` anteriores à separação valiam para os dois; o chart parte
delas até existir a primeira `chart-vX.Y.Z`.

Versões usam `vX.Y.Z` (com `v`) no `Chart.yaml`, nas tags, na imagem e na release. O
`pyproject.toml` segue o padrão do pip, sem `v` (`X.Y.Z`, rc como `X.Y.ZrcN`).

Todo PR roda o workflow `ci` (testes, dashboard e Helm); o resultado de cada teste aparece no
resumo da execução no GitHub Actions e num comentário no PR (atualizado a cada push). Cada merge na `main` roda o workflow `release`, que
primeiro executa o `ci` e só então, para cada componente que mudou desde a sua última tag:

1. o Copilot CLI lê as mudanças do componente (commits, arquivos e diff, mais os READMEs e `docs/`)
   e escreve até 3 tópicos descrevendo o que mudou (as notas da release);
2. a versão vem do **nome da branch do PR**:
   - `release-vX.Y.Z` (ex.: `release-v1.2.0`): a release é `vX.Y.Z` para a imagem e
     `chart-vX.Y.Z` para o chart. O workflow falha se `vX.Y.Z` não for maior que a última tag da
     imagem; se o chart já estiver nela ou acima, o chart recebe um patch;
   - qualquer outra branch (ou push direto) é **bugfix**: a última tag recebe um patch, a não ser
     que o arquivo do componente (`pyproject.toml`/`appVersion` para a imagem, `version` do
     `Chart.yaml` para o chart) ou, só na imagem, uma tag `vX.Y.Z-rcN` tenha uma versão maior
     (vale a maior, sempre sem o sufixo `-rcN`: `v0.2.0-rc3` → `v0.2.0`);
3. se o `pyproject.toml` ou o `Chart.yaml` ficaram desatualizados, o workflow faz o commit
   corrigindo (`chore(release): vX.Y.Z, chart-vX.Y.Z [skip ci]`);
4. cria as tags; para a imagem publica `ghcr.io/andresantiiago/changelog-watcher` com as tags
   `vX.Y.Z`, `vX.Y`, `latest` e `sha-<commit>`; para o chart publica
   `ghcr.io/andresantiiago/changelog-watcher-frontend` com a versão do chart (sem `chart-`) e
   `latest`; e cria as releases no GitHub com a descrição
   do Copilot (ou os assuntos dos commits do componente desde a última tag dele, se o
   Copilot falhar). A release do chart não é marcada como
   "Latest".

Durante o desenvolvimento, criar uma tag `vX.Y.Z-rcN` (ex.: `git tag v0.2.0-rc1 && git push origin v0.2.0-rc1`)
publica a imagem `vX.Y.Z-rcN` (sem mexer em `latest`) e uma pre-release no GitHub, sem
commit na `main`. No merge seguinte a release sai como `vX.Y.Z`. Uma tag rc não publica imagem
do frontend.

O chart usa `appVersion` como tag da imagem, então cada versão do chart aponta para a
imagem mais recente na data da release dele. O workflow usa o secret `GH_TOKEN`: um token fine-grained com
**Contents** (escrita, para o commit e as tags) e **Copilot Requests**. O primeiro push de
`ghcr.io/andresantiiago/changelog-watcher-frontend` cria um pacote privado: uma vez, torne-o
público e vincule-o ao repositório (configurações do pacote no GitHub).
