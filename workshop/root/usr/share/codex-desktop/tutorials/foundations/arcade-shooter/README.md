# Star Patrol

Fly Ember Reef, Twin Moons and Violet Gate. Each sector brings six robots in three pairs. Clear one sector for a short round, or fly on for a complete patrol. Two gold-marked scouts in each sector award dive medals when hit during their descent or climb. A perfect patrol earns six.

On the laptop, use Left and Right, hold Space or Z to fire, and press Enter to pause. On Tab5, drag to steer and fire. A dotted line marks the lane a spark will cross. Move after the line appears to leave the spark pointed at your old spot. Three hearts and a short grace period after a hit give the pilot room to recover. On a clear, choose **Retry** or **Fly on**. X or the B button flies on. Retry on the final card starts a new patrol.

## First remix

Add a falling star that gives a one-hit shield. Try the same marked lane without and with the star. Compare the heart count. For a timing experiment, change the wait between volleys and keep the spark speed the same.

The formation, warning and dive live in `starter.c`. The original GameChangers AI ship and drone atlas, nebula and launcher artwork are credited in `files/assets/artwork.json`. After editing the atlas or nebula, run `python3 tools/pack_patrol_art.py` from the student's game copy to regenerate its RGB565 headers. The classroom validator uses Pillow 11.1.0, which reproduces both shipped headers byte for byte.

The rule and lifecycle tests cover button and touch controls, bounded projectile pools, pause, loss and retry, all three sectors, both decisions at the first spark warning and the six-medal ending.
