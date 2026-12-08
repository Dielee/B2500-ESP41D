# B2500 BLE-Kommandos (aus Firmware `116_HMJ-2_*.bin` disassembliert)

## Frame-Format (bestätigt)
```
73 <len> 23 <cmd> <payload…> <xor>
```
- `0x73` Start, `0x23` Protokoll/Geräte-Byte, `<len>` = Gesamtlänge inkl. Header+XOR.
- `<xor>` = XOR über **alle** vorherigen Bytes. (Frame-Parser @ `0x08012366`.)

## Poll-/Request-Frame (App → Gerät)
Fixe 6-Byte-Anfrage: `73 06 23 <cmd> 01 <xor>`. Fertige Prüfsummen:

| cmd | Poll-Frame | Antwort-Builder | Typ |
|----:|------------|-----------------|-----|
| 0x03 | `73 06 23 03 01 54` | ✔ @0x08002e.. | **binär** Runtime (nutzt du bereits) |
| 0x09 | `73 06 23 09 01 5e` | ✔ @0x080211b0 → NTFY | **Text** (key=value) |
| 0x38 | `73 06 23 38 01 6f` | ✔ @0x08021120 → NTFY | **Text** (key=value, viele Felder) |
| 0x04 | `73 06 23 04 01 53` | (prüfen) | ? |
| 0x0b | `73 06 23 0b 01 5c` | (prüfen) | ? |
| 0x0c | `73 06 23 0c 01 5b` | (prüfen) | ? |
| 0x1a | `73 06 23 1a 01 4d` | (prüfen) | ? |
| 0x23 | `73 06 23 23 01 74` | (prüfen) | ? |
| 0x24 | `73 06 23 24 01 73` | (prüfen) | ? |

Die Antwort-Builder **0x09** und **0x38** hängen ihre Nutzlast per String-Concat
(`bl 0x08007fe4`) feldweise an und senden sie als `AT+QBLEGATTSNTFY=ff02,<len>,<hex>`.
Das sind **Text-Reports** (`key=value,…`) — vermutlich genau die großen Feldlisten aus
[FELDER.md](FELDER.md) (`p1=…,p2=…,pv1v=…,pv1c=…,…`). Damit bekommst du Spannung/Strom/
Temperatur je Kanal, Pack-SoCs, Zellspannungen usw. **ohne** Binär-Offset-Raterei.

## Empfehlung
Text-Antworten sind selbsterklärend. Statt jeden Binärhandler zu disassemblieren:
**poll 0x09 und 0x38 (und 0x04/0x0b/…) und dumpe die Rohantwort** mit dem Harness unten.
Was lesbarer Text ist, ist sofort dekodiert; Binärframes bringst du mir zum Auswerten.

## ESPHome-Poll-Harness (Rohantwort als Hex + ASCII dumpen)
In `b2500-esp41d.yaml` ergänzen/ersetzen:

```yaml
globals:
  - id: poll_cmd
    type: int
    restore_value: no
    initial_value: '0x38'   # hier cmd durchprobieren: 0x09, 0x38, 0x04, 0x0b, ...

# im interval, dort wo bisher poll_cmd[] fix gesendet wird:
#   baue den Frame dynamisch inkl. XOR
- lambda: |-
    uint8_t cmd = (uint8_t) id(poll_cmd);
    uint8_t f[6] = {0x73, 0x06, 0x23, cmd, 0x01, 0x00};
    uint8_t x = 0; for (int i=0;i<5;i++) x ^= f[i];
    f[5] = x;
    id(b2500_uart).write_array(f, 6);
    ESP_LOGI("b2500_tx","POLL cmd=0x%02x", cmd);

# im RX-Zweig für AT+QBLEGATTSNTFY=ff02 zusätzlich ASCII dumpen:
#   (hex -> bytes decodieren hast du schon; dann:)
- lambda: |-
    std::string ascii;
    for (auto b : bytes) ascii += (b>=32 && b<127) ? (char)b : '.';
    ESP_LOGI("b2500_dump","cmd=0x%02x len=%u HEX=%s ASCII=%s",
             bytes.size()>3?bytes[3]:0, bytes.size(), hex.c_str(), ascii.c_str());
```

Dann in den ESPHome-Logs sehen, was 0x09/0x38/… liefern. Für Text-Reports danach einfach
die `key=value`-Paare parsen (siehe FELDER.md für die Bedeutung).
