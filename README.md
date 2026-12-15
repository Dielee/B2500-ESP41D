# B2500-ESP41D

**Local, cloud-free control for Marstek / Hame B2500 battery storage — a drop-in ESP32 replacement for the Quectel FC41D Wi-Fi/BLE module.**

The B2500 (sold as Marstek, Hame, BluePalm, BE COOL, …) uses a **Quectel FC41D**
Wi-Fi/BLE module that talks to the battery's main controller over UART and relays
everything to the Hame/Marstek cloud. **B2500-ESP41D replaces that module with an ESP32**
running [ESPHome](https://esphome.io). The ESP impersonates the FC41D, speaks the
battery's local protocol, and exposes all data and controls to Home Assistant —
**100 % local, no cloud, no app, no account.**

> ⚠️ **Status: experimental, reverse-engineered.** This talks to the battery's main
> MCU over a protocol recovered from firmware images. It works well on the author's
> **HMJ-2 (B2500 V2)**, but see [Limitations](#limitations). Use at your own risk.

---

## How it works

```
 ┌─────────────────────┐   UART (AT commands + framed data)   ┌──────────────────┐
 │  B2500 main MCU      │ ───────────────────────────────────▶│  ESP32-C3        │
 │  (Cortex-M, battery  │ ◀─────────────────────────────────── │  running ESP41D  │──▶ Wi-Fi / Home Assistant
 │   controller)        │                                      │  (replaces FC41D)│
 └─────────────────────┘                                      └──────────────────┘
```

The main MCU drives the FC41D with the Quectel **AT command set** (`AT+QMT*`,
`AT+QHTTP*`, `AT+QBLE*`, …) and exchanges battery data as framed packets
(`73 <len> 23 <cmd> … <xor>`). B2500-ESP41D answers those AT commands like a real module,
polls the battery for runtime/cell/timer data, and injects control commands.

The protocol was reverse-engineered from the FC41D `.rbl` firmware and the main-MCU
`.bin`; see [`ANALYSE.md`](ANALYSE.md), [`UART_PROTOKOLL.md`](UART_PROTOKOLL.md),
[`FELDER.md`](FELDER.md) and [`KOMMANDOS.md`](KOMMANDOS.md).

---

## Features

- **Fully local** — no cloud, no Marstek app, no account. The ESP emulates the cloud
  (HTTP + MQTT) towards the MCU, so it stays happy without any internet access.
- **Encrypted ESPHome API + OTA password** (secrets kept out of git).
- **hm2mqtt-compatible entity IDs** — device name `hame-energy-hmj-2-<mac>` and the
  same entity names as [hm2mqtt](https://github.com/tomquist/hm2mqtt)
  (e.g. `number.hame_energy_hmj_2_<mac>_discharge_depth`), so existing dashboards and
  automations keep working when switching over. Several units can coexist.
- **Fast power updates** — runtime data (PV input, output, SoC) is polled every
  **1 s**; cell, device and timer info every 30 s.
- **Calibration & CT data** — read via the battery's local MQTT path (emulated on the ESP,
  nothing leaves your network) alongside BLE.
- **Automatic clock** — the ESP sets the battery's clock from NTP whenever it has
  a valid time (and daily), so discharge timers run on correct local time.
- **Flash-friendly control** — settings use the device's **no-flash MQTT commands**
  by default (`cd=17/19/20`) so frequent changes don't wear out the MCU's flash.
  A *Use Flash Commands* switch forces the persistent BLE path when you want a
  setting to survive a reboot.
- **Generation detection** — reads the device type (0x04), shows it as *Device Generation* /
  *Firmware Compatibility* and warns on unknown types. V1-only commands are only sent
  when a **V1 (HMB)** is detected; V2 = HMA/HMF/HMJ/HMK/HMG/HMN.
- **Passthrough mode (V2, experimental)** — the output follows the PV input, so the
  battery is never discharged and only PV surplus charges it. See [Passthrough mode](#passthrough-mode).
- **Built-in web UI** on port 80 (ESPHome `web_server`).

### Sensors

| | |
|---|---|
| Battery | Battery Percentage, Battery Capacity (Wh), Battery Output Threshold, Calibration Charge / Discharge (mAh) |
| PV in | Input 1/2 Power, Total Input Power, Input 1/2 Charging, Input 1/2 Pass Through |
| Output | Output 1/2 Power, Total Output Power, Output 1/2 Active |
| Cells | Cell Voltage Host 1–14, Min / Max Cell Voltage Host, Cell Voltage Difference Host |
| Energy | Daily Battery Charging / Discharging, Daily PV Charging, Daily Micro Reverse Output Power |
| Smart meter | Smart Meter Enabled, CT Connected, Smart Meter Power Phase 1/2/3, Grid Power, Total Output |
| Status | Temperature Min / Max, Scene, Device Time, Timer Info |
| Device | Device Type / ID / MAC / Firmware Version / Generation, Firmware Compatibility |
| Diagnostics | ESP Uptime, WiFi Signal + Signal Quality, ESP Reset Reason |

### Controls

| | |
|---|---|
| Discharge Depth | `cd=19` / BLE `0x0B` |
| Charging Mode | *Fully Charge Then Discharge* / *Simultaneous Charging/Discharging* / *PV2 Passthrough* (V1) / *PV Passthrough* (V2, see below) |
| Time Period 1–5 | Enabled, Start Time, End Time, Output Value (`cd=20` / BLE `0x12`) |
| Surplus Feed-in | `0x35` |
| Sync Time | button (`0x14`) |
| Restart | button — reboots the battery (BLE `0x25`) |
| Use Flash Commands | switch (persistent vs. volatile) |
| Charging Mode → *PV Passthrough* | passthrough mode, tuned via *Passthrough Max Power*, *Passthrough Offset*; sensor *Passthrough Setpoint* (V2 only) |
| Mainboard Firmware / Mainboard Update Freigabe / Mainboard Update starten | firmware update of the battery's main MCU — see [Mainboard firmware update](#mainboard-firmware-update); leave alone in normal operation |
| **V1 only (HMB)** | Output 1/2 Enabled, Discharge Threshold (V1) — hidden by default, enable with `v1_internal: "false"`; commands are only sent when a V1 device is detected |

### Passthrough mode

> **Experimental** — not yet verified on real hardware.

The B2500 has no setting for "use PV directly and leave the battery alone". Selecting
*Charging Mode* → *PV Passthrough* emulates it on the ESP: every 5 s it sets the output to

`output = Total Input Power − Passthrough Offset`, capped at *Passthrough Max Power*.

Because the output never exceeds the PV input, the battery doesn't discharge; any PV surplus
above the output still charges it.

- **Below 80 W** (the micro-inverter's minimum) the output is switched **off** (back on from 100 W,
  hysteresis). Decreases are sent immediately (≥ 5 W), increases from 15 W to avoid flapping.
- Uses the volatile `cd=20` timer command only — **never flash**, even if *Use Flash Commands*
  is on. Internally: timer 1 = 00:00–23:59 at the setpoint, timers 2–5 off.
- Your own timer plan is kept: while passthrough is on, timer edits are stored but not sent.
  Turning passthrough off restores your plan. After an ESP or battery reboot passthrough is off
  and the battery runs its stored plan again.
- Requirements: V2 device (the battery is switched to *Simultaneous* mode automatically), adaptive
  (smart meter) mode off (it overrides timers), and the MQTT path ready (≈ 15 min after a battery
  reboot, see [Limitations](#limitations)). If a requirement is missing, *Charging Mode* keeps its
  previous value and the reason is logged.
- *Passthrough Offset* (default 15 W) covers conversion losses and control lag. If you still see
  small battery discharge, increase it.
- V1 (HMB) has a native *PV2 Passthrough* charging mode; this feature is disabled there.

### Mainboard firmware update

> **Experimental** — tested end-to-end on an HMA-1 (232.8). A failed update leaves the main MCU
> waiting in its bootloader; simply start the update again.

The ESP can flash the battery's main MCU itself, using the vendor bootloader protocol
(details in `OTA_ANALYSE.md`). No PC or app needed:

1. Choose *Mainboard Firmware*:
   - *Hame-Server (aktuell)* → `www.hamedata.com/app/download/neng/B2500_All_<model>.bin`
   - *Archiv: neueste / vorherige / aelteste Version* → images for your exact device type from
     [sphings79/marstek-firmware-archiv](https://github.com/sphings79/marstek-firmware-archiv)
     (list refreshed daily, shown in *Mainboard Firmware verfuegbar*)
2. Turn on *Mainboard Update Freigabe*, then press *Mainboard Update starten*.
   *Freigabe* (arm) is a safety catch against accidental starts: without it the button only
   aborts with *Freigabe-Schalter ist aus*. It is valid for exactly one start and turns itself
   off afterwards and after every ESP reboot.
3. Watch *Mainboard Update Status* / *Progress*; *Mainboard Update Abbruchgrund* shows why an
   update was aborted.

The image is downloaded into the ESP's spare OTA partition and validated (size, vector table,
device type) before anything is sent to the battery. Supported: HMA, HMJ, HMK (V2 layout);
HMB (V1) and HMF use a different image layout and are rejected. `tools/mb_ota.py` does the same
from a PC via the `mb_ota_frame` API action.

---

## Hardware installation

This replaces the B2500's **Quectel FC41D** BLE/Wi-Fi module on the UART bus with an
**ESP32-C3 SuperMini** running the B2500-ESP41D firmware.

> ⚠️ **Safety — voltage & USB flashing**
> - Switch the B2500 fully off and unplug all PV and inverter cables before any soldering.
> - **Never** power the ESP32-C3 from USB (PC/charger) while `BT_VDD` (3.3 V) from the
>   B2500 is connected, unless the grounds are properly isolated. After installation,
>   update **only via ESPHome OTA**.
> - Opening the battery voids your warranty and exposes mains-adjacent electronics.
>   Only do this if you know what you are doing.

### Required parts

- **ESP32-C3 SuperMini** (flashed with the B2500-ESP41D firmware)
- 4 thin wires (here: **red, blue, yellow, black**)
- Soldering iron, fine solder, hot glue / double-sided tape to fix the board inside the case

### Pinout & wiring

The pads on the daughterboard (`B2500-FC41D-MK-V1.1`) are labelled **from the Quectel
module's point of view** (`M_TXD` = module TX, `M_RXD` = module RX). Because the ESP32-C3
replaces the module **1:1**, wire each ESP pin to the **same-named** pad — this is a
straight **TX→TX / RX→RX** connection, *not* a crossover. (Swapping TX/RX = no UART data.)

| Pad on B2500 daughterboard | Wire | ESP32-C3 SuperMini pin | ESPHome role |
| :-- | :-- | :-- | :-- |
| **`BT_VDD`** (pad 1 from left) | **Red** | **`3V3`** | 3.3 V supply |
| **`M_RXD`** (pad 2 from left) | **Blue** | **`GPIO20`** | `rx_pin` — data **from** the B2500 MCU |
| **`M_TXD`** (pad 3 from left) | **Yellow** | **`GPIO21`** | `tx_pin` — data **to** the B2500 MCU |
| **`P-`** (pad 4 from left) | **Black** | **`GND`** | common ground |

> ℹ️ The pin numbers above match the shipped firmware (`tx_pin: GPIO21`, `rx_pin: GPIO20`).
> The daughterboard's `MCU_TX` / `MCU_RX` / `BT_POWER` test pads carry the same signals
> on the main board.

```yaml
uart:
  id: b2500_uart
  tx_pin: GPIO21
  rx_pin: GPIO20
  baud_rate: 115200
  rx_buffer_size: 2048
```

### Step 1 — Overview & disabling the FC41D

![Daughterboard overview with Quectel FC41D](images/38142.jpg)

- The four solder pads (bottom right, left→right): `BT_VDD`, `M_RXD`, `M_TXD`, `P-`
  (`P-` sits next to the white silicone blob).
- **Disable the original FC41D:** a black wire bridge ties the FC41D's metal can (`GND`)
  to its enable/reset pin (`CEN`) on the module's right edge, holding the module off.

### Step 2 — Solder the wires to the daughterboard

![Close-up of the soldered wires on the daughterboard](images/38139.jpg)

- `BT_VDD` → red · `M_RXD` → blue · `M_TXD` → yellow · `P-` → black
- Top-centre on the FC41D can: the black ground bridge that disables the FC41D.
- **Before powering on:** use a multimeter (continuity) to confirm there are no solder
  bridges between the four closely-spaced pads (`BT_VDD`, `M_RXD`, `M_TXD`, `P-`).

### Step 3 — Connect to the ESP32-C3 & mount it

![ESP32-C3 SuperMini mounted and wired inside the case](images/38137.jpg)

- On the ESP32-C3 SuperMini: yellow (`M_TXD`) → `GPIO21`, blue (`M_RXD`) → `GPIO20`,
  red (`BT_VDD`) → `3V3`, black (`P-`) → `GND`.
- The red power LED lights up as soon as the B2500 is on and supplies 3.3 V via `BT_VDD`.

### Verification after reassembly

1. Power the B2500 on with its button.
2. Check the ESP32-C3's red LED is on and the device appears online in ESPHome / Home Assistant.
3. In the ESPHome log, confirm that runtime telemetry (`[b2500_data]`) updates about
   once per second. Within ~15 minutes `[b2500_mqtt] Steuer-Topic: …` should appear —
   from then on calibration/CT values and the no-flash controls work.
   To see the raw AT handshake (`AT+QVERSION` → `AT+QSSLCERT` → `AT+QBLEADDR?` →
   `AT+QBLEADVSTART`), set `logger: level: DEBUG`.

> Some units may use a different UART baud rate — if nothing appears, confirm it with a
> logic analyzer and adjust `baud_rate`.

---

## Installation

1. Install [ESPHome](https://esphome.io/guides/installing_esphome.html).
2. Create `secrets.yaml` next to the config (template: [`secrets.yaml.example`](secrets.yaml.example)):
   ```yaml
   wifi_ssid: "YourSSID"
   wifi_password: "YourPassword"
   api_encryption_key: "<32-byte base64 key>"   # esphome generates one, or: openssl rand -base64 32
   ota_password: "<some password>"
   ```
3. Adjust the `substitutions` at the top of `b2500-esp41d.yaml`:
   ```yaml
   substitutions:
     device_name: "hame-energy-hmj-2-<your-ble-mac>"     # lowercase, no colons
     friendly_name: "HAME Energy HMJ-2 <YOUR-BLE-MAC>"
     v1_internal: "true"                                  # V1 (HMB): "false"
     charge_mode_0: "Simultaneous Charging/Discharging"   # V1 (HMB): "PV2 Passthrough"
   ```
   The MAC in `friendly_name` is what ends up in the entity IDs — use the same one as
   hm2mqtt if you want existing entities to match. Any unique value works otherwise;
   the battery's own MAC is shown in the *Device MAC Address* sensor after the first boot.
   For a **V1 (HMB)** both V1 lines must be changed, otherwise the V1 controls stay hidden
   and the charging mode is labelled wrong.
4. Flash:
   ```bash
   esphome run b2500-esp41d.yaml
   ```
5. Add the device in Home Assistant (it appears as **HAME Energy HMJ-2 …**) using the
   `api_encryption_key`.

> ℹ️ Entity IDs are assigned once, at first registration. If you change the names later,
> use **Recreate entity IDs** (top-right menu on the HA device page).

---

## Limitations

- **V2 (HMJ) is verified; V1 (HMB) is not.** V1 shares the same binary data format, so
  sensors should work, but the V1-specific controls are untested (no HMB hardware).
- **Cell voltages** only appear when the battery's BMS reports them (often not while
  idle / empty).
- **The cloud is emulated locally, not contacted.** The ESP answers the MCU's HTTP calls
  (e.g. `getDateInfo` with NTP time) and acts as its MQTT broker, so the MCU believes it
  is online while BLE polling keeps running in parallel. Nothing leaves your network.
- **The MQTT path needs time after an ESP reboot.** The battery only reconnects on its own
  cycle, so for up to ~15 minutes calibration/CT values stay *unknown* and no-flash control
  changes (Discharge Depth, Charging Mode, Time Periods, PV Passthrough) are rejected: the
  binary sensor *MQTT Control Ready* is off, the control jumps back to the device's value and the log
  says `Steuerung noch nicht bereit`. Turn on *Use Flash Commands* if you need to change settings
  right away. BLE data (power, SoC, cells), Surplus Feed-in, Sync Time and Restart work
  immediately.
- **Smart-meter power values are unverified** — the author's unit has no CT attached (all
  values read 0), so the mapping of the `cd=28` fields to phase/grid power may be wrong.
- **Smart-meter setup** (configuring CT/Shelly/P1) is researched but not built in; only
  reading the CT values is.
- **Per-channel PV voltage/current** and extra-battery data are not exposed yet.
- **Main-board firmware updates** were reverse-engineered but **deliberately not
  implemented** — flashing the main MCU in-place is risky. See [`OTA_ANALYSE.md`](OTA_ANALYSE.md).

---

## Credits

Built on the excellent prior work of the Marstek community:

- [tomquist/esphome-b2500](https://github.com/tomquist/esphome-b2500) — protocol & packet structures
- [tomquist/hm2mqtt](https://github.com/tomquist/hm2mqtt) — MQTT command set, no-flash commands
- [lucavb/prometheus-marstek-mqtt-exporter](https://github.com/lucavb/prometheus-marstek-mqtt-exporter) — firmware/cloud analysis
- [fignew/MarstACK](https://github.com/fignew/MarstACK) — cloud endpoint emulation
- [sphings79/marstek-firmware-archiv](https://github.com/sphings79/marstek-firmware-archiv), [rweijnen/marstek-firmware-archive](https://github.com/rweijnen/marstek-firmware-archive) — firmware archives

## Disclaimer

Not affiliated with Marstek, Hame or Quectel. Reverse-engineered for interoperability
and local control. Modifying your battery is at your own risk and may void your
warranty or damage the device.

## License

MIT (see [`LICENSE`](LICENSE)).
