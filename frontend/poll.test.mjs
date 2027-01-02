// An open project page asks for news every 15 seconds, but not while its tab is hidden: that used up GitHub's hourly limit.
// app.js is a browser script, so this pulls the poll code out of it and runs it with a fake page and timer.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const app = readFileSync(new URL('public/app.js', import.meta.url), 'utf8');
const source = app.match(/function startPoll\([\s\S]*?\r?\ndocument\.addEventListener\('visibilitychange'.*\r?\n/);
assert.ok(source, 'startPoll not found in app.js');
assert.ok(/\n {2}startPoll\(refresh\);/.test(app), 'the project page must poll through startPoll');

let tick = null;
let changed = null;
const page = { hidden: false, addEventListener(name, run) { if (name === 'visibilitychange') changed = run; } };
const { startPoll, stopPoll } = vm.runInNewContext(`let pollTimer = null; let pollRefresh = null;\n${source[0]}\n({ startPoll, stopPoll })`, {
  document: page, setInterval(run) { tick = run; return 1; }, clearInterval() { tick = null; },
});

let asked = 0;
startPoll(() => { asked += 1; });
tick();
assert.equal(asked, 1);
page.hidden = true;
changed();
tick();
tick();
assert.equal(asked, 1, 'a hidden tab must not ask');
page.hidden = false;
changed();
assert.equal(asked, 2, 'back in view, it asks at once');
stopPoll();
changed();
assert.equal(asked, 2, 'a page the user left must not ask');

// The server may answer with the last known runs and say newer ones are on their way: the page asks again 2 seconds later, once.
const again = app.match(/ {2}let soon;\r?\n {2}const again = [\s\S]*?\r?\n {2}\};\r?\n/);
assert.ok(again && /\n {2}again\(data\);/.test(app) && /\n {6}again\(fresh\);/.test(app), 'the first page and every refresh must ask again');
const waits = [];
const live = { isConnected: true };
const ask = vm.runInNewContext(`${again[0]}\nagain`, { document: page, live, refresh() { asked += 1; }, setTimeout(run, ms) { waits.push([run, ms]); }, clearTimeout() {} });
ask({ renewing: false });
ask({});
assert.equal(waits.length, 0, 'nothing newer is coming');
ask({ renewing: true });
assert.equal(waits[0][1], 2000);
waits[0][0]();
assert.equal(asked, 3);
live.isConnected = false;
waits[0][0]();
assert.equal(asked, 3, 'a page the user left must not ask');
console.log('poll tests passed');

// The overview asks again soon while the server renews its run list: one follow-up at a time, however many refreshes
// got that answer, and an older answer that arrives late never replaces a newer one.
const overview = app.match(/async function renderOverview\(data\) \{[\s\S]*?\r?\n\}/);
assert.ok(overview, 'renderOverview not found in app.js');
const pending = [];
const followUps = new Map();
const cards = [];
let poll;
let followUpId = 0;
const project = { id: 'p1', clouds: {} };
const state = {
  project, el: () => ({ isConnected: true, replaceChildren: (...items) => cards.push(...items) }), healthCards: (data) => [data.n],
  projectHeader: () => [{}], keepFocus: (_box, draw) => draw(), setPage() {}, askCard() {}, showToast() {}, projectsCache: [], document: { hidden: false },
  startPoll: (refresh) => { poll = refresh; }, api: () => new Promise((resolve) => pending.push(resolve)),
  setTimeout: (run) => { followUps.set(++followUpId, run); return followUpId; }, clearTimeout: (id) => followUps.delete(id),
};
await vm.runInNewContext(`${overview[0]}\nrenderOverview`, state)({ project, renewing: true });
const rounds = [poll(), poll(), poll()];
for (const n of [3, 1, 2]) {
  await new Promise((resolve) => setImmediate(resolve)); // Each answer arrives on its own.
  pending[n - 1]({ project, n, renewing: true });
}
await Promise.all(rounds);
assert.equal(followUps.size, 1, 'one follow-up, not one for each refresh');
assert.deepEqual(cards, [3], 'only the newest answer is drawn');
console.log('overview refresh tests passed');
