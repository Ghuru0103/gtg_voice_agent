import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { mkdirSync, statSync } from "node:fs";
import { dirname } from "node:path";
import { DatabaseSync } from "node:sqlite";

export type Role = "device" | "agent";
export const validId = (id: string) => /^[a-z0-9][a-z0-9-]{0,47}$/.test(id);

function digest(secret: string) {
  return createHash("sha256").update(secret).digest("hex");
}

export class Store {
  private readonly db: DatabaseSync;

  constructor(path: string) {
    const dir = dirname(path);
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    if (statSync(dir).mode & 0o077) throw new Error("Database directory must be private (0700)");
    this.db = new DatabaseSync(path);
    this.db.exec(`
      PRAGMA busy_timeout = 3000;
      CREATE TABLE IF NOT EXISTS credentials (
        id TEXT PRIMARY KEY, device TEXT NOT NULL, agent TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS quotas (
        id TEXT PRIMARY KEY, day TEXT NOT NULL, count INTEGER NOT NULL
      );
    `);
  }

  enroll(id: string, rotate: boolean) {
    if (!validId(id)) throw new Error("Invalid device ID");
    const device = randomBytes(32).toString("base64url");
    const agent = randomBytes(32).toString("base64url");
    const sql = rotate
      ? "UPDATE credentials SET device = ?, agent = ? WHERE id = ?"
      : "INSERT INTO credentials (device, agent, id) VALUES (?, ?, ?) ON CONFLICT DO NOTHING";
    const result = this.db.prepare(sql).run(digest(device), digest(agent), id);
    if (!result.changes) throw new Error(rotate ? "Device not found" : "Device already enrolled");
    return { id, device, agent };
  }

  revoke(id: string) {
    return Boolean(this.db.prepare("DELETE FROM credentials WHERE id = ?").run(id).changes);
  }

  verify(id: string, role: Role, token: string) {
    if (!/^[A-Za-z0-9_-]{43}$/.test(token)) return false;
    const pair = this.db.prepare("SELECT device, agent FROM credentials WHERE id = ?").get(id);
    const stored = pair?.[role];
    return typeof stored === "string" && timingSafeEqual(Buffer.from(stored), Buffer.from(digest(token)));
  }

  reserve(id: string) {
    const day = new Date().toISOString().slice(0, 10);
    return Boolean(this.db.prepare(`
      INSERT INTO quotas (id, day, count) VALUES (?, ?, 1)
      ON CONFLICT(id) DO UPDATE SET day = excluded.day,
        count = CASE WHEN quotas.day = excluded.day THEN quotas.count + 1 ELSE 1 END
      WHERE quotas.day != excluded.day OR quotas.count < 5
    `).run(id, day).changes);
  }

  close() {
    this.db.close();
  }
}
