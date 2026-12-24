FROM openeuler/openeuler:24.03-lts-sp2 AS build
RUN dnf install -y --nogpgcheck gcc make git tar pkgconf-pkg-config \
      protobuf-c-devel protobuf-devel protobuf-compiler libnl3-devel libnet-devel \
      libcap-devel libcap-ng-devel libbsd-devel libuuid-devel libaio-devel lz4-devel \
      python3-devel python3-protobuf && dnf clean all
COPY criu /src/criu
COPY mpc.c /src/mpc.c
RUN make -C /src/criu -j"$(nproc)" criu lib crit && gcc -O2 -o /src/mpc /src/mpc.c

FROM openeuler/openeuler:24.03-lts-sp2
RUN dnf install -y --nogpgcheck protobuf-c libnl3 libnet libcap libcap-ng libbsd \
      libuuid iproute procps-ng util-linux python3 python3-protobuf python3-lz4 lz4 && dnf clean all
COPY --from=build /src/criu/criu/criu /lab/tools/criu/criu
COPY --from=build /src/mpc /usr/local/bin/mpc
COPY --from=build /src/criu/lib/pycriu /lab/tools/lib/pycriu
COPY --from=build /src/criu/crit/crit /lab/tools/crit/crit
WORKDIR /lab
RUN PYTHONPATH=tools/lib:tools/crit python3 -m crit merge --help && ldd tools/criu/criu | grep liblz4
