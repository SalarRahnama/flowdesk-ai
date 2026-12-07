FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM public.ecr.aws/docker/library/python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS application

WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" PYTHONPATH="/app/src"
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY src ./src
RUN install -d -m 0700 -o 10001 -g 10001 /var/lib/flowdesk/source \
    && install -d -m 0750 -o 10002 -g 10001 /var/lib/flowdesk/parser \
    && install -d -m 0750 -o 10003 -g 10001 /var/lib/flowdesk/embedding

FROM application AS embedding
RUN uv sync --locked --no-dev --group semantic --no-install-project --no-cache
USER 10003:10001
CMD ["python", "-m", "flowdesk.embedding_service"]

FROM application AS runtime
USER 10001:10001
CMD ["uvicorn", "flowdesk.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
