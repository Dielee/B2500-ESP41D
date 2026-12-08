# UART-Protokoll B2500 Host-MCU ↔ FC41D — Spezifikation für ESP32-Ersatz

## Kernaussage

Der FC41D ist **kein Batterie-Controller, sondern ein reiner Kommunikations-Bridge**.
Er versteht die Nutzdaten (`p1=…`, `cd=NN`) **nicht** — der Host-MCU baut jede Nutzlast
selbst und schiebt sie als Text durch AT-Befehle. Der ESP32 muss daher nur einen
**Quectel-FC41D-AT-Modem-Nachbau** liefern:

```
WLAN-STA + MQTT-Client + HTTP-Client + TLS + TCP/UDP-Sockets + BLE-GATT-Server
```

Battterie-Semantik (Feldbedeutung von `p1,p2,w1,w2,pe,…`) braucht der ESP32 **nicht** zu
kennen — er transportiert nur Strings. Das macht das Projekt gut machbar.

---

## 1. Physikalische Schicht

- UART, 8N1. **Baudrate vermutlich 1.000.000 (1 MBaud)** — der Wert `1000000` taucht im
  Host-Image 11× auf, die FC41D-Baudtabelle listet 9600/19200/38400/57600/115200/921600/
  **1000000**/1500000/2000000.
- Der Host sendet **nie** `AT+QSETBAUD` → die Verbindung bleibt auf der Modul-Default-Baud.
- **Vor dem Bau unbedingt mit Logic-Analyzer/Oszilloskop am TX/RX des FC41D verifizieren.**
  ESP32 kann zum Erkennen Auto-Baud machen.
- Zeilenende: `\r\n`. Antworten enden mit `\r\nOK\r\n` bzw. `\r\nERROR\r\n`.

---

## 2. Befehle, die der Host SENDET (vollständig aus `116_HMJ-2_*.bin`)

### Boot / Info
```
AT+QVERSION          → muss Versionsstring + OK liefern
AT+QRST              → Reset (ESP32: neu starten)
```

### WLAN (Station)
```
AT+QSTAAPINFODEF=<ssid>,<pwd>   SSID/Passwort dauerhaft setzen
AT+QSTAAPINFODEF=              (Query)
AT+QSTAST                      Verbindungsstatus abfragen
AT+QGETWIFISTATE              → +QGETWIFISTATE:ssid=<ssid>,rssi=..,channel=..,cipher_type=..
AT+QGETIP=station            → +QGETIP:ip:<ip>,gate:..,mask:..,dns:..
```
Erwartete URCs/Status: `+QSTAST:STATION_UP|STATION_DOWN`,
`+QSTASTAT:WLAN_CONNECTED|WLAN_DISCONNECTED|GOT_IP|SCAN_NO_AP|AP_CONNECT|AP_DISCONNECT`

### BLE (lokale App-Anbindung) — GATT-Server
```
AT+QBLEINIT=2
AT+QBLENAME=<name>_<c><c><c><c>     Gerätename
AT+QBLEADDR?                      → +QBLEADDR:<mac>
AT+QBLEGATTSSRV=FF00               Primary Service UUID 0xFF00
AT+QBLEGATTSCHAR=ff01              Characteristic FF01  (App → Gerät, Write)
AT+QBLEGATTSCHAR=ff02              Characteristic FF02  (Gerät → App, Notify)
AT+QBLEGATTSCHAR=ff06              Characteristic FF06  (zusätzl.)
AT+QBLEADVPARAM=150,150
AT+QBLEADVSTART
AT+QBLETRANMODE=ff02               Transparent-Mode auf FF02
AT+QBLEGATTSNTFY=ff02,<len>,<hexdata>   Notify an App senden
```
Notify-Frame-Format: `%02x%02x%02x%02x <payload> %02x` = 4 Header-Bytes + Nutzlast + 1 Prüfbyte.
Status-URCs: `+QBLESTAT:INIT|NOINIT|ADVERTISING|NOADVERTISING|CONNECTED|DISCONNECTED`
Eingehende App-Writes auf FF01 muss der ESP32 als URC an den Host weiterreichen
(Quectel-typisch `+QBLEGATTSWR`/Transparent-Data).

### TLS-Zertifikate (für MQTT über AWS IoT)
```
AT+QSSLCERT="CA",0 / ="User Cert",0 / ="User Key",0        (löschen/query)
AT+QSSLCERT="CA",2,<len> / ="User Cert",2,<len> / ="User Key",2,<len>   (schreiben, danach Daten)
AT+QSSLCERT?
AT+QSSLCFG="ciphersuite",0,0xffff
AT+QSSLCFG="verify",0,2
AT+QSSLCFG="version",0,4
```
Die Zertifikate (CA/Client-Cert/Key) liegen base64-kodiert im Host-Image und werden beim
Start in das Modul geladen. Der ESP32 muss sie für die AWS-IoT-TLS-Verbindung nutzen.

### MQTT (Cloud = AWS IoT Core)
```
AT+QMTCFG="version",0,3
AT+QMTCFG="keepalive",0,60
AT+QMTCFG="datatype",0,0
AT+QMTCFG="ssl",0,<ctx>,0
AT+QMTOPEN=0,"<host>",<port>          host = a40nr6osvmmaw-ats.iot.eu-west-3.amazonaws.com, 8883
AT+QMTCONN=0,"<clientid>","<user>","<pass>"   (auch Form =0,"<id>_<id>",... und =0,"<id>")
AT+QMTSUB=0,1,"hame_energy/<id>/App/<id>/ctrl",0
AT+QMTPUB=0,0,0,0,"hame_energy/<id>/device/<id>/ctrl",<len>,"<payload>"
AT+QMTPUB=0,0,0,0,"hame_energy/<id>/App/<id>/ctrl",5,"cd=01"
AT+QMTCLOSE=0
```
(Neuere Firmware nutzt parallel `marstek_energy/...` Topics.)
Empfang muss als URC kommen: `+QMTRECV: <c>,<msgid>,<topic>,<len>,<payload>` (Format
`+QMTRECV: %d,%d,%d,%d,%d,%d` im Modul — Payload wird an den Host durchgereicht).

### HTTP (hamedata.com REST-APIs)
```
AT+QHTTPCFG="url","http://<r>.hamedata.com/app/Solar/puterrinfo.php"
AT+QHTTPCFG="url","http://<r>.hamedata.com/ems/api/v1/getRealtimeSoc?devid=<id>&type=<t>"
AT+QHTTPCFG="url","http://<r>.hamedata.com/prod/api/v1/setB2500Report?v=<v>"
AT+QHTTPCFG="url","http://eu.hamedata.com/ems/api/v1/getDeviceFire?devid=<id>"
AT+QHTTPCFG="url","http://<host>/v1/json"
AT+QHTTPCFG="sslctxid",3
AT+QHTTPGET=60            → +QHTTPGET, dann +QHTTPURC:"recv",<len>
AT+QHTTPPOST=<len>,120,120
AT+QHTTPREAD=60          → Antwortkörper ausgeben
```

### TCP/UDP-Sockets (lokale Discovery/Steuerung)
```
AT+QIOPEN=1,"UDP SERVICE","<ip>",<port>,<lport>,0|1     UDP-Server (lokales LAN-Protokoll)
AT+QIOPEN=2,"TCP","<ip>",<port>,<lport>,0
AT+QISEND=1|2,<len>,"<data>","<remote_ip>",<rport>
AT+QIRD=1|2,<len>        → +QIRD: <len>,"<ip>",<port> + Daten
AT+QISTATE?             → +QISTATE: <id>,"<type>","<ip>",<port>,...
AT+QICLOSE=1|2
```
Erwartete URCs: `+QIURC:"recv",..`, `+QIURC:"incoming",..`, `+QIURC:"closed",..`,
`+QIURC:"dnsgip",..`

### OTA
```
AT+QWLANOTA=<url>       FC41D-Firmware-Update (für ESP32 eigener Mechanismus)
```

---

## 3. Was der Host aus den Antworten PARST (minimal nötig)

Der Host sucht gezielt nach: `OK`, `ERROR`, `CONNECT`, `+QBLEADDR:`, `+QIRD:`, `+QISTATE:`,
`+QMTRECV:`, `+QHTTPURC:`, `+QIURC:`, sowie den `+QSTAST`/`+QBLESTAT`-Statusmeldungen.
Die exakten URC-Formatstrings stehen oben — der ESP32 muss sie **zeichengenau** ausgeben.

---

## 4. Empfohlenes Vorgehen (ESP32-Nachbau)

1. **Mitschnitt**: Logic-Analyzer an FC41D-TX/RX, echten Boot + Cloud-Zyklus aufzeichnen →
   Baudrate + reale Befehlsreihenfolge + Timing bestätigen. Das ist die Ground Truth.
2. **AT-Parser** auf ESP32 (AT Arduino/ESP-IDF), nur die o.g. ~40 Befehle implementieren.
3. **Transport-Backends**: WiFi (STA), `PubSubClient`/esp-mqtt mit TLS (Zertifikate aus Host),
   `HTTPClient`, `WiFiUDP`/`WiFiClient`, NimBLE-GATT-Server (FF00/FF01/FF02/FF06).
4. **URCs asynchron** an den Host pushen (RECV, Statuswechsel) — genau im Quectel-Format.
5. Nutzlast immer **unverändert** durchreichen (Bridge, keine Interpretation).

## Offene Punkte / zu verifizieren
- Baudrate real (1M vs 115200).
- Exaktes `+QMTRECV`-Ausgabeformat inkl. Payload-Übergabe (Modul nutzt `%d,%d,%d,%d,%d,%d`
  — reale Byte-Folge am Mitschnitt prüfen).
- FF01-Write-Weiterreichung (Transparent-Mode-Framing auf FF02 vs. explizite `+QBLEGATTSWR`).
- Inhalt/Zweck des `UDP SERVICE` auf Port — lokales LAN-Discovery-Protokoll der App.
