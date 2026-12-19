// Game rules test with no dependencies (Node >= 22).
// Usage: node tests/rules.mjs
// Runs public/rules.js in a bare context with no DOM, THREE, storage or audio and checks the
// score, the speeds, the jump arc, collisions per thing type, rewards and row planning.
import vm from 'node:vm';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync(new URL('../public/rules.js', import.meta.url), 'utf8');
assert.doesNotMatch(src.replace(/\/\/.*$/gm, ''), /\b(document|THREE|localStorage|sessionStorage|AudioContext|webkitAudioContext|navigator|matchMedia|requestAnimationFrame)\b/,
  'rules.js must not touch the DOM, THREE, storage or audio');
const ctx = {};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(src, ctx);
const R = ctx.ZoomiesRules;

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test('score: half a point per unit run, 10 per kibble, plus bonus', () => {
  assert.equal(R.score({ dist: 0, eaten: 0, bonus: 0 }), 0);
  assert.equal(R.score({ dist: 101, eaten: 3, bonus: 25 }), 50 + 30 + 25);
});

test('speed: each level starts faster up to 30, and the run ramps up to 44', () => {
  assert.equal(R.levelSpeed(0), 17);
  assert.equal(R.levelSpeed(2), 22);
  assert.equal(R.levelSpeed(20), 30);
  assert.equal(R.rampSpeed(20, 1), 20.3);
  assert.equal(R.rampSpeed(43.99, 1), 44);
});

test('spawn gap: shrinks with speed but never below 9, plus up to 5 at random', () => {
  assert.equal(R.nextSpawnGap(0, () => 0), 17);
  assert.equal(R.nextSpawnGap(100, () => 0), 9);
  assert.equal(R.nextSpawnGap(100, () => 0.5), 11.5);
});

test('level progress: rows stop 15 before the end, the finish is due at 650', () => {
  assert.deepEqual({ ...R.levelProgress(0) }, { spawning: true, finishDue: false, percent: 0 });
  assert.deepEqual({ ...R.levelProgress(325) }, { spawning: true, finishDue: false, percent: 50 });
  assert.equal(R.levelProgress(635).spawning, false);
  assert.equal(R.levelProgress(649).finishDue, false);
  assert.deepEqual({ ...R.levelProgress(700) }, { spawning: false, finishDue: true, percent: 100 });
});

test('jump arc: from the ground only, peaks near v^2/2g, clears a hurdle, lands back at rest', () => {
  const g = 26, dt = 1 / 60;
  assert.ok(R.onGround(R.BASE_Y));
  let py = R.BASE_Y, vy = R.JUMP_VY, peak = py, steps = 0;
  do { ({ py, vy } = R.stepJump(py, vy, dt)); peak = Math.max(peak, py); steps++; assert.ok(steps < 600, 'never lands'); }
  while (!R.onGround(py));
  assert.ok(Math.abs(peak - (R.BASE_Y + R.JUMP_VY ** 2 / (2 * g))) < 0.1, `peak ${peak}`);
  assert.ok(Math.abs(steps * dt - 2 * R.JUMP_VY / g) < 0.05, `airtime ${steps * dt}`);
  assert.ok(peak >= 1.3, 'a jump clears a low obstacle');
  ({ py, vy } = R.stepJump(py, vy, dt));
  assert.equal(py, R.BASE_Y);
  assert.equal(vy, 0);
  assert.ok(!R.onGround(R.BASE_Y + 0.5));
});

test('collisions per thing type', () => {
  const at = (x, y, z) => ({ x, y, z });
  const ground = R.BASE_Y, high = 2;
  // Kibble: close in lane and height.
  assert.ok(R.collides('kibble', at(0, 0.9, 0.5), 0, ground));
  assert.ok(!R.collides('kibble', at(2.3, 0.9, 0), 0, ground), 'other lane');
  assert.ok(!R.collides('kibble', at(0, 0.9, -2), 0, ground), 'not yet reached');
  assert.ok(!R.collides('kibble', at(0, 0.9, 0), 0, 2.5), 'jumped over');
  // Bowl: eaten unless jumped well over.
  assert.ok(R.collides('bowl', at(0, 0.3, 0), 0, ground));
  assert.ok(!R.collides('bowl', at(0, 0.3, 0), 0, high));
  // Tall obstacles cannot be jumped; low ones can.
  assert.ok(R.collides('tall', at(0, 0, 0.5), 0, high));
  assert.ok(!R.collides('tall', at(2.3, 0, 0), 0, ground), 'other lane');
  assert.ok(!R.collides('tall', at(0, 0, -1.5), 0, ground), 'not yet reached');
  assert.ok(R.collides('low', at(0, 0, 0.5), 0, ground));
  assert.ok(!R.collides('low', at(0, 0, 0), 0, 1.4), 'jumped over');
  assert.ok(!R.collides('low', at(0, 0, 0.8), 0, ground), 'low obstacles are shallower than tall ones');
  // The finish counts in any lane and at any height once it reaches the cat.
  assert.ok(!R.collides('finish', at(0, 0, -1), 0, ground));
  assert.ok(R.collides('finish', at(0, 0, -0.4), 2.3, high));
  assert.ok(R.collides('finish', at(0, 0, 5), 0, ground));
});

test('rewards: kibble and bowls only', () => {
  assert.deepEqual({ ...R.reward('kibble') }, { eaten: 1, bonus: 0 });
  assert.deepEqual({ ...R.reward('bowl') }, { eaten: 5, bonus: 25 });
  for (const t of ['tall', 'low', 'finish']) assert.equal(R.reward(t), null);
});

// mulberry32: a small seeded random in [0, 1).
const seeded = (seed) => () => {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
const level = { tall: { bookcase: 0, armchair: 0, plant: 0 }, low: { pouffe: 0, books: 0 } };
const plain = (row) => Array.from(row, (p) => ({ ...p }));

test('row planning: the same seed plans the same row', () => {
  for (let s = 0; s < 20; s++) assert.deepEqual(plain(R.planRow(level, seeded(s))), plain(R.planRow(level, seeded(s))));
});

test('row planning: fixed draws give the expected row', () => {
  const draws = (xs) => { let i = 0; return () => xs[i++]; };
  // Free lane 1 gets a bowl; lane 0 a tall obstacle (2nd of 3); lane 2 a low one (2nd of 2).
  assert.deepEqual(plain(R.planRow(level, draws([0.5, 0.4, 0.5, 0.1, 0.6, 0.9]))), [
    { type: 'tall', sub: 'armchair', lane: 0, dz: 0 },
    { type: 'bowl', sub: null, lane: 1, dz: -1 },
    { type: 'low', sub: 'books', lane: 2, dz: 0 },
  ]);
  // Free lane 0 gets a line of three kibble; lane 1 nothing; lane 2 a tall obstacle.
  assert.deepEqual(plain(R.planRow(level, draws([0, 0.5, 0.5, 0.9, 0.2, 0]))), [
    { type: 'kibble', sub: null, lane: 0, dz: -0 },
    { type: 'kibble', sub: null, lane: 0, dz: -2.2 },
    { type: 'kibble', sub: null, lane: 0, dz: -4.4 },
    { type: 'tall', sub: 'bookcase', lane: 2, dz: 0 },
  ]);
});

test('row planning: every row leaves one lane free of obstacles, and pickups only there', () => {
  const kinds = new Set();
  for (let s = 0; s < 2000; s++) {
    const row = R.planRow(level, seeded(s));
    const blocked = new Set(row.filter((p) => p.type === 'tall' || p.type === 'low').map((p) => p.lane));
    const pickupLanes = new Set(row.filter((p) => p.type === 'kibble' || p.type === 'bowl').map((p) => p.lane));
    assert.ok(blocked.size <= 2, `seed ${s}: all lanes blocked`);
    assert.ok(pickupLanes.size <= 1, `seed ${s}: pickups in two lanes`);
    for (const l of pickupLanes) assert.ok(!blocked.has(l), `seed ${s}: pickup behind an obstacle`);
    for (const p of row) {
      assert.ok(p.lane >= 0 && p.lane < R.LANES.length);
      if (p.type === 'tall' || p.type === 'low') assert.ok(p.sub in level[p.type], `seed ${s}: unknown ${p.type} ${p.sub}`);
      kinds.add(p.type);
    }
  }
  assert.deepEqual([...kinds].sort(), ['bowl', 'kibble', 'low', 'tall']);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); } catch (e) { failed++; console.error(`FAIL ${name}\n  ${e.message}`); }
}
if (failed) process.exitCode = 1;
else console.log(`OK: ${tests.length} rules checks`);
