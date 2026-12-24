# Optional telephone bridge — locally hosted Asterisk

This is an optional **inbound/manual-consented call adapter**, not a phone carrier,
autodialer, SIP PBX installation, or a hosted phone-number service. The browser
voice session works without telephony. You do not need this directory for
mobile browser, Windows, Linux, or server voice-agent use.

The bridge accepts an Asterisk AudioSocket connection on `127.0.0.1:9019`.
Its one-channel, half-duplex turn detector passes 16 kHz mono PCM WAV to the
main application’s voice API on loopback and sends returned 24 kHz mono PCM
audio back to Asterisk as paced 8 kHz int16 frames. AudioSocket narrowband
audio can reduce Tamil recognition quality: use the browser microphone for
the highest-quality initial evaluation. It does not play an initial greeting
and intentionally discards incoming conversation while generating/playing
its answer. Prompt the caller to speak first. Caller can press * to end;
# finalizes a started utterance. This is not full-duplex or interruption-aware.
Silence thresholds and CPU latency must be evaluated on the actual hardware.
No transcript/audio logging or phone numbers are stored by the bridge itself;
the local engine’s own persistence policies still apply.

## Start

Run in the same host/network namespace as the application and Asterisk, using
Python 3.10+ (standard library only). Set the API's existing token privately in
the environment. Do not put tokens in dialplan files, chat or Git.

```sh
# With the application listening on 127.0.0.1:8765 and VOICE_AGENT_TOKEN exported:
python telephony/bridge.py --language ta
# Optional settings: --api-port 8765 --port 9019 --language auto --energy 450 --silence-ms 700
```

AudioSocket has no authentication/TLS of its own. Do not expose port 9019 or the
Asterisk management interface to the Internet; use loopback. If the PBX runs on a
different server, use an explicitly secured private transport with authentication
and firewall controls (not covered by this loopback adapter). The voice API is
called over loopback with the bearer token. One active call per bridge is accepted.
On API busy, malformed/empty response, timeout, disconnection or unsupported
codec, it ends the connection without retrying or dialing anyone. A five-minute
channel deadline and 15-second turn cap prevent unbounded sessions. Real carrier
calls must also have a PBX-level timeout.

## PBX setup (manual review required)
Install Asterisk with the `app_audiosocket`, `res_audiosocket`, and `func_uuid`
modules; verify your selected Asterisk build provides these modules before use.
Check via `asterisk -rx "core show application AudioSocket"` and
`asterisk -rx "core show function UUID"`.

See `extensions.conf.example` for a disabled-by-default, private context.
Do NOT include the context in a public inbound trunk or wildcard extension. For
a private consenting participant, either route a manually answered/consented call
by explicit operator transfer to the context, or have a trusted internal test
endpoint dial the test extension after the operator explains that an AI will
process their spoken audio and obtains consent. Start by speaking a test question.
The PBX's authorized operator reviews all routes; no Asterisk install/config reload,
SIP credential, carrier signup, remote service or real call is performed by this
bundle. Use the PBX’s existing safe fallback if the agent call ends.

For **private, carrier-permitted tests only**, Asterisk `chan_mobile` can
connect a compatible Android phone through BlueZ Bluetooth on a Linux host.
Read the Asterisk Mobile Channel requirements/features before attempting:
the phone must remain powered, in Bluetooth range, paired, and supported;
one connected phone per adapter. You must verify your carrier permits such
gateway usage even for a private test. Your SIM plan and/or hardware costs
remain. The bridge does not auto-pair, manipulate the handset or initiate dialing.
An ordinary Android application cannot capture cellular call uplink/downlink audio:
Android reserves this capability for privileged apps. An Android mobile browser
can still use microphone-based Internet voice sessions.

## Indian public commercial calls: cost and compliance

"Free software" is not "free phone service". Browser/PWA voice uses the
network/data connection and does not dial a telephone number or show your
preferred caller ID. Real telephone connections need a carrier or licensed SIP
provider and a carrier-authorized calling identity. Business AI calls cannot
simply use an ordinary unlimited consumer plan. Airtel's prepaid unlimited
conditions specify personal/noncommercial use; Jio's prepaid conditions
restrict unauthorized commercial calls and linking services to other networks.
TRAI's rules classify interactive artificial-voice commercial calls as robocalls;
promotional calls use designated 140 series, while service/transactional
calls use designated numbering (1600 series and 1601 series rollouts for
eligible sectors). Check the applicable carrier onboarding, number series,
declaration and consent/DND procedures before enabling business calling.
There is no caller-ID spoofing/injection, autodialing, recording or consent
bypass in this project. Existing verified numbers may be portable or usable
only if the carrier approves; otherwise use a legitimately assigned number.
Avoid any claim that an unlimited plan authorizes AI telemarketing.

Official references (checked 24 December 2026):
- [Asterisk AudioSocket protocol](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/)
- [AudioSocket dialplan app](https://docs.asterisk.org/Latest_API/API_Documentation/Dialplan_Applications/AudioSocket/)
- [UUID dialplan function](https://docs.asterisk.org/Latest_API/API_Documentation/Dialplan_Functions/UUID/)
- [Asterisk mobile channel requirements](https://docs.asterisk.org/Configuration/Channel-Drivers/Mobile-Channel/Mobile-Channel-Requirements/)
- [Asterisk mobile channel concepts](https://docs.asterisk.org/Configuration/Channel-Drivers/Mobile-Channel/Mobile-Channel-Concepts/)
- [Android audio capture rules](https://developer.android.com/media/platform/sharing-audio-input)
- [TRAI consent](https://trai.gov.in/manage-your-consent)
- [TRAI UCC and robocalls](https://trai.gov.in/what-spam-or-ucc)
- [TRAI 2025 commercial communication amendments](https://www.trai.gov.in/sites/default/files/2025-02/Regulation_12022025.pdf)
- [TRAI direction on 1601 numbering, November 2026](https://www.trai.gov.in/direction-regarding-mandatory-adoption-1601-numbering-series-eligible-entities-sectors-other-bfsi)
- [Airtel prepaid terms](https://www.airtel.in/terms-conditions/prepaidvouchers)
- [Jio prepaid terms](https://myjiostatic.cdn.jio.com/jio/regulatory/terms-conditions-prepaid-services.pdf)
- [DoT warning against caller ID tampering](https://www.dot.gov.in/static/uploads/2025/07/b5617f94aa59eba08adcccb9f2bebd31.pdf)

## Run tests

```sh
python -m unittest discover -s telephony -p 'test_*.py' -v
```

The tests use synthetic PCM frames and local loopback mock HTTP/TCP only.
No real handset, PSTN/SIP connection, Asterisk installation, or live spoken
Tamil quality has been verified by these tests.

