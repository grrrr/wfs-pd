# WFS runtime image (linux/amd64 and linux/arm64): Pd with ALSA/JACK/MIDI, pdlua, the compiled externals, the engine,
# and a web control (viewer + WebSocket bridge). Build from the repository root, with the submodules checked out:
#   docker build -f docker/Dockerfile -t wfs .
# Usage and settings: docker/README.md
FROM debian:trixie-slim AS build
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends ca-certificates curl build-essential autoconf automake libtool gettext \
      patch git libasound2-dev libjack-jackd2-dev \
 && rm -rf /var/lib/apt/lists/*
# Pd from source with the patches of the test image (cached while these two scripts do not change)
ARG PD_VERSION=0.56-5
ARG PD_PATCHES=opt
COPY tests/docker/build_pd.sh tests/docker/pd-tilde-speed.patch tests/docker/build_pdlua.sh /tmp/
RUN PD_AUDIO=1 sh /tmp/build_pd.sh $PD_VERSION $PD_PATCHES && sh /tmp/build_pdlua.sh
# the external tapmatrix~
COPY ext /src/ext
RUN make -C /src/ext/tapmatrix PDINCLUDEDIR=/usr/local/include/pd \
 && make -C /src/ext/tapmatrix install PDLIBDIR=/opt/wfs/externals \
 && make -C /src/ext/untilloop PDINCLUDEDIR=/usr/local/include/pd \
 && make -C /src/ext/untilloop install PDLIBDIR=/opt/wfs/externals \
 && make -C /src/ext/wfs.vbap PDINCLUDEDIR=/usr/local/include/pd \
 && make -C /src/ext/wfs.vbap install PDLIBDIR=/opt/wfs/externals \
 && make -C /src/ext/wfs.spkcalc PDINCLUDEDIR=/usr/local/include/pd \
 && make -C /src/ext/wfs.spkcalc install PDLIBDIR=/opt/wfs/externals \
 && make -C /src/ext/wfs.hull PDINCLUDEDIR=/usr/local/include/pd \
 && make -C /src/ext/wfs.hull install PDLIBDIR=/opt/wfs/externals \
 && make -C /src/ext/wfs.srctap PDINCLUDEDIR=/usr/local/include/pd \
 && make -C /src/ext/wfs.srctap install PDLIBDIR=/opt/wfs/externals

FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends python3 libasound2 libjack-jackd2-0 alsa-utils \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /usr/local /usr/local
COPY --from=build /opt/wfs/externals /opt/wfs/externals
WORKDIR /opt/wfs
COPY wfs~.pd ./
COPY lib lib
COPY setups setups
COPY tools/wfsgen.py tools/
COPY tools/viewer tools/viewer
COPY docker/wfs.docker.pd docker/wfs.midictl.pd docker/
COPY docker/entrypoint.sh /usr/local/bin/wfs-run
RUN rm -f setups/*.wfs.txt tools/viewer/*-test*.pd \
 && ldconfig
ENV WFS_SETUP=ring16
# OSC (UDP) and web control (HTTP + WebSocket)
EXPOSE 9000/udp 8080/tcp
ENTRYPOINT ["wfs-run"]
