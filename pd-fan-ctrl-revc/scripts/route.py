#!/usr/bin/python3.12
"""Route the board: hand-placed power tracks first, then a small grid router.

The router works on a 0.1 mm grid with exact clearance checking (distance
transform against all foreign copper), so its output is checked again by
KiCad's own DRC afterwards.
"""
import heapq
import math
import os
import sys

import numpy as np
import pcbnew
from pcbnew import FromMM, ToMM, VECTOR2I
from scipy import ndimage

sys.path.insert(0, os.path.dirname(__file__))
import design as D
import gen_board as G
import paths

RES = 0.1
NX = int(round(D.BOARD_W / RES)) + 1
NY = int(round(D.BOARD_H / RES)) + 1
MARGIN = 0.06          # extra clearance to absorb grid quantisation
EDGE = 0.45            # copper to board edge
LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)


def ci(v):
    return int(round(v / RES))


class Router:
    def __init__(self, board):
        self.board = board
        self.own = np.zeros((2, NY, NX), dtype=np.int32)       # 0 free, >0 net code, -1 hard
        self.padmask = np.zeros((2, NY, NX), dtype=bool)        # any pad copper (no via-in-pad)
        self.holes = np.zeros((NY, NX), dtype=bool)             # drilled holes
        self.parent = {}                                        # union-find over groups
        self.cellgrp = {}                                       # (l, iy, ix) -> group
        self.netgroups = {}                                     # net -> set(groups)
        self.padgrp = {}
        self.padcentre = {}                                     # interior cell -> pad centre (mm)
        self.failed = []
        self._setup()

    # --- union-find ---------------------------------------------------------
    def find(self, g):
        while self.parent[g] != g:
            self.parent[g] = self.parent[self.parent[g]]
            g = self.parent[g]
        return g

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[b] = a

    def newgroup(self, net):
        g = len(self.parent)
        self.parent[g] = g
        self.netgroups.setdefault(net, set()).add(g)
        return g

    # --- setup --------------------------------------------------------------
    def _setup(self):
        own = self.own
        e = ci(EDGE)
        own[:, :e, :] = -1
        own[:, -e:, :] = -1
        own[:, :, :e] = -1
        own[:, :, -e:] = -1
        yy, xx = np.mgrid[0:NY, 0:NX]
        # rounded corners + screw-head keep-out around mounting holes
        for hx, hy in D.HOLES:
            d = np.hypot(xx * RES - hx, yy * RES - hy)
            own[:, d < 3.3] = -1
            self.holes |= d < 1.6
        x0, y0, x1, y1 = D.ANT_KEEPOUT
        own[:, ci(y0):ci(y1) + 1, ci(x0):ci(x1) + 1] = -1

        for fp in self.board.GetFootprints():
            for pad in fp.Pads():
                bb = pad.GetBoundingBox()
                bx0, by0 = ToMM(bb.GetLeft()), ToMM(bb.GetTop())
                bx1, by1 = ToMM(bb.GetRight()), ToMM(bb.GetBottom())
                net = pad.GetNetCode()
                has_cu = False
                for li, layer in enumerate(LAYERS):
                    if not pad.IsOnLayer(layer):
                        continue
                    has_cu = True
                    sl = (li, slice(max(0, math.floor(by0 / RES)), math.ceil(by1 / RES) + 1),
                          slice(max(0, math.floor(bx0 / RES)), math.ceil(bx1 / RES) + 1))
                    own[sl] = net if net > 0 else -1
                    self.padmask[sl] = True
                if pad.GetDrillSize().x > 0:
                    c = pad.GetPosition()
                    r = ToMM(pad.GetDrillSize().x) / 2
                    d = np.hypot(xx * RES - ToMM(c.x), yy * RES - ToMM(c.y))
                    self.holes |= d < r
                    if not has_cu:
                        own[:, d < r + 0.3] = -1
                if has_cu and net > 0:
                    g = self.newgroup(net)
                    self.padgrp[(fp.GetReference(), pad.GetNumber(), ToMM(pad.GetPosition().x),
                                 ToMM(pad.GetPosition().y))] = g
                    # interior cells (shrunk a little) are valid track end points
                    for li, layer in enumerate(LAYERS):
                        if not pad.IsOnLayer(layer):
                            continue
                        cells = [(iy, ix)
                                 for iy in range(math.ceil((by0 + 0.1) / RES), math.floor((by1 - 0.1) / RES) + 1)
                                 for ix in range(math.ceil((bx0 + 0.1) / RES), math.floor((bx1 - 0.1) / RES) + 1)]
                        if not cells:
                            # pads too thin for the shrunk interior (fine-pitch pins): use the centre
                            cells = [(ci(ToMM(pad.GetPosition().y)), ci(ToMM(pad.GetPosition().x)))]
                        for iy, ix in cells:
                                k = (li, iy, ix)
                                self.padcentre[k] = (ToMM(pad.GetPosition().x), ToMM(pad.GetPosition().y))
                                if k in self.cellgrp:
                                    self.union(self.cellgrp[k], g)
                                else:
                                    self.cellgrp[k] = g

    # --- copper bookkeeping -------------------------------------------------
    def stamp(self, li, x, y, r, net):
        """Mark a disc of copper (mm coords) on layer li."""
        n = int(math.ceil(r / RES)) + 1
        cx, cy = ci(x), ci(y)
        ys = slice(max(0, cy - n), min(NY, cy + n + 1))
        xs = slice(max(0, cx - n), min(NX, cx + n + 1))
        yy, xx = np.mgrid[ys, xs]
        m = np.hypot(xx * RES - x, yy * RES - y) <= r + 0.04
        sub = self.own[li, ys, xs]
        sub[m & (sub == 0)] = net

    def add_track(self, net, li, pts, w, grp=None):
        code = self.board.GetNetcodeFromNetname(net)
        netinfo = self.board.FindNet(net)
        if grp is None:
            grp = self.newgroup(code)
        for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
            if (xa, ya) == (xb, yb):
                continue
            t = pcbnew.PCB_TRACK(self.board)
            t.SetStart(VECTOR2I(FromMM(xa), FromMM(ya)))
            t.SetEnd(VECTOR2I(FromMM(xb), FromMM(yb)))
            t.SetWidth(FromMM(w))
            t.SetLayer(LAYERS[li])
            t.SetNet(netinfo)
            self.board.Add(t)
            n = max(1, int(math.hypot(xb - xa, yb - ya) / (RES / 2)))
            for i in range(n + 1):
                x = xa + (xb - xa) * i / n
                y = ya + (yb - ya) * i / n
                self.stamp(li, x, y, w / 2, code)
                k = (li, ci(y), ci(x))
                if k in self.cellgrp:
                    self.union(self.cellgrp[k], grp)
                else:
                    self.cellgrp[k] = grp
        return grp

    def add_via(self, net, x, y, dia, drill, grp=None):
        code = self.board.GetNetcodeFromNetname(net)
        if grp is None:
            grp = self.newgroup(code)
        v = pcbnew.PCB_VIA(self.board)
        v.SetPosition(VECTOR2I(FromMM(x), FromMM(y)))
        v.SetWidth(pcbnew.F_Cu, FromMM(dia))
        v.SetDrill(FromMM(drill))
        v.SetNet(self.board.FindNet(net))
        self.board.Add(v)
        for li in (0, 1):
            self.stamp(li, x, y, dia / 2, code)
            k = (li, ci(y), ci(x))
            if k in self.cellgrp:
                self.union(self.cellgrp[k], grp)
            else:
                self.cellgrp[k] = grp
        yy, xx = np.mgrid[0:NY, 0:NX]
        self.holes |= np.hypot(xx * RES - x, yy * RES - y) < drill / 2
        return grp

    # --- automatic routing --------------------------------------------------
    def groups_of(self, net):
        code = self.board.GetNetcodeFromNetname(net)
        return {self.find(g) for g in self.netgroups.get(code, ())}

    def route_net(self, net, w, clr=0.2, via=(0.7, 0.3), allow_via=True, bottom_cost=1.4,
                  only=None, start=None):
        """Join all copper groups of a net.  `only`: list of pad refs to limit to."""
        code = self.board.GetNetcodeFromNetname(net)
        while True:
            groups = self.groups_of(net)
            if only is not None:
                wanted = {self.find(g) for (ref, _n, _x, _y), g in self.padgrp.items()
                          if ref in only and self.find(g) in groups}
            else:
                wanted = set(groups)
            if start:
                main = self.find(next(g for (ref, num, _x, _y), g in self.padgrp.items()
                                      if (ref, num) == start))
            else:
                # biggest group = the one with most cells
                size = {}
                for k, g in self.cellgrp.items():
                    g = self.find(g)
                    if g in groups:
                        size[g] = size.get(g, 0) + 1
                main = max(groups, key=lambda g: size.get(g, 0))
            targets = wanted - {main}
            if not targets:
                return True
            if not self._connect(code, main, targets, w, clr, via, allow_via, bottom_cost):
                bad = sorted({ref + "." + num for (ref, num, _x, _y), g in self.padgrp.items()
                              if self.find(g) in targets})
                self.failed.append((net, bad))
                print("  !! could not finish", net)
                return False

    def _connect(self, code, main, targets, w, clr, via, allow_via, bottom_cost):
        need = clr + w / 2 + MARGIN
        allow = []
        dist = []
        for li in (0, 1):
            foreign = (self.own[li] != 0) & (self.own[li] != code)
            d = ndimage.distance_transform_edt(~foreign) * RES
            dist.append(d)
            # a track may always run over copper of its own net (e.g. out of a pad
            # squeezed between fine-pitch neighbours)
            allow.append((d >= need) | (self.own[li] == code))
        vdia, vdrill = via
        vneed = clr + vdia / 2 + MARGIN
        via_ok = (dist[0] >= vneed) & (dist[1] >= vneed)
        via_ok &= ndimage.distance_transform_edt(~(self.padmask[0] | self.padmask[1])) * RES >= vdia / 2 + 0.15
        via_ok &= ndimage.distance_transform_edt(~self.holes) * RES >= vdrill / 2 + 0.5
        if not allow_via:
            via_ok[:] = False
        A = [a.tobytes() for a in allow]
        V = via_ok.tobytes()

        src, tgt = [], set()
        for k, g in self.cellgrp.items():
            g = self.find(g)
            if g == main:
                src.append(k)
            elif g in targets:
                tgt.add(k)
        best = {}
        prev = {}
        heap = []
        for k in src:
            best[k] = 0
            heap.append((0, k))
        heapq.heapify(heap)
        steps = ((0, 1, 10), (0, -1, 10), (1, 0, 10), (-1, 0, 10),
                 (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))
        lcost = (1.0, bottom_cost)
        end = None
        while heap:
            c, k = heapq.heappop(heap)
            if best.get(k, 1e18) < c:
                continue
            if k in tgt:
                end = k
                break
            li, iy, ix = k
            for dy, dx, sc in steps:
                ny, nx = iy + dy, ix + dx
                if not (0 <= ny < NY and 0 <= nx < NX):
                    continue
                nk = (li, ny, nx)
                if not A[li][ny * NX + nx] and nk not in tgt:
                    continue
                nc = c + sc * lcost[li]
                if nc < best.get(nk, 1e18):
                    best[nk] = nc
                    prev[nk] = k
                    heapq.heappush(heap, (nc, nk))
            if V[iy * NX + ix]:
                nk = (1 - li, iy, ix)
                nc = c + 250
                if nc < best.get(nk, 1e18):
                    best[nk] = nc
                    prev[nk] = k
                    heapq.heappush(heap, (nc, nk))
        if end is None:
            return False
        path = [end]
        while path[-1] in prev:
            path.append(prev[path[-1]])
        path.reverse()
        grp = self.cellgrp[path[0]]
        netname = self.board.FindNet(code).GetNetname()
        # split into per-layer polylines, vias at layer changes
        run = [path[0]]
        for k in path[1:]:
            if k[0] != run[-1][0]:
                self._emit(netname, run, w, grp)
                self.add_via(netname, k[2] * RES, k[1] * RES, vdia, vdrill, grp)
                run = [k]
            else:
                run.append(k)
        self._emit(netname, run, w, grp)
        self.union(grp, self.cellgrp[end])
        return True

    def _emit(self, net, run, w, grp):
        if len(run) < 2:
            return
        pts = [(run[0][2] * RES, run[0][1] * RES)]
        for a, b, c in zip(run, run[1:], run[2:]):
            if (b[1] - a[1], b[2] - a[2]) != (c[1] - b[1], c[2] - b[2]):
                pts.append((b[2] * RES, b[1] * RES))
        pts.append((run[-1][2] * RES, run[-1][1] * RES))
        # finish on the pad centre when the run starts / ends inside a pad
        if run[0] in self.padcentre:
            pts.insert(0, self.padcentre[run[0]])
        if run[-1] in self.padcentre:
            pts.append(self.padcentre[run[-1]])
        self.add_track(net, run[0][0], pts, w, grp)


def manual(r):
    T, B = 0, 1
    # --- USB-C (same as rev B): VBUS escapes, CC lines, shield ------------------
    g = r.add_track("VBUS", T, [(7.29, 16.45), (8.9, 16.45)], 0.5)
    r.add_track("VBUS", T, [(8.9, 16.45), (8.9, 17.6), (10.5, 18.5)], 0.8, g)   # to the TVS diode
    r.add_via("VBUS", 8.9, 17.4, 0.9, 0.5, g)
    r.add_track("VBUS", T, [(7.29, 11.55), (8.9, 11.55)], 0.5, g)
    r.add_via("VBUS", 8.9, 11.55, 0.9, 0.5, g)
    r.add_track("VBUS", B, [(8.9, 11.55), (8.9, 17.4)], 0.8, g)
    # low-resistance input path on the bottom layer: J1 straight across to the shunt
    r.add_track("VBUS", B, [(8.9, 11.55), (23.4, 11.55)], 1.5, g)
    # two vias side by side, and the current enters RS1 pad 1 only from its outer end,
    # so the INA226's IN+ tap on the pad's inner end sees the shunt alone (Kelvin)
    r.add_via("VBUS", 22.3, 11.55, 1.0, 0.5, g)
    r.add_via("VBUS", 23.4, 11.55, 1.0, 0.5, g)
    r.add_track("VBUS", T, [(22.3, 11.55), (24.8, 11.55), (24.8, 12.04)], 1.2, g)
    r.add_track("CC_A", T, [(7.29, 12.75), (11.0, 12.75)], 0.2)
    g = r.add_track("CC_B", T, [(7.29, 15.75), (10.4, 15.75)], 0.2)
    r.add_via("CC_B", 10.4, 15.75, 0.6, 0.3, g)
    r.add_track("CC_B", B, [(10.4, 15.75), (11.7, 14.45), (11.7, 13.6)], 0.2, g)
    r.add_via("CC_B", 11.7, 13.6, 0.6, 0.3, g)
    r.add_track("CC_B", T, [(11.7, 13.6), (12.0, 13.0), (12.0, 12.24)], 0.2, g)
    r.add_track("GND", T, [(6.38, 18.32), (7.29, 17.25)], 0.4)
    # --- CH224A (same as rev B) ---------------------------------------------------
    r.add_track("DPDM", T, [(11.0, 6.96), (12.0, 6.96)], 0.3)
    g = r.add_track("GND", T, [(13.0, 9.0), (13.0, 10.2)], 0.6)
    r.add_via("GND", 13.0, 9.0, 0.6, 0.3, g)
    r.add_via("GND", 13.0, 10.2, 0.6, 0.3, g)
    for net, x in (("SDA", 13.0), ("SCL", 14.0)):
        g = r.add_track(net, T, [(x, 6.96), (x, 4.6)], 0.25)
        r.add_via(net, x, 4.6, 0.6, 0.3, g)
    g = r.add_track("GND", T, [(18.78, 6.4), (19.9, 6.4)], 0.4)
    r.add_via("GND", 19.9, 6.4, 0.8, 0.4, g)
    # --- INA226 (0.5 mm pitch: routed by hand) -----------------------------------
    g = r.add_track("GND", T, [(17.4, 14.5), (17.4, 15.0)], 0.25)          # A1, A0 to ground
    r.add_track("GND", T, [(17.4, 14.5), (16.5, 13.9)], 0.3, g)
    r.add_via("GND", 16.3, 13.7, 0.6, 0.3, g)
    r.add_track("VBUS", T, [(21.8, 14.5), (22.6, 14.5), (24.1, 13.0), (24.3, 12.6)], 0.25)   # IN+
    g = r.add_track("VIN", T, [(21.8, 15.0), (21.8, 15.5)], 0.25)             # IN- and VBUS pin
    # IN- taps RS1 pad 2 at its inner end; the load current leaves from the pad centre down
    r.add_track("VIN", T, [(21.8, 15.25), (23.6, 15.25), (24.3, 14.55)], 0.25, g)
    g = r.add_track("GND", T, [(21.8, 16.0), (23.0, 16.0)], 0.25)
    r.add_via("GND", 23.4, 16.0, 0.6, 0.3, g)
    r.add_track("GND", T, [(23.0, 16.0), (23.4, 16.0)], 0.3, g)
    g = r.add_track("+3V3", T, [(21.8, 16.5), (21.8, 17.7), (19.0, 17.7), (18.825, 18.6)], 0.3)
    r.add_track("+3V3", T, [(21.8, 17.7), (23.6, 17.7)], 0.3, g)            # via to the XIAO's 3V3
    r.add_via("+3V3", 23.6, 17.7, 0.8, 0.4, g)
    g = r.add_track("TACH1_MCU", T, [(19.2, 44.77), (19.2, 43.6)], 0.25)      # FAN1 tach escape
    r.add_via("TACH1_MCU", 19.2, 43.6, 0.7, 0.3, g)
    g = r.add_track("GND", T, [(45.88, 16.58), (44.3, 16.58)], 0.5)          # XIAO GND pin into the pour
    r.add_via("GND", 44.3, 16.58, 0.8, 0.4, g)
    g = r.add_track("SDA", T, [(17.4, 16.0), (15.9, 16.0)], 0.25)            # I2C escapes
    r.add_via("SDA", 15.9, 16.0, 0.6, 0.3, g)
    g = r.add_track("SCL", T, [(17.4, 16.5), (16.9, 17.0), (16.9, 17.5)], 0.25)
    r.add_via("SCL", 16.9, 17.5, 0.6, 0.3, g)
    g = r.add_track("GND", T, [(20.375, 18.6), (21.2, 19.3)], 0.4)
    r.add_via("GND", 21.4, 19.5, 0.8, 0.4, g)
    # UART header ground pin: the pour only reaches it from one side
    g = r.add_track("GND", T, [(69.5, 21.5), (67.6, 21.5)], 0.5)
    r.add_via("GND", 67.4, 21.5, 0.8, 0.4, g)
    # ground pads in a small top-pour island by the voltage divider
    for x in (58.225, 61.225):
        g = r.add_track("GND", T, [(x, 22.6), (x, 21.4)], 0.4)
        r.add_via("GND", x, 21.3, 0.8, 0.4, g)
    # --- converter cells ------------------------------------------------------------
    for name in D.CELLS:
        cell(r, name)
    # --- input bus (after the shunt) to the three 12 V cells ---------------------
    xs = [D.CELLS[c][1] + 2.462 for c in ("A", "B", "C")]
    g = r.add_track("VIN", T, [(24.8, 14.963), (24.8, 25.6)], 1.0)
    r.add_track("VIN", T, [(min(xs), 25.6), (max(xs), 25.6)], 1.0, g)
    for c, x in zip(("A", "B", "C"), xs):
        r.add_track("VIN", T, [(x, 25.6), (x, D.CELLS[c][2] - 5.8)], 1.0, g)


def cell(r, name):
    """Power tracks of one LMR51450 cell, from its centre (see design.CELLS)."""
    T, B = 0, 1
    n, cx, cy, out, en = D.CELLS[name][:5]
    s = name
    sw, boot, fb = "SW_" + s, "BOOT_" + s, "FB_" + s
    lx = cx + D.CELL_OFFSETS["L"][0]
    ly = cy + D.CELL_OFFSETS["L"][1]
    # switch node: pins 1-3 -> inductor pad 1 (right side of the inductor)
    g = r.add_track(sw, T, [(cx - 1.438, cy - 1.25), (cx - 1.438, cy - 0.25)], 0.25)
    r.add_track(sw, T, [(cx - 1.5, cy - 0.75), (lx + 2.921, cy - 0.75)], 1.0, g)
    # bootstrap capacitor: SW side up into the inductor pad, BOOT side round to pin 4
    r.add_track(sw, T, [(cx - 3.475, cy + 3.3), (cx - 3.6, ly + 1.55)], 0.4, g)
    r.add_track(boot, T, [(cx - 1.438, cy + 0.25), (cx - 2.25, cy + 0.25), (cx - 2.25, cy + 2.9),
                          (cx - 1.925, cy + 3.3)], 0.25)
    # input: pins 10-12 to both input capacitors; their ground pads straight into the pad
    bottom = 0.25 if en == "VIN" else -0.25          # the 5 V cell ties EN (pin 9) to VIN
    g = r.add_track("VIN", T, [(cx + 1.438, cy - 1.25), (cx + 1.438, cy + bottom)], 0.3)
    r.add_track("VIN", T, [(cx + 1.438, cy - 1.25), (cx + 2.462, cy - 2.1), (cx + 2.462, cy - 5.8)], 0.8, g)
    g = r.add_track("GND", T, [(cx - 0.462, cy - 5.8), (cx - 0.462, cy - 3.2), (cx - 0.3, cy - 0.9)], 0.6)
    r.add_via("GND", cx - 0.462, cy - 4.5, 0.8, 0.4, g)
    for dy in (-0.9, 0.0, 0.9):                        # three thermal vias in the exposed pad
        r.add_via("GND", cx, cy + dy, 0.6, 0.3, g)
    r.add_track("GND", T, [(cx + 1.438, cy + 0.75), (cx + 0.5, cy + 0.75)], 0.25, g)   # AGND -> pad
    if en != "VIN":
        r.add_track(en, T, [(cx + 1.438, cy + 0.25), (cx + 2.6, cy + 0.25)], 0.25)
    # feedback: pin 7 down to the divider row
    g = r.add_track(fb, T, [(cx + 1.438, cy + 1.25), (cx + 1.8, cy + 1.65), (cx + 1.8, cy + 2.4)], 0.25)
    r.add_track(fb, T, [(cx + 0.3, cy + 2.4), (cx + 3.3, cy + 2.4)], 0.25, g)
    for dx in (0.3, 1.8, 3.3):
        r.add_track(fb, T, [(cx + dx, cy + 2.3), (cx + dx, cy + 3.1)], 0.25, g)
    # output-voltage sense for the divider (RT and RF top ends) -> first output capacitor
    two = "R%d4" % n in D.PARTS
    g = r.add_track(out, T, [(cx + 3.3, cy + 7.675), (cx + 3.3, cy + 9.3), (cx + 0.3, cy + 9.3),
                             (cx + 0.3, cy + 4.675)], 0.3)
    r.add_track(out, T, [(cx + 0.3, cy + 4.9), (cx - 5.0, cy + 4.9), (cx - 5.6, cy + 4.2)], 0.3, g)
    gy = cy + 8.5 if two else cy + 5.6          # bottom divider resistor's ground end -> via
    gp = cy + 7.675 if two else cy + 4.675
    gg = r.add_track("GND", T, [(cx + 1.8, gp), (cx + 1.8, gy)], 0.3)
    r.add_via("GND", cx + 1.8, gy, 0.8, 0.4, gg)
    # output: inductor pad 2 -> output capacitors; their ground pads to vias
    ncout = D.CELLS[name][6]
    g = r.add_track(out, T, [(lx - 2.921, ly + 1.5), (cx - 10.4, cy + 3.725)], 1.0)
    capx = [cx + D.COUT_X[i] for i in range(ncout) if D.COUT_Y[i] == D.COUT_Y[0]]
    r.add_track(out, T, [(min(capx), cy + 3.725), (max(capx), cy + 3.725)], 1.0, g)
    for x in capx:
        gg = r.add_track("GND", T, [(x, cy + 6.675), (x, cy + 7.9)], 0.6)
        r.add_via("GND", x, cy + 7.9, 0.8, 0.4, gg)
    if name in ("A", "B", "C"):
        # on to the fan header's +12 V pin (pin 2), down the left side of the cell
        x2 = cx - 8.0 + 2.54
        r.add_track(out, T, [(lx - 2.921 - 0.8, ly + 1.4), (cx - 12.6, ly + 2.8), (cx - 12.6, 44.0),
                             (cx - 8.0, 47.0), (x2, 49.5), (x2, 51.0)], 1.0, g)


def _inside(px, py, poly):
    """Even-odd point-in-polygon test for arrays of points."""
    inside = np.zeros(px.shape, dtype=bool)
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        cond = (y0 > py) != (y1 > py)
        xint = x0 + (py - y0) * (x1 - x0) / ((y1 - y0) if y1 != y0 else 1e-12)
        inside ^= cond & (px < xint)
    return inside


def stitch_islands(board, r, dia=0.8, drill=0.4):
    """Give every top-layer GND pour island that has no via or through-hole
    ground pad of its own a via down to the bottom-layer pour."""
    gnd = board.FindNet("GND")
    code = gnd.GetNetCode()
    need = 0.2 + dia / 2 + MARGIN + 0.05
    okmask = np.ones((NY, NX), dtype=bool)
    for li in (0, 1):
        foreign = (r.own[li] != 0) & (r.own[li] != code)
        okmask &= ndimage.distance_transform_edt(~foreign) * RES >= need
    okmask &= ndimage.distance_transform_edt(~r.holes) * RES >= drill / 2 + 0.5
    anchors = [(ToMM(v.GetPosition().x), ToMM(v.GetPosition().y)) for v in board.GetTracks()
               if v.GetClass() == "PCB_VIA" and v.GetNetname() == "GND"]
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetname() == "GND" and pad.GetDrillSize().x > 0:
                anchors.append((ToMM(pad.GetPosition().x), ToMM(pad.GetPosition().y)))
    added = 0
    for z in board.Zones():
        if z.GetIsRuleArea() or z.GetNetname() != "GND" or z.GetLayer() != pcbnew.F_Cu:
            continue
        polys = z.GetFilledPolysList(pcbnew.F_Cu)
        for i in range(polys.OutlineCount()):
            ch = polys.Outline(i)
            pts = [(ToMM(ch.CPoint(k).x), ToMM(ch.CPoint(k).y)) for k in range(ch.PointCount())]
            holes = []
            for h in range(polys.HoleCount(i)):
                hc = polys.Hole(i, h)
                holes.append([(ToMM(hc.CPoint(k).x), ToMM(hc.CPoint(k).y)) for k in range(hc.PointCount())])
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            ax = np.array([a[0] for a in anchors])
            ay = np.array([a[1] for a in anchors])
            if len(anchors) and _inside(ax, ay, pts).any():
                continue
            i0, i1 = max(0, ci(min(xs))), min(NX - 1, ci(max(xs)))
            j0, j1 = max(0, ci(min(ys))), min(NY - 1, ci(max(ys)))
            gx, gy = np.meshgrid(np.arange(i0, i1 + 1) * RES, np.arange(j0, j1 + 1) * RES)
            mask = _inside(gx, gy, pts)
            for hp in holes:
                mask &= ~_inside(gx, gy, hp)
            if not mask.any():
                continue
            d = ndimage.distance_transform_edt(mask) * RES
            d[~okmask[j0:j1 + 1, i0:i1 + 1]] = 0
            k = np.unravel_index(np.argmax(d), d.shape)
            if d[k] < dia / 2 + 0.1:
                print("  island at (%.1f, %.1f) too small for a via" % (gx[k], gy[k]))
                continue
            v = pcbnew.PCB_VIA(board)
            v.SetPosition(VECTOR2I(FromMM(float(gx[k])), FromMM(float(gy[k]))))
            v.SetWidth(pcbnew.F_Cu, FromMM(dia))
            v.SetDrill(FromMM(drill))
            v.SetNet(gnd)
            board.Add(v)
            r.add_via  # (bookkeeping below keeps later vias apart)
            for li in (0, 1):
                r.stamp(li, float(gx[k]), float(gy[k]), dia / 2, code)
            okmask &= np.hypot(*np.meshgrid(np.arange(NX) * RES - float(gx[k]),
                                            np.arange(NY) * RES - float(gy[k]))) >= dia + 0.3
            anchors.append((float(gx[k]), float(gy[k])))
            added += 1
    print("  stitching vias added:", added)
    return added


def plan(board):
    nets = sorted({n for p in D.PARTS.values() for n in p[3].values()})
    # signal nets go shortest first (half-perimeter of their pads), so short
    # local connections are not boxed in by long ones
    pos = {}
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            # the CH224A's I2C pins have manual escape vias; leave them out of the
            # ordering so SDA/SCL keep their place among the short local nets
            if pad.GetNetname() and not (fp.GetReference() == "U1" and pad.GetNetname() in ("SDA", "SCL")):
                pos.setdefault(pad.GetNetname(), []).append(
                    (ToMM(pad.GetPosition().x), ToMM(pad.GetPosition().y)))

    def hpwl(n):
        xs = [p[0] for p in pos.get(n, [(0, 0)])]
        ys = [p[1] for p in pos.get(n, [(0, 0)])]
        return max(xs) - min(xs) + max(ys) - min(ys)

    first = [("VBUS", 0.8, {"bottom_cost": 3.0}), ("VIN", 0.6, {"bottom_cost": 3.0}),
             ("CC_A", 0.2, {}), ("CC_B", 0.2, {}), ("VHV", 0.4, {}),
             ("PWM_MCU", 0.25, {"bottom_cost": 1.2}),
             ("+5V", 0.5, {"via": (0.8, 0.4)}), ("XIAO_5V", 0.5, {"via": (0.8, 0.4)}),
             ("+3V3", 0.4, {"via": (0.8, 0.4)}), ("BUCK_EN", 0.3, {"bottom_cost": 1.8}),
             ("FAN_PWM", 0.4, {"bottom_cost": 1.8}), ("VSENSE", 0.25, {"bottom_cost": 1.8}),
             ("PD_PG", 0.25, {"bottom_cost": 1.8})]
    out = [x for x in first if x[0] in nets]
    done = {x[0] for x in out} | {"GND"}
    # signals pay extra for the bottom layer so the ground plane stays as whole as possible
    out += [(n, 0.25, {"bottom_cost": 1.8}) for n in sorted(nets, key=hpwl) if n not in done]
    out.append(("GND", 0.4, {"via": (0.8, 0.4), "bottom_cost": 1.0}))
    return out


ESCAPES = [("SDA", 13.0, 6.96, 4.6), ("SCL", 14.0, 6.96, 4.6), ("TACH1_MCU", 19.2, 44.77, 43.6)]


def prune_unused_escapes(board):
    """Remove an escape via that nothing on the bottom layer reaches, and cut its
    vertical stub back to the lowest point where a routed track joins it."""
    eps = 0.02
    for net, x, y0, y1 in ESCAPES:
        tracks = [t for t in board.GetTracks() if t.GetNetname() == net]
        via = [t for t in tracks if t.GetClass() == "PCB_VIA"
               and abs(ToMM(t.GetPosition().x) - x) < eps and abs(ToMM(t.GetPosition().y) - y1) < eps]
        segs = [t for t in tracks if t.GetClass() != "PCB_VIA"]
        ends = lambda t: [(ToMM(t.GetStart().x), ToMM(t.GetStart().y)), (ToMM(t.GetEnd().x), ToMM(t.GetEnd().y))]
        if not via or any(t.GetLayer() == pcbnew.B_Cu and any(abs(px - x) < eps and abs(py - y1) < eps
                                                               for px, py in ends(t)) for t in segs):
            continue
        board.Remove(via[0])
        stub = [t for t in segs if t.GetLayer() == pcbnew.F_Cu
                and sorted(round(py, 2) for px, py in ends(t)) == sorted([round(y0, 2), round(y1, 2)])
                and all(abs(px - x) < eps for px, py in ends(t))]
        joins = [py for t in segs if t not in stub for px, py in ends(t)
                 if abs(px - x) < eps and y1 - eps <= py <= y0 + eps]
        if stub and (not joins or min(joins) >= y0 - eps):
            board.Remove(stub[0])          # joined at the pad itself: no stub needed
        elif stub and joins:
            top = min(joins)
            stub[0].SetStart(VECTOR2I(FromMM(x), FromMM(y0)))
            stub[0].SetEnd(VECTOR2I(FromMM(x), FromMM(top)))


def merge_gnd(r, board):
    """Everything already on a ground via or a through-hole ground pad reaches the
    bottom-layer pour, so treat those groups as one: the router then only has to
    connect ground copper that has no way down yet."""
    code = board.GetNetcodeFromNetname("GND")
    down = set()
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA" and t.GetNetCode() == code:
            k = (0, ci(ToMM(t.GetPosition().y)), ci(ToMM(t.GetPosition().x)))
            if k in r.cellgrp:
                down.add(r.find(r.cellgrp[k]))
    for (ref, num, x, y), g in r.padgrp.items():
        fp = board.FindFootprintByReference(ref)
        pad = next(p for p in fp.Pads() if p.GetNumber() == num)
        if pad.GetNetCode() == code and pad.GetDrillSize().x > 0:
            down.add(r.find(g))
    down = list(down)
    for g in down[1:]:
        r.union(down[0], g)


def main():
    board = pcbnew.LoadBoard(paths.PCB)
    for t in list(board.GetTracks()):
        board.Remove(t)
    r = Router(board)
    manual(r)
    for net, w, kw in plan(board):
        print("routing", net)
        if net == "GND":
            merge_gnd(r, board)
        r.route_net(net, w, **kw)
    prune_unused_escapes(board)
    G.finish_silk(board)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    for _ in range(3):
        if not stitch_islands(board, r):
            break
        filler.Fill(board.Zones())
    pcbnew.SaveBoard(paths.PCB, board)
    print("tracks:", len(board.GetTracks()), "failed:", r.failed)


if __name__ == "__main__":
    main()
