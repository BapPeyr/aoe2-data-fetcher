#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Donnees locales haute resolution pour petites regions (etendue < ~0.9 deg).
NE 10m (cotes generalisees) et ETOPO du repo (maille ~18 km) sont inutilisables
a cette echelle : presqu'iles, rades et reliefs locaux disparaissent.

Usage : python3 fetch_local.py config.json [--force]
"""
import json, math, os, struct, sys, time, urllib.request, zlib
from collections import deque

cfgpath = sys.argv[1] if len(sys.argv) > 1 else 'config.json'
FORCE = '--force' in sys.argv
CFG = json.load(open(cfgpath))
MODERN = bool(CFG.get('modern_roads', False))
WORK = os.path.dirname(os.path.abspath(cfgpath))
LAT0C = float(CFG['center_lat']); LON0C = float(CFG['center_lon'])
DLAT = float(CFG.get('dlat', 0.10)); DLON = float(CFG.get('dlon', 0.165))
MARGIN = 0.04

def check_geo(land_at):
    checks = CFG.get('geo_checks', [])
    if not checks:
        return 0
    print("\n--- CONTROLES (geo_checks) ---")
    nbad = 0
    for entry in checks:
        name, la, lo, expected = entry[0], float(entry[1]), float(entry[2]), entry[3]
        got = 'terre' if land_at(la, lo) else 'eau'
        status = 'OK' if got == expected else '** ECHEC **'
        if got != expected:
            nbad += 1
        print("%-28s lat=%.4f lon=%.4f -> %s (attendu %s) %s"
              % (name, la, lo, got, expected, status))
    if nbad:
        print("geo_checks : %d/%d en echec -> sortie 1" % (nbad, len(checks)))
    else:
        print("donnees locales : OK (%d geo_checks)" % len(checks))
    return nbad

EXT = 1.0 if float(CFG.get('rotation', -45)) == 0.0 else 0.7071
BLAT0 = LAT0C - EXT*DLAT - MARGIN
BLAT1 = LAT0C + EXT*DLAT + MARGIN
BLON0 = LON0C - EXT*DLON - MARGIN
BLON1 = LON0C + EXT*DLON + MARGIN

UA = {'User-Agent': 'aoe2-hd-mapgen/1.0 (usage personnel)'}

def decode_png(b):
    assert b[:8] == b'\x89PNG\r\n\x1a\n', "pas un PNG"
    pos = 8; idat = b''; w = h = 0; ct = bd = None; plte = None
    while pos < len(b):
        ln = struct.unpack('>I', b[pos:pos + 4])[0]
        typ = b[pos + 4:pos + 8]; pos += 8
        d = b[pos:pos + ln]; pos += ln + 4
        if typ == b'IHDR':
            w, h, bd, ct, comp, filt, inter = struct.unpack('>IIBBBBB', d)
            assert inter == 0, "PNG entrelace"
        elif typ == b'IDAT':
            idat += d
        elif typ == b'PLTE':
            plte = [d[i:i + 3] for i in range(0, len(d), 3)]
        elif typ == b'IEND':
            break
    assert ct in (0, 2, 3, 4, 6), "colortype %d" % ct
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    if bd >= 8:
        stride = w * ch * (bd // 8); bpp = ch * (bd // 8)
    else:
        stride = (w * bd + 7) // 8; bpp = 1
    raw = zlib.decompress(idat)
    rows = []
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        ft = raw[p]; p += 1
        line = bytearray(raw[p:p + stride]); p += stride
        if ft in (1, 2, 3, 4):
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                bb = prev[x]
                cc = prev[x - bpp] if x >= bpp else 0
                if ft == 1:
                    v = a
                elif ft == 2:
                    v = bb
                elif ft == 3:
                    v = (a + bb) // 2
                else:
                    pp = a + bb - cc
                    pa = abs(pp - a); pb = abs(pp - bb); pc = abs(pp - cc)
                    v = a if (pa <= pb and pa <= pc) else (bb if pb <= pc else cc)
                line[x] = (line[x] + v) & 255
        rows.append(line)
        prev = line

    def get(r, c):
        line = rows[r]
        if bd == 8:
            o = c * ch
            if ct == 3:
                return tuple(plte[line[o]]) if line[o] < len(plte) else (0, 0, 0)
            if ct == 0:
                return (line[o],) * 3
            return (line[o], line[o + 1], line[o + 2])
        if bd == 16:
            o = c * ch * 2
            return (line[o], line[o + 2], line[o + 4])
        byte = line[(c * bd) // 8]
        shift = 8 - bd - ((c * bd) % 8)
        idx = (byte >> shift) & ((1 << bd) - 1)
        if ct == 3:
            return tuple(plte[idx]) if idx < len(plte) else (0, 0, 0)
        stepv = 255 // ((1 << bd) - 1)
        v = idx * stepv
        return (v, v, v)
    return w, h, get

def fetch(url, tries=3, timeout=60):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(2)

def y_of_lat(lat):
    return (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2
def lat_of_yn(yn):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yn))))

Z = 14 if DLON <= 0.45 else (13 if DLON <= 0.9 else 12)
SAMPLE = 4 if Z == 14 else (2 if Z == 13 else 1)
NP = 2 ** Z
xt0 = int((BLON0 + 180) / 360 * NP) - 1
xt1 = int((BLON1 + 180) / 360 * NP) + 1
yt0 = int(y_of_lat(BLAT1) * NP) - 1
yt1 = int(y_of_lat(BLAT0) * NP) + 1
NC = (xt1 - xt0 + 1) * 256 // SAMPLE
NR = (yt1 - yt0 + 1) * 256 // SAMPLE
print("tuiles OSM z%d: x %d-%d, y %d-%d (%d tuiles), grille %dx%d"
      % (Z, xt0, xt1, yt0, yt1, (xt1 - xt0 + 1) * (yt1 - yt0 + 1), NC, NR))

def _near(R, G, B, rgb, tol):
    return abs(R - rgb[0]) <= tol and abs(G - rgb[1]) <= tol and abs(B - rgb[2]) <= tol

def road_rgb(R, G, B):
    if not MODERN and _near(R, G, B, (232, 146, 162), 10):  return 0
    if MODERN and _near(R, G, B, (232, 146, 162), 10):     return 1
    if _near(R, G, B, (249, 178, 156), 10):  return 1
    if _near(R, G, B, (252, 214, 164), 10):  return 1
    if _near(R, G, B, (247, 250, 191), 8):   return 2
    return 0

is_water = bytearray(NR * NC)
roads = bytearray(NR * NC)
ntiles = 0
fails = []
for ty in range(yt0, yt1 + 1):
    for tx in range(xt0, xt1 + 1):
        png = fetch("https://tile.openstreetmap.org/%d/%d/%d.png" % (Z, tx, ty))
        try:
            w, h, get = decode_png(png)
        except Exception as e:
            fails.append((tx, ty, repr(e)[:60]))
            continue
        ntiles += 1
        gr = (ty - yt0) * 256 // SAMPLE
        gc = (tx - xt0) * 256 // SAMPLE
        for rr in range(0, 256, SAMPLE):
            gy = gr + rr // SAMPLE
            if gy >= NR:
                break
            base_row = gy * NC
            for cc in range(0, 256, SAMPLE):
                gx = gc + cc // SAMPLE
                if gx >= NC:
                    break
                R, G, B = get(rr, cc)
                if B >= 178 and B - R >= 28 and G >= 180:
                    is_water[base_row + gx] = 1
                rc = 0
                r2 = min(rr + 2, h - 1); c2 = min(cc + 2, w - 1)
                for rr2, cc2 in ((rr, cc), (rr, c2), (r2, cc), (r2, c2)):
                    R2, G2, B2 = get(rr2, cc2)
                    rc |= road_rgb(R2, G2, B2)
                if rc:
                    roads[base_row + gx] = rc
    if ty % 4 == 0:
        time.sleep(0.5)
print("tuiles OSM telechargees:", ntiles, "| echecs:", fails)
assert not fails, "tuiles OSM non decodees"
assert sum(is_water) > 0, "aucune eau detectee"

water = bytearray(NR * NC)
dq = deque()
for gx in range(NC):
    k = (NR - 1) * NC + gx
    if is_water[k]:
        water[k] = 1
        dq.append(k)
while dq:
    k = dq.popleft()
    r, c = divmod(k, NC)
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        rr, cc = r + dr, c + dc
        if 0 <= rr < NR and 0 <= cc < NC:
            kk = rr * NC + cc
            if is_water[kk] and not water[kk]:
                water[kk] = 1
                dq.append(kk)

land = bytearray(1 if not water[k] else 0 for k in range(NR * NC))
seen = bytearray(NR * NC)
for k0 in range(NR * NC):
    if not land[k0] or seen[k0]:
        continue
    comp = [k0]; seen[k0] = 1; q = deque([k0])
    while q:
        k = q.popleft()
        r, c = divmod(k, NC)
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rr, cc = r + dr, c + dc
            if 0 <= rr < NR and 0 <= cc < NC:
                kk = rr * NC + cc
                if land[kk] and not seen[kk]:
                    seen[kk] = 1; comp.append(kk); q.append(kk)
    if len(comp) < 50:
        for k in comp:
            land[k] = 0
print("terre: %d/%d cellules (%.1f%%)" % (sum(land), NR*NC, 100.0*sum(land)/(NR*NC)))

n_main = sum(1 for v in roads if v == 1)
n_sec = sum(1 for v in roads if v == 2)
print("routes OSM (v25): %d cellules axiales + %d secondaires%s"
      % (n_main, n_sec, "" if MODERN else " (epoque medievale : autoroutes ecartees)"))
open(os.path.join(WORK, 'local_roads.b'), 'wb').write(bytes(roads))
open(os.path.join(WORK, 'local_land.b'), 'wb').write(bytes(land))
json.dump({"z": Z, "xt0": xt0, "yt0": yt0, "sample": SAMPLE, "nc": NC, "nr": NR,
           "lat0": BLAT0, "lat1": BLAT1, "lon0": BLON0, "lon1": BLON1,
           "modern_roads": MODERN},
          open(os.path.join(WORK, 'local_land.json'), 'w'))

def land_at(lat, lon):
    gx = int(((lon + 180) / 360 * NP * 256 - xt0 * 256) / SAMPLE)
    gy = int((y_of_lat(lat) * NP * 256 - yt0 * 256) / SAMPLE)
    if 0 <= gx < NC and 0 <= gy < NR:
        return land[gy * NC + gx]
    return 0

EZ = 13 if DLON <= 0.9 else 12
ENP = 2 ** EZ
etx0 = int((BLON0 + 180) / 360 * ENP)
etx1 = int((BLON1 + 180) / 360 * ENP)
ety0 = int(y_of_lat(BLAT1) * ENP)
ety1 = int(y_of_lat(BLAT0) * ENP)
print("tuiles terrarium z%d: x %d-%d, y %d-%d" % (EZ, etx0, etx1, ety0, ety1))

ESTEP = 0.000555
ENLAT = int((BLAT1 - BLAT0) / ESTEP) + 1
ENLON = int((BLON1 - BLON0) / ESTEP) + 1
acc = [0.0] * (ENLAT * ENLON)
cnt = [0] * (ENLAT * ENLON)
for ty in range(ety0, ety1 + 1):
    for tx in range(etx0, etx1 + 1):
        png = fetch("https://s3.amazonaws.com/elevation-tiles-prod/terrarium/%d/%d/%d.png" % (EZ, tx, ty))
        w, h, get = decode_png(png)
        for r in range(0, h, 3):
            yn = (ty * 256 + r + 0.5) / (256 * ENP)
            la = lat_of_yn(yn)
            ri = int((la - BLAT0) / ESTEP)
            if not (0 <= ri < ENLAT):
                continue
            base = ri * ENLON
            for c in range(0, w, 3):
                lo = (tx * 256 + c + 0.5) / (256 * ENP) * 360 - 180
                ci = int((lo - BLON0) / ESTEP)
                if not (0 <= ci < ENLON):
                    continue
                R, G, B = get(r, c)
                e = R * 256 + G + B / 256.0 - 32768.0
                k = base + ci
                acc[k] += e
                cnt[k] += 1

vals = [0.0] * (ENLAT * ENLON)
for k in range(ENLAT * ENLON):
    vals[k] = acc[k] / cnt[k] if cnt[k] else 0.0
for it in range(2):
    for r in range(ENLAT):
        for c in range(ENLON):
            k = r * ENLON + c
            if cnt[k]:
                continue
            for dr, dc in ((0, -1), (-1, 0), (0, 1), (1, 0)):
                rr, cc = r + dr, c + dc
                if 0 <= rr < ENLAT and 0 <= cc < ENLON and cnt[rr * ENLON + cc]:
                    vals[k] = vals[rr * ENLON + cc]
                    break

from array import array
array('f', vals).tofile(open(os.path.join(WORK, 'local_elev.f32'), 'wb'))
json.dump({"lat0": BLAT0, "lon0": BLON0, "step": ESTEP, "nlat": ENLAT, "nlon": ENLON,
           "lat1": BLAT1, "lon1": BLON1},
          open(os.path.join(WORK, 'local_elev.json'), 'w'))

sys.exit(1 if check_geo(land_at) else 0)
