# Protocol notes

## Bluetooth (Blisslights app, `com.quhwa.mesh` 3.3.67)

Sources: two separate decompilations of the app, by vik-pfqld/Vortitron and by
feltocraig (links in the README). "Live" means the first project reports seeing it on
a real Sky Lite with firmware V001.14.

Telink's older "mesh v1" protocol, not Bluetooth SIG Mesh. Service
`00010203-0405-0607-0809-0a0b0c0d1910`, with characteristics ending `1911` (notify),
`1912` (command), `1913` (firmware update, unused here) and `1914` (login).

The projector advertises manufacturer id `0x0211`, and its mesh name as local name.
The password is `123`.

`E(key, block)` is AES-128-ECB with key, input and output byte-reversed. `mac` is the
Bluetooth address reversed.

**Login (live).** `K = pad16(name) XOR pad16(password)`. Write
`0C | a | E(pad16(a), K)[0:8]` with 8 random bytes `a`. Read back
`0D | b | E(pad16(b), K)[0:8]`; anything else is a refusal. The session key is
`E(K, a | b)`.

**Command.** 20 bytes: `seq(3) | mic(2) | encrypted(15)`. The encrypted part is
`address(2) | F0 | 11 02 | params(10)`, with nonce `mac[0:4] | 01 | seq`.

**Notification.** 20 bytes: `head(5) | mic(2) | encrypted(13)`. The encrypted part is
`EA | 11 02 | params(10)`, with nonce `mac[0:3] | head`.

**MIC and cipher.** `mic = E(key, E(key, nonce | length | 0...) XOR data)[0:2]`.
The keystream is `E(key, 00 | nonce | 0...)`.

| Params | Meaning | |
|---|---|---|
| `41 01 01` | On | Live |
| `41 00 01` | Off. **If already off, this turns it on** | Live |
| `41 <id> 00` | Run a scene | Both sources |
| `42 <00/FF>` | Motor | One source |
| `43 <1-3>` | Brightness | One source |
| `47 R G B laser motor level fade` | Set everything; doesn't power on | Live |
| `48` | Read; same layout; zeros while off | Live |
| `44 FF` | Read config; byte 7 is the last scene | Live |
| `44 FD`, `44 FB` | Read device type, firmware | Live |

`42` and `43` are tried first because they shouldn't interrupt a scene. The result is
read back, and `47` is used if they had no effect.

For `fade`, one source says the app sends 0 or 1; the other calls it a breathing
rate from 0 to 255. The fading switch sends the last non-zero value, or 1. The speed
slider sends 0 to 255.

R, G, B and laser are raw 0-255 values. One source says the app only sends 0 or 255;
the other says its sliders pass 0-255 through, and an owner read back partial values.

Your own scenes are stored in Home Assistant and sent as `47`. The projector's DIY
slots (`40 <10-19> ...`, scenes 10-19) are not used.

## Wi-Fi (BlissHome app)

BlissHome is a Tuya app. The Evolve (product `jteg9ktrhbxtiicz`) speaks local
protocol 3.5.

| Point | Meaning |
|---|---|
| 20 | Power |
| 24 | Nebula colour: hue 0-360, saturation 0-1000, value 10-1000, 4 hex digits each |
| 26 | Timer, seconds |
| 51 | Mode: `scene`, `laser`, `colour`, `manual`, `music` |
| 52 | True for colour, false for white. Colours are ignored while false |
| 53, 54 | Laser on, brightness 10-1000 |
| 58 | Theme: `AAA=` Cosmos, `AAE=` Sky, `AAI=` Space, `AAM=` Ocean. Pushed on change only |
| 60, 62 | Rotation on, speed 0-100 |
| 101 | Possibly nebula brightness; unconfirmed and unused |
