FROM openeuler/openeuler:24.03-lts-sp2 AS build
RUN dnf install -y --nogpgcheck gcc make git tar pkgconf-pkg-config \
      protobuf-c-devel protobuf-devel protobuf-compiler libnl3-devel libnet-devel \
      libcap-devel libcap-ng-devel libbsd-devel libuuid-devel libaio-devel \
      python3-devel python3-protobuf && dnf clean all
COPY criu /src/criu
COPY mpc.c /src/mpc.c
RUN make -C /src/criu -j"$(nproc)" criu && gcc -O2 -o /src/mpc /src/mpc.c

FROM openeuler/openeuler:24.03-lts-sp2
RUN dnf install -y --nogpgcheck protobuf-c libnl3 libnet libcap libcap-ng libbsd \
      libuuid iproute procps-ng util-linux python3 && dnf clean all
COPY --from=build /src/criu/criu/criu /usr/local/sbin/criu
COPY --from=build /src/mpc /usr/local/bin/mpc
