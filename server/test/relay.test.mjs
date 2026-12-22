import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import WebSocket from "ws";
import { createRelay } from "../dist/relay.js";
import { Store } from "../dist/store.js";

const space = mkdtempSync(join(tmpdir(), "gtg-test-"));
const keyPath = join(space, "key.pem");
const certPath = join(space, "cert.pem");
execFileSync("openssl", [
  "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
  "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
  "-keyout", keyPath, "-out", certPath,
], { stdio: "ignore" });
const cert = readFileSync(certPath);
const database = join(space, "state.sqlite");
const store = new Store(database);
const peer = store.enroll("unit", false);
const relay = createRelay({ cert, key: readFileSync(keyPath) }, store, 1400);
relay.server.listen(0, "127.0.0.1");
await once(relay.server, "listening");
const base = `wss://127.0.0.1:${relay.server.address().port}`;

after(async () => {
  await relay.close();
  store.close();
  rmSync(space, { recursive: true, force: true });
});

function connect(role, token, id = "unit", options = {}) {
  return new WebSocket(`${base}/v1/voice/${role}/${id}`, {
    headers: { Authorization: `Bearer ${token}` }, ca: cert,
    ...options,
  });
}

async function rejected(socket, code) {
  const [, response] = await once(socket, "unexpected-response");
  assert.equal(response.statusCode, code);
  response.resume();
}

async function room(credentials = peer) {
  const device = connect("device", credentials.device, credentials.id);
  assert.equal((await once(device, "message"))[0].toString(), "waiting");
  const deviceReady = once(device, "message");
  const agent = connect("agent", credentials.agent, credentials.id);
  const agentReady = once(agent, "message");
  const messages = await Promise.all([deviceReady, agentReady]);
  assert.deepEqual(messages.map(([data]) => data.toString()), ["ready", "ready"]);
  return { device, agent };
}

test("TLS verification and role-scoped header-only authentication", async () => {
  await assert.rejects(once(connect("device", peer.device, "unit", { ca: undefined }), "open"),
    { code: "DEPTH_ZERO_SELF_SIGNED_CERT" });
  await rejected(connect("device", ""), 401);
  await rejected(connect("agent", peer.device), 401);
  await rejected(connect("device", peer.device, "unknown"), 401);
  await rejected(connect("device", peer.device, "unit?token=ignored"), 404);
  await rejected(connect("device", peer.device, "unit", { origin: "https://example.test" }), 404);
});

test("authorized PCM relay works in both directions, rejects duplicate peers and ends with either peer", async () => {
  const { device, agent } = await room();
  await rejected(connect("device", peer.device), 409);
  const microphone = Buffer.alloc(640, 13);
  const playback = Buffer.alloc(640, 27);
  const toAgent = once(agent, "message");
  const toDevice = once(device, "message");
  device.send(microphone);
  agent.send(playback);
  assert.deepEqual(await toAgent, [microphone, true]);
  assert.deepEqual(await toDevice, [playback, true]);
  const terminated = once(agent, "close");
  device.close();
  assert.equal((await terminated)[0], 1000);
});

test("invalid frames and revocation terminate both authorized peers", async () => {
  const invalid = await room(store.enroll("invalid", false));
  const invalidClosed = Promise.all([once(invalid.agent, "close"), once(invalid.device, "close")]);
  invalid.agent.send(Buffer.alloc(639));
  for (const [code] of await invalidClosed) assert.equal(code, 1008);

  const credentials = store.enroll("revoked", false);
  const live = await room(credentials);
  assert.ok(store.revoke("revoked"));
  const revoked = Promise.all([once(live.device, "close"), once(live.agent, "close")]);
  live.device.send(Buffer.alloc(640));
  for (const [code] of await revoked) assert.equal(code, 1008);
  await rejected(connect("device", credentials.device, credentials.id), 401);
});

test("session deadline and durable credential rotation and daily quota", async () => {
  const old = store.enroll("quota", false);
  const { agent, device } = await room(old);
  assert.deepEqual((await once(agent, "close")).map(value => value.toString()), ["1000", "session expired"]);
  if (device.readyState !== WebSocket.CLOSED) await once(device, "close");
  const reopened = new Store(database);
  try {
    const updated = reopened.enroll("quota", true);
    assert.equal(store.verify("quota", "device", old.device), false);
    assert.equal(store.verify("quota", "device", updated.device), true);
    for (let remaining = 4; remaining > 0; remaining--) assert.equal(reopened.reserve("quota"), true);
    assert.equal(store.reserve("quota"), false);
  } finally {
    reopened.close();
  }
});
