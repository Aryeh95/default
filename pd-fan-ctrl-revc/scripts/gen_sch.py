#!/usr/bin/python3
"""Generate the KiCad schematic (and the small project symbol library) from design.py.

Every pin gets a net label, so the drawing is a labelled netlist grouped by
function rather than a wired diagram.  `kicad-cli sch export netlist` output is
compared against design.py by check_netlist.py.
"""
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.dirname(__file__))
import design as D

from paths import ROOT, NAME, SCH

SYMDIR = "/usr/share/kicad/symbols/"
ROOT_UUID = str(uuid.uuid5(uuid.NAMESPACE_DNS, NAME))


def uid(*a):
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, NAME + "/" + "/".join(map(str, a))))


# --- project symbols: name -> (left pins, right pins) as (number, name) -----
CUSTOM = {
    "USB_C_16P": ([("S1", "SHIELD"), ("A1", "GND"), ("A12", "GND"), ("B1", "GND"), ("B12", "GND")],
                  [("A4", "VBUS"), ("A9", "VBUS"), ("B4", "VBUS"), ("B9", "VBUS"), ("A5", "CC1"), ("B5", "CC2"),
                   ("A6", "D+"), ("B6", "D+"), ("A7", "D-"), ("B7", "D-"), ("A8", "SBU1"), ("B8", "SBU2")]),
    "CH224A": ([("1", "VHV"), ("8", "VBUS"), ("7", "CC1"), ("6", "CC2"), ("4", "DP"), ("5", "DM")],
               [("10", "PG"), ("9", "CFG1"), ("2", "CFG2/SCL"), ("3", "CFG3/SDA"), ("11", "GND")]),
    "LMR51450": ([("10", "VIN"), ("11", "VIN"), ("12", "VIN"), ("9", "EN"), ("8", "AGND"), ("13", "PGND")],
                 [("1", "SW"), ("2", "SW"), ("3", "SW"), ("4", "BOOT"), ("7", "FB"), ("5", "PG"), ("6", "RT")]),
    "INA226": ([("10", "IN+"), ("9", "IN-"), ("8", "VBUS"), ("6", "VS"), ("7", "GND"), ("2", "A0"), ("1", "A1")],
               [("4", "SDA"), ("5", "SCL"), ("3", "ALERT")]),
    "NPN_BEC": ([("1", "B")], [("3", "C"), ("2", "E")]),
    "Fan_4pin": ([], [("1", "GND"), ("2", "+12V"), ("3", "TACH"), ("4", "PWM")]),
    "Header_I2C": ([], [("1", "GND"), ("2", "3V3"), ("3", "SDA"), ("4", "SCL")]),
    "Header_UART": ([], [("1", "GND"), ("2", "5V"), ("3", "RX"), ("4", "TX")]),
    "Socket_1x7": ([], [(str(k), "P%d" % k) for k in range(1, 8)]),
    "TestPoint": ([("1", "TP")], []),
}
HALF_W = 12.7
WIDE = {"CH224A": 15.24}
PIN_LEN = 2.54

# which symbol each part uses (overrides design.py)
SYMBOL = {}

C1X, C2X, C3X, C4X = 20, 175, 335, 485
MCU = [("MCU: Seeed XIAO ESP32-C6 in two through-hole 1x7 sockets, turned 180 deg (J7 pin k = XIAO pin 7+k, J8 pin k = XIAO pin 8-k)",
        C3X, 190, [["J7", "J8"], ["D1", "C4"], ["R5", "R6"]])]
SECTIONS = [
    ("USB-C input: CH224A requests 15 V (56k on CFG1); firmware can ask for 20 V over I2C", C1X, 30,
     [["J1", "U1"], ["R1", "R16", "C1", "R2"]]),
    ("Input protection, bulk capacitor and power monitor (INA226, 10 mOhm shunt, I2C 0x40)", C1X, 150,
     [["D2", "C30", "RS1", "TP1"], ["U6", "C8"]]),
    ("Input voltage sense (to ADC)", C1X, 270, [["R11", "R12", "C7"]]),
    ("12 V converter A (FAN1): LMR51450, EN from the XIAO", C2X, 30, [["U2", "L2"], ["C21", "C22", "C23", "C25", "C26", "C27"], ["R21", "C24", "R22", "R23", "R24"]]),
    ("12 V converter B (FAN2)", C2X, 150, [["U3", "L3"], ["C31", "C32", "C33", "C35", "C36", "C37"], ["R31", "C34", "R32", "R33", "R34"]]),
    ("12 V converter C (FAN3)", C2X, 270, [["U4", "L4"], ["C41", "C42", "C43", "C45", "C46", "C47"], ["R41", "C44", "R42", "R43", "R44"]]),
    ("5 V converter: LMR51450, EN tied to VIN (always on)", C3X, 30, [["U5", "L5"], ["C51", "C52", "C53", "C55", "C56", "C57"], ["R51", "C54", "R52", "R53", "R54"]]),
    ("Fan PWM (open collector, 1k pull-up to 5 V) and tach inputs (1 nF filters)", C4X, 30,
     [["Q3"], ["R7", "R8", "R9"], ["R61", "R62", "R63", "R64", "R65", "R66"], ["C61", "C62", "C63"]]),
    ("Connectors", C4X, 175, [["J2"], ["J3"], ["J4"], ["J5", "C9"], ["J6", "C10"]]),
] + MCU + [("I2C pull-ups", C4X, 330, [["R14", "R15"]])]


def custom_symbol_text(name):
    left, right = CUSTOM[name]
    HALF_W = WIDE.get(name, 12.7)
    n = max(len(left), len(right))
    h = n * 2.54 + 2.54
    top = h / 2
    out = ['\t(symbol "%s"' % name, '\t\t(exclude_from_sim no)', '\t\t(in_bom yes)', '\t\t(on_board yes)',
           '\t\t(property "Reference" "U" (at 0 %.2f 0) (effects (font (size 1.27 1.27))))' % (top + 1.9),
           '\t\t(property "Value" "%s" (at 0 %.2f 0) (effects (font (size 1.27 1.27))))' % (name, -top - 1.9),
           '\t\t(property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))',
           '\t\t(property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))',
           '\t\t(symbol "%s_0_1"' % name,
           '\t\t\t(rectangle (start %.2f %.2f) (end %.2f %.2f) (stroke (width 0.254) (type default)) (fill (type background)))'
           % (-HALF_W + PIN_LEN, top, HALF_W - PIN_LEN, -top),
           '\t\t)', '\t\t(symbol "%s_1_1"' % name]
    for side, pins in ((-1, left), (1, right)):
        for i, (num, pname) in enumerate(pins):
            y = top - 2.54 - i * 2.54
            out.append('\t\t\t(pin passive line (at %.2f %.2f %d) (length %.2f) (name "%s" (effects (font (size 1.27 1.27)))) '
                       '(number "%s" (effects (font (size 1.27 1.27)))))'
                       % (side * HALF_W, y, 0 if side < 0 else 180, PIN_LEN, pname, num))
    out += ['\t\t)', '\t\t(embedded_fonts no)', '\t)']
    return "\n".join(out)


def lib_symbol_text(lib_id):
    lib, name = lib_id.split(":")
    s = open(SYMDIR + lib + ".kicad_sym").read()
    i = s.index('\n\t(symbol "%s"' % name) + 1
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                break
    blk = s[i:j + 1]
    assert "(extends" not in blk, lib_id
    return blk.replace('(symbol "%s"' % name, '(symbol "%s"' % lib_id, 1)


def pins_of(text):
    """[(number, x, y, angle)] in symbol coordinates."""
    out = []
    for m in re.finditer(r'\(pin \w+ \w+\s*\(at ([-\d.]+) ([-\d.]+) (\d+)\)', text):
        num = re.search(r'\(number "([^"]+)"', text[m.end():]).group(1)
        out.append((num, float(m.group(1)), float(m.group(2)), int(m.group(3))))
    return out


def main():
    used = {}
    for ref, part in D.PARTS.items():
        sym = SYMBOL.get(ref) or part[6]
        if sym.startswith("custom:"):
            sym = sym.split(":", 1)[1]
        if not (":" in sym and sym.split(":")[0] == "Device") and sym not in CUSTOM:
            raise SystemExit("no symbol for " + ref)
        used[ref] = sym

    lib_text = {}
    for sym in sorted(set(used.values())):
        if sym in CUSTOM:
            lib_text["pdfan:" + sym] = custom_symbol_text(sym).replace(
                '(symbol "%s"' % sym, '(symbol "pdfan:%s"' % sym, 1)
        else:
            lib_text[sym] = lib_symbol_text(sym)

    # project symbol library + library tables
    with open(os.path.join(ROOT, "pdfan.kicad_sym"), "w") as f:
        f.write('(kicad_symbol_lib\n\t(version 20241209)\n\t(generator "gen_sch.py")\n\t(generator_version "9.0")\n')
        for sym in CUSTOM:
            f.write(custom_symbol_text(sym) + "\n")
        f.write(")\n")
    with open(os.path.join(ROOT, "sym-lib-table"), "w") as f:
        f.write('(sym_lib_table\n  (version 7)\n  (lib (name "pdfan")(type "KiCad")(uri "${KIPRJMOD}/pdfan.kicad_sym")(options "")(descr "PD fan fan controller symbols"))\n)\n')
    with open(os.path.join(ROOT, "fp-lib-table"), "w") as f:
        f.write('(fp_lib_table\n  (version 7)\n  (lib (name "pdfan")(type "KiCad")(uri "${KIPRJMOD}/pdfan.pretty")(options "")(descr "PD fan fan controller footprints"))\n)\n')

    body = []
    grid = lambda v: round(round(v / 1.27) * 1.27, 2)
    for title, sx, sy, rows in SECTIONS:
        body.append('\t(text "%s" (exclude_from_sim no) (at %.2f %.2f 0) (effects (font (size 2 2) (bold yes)) (justify left bottom)) (uuid "%s"))'
                    % (title, sx, sy - 6, uid("title", title)))
        y = sy
        for row in rows:
            x = sx
            row_h = 0
            for ref in row:
                sym = used[ref]
                lib_id = ("pdfan:" + sym) if sym in CUSTOM else sym
                text = lib_text[lib_id]
                pins = pins_of(text)
                big = sym in CUSTOM
                if big:
                    n = max(len(CUSTOM[sym][0]), len(CUSTOM[sym][1]))
                    h = n * 2.54 + 2.54
                    cx, cy = grid(x + 30), grid(y + h / 2 + 5)
                    x += 78
                    row_h = max(row_h, h + 22)
                else:
                    cx, cy = grid(x + 8), grid(y + 16)
                    x += 22
                    row_h = max(row_h, 40)
                fpid, value, _pos, padnets, lcsc, _smt, _s = D.PARTS[ref]
                fp_name = ("pdfan:" + fpid[1]) if fpid[0] == "custom" else fpid[0] + ":" + fpid[1]
                if big:
                    rpos, vpos = (cx, cy - h / 2 - 2.2), (cx, cy + h / 2 + 2.2)
                    just = ""
                else:
                    rpos, vpos = (cx + 2.8, cy - 1.3), (cx + 2.8, cy + 1.3)
                    just = " (justify left)"
                    if sym == "Device:D_Schottky":
                        rpos, vpos = (cx, cy - 3.2), (cx, cy + 3.2)
                        just = ""
                s = ['\t(symbol (lib_id "%s") (at %.2f %.2f 0) (unit 1) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (uuid "%s")'
                     % (lib_id, cx, cy, uid("sym", ref)),
                     '\t\t(property "Reference" "%s" (at %.2f %.2f 0) (effects (font (size 1.27 1.27))%s))' % (ref, rpos[0], rpos[1], just),
                     '\t\t(property "Value" "%s" (at %.2f %.2f 0) (effects (font (size 1.27 1.27))%s))' % (value, vpos[0], vpos[1], just),
                     '\t\t(property "Footprint" "%s" (at %.2f %.2f 0) (effects (font (size 1.27 1.27)) (hide yes)))' % (fp_name, cx, cy),
                     '\t\t(property "Datasheet" "" (at %.2f %.2f 0) (effects (font (size 1.27 1.27)) (hide yes)))' % (cx, cy),
                     '\t\t(property "LCSC" "%s" (at %.2f %.2f 0) (effects (font (size 1.27 1.27)) (hide yes)))' % (lcsc, cx, cy)]
                for num, _px, _py, _a in pins:
                    s.append('\t\t(pin "%s" (uuid "%s"))' % (num, uid("pin", ref, num)))
                s.append('\t\t(instances (project "%s" (path "/%s" (reference "%s") (unit 1))))' % (NAME, ROOT_UUID, ref))
                s.append('\t)')
                body.append("\n".join(s))
                for num, px, py, a in pins:
                    lx, ly = round(cx + px, 2), round(cy - py, 2)
                    net = padnets.get(num)
                    if net is None:
                        body.append('\t(no_connect (at %.2f %.2f) (uuid "%s"))' % (lx, ly, uid("nc", ref, num)))
                        continue
                    # label points away from the symbol body
                    ang = {0: 180, 180: 0, 90: 270, 270: 90}[a]
                    just = {0: "left bottom", 180: "right bottom", 90: "left bottom", 270: "right bottom"}[ang]
                    body.append('\t(label "%s" (at %.2f %.2f %d) (effects (font (size 1.27 1.27)) (justify %s)) (uuid "%s"))'
                                % (net, lx, ly, ang, just, uid("lbl", ref, num)))
            y += row_h

    notes = [
        "Notes",
        "1. Charger: USB-C PD. 10 fans need about 60 W: use 20 V (65 W or larger charger).",
        "2. Fan PWM is open-collector through Q3, so the firmware output is inverted.",
        "3. FAN_EN low or floating keeps the three 12 V converters off (R6 pull-down).",
        "4. PD_PG is open drain: enable the MCU's internal pull-up in firmware.",
        "5. Tach inputs: 10k pull-up to 3V3 and 10k series resistor (protects against fans that pull tach to 12 V).",
        "6. LMR51450 AGND (pin 8) joins PGND at the exposed pad.",
        "7. Flash the XIAO before plugging it in, or over the air: its USB port faces into the board.",
    ]
    for i, n in enumerate(notes):
        body.append('\t(text "%s" (exclude_from_sim no) (at 25 %.2f 0) (effects (font (size 2 2)%s) (justify left bottom)) (uuid "%s"))'
                    % (n, 330 + i * 5.5, " (bold yes)" if i == 0 else "", uid("note", i)))

    with open(SCH, "w") as f:
        f.write('(kicad_sch\n\t(version 20250114)\n\t(generator "eeschema")\n\t(generator_version "9.0")\n')
        f.write('\t(uuid "%s")\n\t(paper "A2")\n' % ROOT_UUID)
        f.write('\t(title_block (title "PD Fan Controller") (rev "C") (comment 1 "USB-C PD in, 12 V PWM fans, ESP32-C6, ESPHome"))\n')
        f.write('\t(lib_symbols\n')
        for k in sorted(lib_text):
            f.write("\t" + lib_text[k].replace("\n", "\n\t") + "\n")
        f.write('\t)\n')
        f.write("\n".join(body) + "\n")
        f.write('\t(sheet_instances (path "/" (page "1")))\n\t(embedded_fonts no)\n)\n')
    print("wrote schematic with", len(D.PARTS), "parts")


if __name__ == "__main__":
    main()
