import { Store, validId } from "./store.js";

process.umask(0o077);
const [action, id] = process.argv.slice(2);
if (!["enroll", "rotate", "revoke"].includes(action) || !id || !validId(id)) {
  console.error("Usage: node dist/device.js enroll|rotate|revoke DEVICE_ID");
  process.exit(2);
}
const store = new Store(process.env.GTG_DATABASE ?? ".data/voice.sqlite");
try {
  if (action === "revoke") {
    if (!store.revoke(id)) throw new Error("Device not found");
  } else {
    console.log(JSON.stringify(store.enroll(id, action === "rotate")));
  }
} finally {
  store.close();
}
