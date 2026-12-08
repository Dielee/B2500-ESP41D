# B2500 Mainboard-OTA (HMJ) — Analyse aus `116_HMJ-2_*.bin`

## Wo der OTA-Code sitzt
- **Bootloader** im Bereich `0x08000000`–`0x08003988` (danach 0xFF-Lücke bis `0x7000`,
  Konfig `0x7000`–`0x7800`, **App ab `0x08007800`**).
- Der Bootloader treibt das FC41D selbst (enthält `AT+QBLEINIT`, `AT+QBLEGATTSCHAR=ff06`,
  `AT+QBLEADVSTART` …) und hat einen eigenen Frame-Parser/Dispatcher.
- Zweite Vektortabelle bei `0x08007800` (SP `0x20012538`, Reset `0x08007add`) = die App.
- **uboot_version = 107**, App-Version 117.1.

## Frame-Verarbeitung (Bootloader)
- Empfangspuffer wird per **XOR** über alle Bytes geprüft (`0x08000ff6`).
- Antwort-Builder `0x08001ec8` baut: `73 <lenHi> <lenLo> <cmd> 00 <payload…> <xor>`
  (len = payload+6, xor über alles). OTA nutzt also ein **16-bit-Längenfeld**, anders als
  das Runtime-Frame `73 <len8> 23 <cmd>`.
- Kommando-Dispatcher `0x08001be0`, Kommandobyte nahe Frame-Anfang. Fälle:

| cmd | Adresse | Bedeutung |
|----:|---------|-----------|
| `0x01` | 0x08001c14 | Handshake, Antwort `A` (0x41) |
| `0x05` | 0x08001c2c | Antwort `k` (0x6b) |
| `0x3a` | 0x08001c44 | OTA-Modus/Start aktivieren (setzt Flag `0x20000048`, lädt `0x0800256d`) |
| **`0x50`** | 0x08001c7a | **OTA INIT** |
| **`0x51`** | 0x08001cfc | **OTA WRITE (Datenblock)** |
| **`0x52`** | 0x08001e10 | **OTA DONE (prüfen + neustarten)** |

## Das OTA-Protokoll im Detail
### `0x50` INIT
- liest **Gesamtgröße** (u32, Offset 3) → `0x20000024`
- liest **erwartete Prüfsumme** (u32, Offset 7) → `0x20000028`
- rechnet Blockzahl = `größe >> 7` (→128-Byte-Blöcke) und Rest = `größe & 0x7f`
- setzt Zähler `0x20000040/42/44` = 0, füllt 2048-Byte-Puffer `0x20000160` mit 0xFF
- Antwort cmd `0x50`

### `0x51` WRITE
- Nutzlast = **128-Byte-Datenblock** (Offset 7), Blockindex als u32 (Offset 3) → `0x20000044`
- schreibt den 128-Byte-Block in den Puffer `0x20000160 + (subidx*0x80)`
- nach 16 Sub-Blöcken (= 2048-Byte-Seite) bzw. am Ende: **Flash-Seite programmieren**
  via `0x08003018` an Ziel `0x08007800 + offset` (App-Bereich, in-place)
- Antwort cmd `0x51` mit echotem Blockindex

### `0x52` DONE
- berechnet Prüfsumme über die Gesamtgröße (`0x08002fec`) und vergleicht mit dem bei INIT
  übergebenen Wert
- bei Übereinstimmung: Flag setzen, Antwort cmd `0x52` Status 1, dann **Neustart/Apply** (`0x080030d8`)

## Prüfsumme (`0x08002fec`)
```
summe = 0
für jedes byte: summe += byte          (Abbruch wenn größe > 0x2D000 = 184320)
ergebnis = ~summe  (bitweises NICHT, als 1er-Komplement)
```
Das ist **keine CRC**, nur eine invertierte Byte-Summe. Deckt sich mit der Community-Doku.
Maximale Imagegröße: **0x2D000 = 184.320 Bytes**. Deine `116_HMJ-2`-Datei ist 163.840 Bytes.

## Transportweg für den ESP
- Normalerweise schreibt die Handy-App per BLE auf Characteristic **`ff06`**; das FC41D
  reicht die Bytes über UART an den Bootloader weiter.
- Da der **ESP das FC41D ersetzt**, kann er die OTA-Frames direkt als Rohbytes auf den
  UART des Hosts schreiben — gleicher Kanal wie die Runtime-Polls.
- **Offene Punkte (vor einer Implementierung zu klären):**
  - exaktes Request-Header-Layout (Position des cmd-Bytes; Antwort hat `73 lenHi lenLo cmd 00 …`)
  - wie der Bootloader überhaupt aktiv wird: Läuft die App normal, muss sie erst in den
    Bootloader-/OTA-Modus wechseln (vermutlich cmd `0x3a` oder ein Reboot-Kommando).
  - ob `ff06`-Writes im Normalbetrieb als Rohdaten oder als `+QBLERECV:` am Host ankommen.

## Risiko
- Schreibt **in-place** in den App-Flash ab `0x08007800`. Bricht es ab, startet die App ggf.
  nicht mehr. Der Bootloader (`0x0`–`0x7800`) bleibt aber intakt und kann einen erneuten
  OTA-Versuch annehmen — ein harter Brick ist damit unwahrscheinlich, solange der Bootloader
  nicht überschrieben wird (das OTA-Ziel liegt oberhalb).
- Nur **HMJ**-Images (Ladeadresse `0x08007800`, ~sum, ≤184320 B). Keine HMA/HMB/HMK.

## Empfohlenes Vorgehen
1. Request-Header und den Weg in den OTA-Modus sauber bestätigen (Disassembly + ggf.
   [marsemu](https://github.com/tomquist/marsemu) als gefahrloser Test).
2. ESP-Seite bauen: `.bin` per HTTP laden, dann `0x50`→`0x51`×N→`0x52` über UART, Fortschritt
   als Sensor.
3. Erst gegen marsemu, dann am Testgerät.
