# Bounce Lab

A short paddle-and-brick game with eight bricks and three balls. Bounce the ball off the paddle to clear the wall. The point where the ball hits the paddle changes its direction.

- Left / Right or touch drag: move the paddle.
- Space, Z or tap: serve; after a missed ball, aim the paddle before serving again.
- Enter: pause. Space resumes without launching an unserved ball.
- Esc or Home: return to the launcher. Space or tap on the result screen restarts.
- Device controller equivalents: A serves/resumes, Start pauses, and Back exits.

First remix: change `PADDLE_WIDTH` or `BALL_SPEED`, play a round, then say what changed. Keep speed within 120–600 for this small collision foundation. Next change the brick colors or add a different sound for the last brick.

Physics uses steps of at most 8 ms and caps delayed frames at 50 ms. Paddle collisions require crossing its top from above, so moving the paddle underneath a missed ball does not rescue it. The rules test covers input and touch, boundaries, paddle/wall/side collisions, an actual brick-clear win, all three missed balls and retry, pause during a serve, and padded framebuffer bounds. These checks do not substitute for a child playing or hearing sound on the target device.
