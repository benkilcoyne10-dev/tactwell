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
COPY pyproject.toml requirements.txt README.md ./
COPY basil/ basil/
# headless OpenCV: a server has no screen, and it needs no extra system libraries
RUN pip install --no-cache-dir -e ".[live,google,health,system]" "opencv-python-headless>=4.8"
# Optional packages Tactwell doesn't ship, added by you: EXTRA_PIP in .env, for example "python-kasa onnxruntime"
# (Kasa/Tapo lamps and plugs, the Supertonic voice). The app's user can't add packages to a running container.
ARG EXTRA_PIP=""
RUN if [ -n "$EXTRA_PIP" ]; then pip install --no-cache-dir $EXTRA_PIP; fi
COPY --from=hud /hud/dist hud/dist
COPY config/ config/
COPY samples/ samples/
# Run as an ordinary user, not root: files Tactwell writes into the mounted data/ folder then belong to you,
# and a bug in Tactwell can't act as root inside the container. docker-compose.yml can pick another id.
RUN useradd --uid 1000 --create-home tactwell && mkdir -p /app/data && chown tactwell /app/data
USER tactwell
VOLUME ["/app/data"]
EXPOSE 8765
CMD ["python", "-m", "basil", "serve"]
