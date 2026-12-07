# PD fan controller, rev C

Rev C is sized for up to **10 fans** (Arctic P14 Pro PST, about 6 W each from the charger, measured
on rev B) with headroom. It keeps rev B's USB-C/CH224A input and the Seeed XIAO ESP32-C6 in
through-hole sockets, and replaces the power stage.

![Board render](pcb/docs/board-3d.png)

**Status: designed and rule-checked, not built.** KiCad DRC: 0 errors, 0 warnings, 0 unconnected
items. The schematic, PCB and `scripts/design.py` netlists match (52 nets / 271 pins). The board
is 72 × 56 mm, 2-layer. The case in `case/` is still the rev B case and does not fit yet.

## Changes from rev B

| | Rev B | Rev C |
|---|---|---|
| 12 V | One TPS54302, 3 A, both headers | **Three LMR51450** (5 A synchronous buck), one per fan header |
| 5 V | TPS54302 | A fourth LMR51450 (same part) |
| Converter cooling | — | Three thermal vias in each LMR51450's exposed pad into the bottom ground pour |
| Inductors | Two types | One type for all four: 6.8 µH FXL0630-6R8-M, 48 mΩ, 6 A saturation (molded, soft saturation), on the IHLP-2525 land pattern |
| Fan headers | 2, RPM on 2 | **3, RPM on all 3** (D8, D9, D10) |
| Fan PWM line | No pull-up: fans hunted at 100 % with 5–7 fans | **1 kΩ pull-up to 5 V** (about 3.5 V or more even with 10 fans) |
| Power reading | — | **INA226 + 10 mΩ shunt**: board current, voltage and power in Home Assistant |
| 5 V | 5.18 V | **5.01 V** (100 k over 18 k + 1 k), under the 5.25 V limit for a fan PWM line |
| Input | Ceramics only | SMAJ22A TVS diode, 100 µF electrolytic (its ESR damps plug-in ringing), 100 Ω + 1 µF filter on the CH224A supply, and a 1.5 mm bottom-layer path from USB-C to the shunt |
| Input voltage sense | 100 k / 15 k | 100 k / 10 k: 20 V reads 1.82 V, inside every XIAO's ADC range (the C3's ends at about 2.5 V) |
| Tach inputs | 10 k pull-up and 10 k series | Plus 1 nF to ground on the XIAO side of each 10 k (a 10 µs low-pass), against PWM pickup on long fan cables |
| Headers | — | Per-pin labels (G/12/T/P, G/3V3/SDA/SCL, G/5V/RX/TX); 100 nF at the I2C header and 22 µF at the UART header for sensors on a cable |
| 20 V | Optional | Firmware asks for 20 V by default (10 fans need about 60 W) |
| XIAO | USB end at the board edge | Turned round: **antenna end at the board edge**, USB port facing in |

Each 12 V converter carries up to 4 fans (about 1.8 A) of its 5 A rating. All converters start off:
their enable pins are pulled low until the XIAO switches them on.

Because the XIAO's USB port now faces into the board, flash it before plugging it in (web.esphome.io),
then update over the air.

### Power budget

| Fans at 100 % | Charger input | Needs |
|---|---|---|
| 5 | ~30 W | 15 V (45 W) is enough |
| 7 | ~42 W | 20 V recommended |
| 10 | ~60 W | 20 V and a 65 W or larger charger; 100 W with a 5 A cable leaves about 40 % spare |

## Parts

Everything JLCPCB fits is a Basic part except these eight Extended types (about $3 each in fees):
USB-C socket, CH224A, LMR51450 (×4), FXL0630 inductor (×4), INA226, 10 mΩ shunt, the 100 µF
bulk capacitor and the SMAJ22A TVS diode. All were in stock when checked.

You solder these yourself, to keep the order under JLCPCB's $59 cheap-shipping limit:

- J7, J8: 1×7 2.54 mm female headers (through-hole) for the XIAO.
- J2–J4 fan headers, J5/J6 pin headers.

Tip: also set the assembly quantity to 2 of the 5 boards if the total is still over $59.

## Ordering (JLCPCB)

Same as rev B, from `pcb/fab/`:

1. Gerbers: `pd-fan-ctrl-revc-gerbers.zip` (2 layers, 1.6 mm).
2. PCB Assembly, Economic, top side, with a matching BOM and CPL:
   - `*-bom-jlcpcb.csv` + `*-cpl-jlcpcb.csv`: you solder the three fan headers, or
   - `*-bom-jlcpcb-fanhdr-C19795120.csv` + matching CPL: JLCPCB fits them.
3. In the placement preview, check pin 1 of U1 (CH224A), U2–U5 (LMR51450), U6 (INA226), Q3, D1
   D2 and C30 (polarity) against `pcb/fab/pd-fan-ctrl-revc-assembly-top.pdf`. All of them were checked
   in JLCPCB's viewer and were correct.

Seeed Fusion files (`*-bom-seeed*.csv`, `*-cpl-seeed*.csv`) are generated as for rev B.

## Firmware

`esphome/` is the rev B firmware plus:

- Fan 3 RPM, "Fan 3 Fitted" and "Fan 3 Problem".
- Board Current, Board Power and Board Voltage (INA226).
- Chip Temperature (the ESP32's own sensor).
- Request 20 V on by default. On a charger without 20 V it gives up after 3 tries (and starts the
  fans without waiting) instead of asking again every 10 s.
- "Charger Near Limit": on when the board draws over 90 % of what the charger offers.
- Max Fan PWM defaults to 100 % (rev C has the PWM pull-up rev B lacked).
- Input voltage multiplier 11.0 for the new 100 k / 10 k divider.

The same board files (`esphome/boards/`) cover the XIAO ESP32-C6, C5, C3, S3 and S3 Plus.

## Things to check on the first board

- Rails before fitting the XIAO: about 5.0 V on the UART header; VBUS at TP1. The 12 V rails stay off
  until the firmware enables them, then read about 12.0 V on each header.
- Each 12 V converter's temperature with its header fully loaded.
- That the CH224A and INA226 both answer on I2C (0x22/0x23 and 0x40; the boot log's scan shows them).
- Fan PWM line (pin 4) at 100 % with all fans: should be about 3.5 V or more.
- Board Current/Power against a USB-C meter: the shunt now has Kelvin connections, so they should
  agree within a few percent.

## Regenerating

```sh
cd scripts
python3 gen_board.py place     # footprints, outline, zones
python3 route.py               # tracks, vias, silkscreen, pour, stitching
python3 drc.py                 # KiCad DRC summary
python3 gen_sch.py             # schematic
python3 check_netlist.py       # schematic == PCB == design.py
python3 gen_fab.py             # Gerbers, BOM, CPL, schematic PDF
```
