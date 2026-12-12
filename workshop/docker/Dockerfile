# syntax=docker/dockerfile:1
ARG WEBTOP_IMAGE=lscr.io/linuxserver/webtop:debian-xfce
FROM ${WEBTOP_IMAGE}

ARG CHATGPT_DEB_URL
ARG CHATGPT_DEB_SHA256
ENV TITLE="Codex Desktop" \
    TZ="America/Los_Angeles" \
    CODEX_AUTOSTART="true"

RUN set -eux; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates curl git git-lfs gnome-keyring libsecret-1-0 \
      nodejs python3 python3-venv ripgrep build-essential; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in amd64|arm64) ;; *) echo "Unsupported architecture: $arch" >&2; exit 1 ;; esac; \
    url="${CHATGPT_DEB_URL:-https://persistent.oaistatic.com/codex-app-prod/linux/deb/latest/chatgpt_${arch}.deb}"; \
    curl --proto '=https' --tlsv1.2 -fL --retry 3 "$url" -o /tmp/chatgpt.deb; \
    if [ -n "${CHATGPT_DEB_SHA256:-}" ]; then \
      echo "$CHATGPT_DEB_SHA256  /tmp/chatgpt.deb" | sha256sum -c -; \
    fi; \
    test "$(dpkg-deb -f /tmp/chatgpt.deb Architecture)" = "$arch"; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends /tmp/chatgpt.deb; \
    command -v chatgpt; command -v node; command -v npm; \
    mkdir -p /usr/share/codex-desktop; \
    dpkg-query -W chatgpt > /usr/share/codex-desktop/package-version.txt; \
    sha256sum /tmp/chatgpt.deb > /usr/share/codex-desktop/package-sha256.txt; \
    rm -f /tmp/chatgpt.deb; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/*

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tint2 python3-dbus xfwm4 gir1.2-wnck-3.0 python3-gi && rm -rf /var/lib/apt/lists/*

# Complete ESP-IDF workstation, independent of the persistent user profile.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      cmake ninja-build ccache clang gdb pkg-config flex bison gperf \
      python3-pip python3-dev python3-pil libffi-dev libssl-dev libusb-1.0-0-dev \
      dfu-util usbutils gh jq unzip zip wget rsync libsdl3-dev \
    && rm -rf /var/lib/apt/lists/*
ARG ESP_IDF_VERSION=5.5.3
ARG ESP_IDF_COMMIT=2c211b236707889e8400c4dc5644dd5c4ee071e0
ENV IDF_PATH=/opt/esp/esp-idf P4_IDF_PATH=/opt/esp/esp-idf IDF_TOOLS_PATH=/opt/espressif
RUN git clone --branch "v${ESP_IDF_VERSION}" --depth 1 --recursive --shallow-submodules --jobs 4 \
      https://github.com/espressif/esp-idf.git "$IDF_PATH" \
    && test "$(git -C "$IDF_PATH" rev-parse HEAD)" = "$ESP_IDF_COMMIT" \
    && env -u VIRTUAL_ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin "$IDF_PATH/install.sh" all \
    && chown -R 99:100 /opt/esp /opt/espressif \
    && rm -rf /opt/espressif/dist
# P4's guarded installer deliberately uses its own locked esptool major version.
RUN python3 -m venv /opt/p4-install \
    && /opt/p4-install/bin/pip install --no-cache-dir esptool==4.12.0 pyserial==3.5

ARG P4_REPO_COMMIT=f7387a009a38293833b2eb6ed8715b316a920285
RUN mkdir -p /opt/builtin-projects/P4-Game-Console \
    && cd /opt/builtin-projects/P4-Game-Console \
    && git init -b main \
    && git remote add origin https://github.com/lnxgod/P4-Game-Console.git \
    && git fetch --depth=1 origin "$P4_REPO_COMMIT" \
    && git reset --hard FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$P4_REPO_COMMIT"
RUN python3 -m venv --system-site-packages /opt/codex-serial \
    && /opt/codex-serial/bin/pip install --no-cache-dir esptool==5.5.0 pyserial==3.5 aiohttp==3.14.4
# The native game test suite links AddressSanitizer/UBSan with Clang.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libclang-rt-dev llvm && rm -rf /var/lib/apt/lists/*
RUN cp /defaults/startwm.sh /defaults/startwm-desktop.sh
COPY root/usr/local/bin/install-p4-voice /tmp/install-p4-voice
RUN sh /tmp/install-p4-voice && rm /tmp/install-p4-voice
COPY root/ /
RUN /usr/local/bin/install-p4-maker-sdk
RUN chmod 755 /usr/local/bin/install-p4-transport /custom-cont-init.d/56-p4-content-transport \
    && /usr/local/bin/install-p4-transport --project /opt/builtin-projects/P4-Game-Console --seed
# Preserve Docker proc masks while making the native Codex fallback compatible
# with Bubblewrap 0.12. dpkg-divert also preserves this adapter on apt upgrades.
RUN mkdir -p /usr/libexec/codex-desktop \
    && dpkg-divert --local --rename --add --divert /usr/libexec/codex-desktop/bwrap.real /usr/bin/bwrap \
    && install -m 755 /usr/local/bin/codex-bwrap /usr/bin/bwrap
RUN CODEX_WORKSHOP_LAB=true python3 /usr/local/lib/codex-tools/preview_fit.py /opt/builtin-projects/P4-Game-Console
RUN /usr/local/bin/configure-voice-handoff
RUN /usr/local/bin/configure-microphone-latency
RUN /usr/local/bin/record-esp-toolchain
RUN mv /usr/bin/xdg-open /usr/bin/xdg-open.original \
    && install -m 755 /usr/local/bin/codex-open-url /usr/bin/xdg-open
RUN sed -i 's|^Exec=chatgpt %U|Exec=/usr/local/bin/codex-desktop %U|' /usr/share/applications/chatgpt.desktop
RUN chmod 755 /usr/local/bin/codex-desktop /usr/local/bin/codex-entrypoint \
    /custom-cont-init.d/50-codex-desktop /defaults/startwm.sh \
    /usr/local/bin/codex-single-app-session /usr/local/bin/codex-kid-window-manager /custom-cont-init.d/56-kid-preview
RUN sed -i '/location SUBFOLDER {/i\  include /etc/nginx/codex-tools.conf;' /defaults/default.conf
ENV CODEX_WORKSHOP_LAB="true" CODEX_WINDOW_MANAGER="kid" \
    CODEX_SINGLE_APP="true" SELKIES_UI_SHOW_SIDEBAR="false" SUBFOLDER="/desktop/" SELKIES_SCALING_DPI="144" \
    SELKIES_COMMAND_ENABLED="false" SELKIES_UI_SIDEBAR_SHOW_APPS="false" SELKIES_UI_SIDEBAR_SHOW_FILES="false" \
    GTK_THEME="Adwaita:dark" CODEX_UI_SCALE="1.5"
EXPOSE 3001
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD /usr/local/bin/desktop-healthcheck
ENTRYPOINT ["/usr/local/bin/codex-entrypoint"]
