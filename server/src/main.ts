import { readFileSync } from "node:fs";
import { isIP } from "node:net";
import { createRelay } from "./relay.js";
import { Store } from "./store.js";

process.umask(0o077);
const host = process.env.GTG_HOST ?? "127.0.0.1";
const port = Number(process.env.GTG_PORT ?? "8787");
const certPath = process.env.GTG_TLS_CERT;
const keyPath = process.env.GTG_TLS_KEY;
const privateBind = isIP(host) === 4
  ? /^(127\.|10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.)/.test(host)
  : isIP(host) === 6 && (host === "::1" || /^f[cd][0-9a-f]{2}:/i.test(host));
if (!certPath || !keyPath || !Number.isInteger(port) || port < 1 || port > 65535 ||
    !privateBind) {
  throw new Error("Set a certificate, key, valid port and explicit local or private bind address");
}
const store = new Store(process.env.GTG_DATABASE ?? ".data/voice.sqlite");
const relay = createRelay({ cert: readFileSync(certPath), key: readFileSync(keyPath) }, store);
relay.server.listen(port, host, () => console.log("GTG Voice TLS relay listening"));
for (const signal of ["SIGINT", "SIGTERM"] as const) {
  process.once(signal, () => void relay.close().then(() => store.close()));
}
