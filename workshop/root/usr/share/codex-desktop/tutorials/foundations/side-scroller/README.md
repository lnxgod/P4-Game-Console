# Hop Home

Deliver the last letter from Lantern Lane to the lighthouse on Moon Pier. The blue post halfway through the route saves the runner’s place, stamps and air-mail charge for the current run. Tapping Retry after the post returns the runner there. A delivery earns a receipt. All seven stamps earn a gold Perfect Postmark.

## Play

On the laptop, move with Left and Right and jump with Space, Z or Up. Enter pauses, X retries, and Esc exits. On the Tab5, hold a direction with one finger and tap Jump with another. A controller maps jump, pause, retry, and home to A, Start, B, and Back.

The street introduces striped barricades one at a time before combining them. For the upper route, jump onto the low awnings, then jump again to climb. Golden chevrons mark four rooftops with a forward tailwind. Each stamp charges one extra midair jump. Tap jump again while airborne to spend it. A fresh stamp refills the charge. The street route takes about 43 seconds of continuous running. The rooftops can bring that under 42 seconds.

## First remix

Choose one change. Move the stamp over Signal Yard to a different landing, widen the landing at Kite Market, or change how much faster the tailwind feels. Predict what a player will do, make the edit, then compare the street and rooftop routes with the same controls.

The generated game’s main C source holds `RUN_SPEED`, `JUMP_STRENGTH`, and `GRAVITY`. Its `src/mail_level.h` holds the ledges, barricades, seven stamps, four express rooftops and delivery post. Coordinates are measured in world pixels, with the street at y=394. When moving a ledge or a barricade past a neighbor, keep each table in left-to-right order. The sky, courier and city artwork live in `assets/`; the packed art and drawing code live in `src/hop_pixels.h` and `src/hop_art.h`.

The rule test drives both routes from the start through delivery, including the upper route with the SDK’s two-finger touch mapper. It also spends an air-mail charge, misses a jump, restores the post’s saved stamps, and delivers the letter after retry. Deliberate changes to the level can change jump timings, so adjust the test route after playing the new layout.
