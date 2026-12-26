FROM docker:29-cli AS docker_cli
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.15-slim-bookworm

COPY --from=docker_cli /usr/local/bin/docker /usr/local/bin/docker
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HA_SMOKETEST_CONTAINER=1
WORKDIR /opt/runner
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY ha_smoketest/ ha_smoketest/
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --no-editable --group docker --no-cache --no-python-downloads
ENV PATH="/opt/runner/.venv/bin:${PATH}"

WORKDIR /work
COPY smoketest.example.yaml smoketest.yaml
ENTRYPOINT ["ha-smoketest"]
CMD ["run", "--results-dir", "/results"]
