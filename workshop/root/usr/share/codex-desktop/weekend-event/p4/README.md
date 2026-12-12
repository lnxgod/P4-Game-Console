# Weekend P4 cartridges

The event uses two original arcade games. Patrol has three sectors, marked firing lanes and optional scout medals. Rally has four cars, a winding circuit, stars, bubble and jelly items, and a finishing position. Each has Space, Ocean and Garden editions with a painted panorama, place names and accents. A seed varies the initial patrol formation or the order of the race bends. The guest's chosen title appears on the launcher and opening screen.

The event can select bells, pulse or pluck for the cartridge's game cues. Space uses pulse, Ocean uses bells and Garden uses pluck by default. A sound-only revision keeps the course seed and power. In Patrol, a low shot leaves room for the shield cue, a scout medal, and the sector-clear phrase.

Shield catches the next spark in Patrol or the next kart collision in Rally. A new patrol sector restores the shield. On the track, picking up another star restores it. Boost gives the ship faster movement and a shorter firing interval, or gives the kart faster, longer star boosts. Both games support touch, button controls, retry and return to the launcher.

## Guest build

The installed Python module `weekend_p4.build(spec, directory)` creates one ready-to-install FAT-compatible `.P4G`. Generation reads a verified native base, fills its fixed-size event record, synchronizes the package and game descriptor identities, and recalculates the ordinary Game Changer OS payload checksum. The guest path runs without a compiler. Repeating a request produces the same name and bytes. Each theme has its own compiled panorama, so the console continues to blit the painted art at native speed.

## Reproduce the bases and native gameplay checks

Run from the `workshop/` directory with the classroom SDK image installed. The commands run entirely offline. The output lives in the two explicitly writable directories.

```sh
mkdir -p root/usr/share/codex-desktop/weekend-event/p4/bases artifacts/weekend-event/p4-verification
docker run --rm --platform linux/amd64 --network none --read-only --cap-drop=ALL \
  --security-opt no-new-privileges --tmpfs /tmp:rw,exec,size=512m \
  -v "$PWD:/repo:ro" -v "$PWD/root/usr/share/codex-desktop/weekend-event/p4/bases:/bases" \
  --entrypoint python3 gamechangers-foundation-validator:dual-arch-local \
  -B /repo/scripts/prepare-weekend-p4.py --sdk /opt/builtin-projects/P4-Game-Console \
  --compiler /opt/espressif/tools/riscv32-esp-elf/esp-14.2.0_20251107/riscv32-esp-elf/bin/riscv32-esp-elf-gcc --out /bases

docker run --rm --platform linux/amd64 --network none --read-only --cap-drop=ALL \
  --security-opt no-new-privileges --tmpfs /tmp:rw,exec,size=800m \
  -v "$PWD:/repo:ro" -v "$PWD/artifacts/weekend-event/p4-verification:/proof" \
  --entrypoint python3 gamechangers-foundation-validator:dual-arch-local \
  -B /repo/tests/check_weekend_p4_native.py --sdk /opt/builtin-projects/P4-Game-Console \
  --compiler /opt/espressif/tools/riscv32-esp-elf/esp-14.2.0_20251107/riscv32-esp-elf/bin/riscv32-esp-elf-gcc --out /proof
```

The native check independently rebuilds every game/world/power choice from source and compares every cartridge byte with the fast output. It runs the stock Console OS package parser and ordinary native gameplay inputs through finish, retry and exit. It verifies each complete RGB565 painting inside the executable, samples the painting from a live gameplay frame, and writes the six native screenshots to `six-worlds.png`.

## Editable art and credits

The patches apply only to disposable copies of the original classroom foundations. Source artwork, generation credits and licenses are under [Star Patrol assets](../../tutorials/foundations/arcade-shooter/files/assets/artwork.json) and [Pocket Rally assets](../../tutorials/foundations/track-racer/files/assets/artwork.json). The game SDK supplies Arimo presentation glyphs. Space Patrol and Coral Coast use the classroom paintings. The [event artwork](../art/) supplies four original WebP paintings for the coral reef, moonlit garden, lunar observatory and greenhouse. The offline SDK converts them to 384 × 192 Patrol backgrounds and 880 × 150 Rally panoramas. Each race panorama includes the terrain used beyond the road. Lunar signal crystals, garden flowers and coastal palms mark the corresponding tracks.
