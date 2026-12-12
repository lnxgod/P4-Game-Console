---
name: esp32-waveshare-sound
description: "Use for explicitly requested legacy Waveshare ESP32-P4-WIFI6-Touch-LCD-4.3 ES8311/ES7210 audio-service changes, speaker faults or acoustic qualification."
---

# ESP32 - Waveshare Sound

## Workshop coordination

In the Game Workshop, apply [the shared workflow](../tutorial-studio/references/workflow.md) for guided entry/exit, confirmed intent, the same saved chat/game, models and team ownership. Build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If Sol is unavailable, keep the project and tell the instructor. Keep child prompts brief: reuse answers, ask one useful question and avoid another interview after confirmation.

Full creative builds coordinate gameplay, graphics/animation, sound/music and verification with explicit contracts and separate file ownership, up to four active subagents across the tree and any lower tool capacity. Start graphics AND sound concurrently; workers do not spawn workers. The coordinator integrates and serializes all state-changing `workshop-mission` commands after source writers finish, with real checks/render/audio evidence. Small fixes or hardware-only tasks use only useful lanes. Parallel work does not authorize device operations or replace the exact-board gates below; preserve pending human play and device acceptance.

This board's official schematic identifies an ES8311 codec, an ES7210
echo-cancellation input chip, and an 8 ohm 2 W speaker header. Do not reuse the
Elecrow factory I2S1/GPIO30 contract or its in-memory codec shim.

Read `hardware/board-profiles/waveshare-esp32-p4-wifi6-touch-lcd-4.3.json`,
`docs/WAVESHARE_P4_WIFI6_TOUCH_LCD_4_3_PORT.md` and
`components/platform_audio_es8311/README.md`. The implementation is
`components/platform_audio_es8311`, selected through the counted adapter in
`apps/doom_embedded_touch_audio/components/platform_audio`; games consume the
stable P4 audio API. Use `$esp32-waveshare` for build/install gates.

Preserve the profile's exact I2C/I2S pins, master clock, amplifier polarity,
muted startup and ordered shutdown. The ES7210's presence does not establish a
supported microphone service. Check the existing audio service's host tests
and build the consuming Waveshare target after a service change; ordinary
game audio uses `$esp32-make-game` and `$esp32-test-game`. Record delivery counters and acoustic
feedback separately for each named artifact/unit. Do not require a fresh board
bring-up for games using the already implemented audio API.

## Game Changers AI OS release quality

For game-related work, apply [the launch and remix gates](../../../docs/LAUNCH_QUALITY.md).
Preserve gameplay and saves, keep incomplete titles out of default bundles,
and distinguish native-size art, operator feedback and measured P4 cadence.
