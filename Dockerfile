# Pinned digest (Dependabot updates it, see .github/dependabot.yml): reproducible build and reviewed base.
FROM python:3.15.3-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS build
WORKDIR /src
COPY pyproject.toml README.md ./
COPY changelog_watcher ./changelog_watcher
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.15.3-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATABASE_URL=sqlite:////data/changelog-watcher.db \
    PORT=8080
# Debian security fixes published after the base image; pip is not used at runtime.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /data && chown app /data
COPY --from=build /install /usr/local
USER 10001
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2)" || exit 1
ENTRYPOINT ["changelog-watcher"]
CMD ["serve"]
