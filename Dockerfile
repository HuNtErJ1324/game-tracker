# Game Tracker server (dashboard + database + coach) for a home server. The tracker agent still runs on your Windows
# gaming PC and reports here. The same image runs the coach container, with prime-agent installed.
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends tzdata curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt uv  # uv: prime-agent builds its Python kernel with it

# prime-agent, the coach's harness, from Prime Intellect's own installer, pinned to a release. Its launcher is
# /opt/prime-agent/bin/prime-agent. Build with --build-arg PRIME_AGENT_VERSION=x.y.z for another release. The
# installer also readies a Python kernel in its HOME, which is thrown away here: the coach's own home gets one on its
# first question (in data/coach-home, so only once).
ARG PRIME_AGENT_VERSION=0.10.8
RUN curl -fsSL https://app.primeintellect.ai/prime-agent/install.sh -o /tmp/prime-agent-install.sh \
    && HOME=/tmp/prime-agent-build PRIME_AGENT_VERSION="$PRIME_AGENT_VERSION" PRIME_AGENT_RUST_PREFIX=/opt/prime-agent \
       sh /tmp/prime-agent-install.sh \
    && chmod -R a+rX /opt/prime-agent \
    && HOME=/tmp setpriv --reuid=1000 --regid=1000 --clear-groups /opt/prime-agent/bin/prime-agent --version \
    && rm -rf /tmp/prime-agent-install.sh /tmp/prime-agent-build
# `prime-agent` in a shell in the container (docker compose exec coach prime-agent ...). On the PATH rather than linked
# into /usr/local/bin: the launcher finds its payload next to its own path ($0/../share), which a link would move.
ENV PATH="${PATH}:/opt/prime-agent/bin"

COPY docker/entrypoint.sh /usr/local/bin/gametracker-entrypoint
COPY docker/gametracker.sh /usr/local/bin/gametracker
RUN chmod 0755 /usr/local/bin/gametracker-entrypoint /usr/local/bin/gametracker
COPY gametracker ./gametracker
ENV GAMETRACKER_DATA=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8787
ENTRYPOINT ["gametracker-entrypoint"]
CMD ["python", "-m", "gametracker", "server", "--host", "0.0.0.0", "--port", "8787"]
