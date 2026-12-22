# Private GTG Voice trial

## Relay and enrollment

Run the relay under a dedicated, unprivileged account. Start from a private state
directory with mode 0700. Build in `server/` using the pinned Node dependency
lockfile. Set `GTG_DATABASE` to the SQLite file in the private directory and
supply certificate and key paths in `GTG_TLS_CERT` and `GTG_TLS_KEY`. Store the
TLS key outside the checkout with restricted permissions. The `GTG_HOST` default
is `127.0.0.1`, and `GTG_PORT` defaults to 8787. The relay accepts only explicit
loopback or supported private IP addresses, refuses wildcard binds and always
requires TLS. Any remote trial should be restricted to an approved private
network. A private TLS hostname for the phone and a loopback path for the agent
can be provided by private DNS and an approved private network ingress. Do not
enable public routing.

Run `node dist/device.js enroll demo` from a private operator terminal. It emits
one device token and one differently scoped agent token. The CLI and service
must use the same database and service identity. Transfer credentials using an
approved private channel. Keep them out of URL queries, terminal capture and
Git. Use `rotate demo` to replace both credentials, and `revoke demo` to remove
them. Active connections are checked before relaying each frame and at least
once per second during silence. A disconnected peer ends the entire session.

Pair manually by entering the private relay HTTPS origin, device ID and device
token in Android. It holds these fields in memory and disables platform view
state saving and token autofill. There are no incoming deep links or remote
enrollment routes.

The draft systemd unit in `server/deploy/` assumes those install paths and the
`gtg-voice` account. Verify the Node binary path and service user's access to
the TLS key. Reload and enable the unit only when deployment is approved.
A date-based quota survives the relay's restart. In-progress sessions are ended.

## Local agent

Run from `agent/` with the pinned Python environment. Set `GTG_AGENT_URL` to
the loopback WSS agent endpoint, `GTG_AGENT_TOKEN` to the agent token, and
`GTG_WHISPER_MODEL` to a previously approved, existing multilingual Faster
Whisper model directory. The agent does not fetch a model. Install eSpeak NG
with Tamil and English voices only after operator approval. The agent uses
`qwen2.5:3b` on the existing local Ollama API by default. Override the model name
with `GTG_OLLAMA_MODEL`. If the agent is connecting through an approved local CA,
set `GTG_AGENT_CA` to the CA certificate file. Its TLS hostname must still
match the endpoint. Start `uv run --locked python main.py` and connect the
phone within the 15-second peer window. Start the agent afresh for each session.

When the agent hears a complete utterance, it transcribes it locally, requests a
short reply from the existing Ollama service, and plays synthesized PCM back to
the device. The prototype processes one turn at a time and does not support
interrupting playback. Its six most recent messages live only in memory until
disconnect. No audio or transcript is written to SQLite. Actual Tamil and English
quality still requires local model and device testing.

## Protocol

The paths are `/v1/voice/device/{id}` and `/v1/voice/agent/{id}` with distinct
Bearer credentials. On successful upgrade the first peer receives `waiting`.
After both join, each receives `ready` and can send binary frames. Each frame
is 640 bytes, little-endian signed 16-bit mono PCM at 16 kHz (20 ms). The
server rejects text frames from peers and rejects browser Origins. Upgrade
keys in queries are rejected. Each device ID permits one paired session at a
time, five pairings per UTC day across restarts, and a 60-second active session.
The relay bounds connection count, upgrade attempts, frame size, send rate
and outbound buffer occupancy. It never interprets an audio frame as a command.

Run one relay per state database. Do not start a second listener sharing the
database as a substitute for load balancing. Use the service shutdown or revoke
the demo credentials to end a trial. Persist only the enrollment hashes and
quota records. Back up and restore SQLite privately using a consistent database
backup while the service is stopped. Check dependency advisories on all three
components before live deployment. Server API and synthetic media tests do not
establish Realme performance or production readiness.
