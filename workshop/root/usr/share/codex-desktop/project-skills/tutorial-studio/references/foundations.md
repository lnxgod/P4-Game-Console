# Small games, quick experiments

The first tutorial is the child's OWN game. Begin with their idea, not a menu of
demos. A native template can supply the mechanics behind the scenes; adapt
the actual rules, theme and title to their confirmed idea. The same game grows
through the five learner steps and their real playtests on three saved versions.

The Remix Arcade is a separate path after those chapters. Its installed games
come from the foundation catalog.
They can be played during a build, but neither playing nor winning a demo counts
as the child's tutorial playtest. Remix, new-creation and selection actions stay
blocked while a build is queued or running. Never bypass these guards with SQL
or by replacing the active game's files.

The Core2 FACES scaffold uses shared `main/game.cpp`. For a Core2 game, implement the chosen mechanics there using the Core2 skill. Keep the installed arcade demos available to play. The source-copy instructions below apply to the Tab5 templates.

Read `/usr/share/codex-desktop/tutorials/foundations/catalog.json` when choosing
a template. For an uncreated first game whose agreed mechanics match, the
coordinator may run `workshop-mission scaffold --foundation ID`. Use an ID from the installed catalog. If none fits,
use the ordinary scaffold and implement the actual idea. This command never
replaces an existing owned game. A saved arcade remix already has `foundationId`;
ordinary `workshop-mission scaffold` copies its chosen foundation automatically.

For a Tab5 arcade build, read the [arcade design skill](../../tab5-arcade-design/SKILL.md)
for the playable decision, camera, level pacing and genre-specific remix. Use the
[cartridge assets skill](../../tab5-cartridge-assets/SKILL.md) for original or
approved GameChangers art, poses, stage landmarks and event sounds.

These are native C / Game API v1 sources, with meaningful rules tests, basic
feedback, pause, retry and exit. Read the copied `FOUNDATION.md`, tuning constants
and `tests/rules_test.c`. Personalize one small playable slice before adding
systems. A short course, one wave, a few cleared rows or one wall of bricks is
enough. Don't add inventories, quests, large maps, multiple modes or a large
level set just because the template could support them.

After the child plays, ask what they noticed. Help them predict one change,
change it, check it and compare the next round: higher jump, faster shots, slower
falling pieces, wider paddle. Keep the last working version. There is no fixed
minimum duration and no need for four agents on a one-number experiment; reserve
the full creative team for meaningful parallel work. Art and sound still belong
together when creating a new presentation. Compile and inspect the integrated
native game; never count a renamed template as the requested custom mechanic.

Use `workshop-mission check` after edits. `build` intentionally refuses a copied
foundation so it cannot regenerate over the learner's work. Actual child play
and unavailable hardware/audio checks remain pending until observed.
