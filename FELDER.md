# B2500 Feld-Wörterbuch (aus Firmware `116_HMJ-2_*.bin`)

Quelle: HTTP-Report-URL `setB2500Report` + MQTT/BLE-Textformat. Das sind die **sprechenden
Feldnamen** der Firmware — ideal zum Einordnen des binären 0x03-BLE-Frames.

## HTTP `setB2500Report` (vollständige Klartext-Namen)
```
soc        Ladezustand (%)
pvs        PV-Status        esps  Ausgangs-/EPS-Status   grids Netz-Status
bi / bo    Batterie rein / raus (Leistung)
pv         PV-Leistung      iv    Inverter/Ausgang-Leistung
bid/bod    Batterie in/out heute   pvd/ivd  PV/INV heute
bih/boh    Batterie in/out gesamt  pvh/ivh  PV/INV gesamt
tn         Zeit/Anzahl?
pe0/pe1/pe2   Energie je Batteriepack 0/1/2
b0f/b1f/b2f   SoC je Pack 0/1/2 (%)
vs/svs     Version / Sub-Version
st/sp      Zeitplan Start/Stop?    it/is/ie  Timer typ/start/ende
ity/itp    Timer-Typ / -Leistung
sm         Smart-Meter ein?        bn    Anzahl Batteriepacks
b0max/b0min/b0maxn/b0minn   Zellspannung max/min (+ Zellindex) Pack 0
b1*/b2*    dito Pack 1/2
pv1v/pv2v  PV1/PV2 Spannung        pv1c/pv2c  PV1/PV2 Strom
out1v/out2v Ausgang1/2 Spannung    out1c/out2c Ausgang1/2 Strom
bat0v/bat0c Batterie Spannung/Strom
pv1s/pv2s  PV1/PV2 Status          out1s/out2s Ausgang1/2 Status
pv1t/pv2t  PV1/PV2 Temperatur      bat0t1/bat0t2 Batterietemp 1/2
tc_dis     Temp-Schutz aus?        fktc  ?
blidsg/blichg  BL-Entlade-/Lade-Flag
ps         Power-Status            dod   Entladetiefe (%)
ct_t       CT/Wandler-Typ          mqt_t MQTT-Typ
pv1/pv2    PV1/PV2 Leistung        wbs/ws  (Wi-Fi/WS-Status)
date       Zeitstempel
```

## MQTT/BLE-Textformat (lange Form, Gerät → App/Cloud)
```
p1,p2    PV1/PV2 Leistung (W)        w1,w2  Ausgang1/2 Leistung (W)
pe       SoC (%)                      vv/sv  FW-Version / Sub
cs       Ladezustand/Status          cd     Kommando-/Lade-Flag
am       Arbeitsmodus                o1/o2  Ausgang1/2 ein
do       Entladetiefe (DoD)          lv     ?
g1,g2    ?                           b1,b2  Pack1/2 SoC
md       Modus
d1,e1:e1,f1:f1,h1 … d5…h5   Zeitplan-Slots 1..5 (Tag / Start h:m / Ende h:m / Leistung)
sg/sp/st Smart-/Schalt-Status        tl,th  Temp low/high
tc,tf    Temp charge/… (°C)          fc=%s  FC41D-Versionsstring
a0,a1,a2 / l0,l1 / c0,c1  Zusatz-Flags
bc,bs    Batterie-Kapazität/Status   pt,it  Port/Timer
lmo/lmi/lmf   Last-Limits            uv/sm/bn  /Smart-Meter/Anzahl Packs
ct_t,tc_dis,ws,fktc   siehe oben
```
(Kurzform beginnt mit `pe=…` ohne `p1,p2,w1,w2` — ältere/andere Gerätegeneration.)

## Zell-/Detaildaten (eigenes Textframe)
`a0..af, b0..bf, c0..cf` = 48 Werte, sehr wahrscheinlich **Einzel-Zellspannungen** (mV)
der drei Batteriepacks (je 16 Zellen). Eigenes Kommando (nicht 0x03-Runtime).

## Steuerung (App → Gerät), Textkommandos
`cd=NN` Befehle, u.a.: `cd=01` (Status anfordern), `cd=%d,type=%d`,
`cd=%d,len=%d,ip=%s|vid=%s|xid=%s|gid=%s`, `cd=%d,id=%d,port=%d`.
→ Entsprechen den binären Kommando-IDs im BLE-Frame (`73 len 23 <cmd> …`).

---

## Bezug zum ESPHome-Parser (`b2500-esp41d.yaml`)
Dein 0x03-Frame liefert nur einen **Teil** davon (Leistung, SoC, Temp, 4 Energiezähler).
Verfügbar wären zusätzlich: **Spannung/Strom je PV- und Ausgangskanal, Batteriespannung,
Einzelzellspannungen, Zeitpläne, Arbeitsmodus, Pack-SoCs**.

⚠️ **Zu verifizieren (geratene Offsets im Parser):** SoC-Skalierung (`/10`), `dod@18`,
`limit@19`, `t1@33/t2@35`, Energiezähler `@41/45/49/53`, und die `2240 Wh`-Annahme
(Nennkapazität hängt von `bn`/angeschlossenen Packs ab — besser aus `pe0..pe2` bzw.
Pack-SoC `b0f..b2f` rechnen). Exakte Binär-Offsets nur per Ghidra-Disassembly der
Packer-Funktion sicher (Basis 0x08000000, Thumb-2) oder empirisch gegen echte Frames.
