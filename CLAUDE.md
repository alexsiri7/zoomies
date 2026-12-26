# Zoomies — agent guide

A 3D endless-runner for phones: a ginger-and-white cat with the 3am zoomies runs through a hallway, a garden and the rooftops, eating kibble and dodging obstacles, with nine lives. Live at https://zoomies.interstellarai.net (Cloudflare Pages, git-connected: no build command, output directory `public`).

## Layout

A static page with no build step and no dependencies:

- `public/`: the only directory Cloudflare Pages serves. Everything else in the repo (tests, `.github/`, docs) stays private, so every file the site needs lives here.
  - `public/index.html`: markup only. It loads Three.js r128 from cdnjs (with SRI), `things.js`, `envs.js`, `rules.js`, `sound.js` and `game.js`.
  - `public/things.js`: the collectable, obstacle and finish builders and `LEVELS`, published as `window.ZoomiesThings`. It touches no DOM, so `tests/style.mjs` can build them.
  - `public/envs.js`: the three levels' scenery (the hallway, the garden and the rooftops), published as `window.ZoomiesEnvs`. Each builder returns `{root,bg,fog,near,far,hemi,light,update}`; the shared helpers (`strip`, `sideWalls`, `skyGradient`, `scrollingDecor`) keep the walls, skies and scrolling decor written once.
  - `public/rules.js`: the game rules over plain data (score, speeds, the jump arc, collisions, rewards, row planning, level progress), published as `window.ZoomiesRules`. It touches no DOM, THREE, storage or audio, so `tests/rules.mjs` can run it.
  - `public/sound.js`: all the sound, synthesised live with the Web Audio API (the sound effects, the meow and the music), published as `window.ZoomiesSound`. It reads no DOM, storage or game state: `game.js` passes in the tune (`setTune`), the game speed the beat follows (a getter given to `startMusic`) and the mute setting (`setMuted`).
  - `public/game.js`: the game (Three.js scene, the active environment (`ENVS`/`setEnv`), input, the levels loop, the mute button and its `zoomies-muted` setting).
  - `public/style.css`: the styles.
  - `public/fonts/`: the self-hosted Bungee and Nunito fonts (latin subset, woff2), each with its SIL OFL licence.
  - `public/_headers`: the Cloudflare Pages response headers: the CSP, HSTS, nosniff, Referrer-Policy, Permissions-Policy and `Cache-Control: no-cache`. Pages does not serve it.
- `tests/serve.mjs`: a tiny static server with no dependencies that serves `public/` with the `_headers` rules applied, as Pages does.
- `tests/smoke.mjs`: a headless Chrome smoke test with no dependencies (Node >= 22).
- `tests/rules.mjs`: checks the rules in `public/rules.js`, with no dependencies (Node >= 22).
- `tests/style.mjs`: checks the collectable and obstacle style rule against the real Three.js r128, with no dependencies (Node >= 22).

## Run

```sh
node tests/serve.mjs public 8000   # then open http://127.0.0.1:8000/ (with the production headers and CSP)
```

`python3 -m http.server -d public 8000` also works but sends no CSP.

## Test

```sh
node tests/smoke.mjs http://127.0.0.1:8000/ /tmp/zoomies-shots
node tests/rules.mjs
node tests/style.mjs   # optionally with a local copy of three.min.js r128 as the argument
```

The test loads the page in headless Chrome at phone size, clicks Play and saves `menu.png`, `playing.png` and `pickup.png`. It fails on uncaught JS errors, `console.error`, CSP violations, a web font that fails to load, a missing WebGL canvas, a spawned collectable that does not bob and spin (it wraps the `kibble`/`bowl` builders on `window.ZoomiesThings` to find them), a pickup pop that widens the page (phones then rescale the whole view), or a mute button whose clicks do not reach `setMuted` on `window.ZoomiesSound`. `tests/style.mjs` builds every collectable, obstacle and finish from `public/things.js` and checks their materials, motion and markers. `tests/rules.mjs` runs `public/rules.js` without a DOM and checks the score, speeds, jump arc, collisions, rewards and row planning. CI (`.github/workflows/ci.yml`) runs all three, the smoke test against `tests/serve.mjs`, which applies `public/_headers`, so the production CSP is exercised. For any UI or gameplay change, look at the screenshots, not just the exit code.

## Invariants

- Anything the site serves goes in `public/`; nothing outside it is deployed.
- Keep it a static page with no build step, no bundler, no npm dependencies and no backend, unless the owner says otherwise.
- Three.js is pinned to r128 from cdnjs with an SRI `integrity` hash and `crossorigin="anonymous"`. Any version or URL change must update the SRI hash (take it from `https://api.cdnjs.com/libraries/three.js/<ver>?fields=sri` and verify it by hashing the file) and the CSP `script-src` in `public/_headers`, which allows only that exact file URL.
- All sound is synthesised live with the Web Audio API. Add no audio, image or model asset files.
- Fonts are self-hosted in `public/fonts/`, each with its OFL licence. Load nothing from Google Fonts or any other font CDN, which would send visitors' IPs to a third party.
- Keep the CSP working without `'unsafe-inline'`: no inline `<script>`, no inline `<style>` or `style="..."` attributes, and no `on*=` handlers in HTML. Setting `element.style.x` from JS is fine. A new external origin needs a matching CSP change in `public/_headers`.
- Controls are mobile-first: swipe left/right to change lanes, swipe up or tap to jump, plus the keyboard (arrows, A/D/W, Space). Keep both working, and keep `touch-action: none` on the stage.
- Collectables and obstacles must read apart at a glance, without relying on hue: collectables use `pickupMat` (warm gold that glows) and bob and spin through `bobbing`/`bob`; obstacles are cool or dark, never glow, never use `MeshBasicMaterial` and stay still; every low obstacle carries the `hurdle` marker and no tall one does. `tests/style.mjs` enforces the materials, the motion and the marker; `tests/smoke.mjs` checks the motion in the running game.
- The best score is stored in `localStorage` under `zoomies-best`. Keep reads and writes in try/catch.
