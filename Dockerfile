# dtask bot image — 24/7 hosting of dtask-dc / dtask-tg.
# Slim base + ffmpeg (Vosk needs it to decode audio) + the "[bots]" extras
# (discord.py + vosk). Runs as a non-root user; data lives under /data so the
# named volumes in docker-compose.yml persist it across restarts.

FROM python:3.12-slim

# ffmpeg is required by Vosk for audio decoding; ca-certificates for the model
# download over HTTPS. Keep the layer small by clearing the apt cache.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Non-root user (uid 1000) so the bot never runs as root.
RUN useradd --create-home --uid 1000 --shell /bin/bash dtask

WORKDIR /app

# Copy only what `pip install .` needs: the manifest, the readme it references,
# and the five flat top-level modules declared in pyproject.toml.
COPY pyproject.toml README.md ./
COPY dtask.py dtask_bot.py dtask_tg.py dtask_dc.py dtask_voice.py ./

# Install dtask with the bot extras (discord.py + vosk).
RUN pip install --no-cache-dir ".[bots]"

# Prepare the data + cache dirs owned by the non-root user, so the named
# volumes that docker-compose mounts here are initialized with uid 1000
# (a mounted named volume inherits the image dir's ownership on first use).
RUN mkdir -p /data/dtask-bot /data/.cache/dtask && chown -R dtask:dtask /data

USER dtask

# HOME=/data so ~/.cache resolves inside the persisted volume (Vosk model lives
# there and survives container recreation). DTASK_BOT_DIR points the per-user /
# per-guild JSON stores at the persisted volume too.
ENV HOME=/data \
    DTASK_BOT_DIR=/data/dtask-bot

# Default: the Discord bot. Override in compose (command: ["dtask-tg"]) for TG.
CMD ["dtask-dc"]
