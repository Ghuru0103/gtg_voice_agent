# GTG Voice

Original private project code for a TLS voice relay, an Android 12+ microphone
and playback client, and a local Pipecat voice agent. OpenLine provided an
architectural reference for separating control, phone and agent. GTG Voice uses
Android's public app audio APIs and does not require debugging, a default dialer
role or intrusive phone permissions.

This is an in-app internet voice session over Wi-Fi or mobile data. The app
does not capture, inject, originate or answer SIM calls. Android's public APIs
do not give ordinary third-party apps access to carrier-call audio. Any future
PSTN integration requires a separate supported carrier or hardware interface.

## Use the voice agent

Install the [signed GTG Voice APK](releases/GTGVoice-0.1.0.apk) on an Android 12+
phone. Run the relay and agent on your Linux server, then connect from the app
over Wi-Fi or mobile data.

1. **Start the relay.** From `server/` on a machine with Node.js 22.13 or
   newer, run `npm ci --ignore-scripts` and `npm run build`. Set
   `GTG_TLS_CERT` and `GTG_TLS_KEY` to your server's certificate and key
   paths, then run `npm start`. The Android app needs a private HTTPS origin
   it can reach, with a certificate it trusts. See the
   [private networking and certificate setup](docs/OPERATIONS.md#relay-and-enrollment).
2. **Enroll the phone.** In a second terminal, run
   `npm run device -- enroll realme7` from `server/` using the same service
   account and database as the relay. The command outputs a device token for
   the app and a separate agent token for the server. Keep both out of Git
   and chat.
3. **Prepare the app and start the agent.** In the APK, enter your private
   HTTPS origin, `realme7`, and the device token. On the server, make sure
   Ollama is running, eSpeak NG is installed, and a local multilingual Faster
   Whisper model directory is available. From `agent/`, run
   `uv sync --locked`. Set `GTG_AGENT_URL` to your loopback agent endpoint,
   such as `wss://localhost:8787/v1/voice/agent/realme7` when the endpoint's
   certificate matches `localhost`. Set `GTG_AGENT_TOKEN` to the agent token
   and `GTG_WHISPER_MODEL` to the existing model directory. Then run
   `uv run --locked python main.py`. See the
   [agent setup](docs/OPERATIONS.md#local-agent) for certificate and model options.
4. **Connect and speak.** Tap **Connect** within the agent's 15-second wait
   window. Allow microphone access, wait for the connected status, then
   speak. Keep the app in the foreground. A trial session lasts up to
   60 seconds.

The relay has not been deployed on Altare. A live Tamil or English session on
the Realme 7 remains untested.

## Repository

- `android/` Android client and build configuration
- `server/` TypeScript TLS relay, local enrollment CLI and integration suite
- `agent/` Pipecat, local Faster Whisper, existing Ollama and eSpeak NG
- `simulator/` synthetic media testing notes
- `docs/OPERATIONS.md` private setup, protocol, limits and verification

## Run the tests

- In `server/`, run `npm ci --ignore-scripts` followed by `npm test`. The tests use only loopback and require OpenSSL and Node.js 22.13 or later.
- In `agent/`, run `uv sync --locked` and `uv run --locked python test_pipeline.py`. The smoke test uses synthetic model output and requires no voice model download or API keys.
- For Android, use a locally licensed SDK Platform 36, Android SDK Build Tools 35, Gradle 8.13 and JDK 17 or newer. With the SDK selected, run `gradle :app:assembleDebug` from `android/`. The resulting debug APK is for device testing. Release signing requires an operator-owned key outside Git.

For development, use a certificate trusted by the Android device and whose DNS
name matches the private endpoint. The client disables cleartext and redirects
and uses normal TLS certificate verification. It starts the microphone when the
authenticated agent connects, and disconnects when the app leaves the foreground.

[Android audio capture policy](https://developer.android.com/media/platform/sharing-audio-input)
· [OpenLine](https://github.com/Manohar-k-Reddy/openline)
· [Pipecat](https://docs.pipecat.ai/pipecat/learn/pipeline)
