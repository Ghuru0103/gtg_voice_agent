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
