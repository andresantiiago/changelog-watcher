# Screens

🇺🇸 English · 🇧🇷 [Português](screens.pt-BR.md)

[← Documentation](README.md)

**Applications**: the version in use in each environment, the largest pending update and
the latest version, with filters by status, environment, tag and namespace.

![Application list with the version and status in each environment](applications.png)

**Application detail**: per environment, the version in use (manual or detected via
Prometheus, with the image), the available bugfix/minor/major, how long it has been
outdated and the pending changelog; below, every published version with its notes.

![argo-cd detail with one card per environment and the release notes](application.png)

**Compare environments**: what is ahead or behind between two environments (e.g.
production × development), with the versions between them, and the version matrix of every
environment.

![production × development comparison](compare.png)

**New versions**: releases published in the last 7/14/30/90 days that are not in use yet,
with the kind of update and the version of each environment.

![New versions of the last 7 days](new-versions.png)

**Reports**: the weekly report (summary per environment, new versions and outdated
applications) with the history, the preview and the delivery to the webhooks.

![Generated weekly report](report.png)

The **Discover in the cluster** screen is in
[Helm releases and cluster discovery](detection.md#helm-releases-and-cluster-discovery). The images use
demo data; see [docs/screenshots](screenshots/README.md) to regenerate them.
