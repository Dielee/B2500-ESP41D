# Firmware-Analyse B2500 (HMJ-2)

## Überblick der Architektur

Zwei Firmware-Images, zwei Prozessoren:

```
  ┌──────────────────────┐        UART / AT-Befehle        ┌───────────────────────┐
  │  Host-MCU (Cortex-M) │  ─────────────────────────────▶ │  FC41D WLAN/BLE-Modul │  ──▶ WLAN/BLE
  │  Batteriecontroller  │        (AT+..., AT+HMIOPEN)     │  Beken BK7231N        │      Cloud
  │  116_HMJ-2_...bin    │                                 │  .rbl (diese Datei)   │
  └──────────────────────┘                                 └───────────────────────┘
```

Das ist ein Marstek/Hame **B2500**-Speicher (Gerätetypen HMA-1…HMA-14, HMJ-2).

---

## 1. Die RBL-Datei (FC41D-Modulfirmware) — *die analysierte Datei*

`202512040635_HMJ-2_20251204_144106.rbl`

### Container (RT-Thread RBL-Format, 96-Byte-Header)
| Feld | Wert |
|---|---|
| Magic / Algo | `RBL\0` / `0x0102` = AES-256-CBC + gzip |
| Zeitstempel | 2025-12-04 06:36:19 UTC |
| Partition | `app` |
| Version | `FC41DAAR18A04M02_HM_BETA` (Build `...20251204`) |
| Größe entpackt / Paket | 1.017.000 / 682.864 Bytes |
| Body-CRC32 | `0x2f0fd756` ✓ |

### Entschlüsselung (erfolgreich)
- **AES-256-CBC** mit dem **Standard-Schlüssel/IV des Beken-SDK** (BDK/Armino).
  Der konkrete Schlüsselwert ist hier bewusst **nicht abgedruckt** (Umgehungsmittel,
  §95a UrhG). Er ist im öffentlichen Beken-SDK zu finden.
- Danach **gzip** → genau 1.017.000 Bytes (= Header-Angabe `size_raw`).
- Ergebnis: `app_decrypted_0x10000.bin` (ARM, Ladeadresse **0x10000**).

### Inhalt
- **SoC:** Beken **BK7231N** (ARM968E-S, ARMv5TE), `beken378`-SDK (Armino/BDK), BLE-5.x-Stack.
- **Rolle:** Quectel **FC41D** WLAN+BLE-Combo-Modul mit vollständigem Quectel-**AT-Befehlssatz**
  (`AT+QMT*` MQTT, `AT+QHTTP*`, `AT+QSSL*`, `AT+QI*` TCP/UDP, `AT+QBLE*`, `AT+QSTA*`/`AT+QSOFTAP` WLAN).
- **Herstellereigene Erweiterungen (Präfix HM/Hame):**
  - `AT+HMIOPEN=1/0,ip,remote,local` — öffnet einen TCP-Tunnel zur Cloud; Daten vom Host-MCU
    werden von `hame_msg_handle()` verarbeitet (`hame_tcp_connect_server_command`, `hm_task_enable`).
  - `AT+CSUB`, `AT+QREDDAVN` → Kennung `SRCI0885TREDDAVN001`.
- **Keine fest kodierte Cloud-Domain** in diesem Modul — der Broker/Host kommt zur Laufzeit
  vom Host-MCU. NTP: `ntp.aliyun.com`, `pool.ntp.org`.
- Zertifikate liegen in einer eigenen Flash-Partition (`ql_cert_*`, Magic/CRC-geprüft).

---

## 2. Die Host-MCU-Firmware (Batteriecontroller) — *Bonus, zweite Datei*

`116_HMJ-2_202508051050536604e3965.bin` (163.840 B, Cortex-M, Flash @ `0x08000000`, SRAM @ `0x20000000`)

Hier steckt das eigentliche **Cloud-/App-Protokoll**:

### Endpunkte
- **MQTT über AWS IoT Core:** `a40nr6osvmmaw-ats.iot.eu-west-3.amazonaws.com`
  (im Binary mit `byte-7`-Cipher verschleiert).
- **HTTP (hamedata.com):**
  - `http://<region>.hamedata.com/app/Solar/puterrinfo.php`
  - `http://<region>.hamedata.com/ems/api/v1/getRealtimeSoc?devid=%s&type=%s`
  - `http://<region>.hamedata.com/prod/api/v1/setB2500Report?v=%s`
  - `http://eu.hamedata.com/ems/api/v1/getDeviceFire?devid=%s`
  - `http://<region>.hamedata.com/app/neng/getDateInfo…php?uid=…`

### MQTT-Topics
```
hame_energy/<id>/App/<id>/ctrl        (App → Gerät)
hame_energy/<id>/device/<id>/ctrl     (Gerät → App)
marstek_energy/<id>/...               (neuere Marstek-Variante, parallel)
```
Payload-Kommandos: `cd=01` (Statusabfrage), `cd=<n>,...` (Steuerbefehle).

### Geräte-Identität
`type=%s,id=%s,mac=%s,version=%d.%d,uboot_version=%d`

### Telemetrie-/Report-Format (das wichtigste fürs Reversing)
Statusbericht als Komma-Liste, u.a.:
```
p1,p2   = PV-Eingangsleistung Kanal 1/2
w1,w2   = Ausgangsleistung
pe      = Batterie-SoC (%)
vv,sv   = Firmware-Versionen
cs,cd   = Status/Lade-Flags
am      = Arbeitsmodus
d1/e1/f1/h1 … = Zeitplan-Slots (Start/Ende/Leistung/aktiv)
tl,th,tc,tf   = Temperaturwerte
fc      = FC41D-Versionsstring
... (vollständige Feldliste in strings_dump bzw. im Binary)
```

---

## Erzeugte Artefakte
- `app_decrypted_0x10000.bin` — entschlüsselte+entpackte FC41D-Firmware (für Ghidra: ARM v5TE, LE, Basis 0x10000).
- `strings_dump.txt` — Strings der FC41D-Firmware.

## Nächste Schritte (Vorschläge)
1. FC41D-Image in Ghidra/IDA laden (ARM v5TE, Basis 0x10000), `hame_msg_handle` als Einstieg.
2. Host-MCU-Firmware disassemblieren (Cortex-M, Basis 0x08000000) — dort liegt die komplette
   `p1=…`-Feld-Semantik und die `cd=`-Befehlstabelle.
3. Byte-7-Cipher prüfen: evtl. werden weitere Strings (Keys, Topics) so verschleiert.
