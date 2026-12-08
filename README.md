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

- **Fully local** — no cloud, no Marstek app, no account. Cloud HTTP calls are
  answered/rejected locally so the MCU stays happy.
- **Encrypted ESPHome API + OTA password** (secrets kept out of git).
- **Unique device name per battery** (`hame-marstek-b2500-<mac>`), so several
  units coexist.
- **Automatic clock** — the ESP sets the battery's clock from NTP whenever it has
  a valid time (and daily), so discharge timers run on correct local time.
- **Flash-friendly control** — settings use the device's **no-flash MQTT commands**
  by default (`cd=17/19/20`) so frequent changes don't wear out the MCU's flash.
  A *Use Flash Commands* switch forces the persistent BLE path when you want a
  setting to survive a reboot.
- **Firmware/generation detection** — reads the device type, logs it, and warns on
  unknown firmware. Adapts the control set for **V1 (HMB)** vs **V2 (HMA/HMF/HMJ/HMK)**.

### Sensors

| | |
|---|---|
| Battery | Battery Level (SoC), Battery Capacity (Wh), Battery Output Threshold |
| PV in | PV Input 1/2 Power, Total Input Power |
| Output | Output 1/2 Power, Total Output Power, Output 1/2 Active |
| Cells | Cell 1–14 Voltage, Cell Voltage Min / Max / Delta |
| Energy | Daily Battery Charging / Discharging, Daily PV Charging, Daily Output Energy |
| Status | Temperature 1/2, Device Scene, Device Time, Timer Info, Smart Meter Enabled/Connected |
| Device | Device Type / ID / MAC / Firmware Version / Generation, Firmware Compatibility |
| Diagnostics | ESP Uptime, WiFi Signal + Signal Quality, ESP Reset Reason |

### Controls

| | |
|---|---|
| Depth of Discharge | `cd=19` / BLE `0x0B` |
| Charge Mode | *Fully Charge Then Discharge* / *Simultaneous Charging/Discharging* / *PV2 Passthrough* (V1) |
| Timers 1–5 | Enabled, Start Time, End Time, Output Power (`cd=20` / BLE `0x12`) |
| Surplus Feed-in | `0x35` |
| Set Device Time | button (`0x14`) |
| Use Flash Commands | switch (persistent vs. volatile) |
| **V1 only (HMB)** | Output 1/2 Enabled, Discharge Threshold — sent only when a V1 device is detected |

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
3. In the ESPHome log, confirm the handshake runs cleanly
   (`AT+QVERSION` → `AT+QSSLCERT` → `AT+QBLEADDR?` → `AT+QBLEADVSTART`) and that
   telemetry (`[b2500_data]`) appears every ~5 s.

> Some units may use a different UART baud rate — if nothing appears, confirm it with a
> logic analyzer and adjust `baud_rate`.

---

## Installation

1. Install [ESPHome](https://esphome.io/guides/installing_esphome.html).
2. Create `secrets.yaml` next to the config:
   ```yaml
   wifi_ssid: "YourSSID"
   wifi_password: "YourPassword"
   api_encryption_key: "<32-byte base64 key>"   # esphome generates one, or: openssl rand -base64 32
   ota_password: "<some password>"
   ```
3. Flash:
   ```bash
   esphome run b2500-esp41d.yaml
   ```
4. Add the device in Home Assistant (it appears as **HAME Marstek B2500 …**) using the
   `api_encryption_key`.

---

## Limitations

- **V2 (HMJ) is verified; V1 (HMB) is not.** V1 shares the same binary data format, so
  sensors should work, but the V1-specific controls are untested (no HMB hardware).
- **Cell voltages** only appear when the battery's BMS reports them (often not while
  idle / empty).
- **Cloud emulation is intentionally disabled.** When the MCU believes it has a cloud
  connection, it stops answering local BLE polls (no runtime data). B2500-ESP41D therefore
  rejects cloud HTTP so local data keeps flowing. (The decoded cloud flow is kept in
  [`OTA_ANALYSE.md`](OTA_ANALYSE.md)/notes for reference.)
- **Smart-meter setup** is researched (CT/Shelly/P1 commands known) but not built in.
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
