# Two stages: build the HUD with Node, then run Basil on slim Python.
FROM node:22-slim AS hud
WORKDIR /hud
COPY hud/package.json hud/package-lock.json ./
RUN npm ci
COPY hud/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml requirements.txt ./
COPY basil/ basil/
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -e ".[vision,live,google,health,system]"
COPY --from=hud /hud/dist hud/dist
COPY config/ config/
COPY samples/ samples/
VOLUME ["/app/data"]
EXPOSE 8765
CMD ["python", "-m", "basil", "serve"]
