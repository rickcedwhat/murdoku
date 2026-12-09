FROM python:3.12-slim-bookworm

RUN apt-get update \
  && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    jq \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Input pack is copied in at prepare time under /app/input/
# Agent writes /app/submission/
RUN mkdir -p /app/input /app/submission

CMD ["bash"]
