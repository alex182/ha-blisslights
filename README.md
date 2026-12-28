# BlissLights for Home Assistant

Local control of BlissLights projectors, without the BlissLights apps.

| Your light | Its app | Connection |
|---|---|---|
| Sky Lite 2.0 generation | Blisslights (`com.quhwa.mesh`) | Bluetooth |
| Sky Lite Evolve | BlissHome (Tuya-based) | Wi-Fi, local |

**Status: 0.2.0, not yet tried on a real projector or in a running Home Assistant.**
The Bluetooth protocol comes from published reverse engineering of the Android
app. The Evolve mapping comes from the tuya-local project and one owner's probing.

Other BlissHome lights (BlissRadia, BlissEmber) may connect, but only the Evolve's
functions are mapped. BlissGlow LED strips are not supported.

## Install

Needs Home Assistant 2025.3 or newer and HACS.

1. HACS > ⋮ > **Custom repositories**. Add `https://github.com/alex182/ha-blisslights`
   with type **Integration**.
2. Download **BlissLights** and restart Home Assistant.
3. Settings > Devices & services > **Add integration** > **BlissLights**.

This uses the domain `blisslights`, as does `blisslights-telink-ha`. Install only
one of them.

### Bluetooth

Home Assistant needs a Bluetooth adapter or proxy in range. Close the Blisslights
app on every phone first: the projector accepts one connection at a time.

Keep the suggested mesh name and password unless they are rejected. If the projector
isn't listed, hold its power button until it flashes 6 times.

### Wi-Fi

You need the light's local key.

1. Pair the light with the **Smart Life** or **Tuya Smart** app. A BlissHome account
   doesn't work for this. Pairing again changes the key.
2. Choose the QR code option, enter the app's User Code, and scan the code.

The Tuya login is used once to read the key and is not saved. Control is local after
that. If you already know the device ID and local key, choose the manual option.

## Entities

| | Bluetooth | Wi-Fi |
|---|---|---|
| Light | On/off, colour, 3 brightness levels, scenes as effects | On/off, colour, white, brightness, themes and Music as effects |
| Laser stars | Switch | Light with brightness |
| Rotation | Switch | Switch and speed |
| Fading | Switch | |
| Scene / Theme | 8 scenes, 10 DIY slots | Cosmos, Sky, Space, Ocean |
| Timer | | Minutes |

## Known limits

- Bluetooth state is read every 2 minutes, so changes made with the projector's
  button take that long to show.
- Setting a colour stops the running scene.
- The Evolve only reports its theme when it changes, so the theme is unknown after
  a restart.

## Debugging

Both files below can be downloaded from Settings > Devices & services > BlissLights.

**Diagnostics** (⋮ on the light > **Download diagnostics**) works without any
setup. It holds:
- the last 150 events, such as connections, logins, each command and reply, and
  timeouts;
- counters, the last error and the current state;
- for Bluetooth, which adapter or proxy saw the projector and at what signal
  strength.

**Debug log** has everything from setup onward:
1. On the integration page, select **Enable debug logging**.
2. Reproduce the problem.
3. Select **Disable debug logging**. Home Assistant then downloads the log.

To include the Tuya library's low-level Wi-Fi output, add this to
`configuration.yaml` and restart:

```yaml
logger:
  logs:
    tinytuya: debug
```

Neither file contains the mesh name, mesh password, local key or session keys.
Addresses and device IDs are cut to their last few characters. Lines where the Tuya
library prints keys are dropped.

If something doesn't work, open an issue and attach the diagnostics file and, if
you can, the debug log.

## Credits

- [vik-pfqld](https://github.com/vik-pfqld/blisslights-telink-ha) and
  [Vortitron](https://github.com/Vortitron/blisslights-telink-ha): Bluetooth protocol
  and live testing (MIT)
- [feltocraig](https://github.com/feltocraig/BlissLights): second, independent
  protocol write-up
- [tuya-local](https://github.com/make-all/tuya-local) and
  [yorickvP](https://gist.github.com/yorickvP/64ece91debb4ebf4f5b24f2adb32af24):
  Evolve data points
- [tinytuya](https://github.com/jasonacox/tinytuya): local Tuya protocol

Not affiliated with BlissLights.
