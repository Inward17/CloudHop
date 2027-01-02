// The approval dialog: nothing runs without the button, a destroy needs the cloud typed, and a request that came from a
// link says so. app.js is a browser script, so this pulls propose out of it and runs it against small fake elements.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const app = readFileSync(new URL('public/app.js', import.meta.url), 'utf8');
const source = app.match(/async function propose\([\s\S]*?\r?\n\}/);
assert.ok(source, 'propose not found in app.js');

const el = (tag, props = {}, ...children) => ({ tag, ...props, children: children.flat().filter(Boolean) });
const words = (node) => (typeof node === 'string' ? node : (node.children ?? []).map(words).join(' '));
const find = (node, match) => (typeof node === 'string' ? null : match(node) ? node : (node.children ?? []).reduce((hit, child) => hit ?? find(child, match), null));

const open = async (proposal, ...rest) => {
  const calls = [];
  const dialog = { shown: false, showModal() { this.shown = true; }, close() { this.shown = false; }, replaceChildren(...children) { this.children = children; } };
  const context = {
    api: async (path, options) => { calls.push([path, options.body]); return path.endsWith('/command') ? proposal : {}; },
    proposalDialog: dialog, showToast() {}, el, icon: () => null, costLine: () => null,
    text: (tag, value) => el(tag, {}, value), notice: (value) => el('p', {}, value),
    field: (label, props) => { const input = el('input', { ...props, value: '' }); return [el('label', {}, label, input), input]; },
    action: (_button, run) => run,
  };
  await vm.runInNewContext(`${source[0]}\npropose`, context)({ id: 'p1', repo: 'acme/shop' }, 'the command', ...rest);
  return { calls, dialog, button: (name) => find(dialog, (node) => node.tag === 'button' && words(node) === name), input: find(dialog, (node) => node.tag === 'input') };
};
const deploy = { action: 'deploy', cloud: 'aws', source: '', summary: 'Deploy to AWS', warnings: [] };
const destroy = { action: 'destroy', cloud: 'gcp', source: '', summary: 'Permanently delete everything', warnings: ['It cannot be undone.'], confirmText: 'gcp' };

const typed = await open(deploy);
assert.ok(typed.dialog.shown);
assert.equal(typed.calls.length, 1, 'opening the dialog runs nothing');
assert.doesNotMatch(words(typed.dialog), /A link asked for this/);
assert.match(words(typed.dialog), /acme\/shop/, 'the dialog names the project');
assert.equal(typed.button('Cancel').autofocus, true, 'Enter does not approve by accident');
await typed.button('Approve and run').onclick();
assert.equal(typed.calls[1][0], '/projects/p1/run');
assert.equal(typed.calls[1][1].approved, true);

const linked = await open(destroy, undefined, undefined, () => true);
assert.match(words(linked.dialog), /A link asked for this/);
assert.equal(linked.calls.length, 1, 'a link only opens the dialog');
assert.equal(linked.button('Cancel').autofocus, false, 'the box to type in comes first');
assert.equal((await open(destroy, undefined, undefined, () => false)).dialog.shown, false, 'the user went to another page while it was worked out');
const button = linked.button('Destroy');
assert.equal(button.disabled, true, 'destroy waits for the cloud name');
for (const [value, disabled] of [['aws', true], ['gcp', false], ['gcp ', true], ['gcp', false]]) {
  linked.input.value = value;
  linked.input.oninput();
  assert.equal(button.disabled, disabled, `typed ${JSON.stringify(value)}`);
}
await button.onclick();
assert.equal(linked.calls[1][1].confirmText, 'gcp');

const route = app.match(/if \(ask && current\(\)\) \{[\s\S]*?\r?\n {6}\}/)?.[0] ?? '';
assert.match(route, /history\.replaceState/, 'a reload does not open the dialog again');
assert.match(route, /ask\.slice\(0, 200\), undefined, undefined, current\)/, 'an ?ask= link is marked as a link');
console.log('proposal tests passed');
