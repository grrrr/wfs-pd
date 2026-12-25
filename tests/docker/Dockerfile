# Test image: Pd built from source (tests/docker/build_pd.sh: default 0.56-5 + patches), pdlua, Python/numpy, C++.
# Only the project folder is mounted at run time (see tests/docker/run.sh).
FROM debian:trixie-slim
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends ca-certificates curl build-essential autoconf automake libtool gettext \
      patch python3 python3-numpy python3-venv git \
 && rm -rf /var/lib/apt/lists/*
ARG PD_VERSION=0.56-5
ARG PD_PATCHES=opt
COPY build_pd.sh pd-tilde-speed.patch /tmp/
RUN sh /tmp/build_pd.sh $PD_VERSION $PD_PATCHES
# pdlua (Lua objects): wfs.setup reads JSON setups
COPY build_pdlua.sh /tmp/build_pdlua.sh
RUN sh /tmp/build_pdlua.sh
ENV PD=/usr/local/bin/pd PY=python3
WORKDIR /repo
