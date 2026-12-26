FROM docker:29-cli AS docker_cli
FROM python:3.13-slim-bookworm

COPY --from=docker_cli /usr/local/bin/docker /usr/local/bin/docker
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HA_SMOKETEST_CONTAINER=1
WORKDIR /opt/runner
COPY pyproject.toml README.md LICENSE ./
COPY ha_smoketest/ ha_smoketest/
RUN python -m pip install --no-cache-dir --disable-pip-version-check . tzdata

WORKDIR /work
COPY smoketest.example.yaml smoketest.yaml
ENTRYPOINT ["ha-smoketest"]
CMD ["run", "--results-dir", "/results"]
