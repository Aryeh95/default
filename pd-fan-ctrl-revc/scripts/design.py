"""PD fan controller, rev C: parts, nets and placement.

Goal: up to 10 fans (Arctic P14 Pro PST, about 6 W each from the charger) with headroom.

Changes from rev B
  - 12 V: three LMR51450 synchronous bucks (5 A each), one per fan header, instead of one
    TPS54302 (3 A). 5 V: a fourth LMR51450. All four share one inductor type (6.8 uH FXL0630, on the IHLP-2525 land pattern).
  - Converters enabled by the XIAO (EN pull-down, so they are off until the firmware says so).
  - Fan PWM line pulled up to +5 V with 1 k (rev B left it to the fans; with 5-7 fans it
    only reached about 2.7 V and the fans hunted at 100 %). 1 k keeps it above about 3.5 V
    even with 10 fans loading it.
  - Three fan headers, each with its own tach input (D8, D9, D10).
  - INA226 + 10 mOhm shunt on the input: board power in Home Assistant.
  - Input: 24 V TVS diode and a 100 uF bulk capacitor.
  - XIAO turned round so its antenna end is at the board edge (flash it before plugging in,
    or over the air; its USB port faces into the board).
"""

FP = "/usr/share/kicad/footprints/"

R0603 = ("Resistor_SMD", "R_0603_1608Metric")
R1206 = ("Resistor_SMD", "R_1206_3216Metric")
C0603 = ("Capacitor_SMD", "C_0603_1608Metric")
C1206 = ("Capacitor_SMD", "C_1206_3216Metric")
SOT23 = ("Package_TO_SOT_SMD", "SOT-23")
WSON12 = ("Package_SON", "WSON-12-1EP_3x3mm_P0.5mm_EP1.5x2.5mm")
IHLP = ("Inductor_SMD", "L_Vishay_IHLP-2525")
SMA = ("Diode_SMD", "D_SMA")
HDR4 = ("Connector_PinHeader_2.54mm", "PinHeader_1x04_P2.54mm_Vertical")
SOCK7 = ("Connector_PinSocket_2.54mm", "PinSocket_1x07_P2.54mm_Vertical")
FAN4 = ("Connector", "FanPinHeader_1x04_P2.54mm_Vertical")

BOARD_W, BOARD_H = 72.0, 56.0

# LCSC numbers used more than once
LMR51450, L6U8 = "C6890985", "C167221"
C22U, C10U50, C100N, C33P = "C12891", "C13585", "C14663", "C1663"
R100K, R10K, R1K, R4K7 = "C25803", "C25804", "C21190", "C23162"

# ref: (footprint, value, (x, y, rot), {pad: net}, lcsc, assembled_by_jlc, symbol)
PARTS = {
    # --- USB-C input and PD sink (same as rev B) ----------------------------
    "J1": (("Connector_USB", "USB_C_Receptacle_HRO_TYPE-C-31-M-12"), "USB-C 16P TYPE-C-31-M-12",
           (3.25, 14.0, -90),
           {"A1": "GND", "B1": "GND", "A12": "GND", "B12": "GND", "S1": "GND",
            "A4": "VBUS", "B4": "VBUS", "A9": "VBUS", "B9": "VBUS",
            "A5": "CC_A", "B5": "CC_B"}, "C165948", True, "custom:USB_C_16P"),
    "U1": (("Package_SO", "SSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm"), "CH224A",
           (13.0, 9.6, -90),
           {"1": "VHV", "2": "SCL", "3": "SDA", "4": "DPDM", "5": "DPDM", "6": "CC_A", "7": "CC_B",
            "8": "VBUS_DET", "9": "CFG1", "10": "PD_PG", "11": "GND"}, "C42459160", True, "custom:CH224A"),
    "R1": (R1206, "100R", (18.6, 8.6, 180), {"1": "VBUS", "2": "VHV"}, "C17901", True, "Device:R"),   # RC filter with C1
    "C1": (C0603, "1uF 50V", (18.0, 6.4, 0), {"1": "VHV", "2": "GND"}, "C15849", True, "Device:C"),
    "R16": (R0603, "0R", (13.0, 14.9, 90), {"1": "VBUS", "2": "VBUS_DET"}, "C21189", True, "Device:R"),
    "R2": (R0603, "56k", (14.6, 14.9, 90), {"1": "GND", "2": "CFG1"}, "C23206", True, "Device:R"),
    # --- input protection, bulk capacitor, power monitor -------------------
    "D2": (SMA, "SMAJ22A", (10.5, 20.5, -90), {"1": "VBUS", "2": "GND"}, "C134971", True,
           "Device:D_TVS"),
    "C30": (("Capacitor_SMD", "CP_Elec_6.3x7.7"), "100uF 35V", (25.5, 5.6, 0),
            {"1": "VBUS", "2": "GND"}, "C2836437", True, "Device:C_Polarized"),
    "RS1": (R1206, "10mR 1W", (24.8, 13.5, -90), {"1": "VBUS", "2": "VIN"}, "C105362", True,
            "Device:R"),
    "U6": (("Package_SO", "VSSOP-10_3x3mm_P0.5mm"), "INA226", (19.6, 15.5, 0),
           {"1": "GND", "2": "GND", "4": "SDA", "5": "SCL", "6": "+3V3", "7": "GND", "8": "VIN",
            "9": "VIN", "10": "VBUS"}, "C49851", True, "custom:INA226"),
    "C8": (C0603, "100nF 50V", (19.6, 18.6, 0), {"1": "+3V3", "2": "GND"}, C100N, True, "Device:C"),
    # --- input voltage sense (VIN, after the shunt) -------------------------
    "R11": (R0603, "100k", (56.0, 22.6, 0), {"1": "VIN", "2": "VSENSE"}, R100K, True, "Device:R"),
    "R12": (R0603, "10k", (59.0, 22.6, 0), {"1": "GND", "2": "VSENSE"}, R10K, True, "Device:R"),   # 20 V -> 1.82 V
    "C7": (C0603, "100nF 50V", (62.0, 22.6, 0), {"1": "GND", "2": "VSENSE"}, C100N, True, "Device:C"),
    # --- fan enable: XIAO D1 high = 12 V converters on; pulled low by default ---
    "R5": (R0603, "10k", (65.0, 22.6, 0), {"1": "FAN_EN", "2": "BUCK_EN"}, R10K, True, "Device:R"),
    "R6": (R0603, "100k", (65.0, 24.4, 0), {"1": "GND", "2": "BUCK_EN"}, R100K, True, "Device:R"),
    # --- fan PWM: open collector with a 1 k pull-up to +5 V -----------------
    "Q3": (SOT23, "MMBT3904", (23.8, 45.6, 0), {"1": "Q3_B", "2": "GND", "3": "FAN_PWM"}, "C20526",
           True, "custom:NPN_BEC"),
    "R7": (R0603, "1k", (23.8, 42.8, 0), {"1": "PWM_MCU", "2": "Q3_B"}, R1K, True, "Device:R"),
    "R8": (R0603, "100k", (21.0, 46.2, -90), {"1": "GND", "2": "Q3_B"}, R100K, True, "Device:R"),
    "R9": (R0603, "1k", (23.8, 48.2, 0), {"1": "+5V", "2": "FAN_PWM"}, R1K, True, "Device:R"),
    # --- XIAO 5 V (D1 stops a USB-powered XIAO back-feeding the board) and 3V3 decoupling
    "D1": (SMA, "SS14", (46.1, 23.0, 0), {"1": "XIAO_5V", "2": "+5V"}, "C2480", True,
           "Device:D_Schottky"),
    "C4": (C0603, "100nF 50V", (51.5, 15.5, 90), {"1": "+3V3", "2": "GND"}, C100N, True, "Device:C"),
    # --- sensor headers and I2C pull-ups ------------------------------------
    "J5": (HDR4, "I2C", (69.5, 9.0, 0), {"1": "GND", "2": "+3V3", "3": "SDA", "4": "SCL"}, "", False,
           "custom:Header_I2C"),
    "J6": (HDR4, "UART", (69.5, 21.5, 0), {"1": "GND", "2": "+5V", "3": "UART_RX", "4": "UART_TX"}, "",
           False, "custom:Header_UART"),
    # local decoupling at the off-board headers (sensors on a cable)
    "C9": (C0603, "100nF 50V", (64.8, 10.3, 90), {"1": "+3V3", "2": "GND"}, C100N, True, "Device:C"),
    "C10": (C1206, "22uF 25V", (69.7, 33.5, 90), {"1": "+5V", "2": "GND"}, C22U, True, "Device:C"),
    "R14": (R0603, "4.7k", (16.0, 19.8, 0), {"1": "+3V3", "2": "SDA"}, R4K7, True, "Device:R"),
    "R15": (R0603, "4.7k", (16.0, 21.6, 0), {"1": "+3V3", "2": "SCL"}, R4K7, True, "Device:R"),
    # --- test pad for the charger voltage ---------------------------------
    "TP1": (("TestPoint", "TestPoint_Pad_D1.5mm"), "VBUS", (13.4, 24.6, 0), {"1": "VBUS"}, "", False,
            "custom:TestPoint"),
}

# --- converter cells -----------------------------------------------------------
# One LMR51450 cell. Pin map (rot 0): 1-3 SW, 4 BOOT, 5 PG, 6 RT down the left side;
# 7 FB, 8 AGND, 9 EN, 10-12 VIN up the right side; exposed pad = PGND.
# The inductor sits left of the SW pins, the input capacitors above the chip with their
# ground pads joined straight to the exposed pad, the output capacitors under the
# inductor and the feedback network under the chip.
CELLS = {
    # name: (index, centre x, centre y, output net, EN net, bottom feedback, output caps)
    "A": (2, 17.0, 33.5, "+12V_A", "BUCK_EN", ("6.8k", "C23212", "330R", "C23138"), 3),
    "B": (3, 39.0, 33.5, "+12V_B", "BUCK_EN", ("6.8k", "C23212", "330R", "C23138"), 3),
    "C": (4, 61.0, 33.5, "+12V_C", "BUCK_EN", ("6.8k", "C23212", "330R", "C23138"), 3),
    # 5 V: 100k over 18k + 1k = 5.01 V, under the 5.25 V a fan's PWM input may be pulled to
    "5": (5, 38.0, 14.0, "+5V", "VIN", ("18k", "C25810", "1k", "C21190"), 3),
}
CELL_OFFSETS = {
    "U": (0.0, 0.0, 0), "L": (-7.5, -1.25, 180), "CB": (-2.7, 3.3, 0),
    "CI1": (1.0, -3.2, 0), "CI2": (1.0, -5.8, 0),
    "RT": (0.3, 3.9, -90), "RB1": (1.8, 3.9, -90), "RB2": (1.8, 6.9, -90),
    "CF": (3.3, 3.9, -90), "RF": (3.3, 6.9, -90),
}
COUT_X = (-10.4, -8.0, -5.6, -10.4)
COUT_Y = (5.2, 5.2, 5.2, 8.0)


def cell_parts(name):
    n, cx, cy, out, en, (rb1, rb1c, rb2, rb2c), ncout = CELLS[name]
    s = name if name != "5" else "5"
    sw, boot, fb, ffm, fbm = "SW_" + s, "BOOT_" + s, "FB_" + s, "FFM_" + s, "FBM_" + s

    def at(key):
        dx, dy, rot = CELL_OFFSETS[key]
        return (round(cx + dx, 3), round(cy + dy, 3), rot)

    p = {
        "U%d" % n: (WSON12, "LMR51450", at("U"),
                    {"1": sw, "2": sw, "3": sw, "4": boot, "7": fb, "8": "GND", "9": en,
                     "10": "VIN", "11": "VIN", "12": "VIN", "13": "GND"}, LMR51450, True, "custom:LMR51450"),
        "L%d" % n: (IHLP, "6.8uH FXL0630-6R8-M", at("L"), {"1": sw, "2": out}, L6U8, True, "Device:L"),
        "C%d1" % n: (C0603, "100nF 50V", at("CB"), {"1": sw, "2": boot}, C100N, True, "Device:C"),
        "C%d2" % n: (C1206, "10uF 50V", at("CI1"), {"1": "GND", "2": "VIN"}, C10U50, True, "Device:C"),
        "C%d3" % n: (C1206, "10uF 50V", at("CI2"), {"1": "GND", "2": "VIN"}, C10U50, True, "Device:C"),
        "R%d1" % n: (R0603, "100k", at("RT"), {"1": fb, "2": out}, R100K, True, "Device:R"),
        "C%d4" % n: (C0603, "33pF", at("CF"), {"1": fb, "2": ffm}, C33P, True, "Device:C"),
        "R%d2" % n: (R0603, "1k", at("RF"), {"1": ffm, "2": out}, R1K, True, "Device:R"),
    }
    if rb2:
        p["R%d3" % n] = (R0603, rb1, at("RB1"), {"1": fb, "2": fbm}, rb1c, True, "Device:R")
        p["R%d4" % n] = (R0603, rb2, at("RB2"), {"1": fbm, "2": "GND"}, rb2c, True, "Device:R")
    else:
        p["R%d3" % n] = (R0603, rb1, at("RB1"), {"1": fb, "2": "GND"}, rb1c, True, "Device:R")
    for i in range(ncout):
        p["C%d%d" % (n, 5 + i)] = (C1206, "22uF 25V", (round(cx + COUT_X[i], 3), round(cy + COUT_Y[i], 3), -90),
                                   {"1": out, "2": "GND"}, C22U, True, "Device:C")
    return p


for _c in CELLS:
    PARTS.update(cell_parts(_c))

# --- fan headers, one per 12 V converter, each with its own tach input ---------
for _i, (_c, _tach) in enumerate((("A", "TACH1"), ("B", "TACH2"), ("C", "TACH3"))):
    _n, _cx, _cy = CELLS[_c][:3]
    _x0 = _cx - 8.0
    PARTS["J%d" % (2 + _i)] = (FAN4, "Molex 47053-1000", (_x0, 51.0, 0),
                              {"1": "GND", "2": CELLS[_c][3], "3": "FAN_" + _tach, "4": "FAN_PWM"},
                              "C240840", False, "custom:Fan_4pin")
    # tach: 10 k pull-up at the header side, 10 k in series to the GPIO
    # 1 nF on the XIAO side of the 10 k series resistor: a 10 us RC low-pass on what
    # reaches the pin (PWM pickup on long fan cables). FAN1's has no room by R62 (Q3/R8),
    # so it sits at the other end of the same line, beside the XIAO's pin (J7 pin 2).
    PARTS["C%d" % (61 + _i)] = (C0603, "1nF 50V",
                                (42.5, 5.0, 0) if _i == 0 else (_x0 + 11.8, 45.6, -90),
                                {"1": _tach + "_MCU", "2": "GND"}, "C1588", True, "Device:C")
    PARTS["R%d" % (61 + 2 * _i)] = (R0603, "10k", (_x0 + 8.6, 45.6, -90),
                                    {"1": "+3V3", "2": "FAN_" + _tach}, R10K, True, "Device:R")
    PARTS["R%d" % (62 + 2 * _i)] = (R0603, "10k", (_x0 + 10.2, 45.6, -90),
                                    {"1": _tach + "_MCU", "2": "FAN_" + _tach}, R10K, True, "Device:R")

# --- XIAO ESP32-C6 in two through-hole 1x7 sockets, turned so its antenna end is at the top edge ---
# XIAO pin -> net
XIAO_NETS = {1: "VSENSE", 2: "FAN_EN", 3: "PWM_MCU", 4: "PD_PG", 5: "SDA", 6: "SCL", 7: "UART_TX",
             8: "UART_RX", 9: "TACH1_MCU", 10: "TACH2_MCU", 11: "TACH3_MCU", 12: "+3V3", 13: "GND",
             14: "XIAO_5V"}
XIAO_X, XIAO_Y = 53.5, 11.5
# Rotated 180 degrees (USB end down): the left socket holds XIAO pins 8..14 top to bottom,
# the right socket pins 7..1. Socket pin 1 is at the top.
PARTS.update({
    "J7": (SOCK7, "1x7 female header 2.54mm (through-hole, hand soldered)",
           (XIAO_X - 7.62, XIAO_Y - 7.62, 0),
           {str(k): XIAO_NETS[7 + k] for k in range(1, 8)}, "", False, "custom:Socket_1x7"),
    "J8": (SOCK7, "1x7 female header 2.54mm (through-hole, hand soldered)",
           (XIAO_X + 7.62, XIAO_Y - 7.62, 0),
           {str(k): XIAO_NETS[8 - k] for k in range(1, 8)}, "", False, "custom:Socket_1x7"),
})
# copper keep-out under the XIAO's chip antenna (x0, y0, x1, y1), now at the top edge
ANT_KEEPOUT = (XIAO_X - 4.3, 0.0, XIAO_X + 4.3, 6.9)    # clear of the socket pads
HOLES = [(3.5, 3.5), (68.5, 3.5), (3.5, 52.5), (68.5, 52.5)]

# net classes: (track width, clearance, via dia, via drill)
POWER_NETS = ["VBUS", "VIN", "+12V_A", "+12V_B", "+12V_C", "SW_A", "SW_B", "SW_C", "SW_5"]
MID_NETS = ["+5V", "XIAO_5V", "+3V3", "GND", "VHV"]
CLASSES = {
    "Default": (0.25, 0.2, 0.7, 0.3),
    "Power": (0.8, 0.2, 0.9, 0.5),
    "Mid": (0.5, 0.2, 0.8, 0.4),
}
