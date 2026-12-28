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
const again = app.match(/ {2}const again = .*\r?\n/);
assert.ok(again && /\n {2}again\(data\);/.test(app) && /\n {6}again\(fresh\);/.test(app), 'the first page and every refresh must ask again');
const waits = [];
const live = { isConnected: true };
const ask = vm.runInNewContext(`${again[0]}\nagain`, { document: page, live, refresh() { asked += 1; }, setTimeout(run, ms) { waits.push([run, ms]); } });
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
