# Workshop desktop in Docker

Start in `workshop/docker` with Docker Compose v2, Bash and OpenSSL. The default setup binds to loopback and writes a unique local password to a private `.env` file. It preserves existing settings.

```sh
./scripts/setup.sh --local
docker compose config --quiet
docker compose up -d --build
```

Open [the local desktop](https://127.0.0.1:3001/desktop/) and sign in as `codex`. The local service uses a self-signed certificate. View the password on the host with `./scripts/show-password.sh`. Keep the output private. Sign in to the desktop application separately when needed. Stop the service with `docker compose down`. Local profiles and projects persist under `docker/data/`.

The first build downloads a Webtop base, the desktop application, voice dependencies, ESP-IDF tools and a pinned P4 SDK checkout. Use the provided Compose file to set the build context to `workshop/`. For a build check alone, run `docker build --check -f docker/Dockerfile .` from `workshop/`. The optional `Dockerfile.workshop` overlay requires an existing verified Workshop base image.

The [context rules](../.dockerignore) limit the image to the desktop runtime in `root/` and the Dockerfiles. Keep sign-ins, account caches, device keys, local settings and student work outside `root/`. Never commit or distribute `.env` or `data/`. Use [the offline Core2 checks](../README.md#try-a-complete-core2-route) for game development without a desktop session. A managed classroom station provides the live Weekend handoff and automatic delivery.
