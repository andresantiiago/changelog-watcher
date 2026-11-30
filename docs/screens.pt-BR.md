# Telas

🇺🇸 [English](screens.md) · 🇧🇷 Português

[← Documentação](README.pt-BR.md)

**Aplicações**: versão em uso em cada ambiente, a maior atualização pendente e a versão
mais recente, com filtros por status, ambiente, tag e namespace.

![Lista de aplicações com a versão e o status em cada ambiente](pt-BR/applications.png)

**Detalhe da aplicação**: por ambiente, a versão em uso (manual ou detectada via
Prometheus, com a imagem), o bugfix/minor/major disponível, há quanto tempo está
atrasada e o changelog pendente; abaixo, todas as versões publicadas com as notas.

![Detalhe do argo-cd com um cartão por ambiente e as notas das versões](pt-BR/application.png)

**Comparar ambientes**: o que está à frente ou atrás entre dois ambientes (ex.:
produção × desenvolvimento), com as versões entre eles, e a matriz de versões de
todos os ambientes.

![Comparação produção × desenvolvimento](pt-BR/compare.png)

**Novas versões**: releases publicadas nos últimos 7/14/30/90 dias que ainda não
estão em uso, com o tipo de atualização e a versão de cada ambiente.

![Novas versões dos últimos 7 dias](pt-BR/new-versions.png)

**Relatórios**: o relatório semanal (resumo por ambiente, novas versões e aplicações
desatualizadas) com o histórico, a prévia e o envio aos webhooks.

![Relatório semanal gerado](pt-BR/report.png)

A tela **Descobrir no cluster** está em
[Releases Helm e descoberta no cluster](detection.pt-BR.md#releases-helm-e-descoberta-no-cluster). As
imagens usam dados de demonstração; veja [docs/screenshots](screenshots/README.pt-BR.md)
para regerá-las.
