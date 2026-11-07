# Test image: Pd 0.55 (multichannel capable) + Python/numpy + C++ compiler.
# Only the project folder is mounted at run time (see tests/docker/run.sh).
FROM debian:trixie-slim
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends puredata-core python3 python3-numpy python3-venv g++ git \
 && rm -rf /var/lib/apt/lists/*
ENV PD=/usr/bin/pd PY=python3
WORKDIR /repo
