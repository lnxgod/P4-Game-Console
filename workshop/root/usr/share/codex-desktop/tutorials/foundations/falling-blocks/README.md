# Block Stack

A short falling-block game: move and turn pairs, fill any complete row, and clear four rows before the stack reaches the top. Colors are decoration; matching colors is not a second rule.

- Left / Right: move the pair; hold to repeat.
- Space, Z or Up: rotate, with a forgiving one-square turn at the right wall.
- Down: soft drop; the pair locks when it cannot move down.
- Enter: pause; Space resumes. Esc or Home returns to the launcher.
- Device controller equivalents: A rotates/resumes, Start pauses, and Back exits.
- Touch: use the large move, Turn and Drop buttons. Tap the ready or result panel to start or retry.

First remix: change `FALL_MS`, `SOFT_DROP_MS` or `ROW_GOAL`, then play one round and describe what became easier or harder. Next, change the three block colors or the clear-row sound. Keep the board size and one clear rule until those changes work.

The native rules test drives real input through movement, rotation, dropping, locking, row clearing and the win condition. It also checks wall and occupied-cell collision, simultaneous row collapse, overflow and retry, pause, touch controls, and padded framebuffers for every screen. It does not claim a child has played the game or that sound has been heard on hardware.
