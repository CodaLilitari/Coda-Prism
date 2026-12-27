// Offline interoperability check against Tristamus web-mp. Requires Node.js 22+.
// Supply a local checkout of the cited web engine and a Prism-created mod.
// No live lobby, browser, game data or network transport is used.
import assert from 'node:assert/strict';
import { Console } from 'node:console';
import { createHash } from 'node:crypto';
import { readFileSync, statSync } from 'node:fs';
import { basename, extname, join, posix } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const revision = '5e3aa80b3c0ddf425959f892df35450f3ec8e617';
const digests = {
  'maps.js': '2f00ffd489cc758f0fc40457381238d2ea45cf3a814ae94b12a389f61a587da6',
  'mods.js': '2b1432f138a822d70ee612b2439438ca9dac1c2b7ecf5cf8c2cb9f52258b4c73',
  'test/helpers.mjs': 'a3069909860a05a45cd4d830f9f9a7f5e0f55983e18d6d6725d231aa14ad2c10',
};
const [wasm, archive, fingerprint] = process.argv.slice(2);
if (!wasm || !archive || !/^[0-9a-f]{64}$/.test(fingerprint ?? '') || process.argv.length !== 5) {
  throw Error('Usage: node tools/verify_zone.mjs PATH_TO_packaging/wasm MOD.gob MOD_FINGERPRINT');
}
const hash = data => createHash('sha256').update(data).digest('hex');
function source(name) {
  const body = readFileSync(join(wasm, name), 'utf8').replaceAll('\r\n', '\n');
  assert.equal(hash(body), digests[name], name + ' differs from web-mp ' + revision);
  return body;
}

// Load only the three pinned texts, independent of the checkout's package setup.
const helpers = source('test/helpers.mjs');
const { makeGob, makeFS, makeIDB } = await import(
  'data:text/javascript;base64,' + Buffer.from(helpers).toString('base64')
);
const log = new Console(process.stderr);
const engine = ['maps.js', 'mods.js'].map(name =>
  new Function('Module', 'indexedDB', 'console', source(name))
);
const leaf = basename(archive);
const ext = extname(leaf).toLowerCase();
assert.ok(['.goo', '.gob'].includes(ext), 'Choose a Prism GOB or GOO');
const mots = ext === '.goo';
const root = mots ? '/mots' : '/jk1';
const path = 'jkmods/0-Prism';
const size = statSync(archive).size;
assert.ok(size > 0 && size <= 512 * 1024 * 1024, 'Invalid Zone package size');
const payload = readFileSync(archive);

async function until(ready, label) {
  const start = Date.now();
  while (!ready()) {
    if (Date.now() - start > 30000) throw Error('Timed out waiting for ' + label);
    await delay(5);
  }
}

async function client(host) {
  // A tiny stand-in for installed resources. The engine only needs mount names.
  const fixture = makeGob([{ name: 'misc\\prism.txt', bytes: Buffer.from('synthetic') }]);
  const files = {
    [root + (mots ? '/resource/Jkmres.goo' : '/resource/Res2.gob')]: fixture,
    [root + (mots ? '/episode/JKM_MP.goo' : '/episode/JK1MP.gob')]: fixture,
  };
  if (host) files[posix.join(root, path, leaf)] = payload;
  const pending = new Set();
  const db = makeIDB();
  const mod = {
    FS: makeFS(files, root),
    arguments: [...(mots ? ['-motsCompat'] : []), ...(host ? ['-path', path] : [])],
    jkModFolders: host ? [{ name: 'Prism', path }] : [],
    preRun: [],
    addRunDependency: d => pending.add(d),
    removeRunDependency: d => pending.delete(d),
  };
  for (const load of engine) load(mod, db, log);
  for (const init of mod.preRun) init();
  await until(() => pending.size === 0, 'mod discovery');
  return mod;
}

async function exercise(direct) {
  const host = await client(true);
  const guest = await client(false);
  const current = host.jkMods.current();
  assert.equal(current?.fp, fingerprint, 'JS packer disagrees with the Prism receipt');
  assert.equal(guest.jkMods.current(), null);
  const counts = { direct: 0, relay: 0 };
  const route = (from, to) => ({
    mapDirect: () => direct,
    rtcEnabled: () => direct,
    mapSend(id, bytes, method) {
      assert.equal(id, from === 1 ? 2 : 1);
      const via = direct && method !== 'relay' ? 'direct' : 'relay';
      const data = bytes.slice(0);
      if (via === 'relay') assert.ok(data.byteLength <= 65536);
      counts[via]++;
      setImmediate(() => to.jkMaps.onFrame(from, data, via));
      return via;
    },
  });
  host.jkNet = route(1, guest);
  guest.jkNet = route(2, host);
  host.jkMods.host();
  await delay(50);
  const joinGame = async expected => {
    guest.jkMods.fetch(host.jkMods.tail());
    await until(() => guest.jkMods.state() !== 0, 'mod transfer');
    assert.equal(guest.jkMods.state(), expected);
  };
  await joinGame(3);  // Restart with the incoming mod.
  const destination = guest.jkMods.restart();
  assert.equal(destination, 'netmods/' + fingerprint.slice(0, 16));
  const prefix = posix.join(root, destination) + '/';
  const received = [...guest.FS.files].filter(([name]) => name.startsWith(prefix));
  assert.deepEqual(received.map(([name]) => name), [prefix + leaf]);
  assert.deepEqual(Buffer.from(received[0][1]), payload);
  assert.equal(guest.jkMods.current()?.fp, fingerprint);
  const frames = { ...counts };
  assert.ok(direct ? frames.direct > 0 : frames.direct === 0 && frames.relay > 0);
  await joinGame(1);  // Already installed and ready.
  assert.deepEqual(counts, frames, 'Rejoining sent additional frames');
  return { frames, byte_exact: true, rejoin: 'ready' };
}

const report = {
  revision, game: mots ? 'mots' : 'jk', bytes: size, sha256: hash(payload),
  mod_fingerprint: fingerprint, direct: await exercise(true), relay: await exercise(false),
};
console.log(JSON.stringify(report, null, 2));
