FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml .
COPY platform_tools platform_tools
RUN pip install --no-cache-dir ".[server]"
USER 10001
ENTRYPOINT ["pave"]
