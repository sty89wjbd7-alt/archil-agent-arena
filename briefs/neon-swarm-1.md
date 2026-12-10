# Brief: NEON SWARM — single-file HTML canvas game

Build a complete, playable browser game in ONE file named `index.html`, written to your working directory.

## Hard requirements

1. **Single file, zero external resources.** Everything (CSS, JS) inline in `index.html`. No CDN links, no external fonts/images/scripts, no `http://` or `https://` resource references. The file must work by simply opening it in a browser.
2. **Canvas rendering.** The game renders on an HTML `<canvas>` that fills the browser window, with a `requestAnimationFrame` game loop.
3. **Gameplay — neon arena survivor:**
   - The player is a glowing ship/orb near the center, moved with the mouse OR WASD/arrow keys.
   - Enemies (neon shapes) spawn from the edges in waves and move toward the player.
   - The player shoots bullets (auto-fire or mouse click) that destroy enemies; destroyed enemies burst into particles.
   - Colliding with an enemy costs the player one life / HP.
   - Difficulty ramps up over time (spawn rate and/or enemy speed increases).
4. **Score.** A visible score counter that increases when enemies are destroyed.
5. **Game over.** When lives/HP reach zero, show a game over screen with the final score and a way to restart (click or R key), which actually restarts the game.
6. **Look.** Dark background, bright neon colors, glow effects. Keep it performant (a few hundred entities max).

## Delivery rules

- Write the finished game to `index.html` in your working directory using the write_file tool.
- You have at most 15 steps (one step = one of your replies). Budget them: write the full game early, then use remaining steps to verify with run_bash (e.g. check the file exists and its size) and fix anything broken.
- Do not split the game across multiple files. Do not fetch anything from the network.
