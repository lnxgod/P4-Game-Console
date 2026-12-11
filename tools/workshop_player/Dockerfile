FROM debian:trixie-slim AS compiler
RUN apt-get update -qq && apt-get install -y --no-install-recommends gcc-riscv64-unknown-elf qemu-user && rm -rf /var/lib/apt/lists/*
COPY include /include
COPY tab5.c /
RUN riscv64-unknown-elf-gcc -Wall -Wextra -Werror -O2 -march=rv32imafc -mabi=ilp32f \
    -mno-relax -Wl,--no-relax -msmall-data-limit=0 -ffreestanding -nostdlib -I/include -o /bridge /tab5.c && \
    riscv64-unknown-elf-nm /bridge > /symbols

FROM debian:trixie-slim
RUN apt-get update -qq && apt-get install -y --no-install-recommends g++ python3 && rm -rf /var/lib/apt/lists/*
COPY --from=compiler /usr/bin/qemu-riscv32 /usr/bin/
COPY --from=compiler /bridge /symbols /
COPY core2.cpp core2_game.hpp run.py /
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python3","-I","-B","/run.py"]
