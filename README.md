# BlissLights for Home Assistant

Local control of BlissLights projectors, without the BlissLights apps.

| Your light | Its app | Connection |
|---|---|---|
| Sky Lite 2.0 generation | Blisslights (`com.quhwa.mesh`) | Bluetooth |
| Sky Lite Evolve | BlissHome (Tuya-based) | Wi-Fi, local |

**Status: 0.4.0, not yet tried on a real projector or in a running Home Assistant.**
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
| Light | On/off, colour, overall brightness, scenes as effects | On/off, colour, white, brightness, themes and scenes as effects |
| Red, Green, Blue | Separate sliders, 0-100% | |
| Laser stars | Switch, and a brightness slider | Light with brightness |
| Fading | Switch, and a speed slider | |
| Rotation | Switch, and a speed slider | Switch and speed |
| Scene / Theme | Built-in scenes and your own | Cosmos, Sky, Space, Ocean, Music and your own |
| Timer | Sleep timer in minutes, run by Home Assistant | Minutes, run by the light |

Overall brightness on Bluetooth projectors has 3 steps, so the light's brightness
slider jumps between low, medium and high. For finer control, use the colour and
laser sliders.

## Your own scenes

Go to Settings > Devices & services > BlissLights and select **Configure** on the
light. Then choose one of:

- **Save what the light shows now:** set it up with the sliders first, then name it.
- **Build a scene:** set each colour, the laser, rotation speed, overall brightness
  and fading speed.
- **Delete scenes.**

Your scenes appear next to the built-in ones in the Scene select and in the light's
effects. They're stored in Home Assistant, not on the projector, so the Blisslights
app won't show them.

## Sleep timer (Bluetooth)

Set **Sleep timer** to a number of minutes and Home Assistant turns the projector off
when it reaches 0. Set it to 0 to cancel. It keeps counting through a Home Assistant
restart. If Home Assistant is down when the timer ends, the projector is turned off
when Home Assistant comes back.

## Actions for automations

All three target a BlissLights light.

**Save scene** saves what the light shows now. Set `replace` to overwrite a scene with
the same name.

```yaml
action: blisslights.save_scene
target:
  entity_id: light.sky_lite
data:
  name: Reading
```

**Delete scene** deletes one of your scenes by name.

**Ramp brightness** fades the colour and laser levels to a brightness over a set
time.
- If the light is off, it starts from dark.
- If you give a scene, the ramp shows that scene. If the light is already on, it
  switches to the scene first.
- 0% ends with the light off.
- Changing the light any other way stops the ramp.

Wake-up over 20 minutes:

```yaml
action: blisslights.ramp
target:
  entity_id: light.sky_lite
data:
  duration: "00:20:00"
  brightness: 100
  scene: Sunrise glow
```

Wind-down over 30 minutes, ending off:

```yaml
action: blisslights.ramp
target:
  entity_id: light.sky_lite
data:
  duration: "00:30:00"
  brightness: 0
```

Bluetooth ramps take a step every 2 seconds, and Wi-Fi ramps every second. Each ramp
has at most 100 steps.

Bluetooth ramps dim the colour and laser levels rather than overall brightness, which
only has 3 steps. Scenes can be ramped, but built-in scenes like Ocean can't, because
their colours are animated by the projector. Wi-Fi ramps change colour and laser
brightness. Wi-Fi lights can't go fully dark, so ramps to 0% turn them off at the end.

## Known limits

- Bluetooth state is read every 2 minutes, so changes made with the projector's
  button take that long to show.
- Setting a colour, or any of the sliders, stops the running built-in scene.
- Fading speed is unconfirmed. One analysis of the app says the projector takes a
  speed from 0 to 255; another says the app only sends on or off. If the speed slider
  changes nothing beyond on and off, that's why. Which end is faster isn't known
  either.
- Rotation speed on Bluetooth projectors is unconfirmed in the same way: one analysis
  calls the motor value a speed from 0 to 255, the other says the app only sends on or
  off. Full speed and stopped use the projector's own rotation command, which doesn't
  interrupt a built-in scene. Speeds in between use manual control, which does.
- Laser brightness relies on the same channel taking values between off and full.
  An owner's readback showed partial values, but no one has reported dimming it.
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
