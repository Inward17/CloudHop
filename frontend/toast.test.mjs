// A toast shows only its message: no stray "null" text, and only errors get a Dismiss button and stay up.
// app.js is a browser script, so this pulls showToast out of it and runs it against a small fake element.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const app = readFileSync(new URL('public/app.js', import.meta.url), 'utf8');
const source = app.match(/function showToast\([\s\S]*?\r?\n\}/);
assert.ok(source, 'showToast not found in app.js');

// Mirrors the DOM: replaceChildren and append turn null into a "null" text node, as browsers do.
const node = (value) => (value && typeof value === 'object' ? value : { text: String(value) });
const toast = {
  children: [], attrs: {}, hidden: true, className: '',
  setAttribute(name, value) { this.attrs[name] = value; },
  replaceChildren(...items) { this.children = items.map(node); },
  append(...items) { this.children.push(...items.map(node)); },
  get textContent() { return this.children.map((child) => child.text ?? '').join(''); },
};
const timers = [];
const page = { appended: 0, append(node) { this.appended += 1; assert.equal(node, toast); } };
const dialog = { ...page };
let open = null;
const context = {
  document: { body: page, querySelector: () => open },
  toast, toastTimer: null,
  clearTimeout() {}, setTimeout(fn) { timers.push(fn); return timers.length; },
  text: (tag, value) => ({ tag, text: value }),
  el: (tag, props) => ({ tag, ...props }),
  icon: () => ({ tag: 'svg' }),
};
const showToast = vm.runInNewContext(`${source[0]}\nshowToast`, context);

showToast('Profile saved.', 'info');
assert.equal(toast.textContent, 'Profile saved.', 'an info toast must show only its message');
assert.equal(toast.children.length, 1);
assert.equal(toast.attrs.role, 'status');
assert.equal(timers.length, 1, 'info toasts fade');

showToast('Could not reach GitHub.');
assert.equal(toast.textContent, 'Could not reach GitHub.');
assert.equal(toast.attrs.role, 'alert');
assert.equal(toast.children[1]?.className, 'toast-close', 'errors get a Dismiss button');
assert.equal(timers.length, 1, 'errors stay until dismissed');
toast.children[1].onclick();
assert.equal(toast.hidden, true);

open = dialog;
showToast('Wrong name.');
assert.equal(dialog.appended, 1, 'a note about an open dialog shows inside it, not behind it');
open = null;
showToast(null);
assert.equal(toast.hidden, true);
console.log('toast tests passed');
