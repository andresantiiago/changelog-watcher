"""Decide the next image and chart versions and sync pyproject.toml and Chart.yaml.

Two components, each with its own tag and only its own files:

- **image** (``changelog_watcher/``, ``Dockerfile``, ``.dockerignore``, ``pyproject.toml``): tag
  ``vX.Y.Z``, GHCR image and release; updates the pyproject.toml ``version`` (PEP 440, no ``v``)
  and the Chart.yaml ``appVersion``.
- **chart** (``charts/changelog-watcher/`` and ``frontend/``, which holds the UI): tag ``chart-vX.Y.Z``,
  release and the frontend image with the chart version (the chart's default frontend tag); updates
  the Chart.yaml ``version``. So a UI-only change neither builds a backend image nor restarts it.
  A new image changes ``appVersion`` (the chart's default image), so it also bumps the chart
  (patch, if the chart itself didn't change).

Everything else (docs, tests, CI) never releases: README and ``docs/`` go into the next
release's notes. Before the split, ``vX.Y.Z`` tags covered both; with no ``chart-v*`` tag
yet, the chart starts from the last ``vX.Y.Z``.

``--changes``: writes ``changes-<component>.txt`` (commits, files and truncated diff since
the component's last tag) for each changed component, which Copilot summarizes into
``copilot-<component>.txt`` (release notes). Writes ``any=true|false`` to $GITHUB_OUTPUT.

Merge to main (no argument), for each changed component; $HEAD_BRANCH is the PR's branch:
1. Branch ``release-vX.Y.Z``: the version is ``vX.Y.Z``. The image fails if it is not above the
   last final tag; the chart then just bumps the patch.
2. Any other branch (or a direct push): bugfix. If the declared version (pyproject.toml/``appVersion``
   for the image, Chart.yaml ``version`` for the chart) or, for the image only, that of a
   ``vX.Y.Z-rcN`` tag is above the last final tag, use the highest of them, always without the
   suffix: the merge to main is the final version (v0.2.0-rc3 -> v0.2.0). Otherwise bump the patch.

Image release candidate tag (argument ``vX.Y.Z-rcN``): only validates and writes that version
to the image files, so it reports the right version (no commit).

Writes ``app_version``, ``chart_version`` (frontend image tag), ``chart_tag``, ``changed``,
``prerelease``, ``app_notes`` and ``chart_notes`` to $GITHUB_OUTPUT (or stdout); empty version = no
release. Without Copilot notes,
the notes are the subjects of the component's commits since its last tag (``--generate-notes``
would start from the previous release by date, which may belong to the other component).
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / "pyproject.toml"
CHART = ROOT / "charts/changelog-watcher/Chart.yaml"
PATHS = {  # git pathspecs: what releases and goes into the notes
    "app": ("changelog_watcher", "Dockerfile", ".dockerignore", "pyproject.toml"),
    "chart": ("charts/changelog-watcher", "frontend"),
}
LABELS = {"app": "application image", "chart": "Helm chart and frontend image (UI)"}
DOC_PATHS = ("README.md", "README.pt-BR.md", "docs")
CHART_TAG = "chart-"
SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
RC = re.compile(r"^v?(\d+\.\d+\.\d+)-?rc\.?\d+$")  # v0.2.0-rc1, 0.2.0rc1 (PEP 440)
RELEASE_BRANCH = re.compile(r"^release-(v\d+\.\d+\.\d+)$")
MAX_CHANGES = 60_000  # fits in a command-line argument (128 KiB limit)


def parse(text: str | None) -> tuple[int, int, int] | None:
    m = SEMVER.match((text or "").strip().removeprefix(CHART_TAG))
    return tuple(int(x) for x in m.groups()) if m else None


def base(text: str | None) -> tuple[int, int, int] | None:
    """Final version of a vX.Y.Z or vX.Y.Z-rcN."""
    m = RC.match((text or "").strip())
    return parse(m.group(1) if m else text)


def fmt(v: tuple[int, int, int]) -> str:
    return "v" + ".".join(map(str, v))


def read_ai(text: str) -> str:
    """Copilot answer -> notes (no code fences)."""
    return "\n".join(ln for ln in text.strip().splitlines() if not ln.strip().startswith("```")).strip()


def release_branch() -> str | None:
    """vX.Y.Z of a PR from ``release-vX.Y.Z``; None for other branches (bugfix)."""
    m = RELEASE_BRANCH.match(os.environ.get("HEAD_BRANCH", ""))
    return m.group(1) if m else None


def next_version(declared: list[str], last_tag: str | None, rc_tags: list[str] = ()) -> str:
    last = parse(last_tag)
    rc_bases = [base(t) for t in rc_tags if RC.match(t)]
    ahead = [v for v in [*map(base, declared), *rc_bases] if v and (last is None or v > last)]
    if ahead:
        v = max(ahead)
    elif last is None:
        v = (0, 1, 0)
    else:
        v = (last[0], last[1], last[2] + 1)
    return fmt(v)


def _set(path: Path, pattern: str, value: str) -> bool:
    text = path.read_text()
    new = re.sub(pattern, lambda m: m.group(1) + value + m.group(2), text, count=1, flags=re.M)
    if new != text:
        path.write_text(new)
    return new != text


def pep440(version: str) -> str:
    """v0.2.0-rc1 -> 0.2.0rc1 (pip's canonical form)."""
    return re.sub(r"-?rc\.?", "rc", version.removeprefix("v"))


def sync_files(app_version: str = "", chart_version: str = "") -> bool:
    changed = False
    if app_version:
        changed |= _set(PYPROJECT, r'^(version\s*=\s*")[^"]*(")', pep440(app_version))
        changed |= _set(CHART, r'^(appVersion:\s*")[^"]*(")', app_version)
    if chart_version:
        changed |= _set(CHART, r"^(version:\s*)\S+()", chart_version)
    return changed


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def last_final_tag(prefix: str = "") -> str | None:
    finals = [t for t in _git("tag", "--list", f"{prefix}v*", "--merged", "HEAD").split() if parse(t)]
    return max(finals, key=parse) if finals else None


def last_tags() -> dict[str, str | None]:
    app = last_final_tag()
    return {"app": app, "chart": last_final_tag(CHART_TAG) or app}  # old vX.Y.Z tags covered both


def _since(tag: str | None) -> str:
    return tag or _git("rev-list", "--max-parents=0", "HEAD").split()[0]  # 1st release: since the 1st commit


def changed(component: str, tag: str | None) -> bool:
    return bool(_git("diff", "--name-only", _since(tag), "HEAD", "--", *PATHS[component]))


def commit_log(component: str, tag: str | None, fmt: str = "%B") -> str:
    return _git("log", f"--format={fmt}", f"{tag}..HEAD" if tag else "HEAD", "--", *PATHS[component])


def write_changes() -> bool:
    any_changes = False
    for component, tag in last_tags().items():
        if not changed(component, tag):
            continue
        any_changes = True
        start, paths = _since(tag), (*PATHS[component], *DOC_PATHS)
        text = (
            f"Component: {LABELS[component]}\n\n"
            f"Commits since {tag or 'the start'}:\n{_git('log', '--format=- %s%n%b', f'{start}..HEAD', '--', *paths)}\n\n"
            f"Changed files:\n{_git('diff', '--stat', start, 'HEAD', '--', *paths)}\n\n"
            f"Diff:\n{_git('diff', start, 'HEAD', '--', *paths)}"
        )
        Path(f"changes-{component}.txt").write_text(text[:MAX_CHANGES])
    return any_changes


def _declared() -> dict[str, list[str]]:
    chart = CHART.read_text()
    py = re.search(r'^version\s*=\s*"([^"]*)"', PYPROJECT.read_text(), re.M)
    app = re.search(r'^appVersion:\s*"?([^"\s]+)', chart, re.M)
    ver = re.search(r"^version:\s*(\S+)", chart, re.M)
    return {"app": [m.group(1) for m in (py, app) if m], "chart": [ver.group(1)] if ver else []}


def _ai(component: str) -> str:
    d = os.environ.get("AI_DIR")
    path = d and Path(d, f"copilot-{component}.txt")
    return read_ai(path.read_text()) if path and path.exists() else ""


def plan() -> dict[str, str]:
    """Versions (empty = no release) and notes of each component since its last tag."""
    declared, tags, release = _declared(), last_tags(), release_branch()
    out = {"app_version": "", "chart_version": "", "app_notes": "", "chart_notes": ""}
    if changed("app", tags["app"]):
        if release and tags["app"] and parse(release) <= parse(tags["app"]):
            sys.exit(f"branch release-{release}: the version must be above the last tag {tags['app']}")
        rc_tags = [] if release else _git("tag", "--list", "v*").split()  # rc may be off main (squash)
        out["app_version"] = next_version([release] if release else declared["app"], tags["app"], rc_tags)
        out["app_notes"] = _ai("app") or commit_log("app", tags["app"], "- %s")
    chart_changed = changed("chart", tags["chart"])
    if chart_changed or out["app_version"]:
        notes = (_ai("chart") or commit_log("chart", tags["chart"], "- %s")) if chart_changed else ""
        out["chart_version"] = next_version([release] if release else declared["chart"], tags["chart"])
        if out["app_version"]:
            notes = f"{notes}\n- Update the default image (appVersion) to {out['app_version']}".strip()
        out["chart_notes"] = notes
    return out


def _emit(text: str) -> None:
    if gh := os.environ.get("GITHUB_OUTPUT"):
        with open(gh, "a") as f:
            f.write(text)
    sys.stdout.write(text)


def main(argv: list[str]) -> None:
    if argv[:1] == ["--changes"]:
        return _emit(f"any={str(write_changes()).lower()}\n")
    if argv:  # build of an image release candidate tag
        if not argv[0].startswith("v") or not RC.match(argv[0]):
            sys.exit(f"invalid tag: {argv[0]} (expected vX.Y.Z-rcN)")
        notes = _ai("app") or commit_log("app", last_final_tag(), "- %s")
        result = {"app_version": argv[0], "chart_version": "", "app_notes": notes, "chart_notes": ""}
        prerelease = True
    else:
        result, prerelease = plan(), False
    changed_files = sync_files(result["app_version"], result["chart_version"])
    chart_tag = CHART_TAG + result["chart_version"] if result["chart_version"] else ""
    out = (
        f"app_version={result['app_version']}\nchart_version={result['chart_version']}\nchart_tag={chart_tag}\n"
        f"changed={str(changed_files).lower()}\nprerelease={str(prerelease).lower()}\n"
    )
    for key in ("app_notes", "chart_notes"):
        eof = f"EOF_{secrets.token_hex(8)}"
        out += f"{key}<<{eof}\n{result[key]}\n{eof}\n"
    _emit(out)


if __name__ == "__main__":
    main(sys.argv[1:])
