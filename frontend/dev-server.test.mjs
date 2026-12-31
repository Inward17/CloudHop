// A broken address gets a 400 and the dev server keeps running.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { request } from 'node:http';

const PORT = 5199;
const server = spawn(process.execPath, [new URL('dev-server.mjs', import.meta.url).pathname.replace(/^\/([A-Z]:)/i, '$1')], { env: { ...process.env, PORT }, stdio: ['ignore', 'pipe', 'inherit'] });
// fetch would tidy the address up before sending it, so this uses the plain client.
const status = (path) => new Promise((done, fail) => { request({ host: '127.0.0.1', port: PORT, path }, (answer) => { answer.resume(); done(answer.statusCode); }).on('error', fail).end(); });
try {
  await new Promise((ready, fail) => { server.stdout.once('data', ready); server.once('exit', () => fail(new Error('the dev server did not start'))); });
  assert.equal(await status('/%E0%A4%A'), 400);
  assert.equal(await status('/'), 200, 'still running');
  console.log('dev server tests passed');
} finally {
  server.kill();
}
