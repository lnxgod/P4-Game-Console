# Pocket Rally

Drive Ember’s kart around Citrine Coast with three rivals. A gold star gives your kart a burst of speed. An item crate gives you a bubble to send toward a rival ahead or a jelly puddle to drop for a rival behind.

## Play

On a laptop, steer with Left and Right, hold Space or Z for gas, and press X to brake. Tap Up or W to use your item. On a Tab5, use the steering and gas buttons, then tap **Fire** for a bubble or **Drop** for jelly.

## First remix

Move one boost star from the entrance of a bend to the exit. Predict where you will need to steer to collect it. Try both versions from the same starting position. Which star helped you leave the bend faster?

In your game’s C source, change the star’s position in `stars`. The first number measures distance along the track. The second sets the lane, with zero at the center. The `road_offset` table shapes the bends. The driver, rivals and pickups are in `assets`. The engine and item sounds are in `src/rally_audio.h`.
