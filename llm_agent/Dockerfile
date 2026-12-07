# llm_agent/Dockerfile
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/mpl \
    TZ=America/Fortaleza

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY config ./config

# usuário sem privilégios; /app/data guarda alertas e timers (monte como volume)
RUN useradd --create-home --uid 1000 agent \
 && mkdir -p /app/data /tmp/mpl \
 && chown -R agent:agent /app /tmp/mpl
USER agent

CMD ["python", "-m", "app"]
