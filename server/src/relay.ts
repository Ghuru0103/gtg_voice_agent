import { createServer, type ServerOptions } from "node:https";
import type { Duplex } from "node:stream";
import { WebSocket, WebSocketServer } from "ws";
import { Store, type Role } from "./store.js";

const FRAME_BYTES = 640; // 20 ms at 16 kHz, mono s16le.
const BUFFER_BYTES = FRAME_BYTES * 10;
const MAX_ROOMS = 32;
const MAX_UPGRADES_PER_MINUTE = 60;
const MAX_TRACKED_IPS = 1024;

interface Peer {
  socket: WebSocket;
  token: string;
  alive: boolean;
  allowance: number;
  updated: number;
}

interface Room {
  peers: Partial<Record<Role, Peer>>;
  started: boolean;
  timeout: NodeJS.Timeout;
}

function reject(socket: Duplex, status: string) {
  socket.end(`HTTP/1.1 ${status}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
}

export function createRelay(tls: ServerOptions, store: Store, sessionMs = 60_000) {
  const rooms = new Map<string, Room>();
  const attempts = new Map<string, number>();
  const ws = new WebSocketServer({ noServer: true, maxPayload: FRAME_BYTES, perMessageDeflate: false });
  const server = createServer({ ...tls, minVersion: "TLSv1.2", maxHeaderSize: 4096 }, (_request, response) => {
    response.writeHead(404, { "cache-control": "no-store" }).end();
  });
  server.maxConnections = 128;
  server.headersTimeout = 5_000;
  server.requestTimeout = 10_000;
  server.setTimeout(10_000, socket => socket.destroy());

  function end(id: string, room: Room, code: number, message: string) {
    if (rooms.get(id) !== room) return;
    rooms.delete(id);
    clearTimeout(room.timeout);
    for (const peer of Object.values(room.peers)) {
      peer.socket.close(code, message);
      const kill = setTimeout(() => peer.socket.terminate(), 500);
      kill.unref();
    }
  }

  function available(id: string, ip: string, role: Role, token: string) {
    const count = attempts.get(ip) ?? 0;
    if (count >= MAX_UPGRADES_PER_MINUTE || (!count && attempts.size >= MAX_TRACKED_IPS)) {
      return "429 Too Many Requests";
    }
    attempts.set(ip, count + 1);
    if (!store.verify(id, role, token)) return "401 Unauthorized";
    const room = rooms.get(id);
    if (room?.peers[role]) return "409 Conflict";
    if (!room && rooms.size >= MAX_ROOMS) return "503 Service Unavailable";
  }

  server.on("upgrade", (request, socket, head) => {
    const match = /^\/v1\/voice\/(device|agent)\/([a-z0-9][a-z0-9-]{0,47})$/.exec(request.url ?? "");
    if (!match || request.headers.origin) return reject(socket, "404 Not Found");
    const role = match[1] as Role;
    const id = match[2];
    const token = request.headers.authorization?.match(/^Bearer ([A-Za-z0-9_-]{43})$/)?.[1] ?? "";
    try {
      const refusal = available(id, request.socket.remoteAddress ?? "unknown", role, token);
      if (refusal) return reject(socket, refusal);
      ws.handleUpgrade(request, socket, head, client => {
        // The HTTP idle timeout is replaced by WebSocket heartbeat and session deadlines.
        request.socket.setTimeout(0);
        const room = rooms.get(id) ?? {
          started: false,
          peers: {},
          timeout: setTimeout(() => {
            const waiting = rooms.get(id);
            if (waiting) end(id, waiting, 1000, "peer wait expired");
          }, 15_000),
        };
        rooms.set(id, room);
        const peer: Peer = { socket: client, token, alive: true, allowance: 15, updated: performance.now() };
        room.peers[role] = peer;
        const other = room.peers[role === "agent" ? "device" : "agent"];
        client.on("pong", () => { peer.alive = true; });
        client.on("error", () => end(id, room, 1011, "connection error"));
        client.on("close", () => end(id, room, 1000, "peer disconnected"));
        client.on("message", (data, binary) => {
          try {
            const destinationRole = role === "agent" ? "device" : "agent";
            const destination = room.peers[destinationRole];
            if (!store.verify(id, role, token) ||
                (destination && !store.verify(id, destinationRole, destination.token))) {
              return end(id, room, 1008, "credential revoked");
            }
            const bytes = Buffer.isBuffer(data) ? data : Buffer.from(data as ArrayBuffer);
            if (!binary || bytes.length !== FRAME_BYTES || !room.started) {
              return end(id, room, 1008, "invalid audio frame");
            }
            const now = performance.now();
            peer.allowance = Math.min(15, peer.allowance + (now - peer.updated) * 0.055);
            peer.updated = now;
            if (peer.allowance < 1) return end(id, room, 1008, "audio rate exceeded");
            peer.allowance--;
            if (!destination || destination.socket.readyState !== WebSocket.OPEN ||
                destination.socket.bufferedAmount > BUFFER_BYTES) {
              return end(id, room, 1013, "audio peer unavailable");
            }
            destination.socket.send(bytes, { binary: true }, error => {
              if (error) end(id, room, 1011, "connection error");
            });
          } catch {
            end(id, room, 1011, "session failed");
          }
        });
        if (!other) {
          client.send("waiting");
          return;
        }
        try {
          if (!store.verify(id, role === "agent" ? "device" : "agent", other.token)) {
            return end(id, room, 1008, "credential revoked");
          }
          if (!store.reserve(id)) return end(id, room, 1008, "daily session limit");
          clearTimeout(room.timeout);
          room.timeout = setTimeout(() => end(id, room, 1000, "session expired"), sessionMs);
          room.started = true;
          other.socket.send("ready");
          client.send("ready");
        } catch {
          end(id, room, 1011, "session failed");
        }
      });
    } catch {
      if (!socket.destroyed) reject(socket, "503 Service Unavailable");
    }
  });

  let ticks = 0;
  const sweep = setInterval(() => {
    ticks++;
    if (ticks % 60 === 0) attempts.clear();
    for (const [id, room] of rooms) {
      for (const role of ["device", "agent"] as const) {
        const peer = room.peers[role];
        if (!peer) continue;
        try {
          if (!store.verify(id, role, peer.token)) {
            end(id, room, 1008, "credential revoked");
            break;
          }
          if (ticks % 5 === 0) {
            if (!peer.alive) {
              end(id, room, 1001, "heartbeat expired");
              break;
            }
            peer.alive = false;
            peer.socket.ping();
          }
        } catch {
          end(id, room, 1011, "session failed");
          break;
        }
      }
    }
  }, 1000);
  sweep.unref();

  return {
    server,
    close() {
      clearInterval(sweep);
      for (const [id, room] of rooms) end(id, room, 1001, "server stopping");
      ws.close();
      return new Promise<void>(resolve => server.close(() => resolve()));
    },
  };
}
