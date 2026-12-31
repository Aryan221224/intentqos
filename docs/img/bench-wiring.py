"""IntentQoS test bench wiring diagram: every device, port and cable.  bench_wiring.py OUTDIR"""
import html
import os
import sys

from playwright.sync_api import sync_playwright

OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
W, H = 1800, 1228

INK, MUTED, RULE = "#1E293B", "#5B6472", "#D5DCE6"
ZONE, ZONE_LINE = "#F6F8FB", "#DCE3EC"
FIBRE, WANC, LANC, G4, USB, PWR, WIFI = "#D4A017", "#1D6FD8", "#0F8A8A", "#E8590C", "#7C3AED", "#DC2626", "#0F8A8A"
NAVY, NAVY2, GOLD, PURPLE = "#0B2545", "#12355E", "#F5B700", "#6D28D9"
ORANGE_BG, ORANGE_LINE = "#FFF6EF", "#F3C7A4"
FONT = "Inter, 'Fira Sans', 'DejaVu Sans', sans-serif"

svg = []


def t(x, y, s, size=12, weight=400, fill=INK, anchor="start", italic=False, spacing=None):
    st = ' font-style="italic"' if italic else ""
    ls = f' letter-spacing="{spacing}"' if spacing else ""
    svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
               f'text-anchor="{anchor}"{st}{ls}>{html.escape(s)}</text>')


def r(x, y, w, h, fill="#FFFFFF", stroke=RULE, rx=10, sw=1.2, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" '
               f'stroke-width="{sw}"{d}/>')


def path(d, color, w=3.2, dash=None, cap="round"):
    ds = f' stroke-dasharray="{dash}"' if dash else ""
    svg.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="{cap}" '
               f'stroke-linejoin="round"{ds}/>')


def badge(x, y, letter, color, dark=False):
    svg.append(f'<circle cx="{x}" cy="{y}" r="11.5" fill="{color}" stroke="#FFFFFF" stroke-width="2.2"/>')
    t(x, y + 4.4, letter, 12.5, 800, "#1E293B" if dark else "#FFFFFF", "middle")


def tag(x, y, text="optional"):
    w = 8 + 6.3 * len(text)
    r(x, y - 12, w, 17, "#FDE68A", "#F59E0B", 8.5, 1)
    t(x + w / 2, y + 0.5, text, 10.5, 700, "#7C4A03", "middle")


def icon(kind, cx, cy, color, rad=19):
    svg.append(f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="{color}"/>')
    s = 'fill="none" stroke="#FFFFFF" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"'
    g = {
        "laptop": f'<rect x="{cx-9}" y="{cy-8}" width="18" height="12" rx="1.5" {s}/><path d="M{cx-12} {cy+7}H{cx+12}" {s}/>',
        "phone": f'<rect x="{cx-5.5}" y="{cy-10}" width="11" height="20" rx="2.5" {s}/><path d="M{cx-1.5} {cy+6.5}H{cx+1.5}" {s}/>',
        "router": f'<rect x="{cx-11}" y="{cy-1}" width="22" height="9" rx="2" {s}/><path d="M{cx-6} {cy-1}V{cy-9}M{cx+6} {cy-1}V{cy-9}M{cx-6} {cy+3.5}H{cx-4}M{cx-1} {cy+3.5}H{cx+1}" {s}/>',
        "tv": f'<rect x="{cx-11}" y="{cy-8}" width="22" height="14" rx="1.5" {s}/><path d="M{cx-5} {cy+10}H{cx+5}" {s}/>',
        "game": f'<rect x="{cx-12}" y="{cy-6}" width="24" height="13" rx="6" {s}/><path d="M{cx-7} {cy}H{cx-3}M{cx-5} {cy-2}V{cy+2}M{cx+4} {cy-1}H{cx+4.2}M{cx+7} {cy+2}H{cx+7.2}" {s}/>',
        "switch": f'<rect x="{cx-12}" y="{cy-6}" width="24" height="12" rx="2" {s}/><path d="M{cx-8} {cy+1}H{cx-6}M{cx-3} {cy+1}H{cx-1}M{cx+2} {cy+1}H{cx+4}M{cx+7} {cy+1}H{cx+9}" {s}/>',
        "plug": f'<path d="M{cx-5} {cy-10}V{cy-4}M{cx+5} {cy-10}V{cy-4}M{cx-9} {cy-4}H{cx+9}V{cy+1}A9 9 0 0 1 {cx-9} {cy+1}Z M{cx} {cy+8}V{cy+12}" {s}/>',
        "wifi": f'<path d="M{cx-11} {cy-3}A16 16 0 0 1 {cx+11} {cy-3}M{cx-7} {cy+1}A10 10 0 0 1 {cx+7} {cy+1}M{cx-3} {cy+5}A4.5 4.5 0 0 1 {cx+3} {cy+5}" {s}/><circle cx="{cx}" cy="{cy+8.5}" r="1.2" fill="#FFFFFF"/>',
        "tower": f'<path d="M{cx} {cy-4}L{cx-6} {cy+10}M{cx} {cy-4}L{cx+6} {cy+10}M{cx-3.5} {cy+5}H{cx+3.5}M{cx-7} {cy-10}A9 9 0 0 0 {cx-7} {cy+1}M{cx+7} {cy-10}A9 9 0 0 1 {cx+7} {cy+1}" {s}/><circle cx="{cx}" cy="{cy-5}" r="1.6" fill="#FFFFFF"/>',
        "fibre": f'<circle cx="{cx}" cy="{cy}" r="7" {s}/><circle cx="{cx}" cy="{cy}" r="2" fill="#FFFFFF"/>',
    }[kind]
    svg.append(g)


def port(x, y, w, h, name, sub, dark=False):
    fill, stroke = ("#E8EEF7", "#9FB3CF") if dark else ("#F1F5F9", "#B8C4D3")
    r(x, y, w, h, fill, stroke, 7, 1.2)
    if not sub:
        t(x + w / 2, y + h / 2 + 4, name, 12, 700, INK, "middle")
        return
    t(x + w / 2, y + h / 2 - 2, name, 12, 700, INK, "middle")
    t(x + w / 2, y + h / 2 + 13, sub, 10.5, 400, MUTED, "middle")


# ------------------------------------------------------------------ header and legend
t(40, 50, "IntentQoS test bench: every device, port and cable", 32, 800)
t(40, 80, "Banana Pi OpenWrt One on a home fibre line, an Android phone on its USB port as the 4G backup, and one "
          "double-click on Laptop A (IntentQoS Start) to bring it all up. Letters on the cables match the cable list.", 15, 400, MUTED)
lx, ly = 40, 112
legend = [("line", FIBRE, None, "Fibre"), ("line", WANC, None, "Ethernet, internet side"),
          ("line", LANC, None, "Ethernet, home side"), ("line", G4, "2 6", "4G radio"),
          ("line", USB, None, "USB (phone's 4G into the router)"), ("line", PWR, None, "Power"), ("line", WIFI, "2 6", "Wi-Fi"),
          ("badge", None, None, "cable letter, see the list"), ("tag", None, None, "for realism; tests run without it")]
for kind, col, dash, label in legend:
    if kind == "line":
        path(f"M{lx} {ly}H{lx+30}", col, 4, dash)
        t(lx + 38, ly + 4, label, 12.5, 500, INK)
        lx += 38 + 6.6 * len(label) + 30
    elif kind == "badge":
        badge(lx + 11, ly, "A", WANC)
        t(lx + 28, ly + 4, label, 12.5, 500, INK)
        lx += 28 + 6.6 * len(label) + 30
    else:
        tag(lx, ly + 4)
        t(lx + 72, ly + 4, label, 12.5, 500, INK)

# ------------------------------------------------------------------ zones
for x, w, title in ((30, 540, "INTERNET SIDE"), (590, 520, "THE ROUTER"),
                    (1130, 640, "HOME SIDE: THE HOUSEHOLD INTENTQOS MANAGES")):
    r(x, 135, w, 670, ZONE, ZONE_LINE, 16, 1.2)
    t(x + 20, 162, title, 13, 800, MUTED, spacing="0.8")

# ------------------------------------------------------------------ cables (drawn first, under the cards)
# F: fibre into the ISP router's PON port
path("M56 207H44V386H72", FIBRE, 4)
# A: ISP router LAN 1 -> OpenWrt One 2.5G WAN
path("M279 414V452H578V542H645", WANC, 4)
# U: Phone B -> the router's USB-A port
path("M546 640H803V576", USB, 4)
# P: power adapter -> USB-C power
path("M911 626V576", PWR, 4)
# B: 1G LAN -> switch port 1
path("M1065 550H1118V714H1162", LANC, 4)
# Wi-Fi from the router
path("M1075 300H1150", WIFI, 4, "2 7")
# C, D, E: switch -> wired devices
for yy in (498, 627, 733):
    path(f"M1392 {yy}H1450", LANC, 4)
# 4G radio to the phone
path("M300 520V590", G4, 2.4, "2 6")

# ------------------------------------------------------------------ internet side
r(56, 180, 240, 54, "#FFFFFF", RULE, 10)
icon("fibre", 82, 207, FIBRE, 16)
t(106, 203, "Fibre from the street", 14, 700)
t(106, 222, "the ISP's line, already in the wall", 11.5, 400, MUTED)

r(56, 262, 490, 170, "#FFFFFF", RULE, 12)
icon("router", 92, 297, WANC, 20)
t(124, 293, "ISP fibre router / ONT", 18, 800)
t(124, 314, "e.g. Airtel Xstream Fiber · 192.168.1.1 · your 100 Mbit/s plan", 12, 400, MUTED)
t(124, 334, "Its own Wi-Fi: keep every test device off it", 12, 600, "#B45309")
port(72, 358, 130, 56, "PON / fibre in", "cable F")
port(214, 358, 130, 56, "LAN 1", "cable A (normal)")
port(356, 358, 174, 56, "LAN 2–4", "not used by the bench")

icon("tower", 300, 500, G4, 16)
t(324, 497, "Mobile network (4G)", 14, 700)
t(324, 515, "Phone B's operator", 11.5, 400, MUTED)

r(56, 590, 490, 110, ORANGE_BG, ORANGE_LINE, 12)
icon("phone", 90, 622, G4, 18)
t(118, 619, "Phone B · Android · the 4G backup", 16, 800)
t(118, 637, "nothing installed; plugged into the router's USB-A port", 11.5, 400, MUTED)
for i, line in enumerate(("SIM with mobile data ON", "USB tethering ON (Settings > Hotspot & tethering)",
                          "Wi-Fi OFF: with Wi-Fi on, Android shares Wi-Fi, not 4G")):
    t(72, 662 + 16 * i, line, 12, 600 if i < 2 else 400, INK)

r(56, 716, 490, 76, "#FFFFFF", RULE, 12)
t(72, 738, "iPhone instead?", 13, 800)
for i, line in enumerate(("iPhones do not work as the router's backup: plug it into a second laptop",
                          "with IntentQoS 4G Bridge and move cable A there when the Test Kit asks.")):
    t(72, 757 + 16 * i, line, 11.5, 400, MUTED)

# ------------------------------------------------------------------ the router
t(850, 192, "3 × MMCX antennas: screw them on before powering up", 12, 600, MUTED, "middle")
for ax in (722, 850, 978):
    path(f"M{ax} 245V214", "#334155", 3.2)
    r(ax - 4, 202, 8, 16, "#334155", "#334155", 3, 1)
r(625, 245, 450, 345, NAVY, NAVY, 18, 1)
t(650, 284, "Banana Pi OpenWrt One", 24, 800, "#FFFFFF")
t(650, 308, "MediaTek MT7981B · 2 × Cortex-A53, 1.3 GHz · 1 GB DDR4", 12.5, 400, "#C7D2E0")
t(650, 327, "Wi-Fi 6 (MT7976C), 2.4 + 5 GHz · 256 MB NAND + 16 MB NOR flash", 12.5, 400, "#C7D2E0")
r(650, 342, 400, 150, NAVY2, GOLD, 10, 1.6)
t(668, 368, "IntentQoS runs here", 15.5, 800, GOLD)
for i, line in enumerate(("Engine, watchdog and agent, installed by Router Setup.exe",
                          "Router console: http://192.168.50.1:8080",
                          'Wi-Fi "IntentQoS": 2.4 + 5 GHz, WPA2/WPA3, country IN',
                          "Fails over to Phone B by itself; the shaper follows the line")):
    t(668, 391 + 19 * i, line, 11.8, 400, "#FFFFFF")
t(668, 478, "Boot switch: leave as shipped (NAND); NOR is for recovery", 11.3, 400, "#AFC0D6", italic=True)
t(650, 513, "PORTS (BY FUNCTION; CHECK THE CASE LABELS) · USB-C CONSOLE: NOT USED", 9.8, 700, "#AFC0D6", spacing="0.4")
port(645, 524, 100, 52, "2.5G WAN", "internet in", True)
port(753, 524, 100, 52, "USB-A", "Phone B (4G)", True)
port(861, 524, 100, 52, "USB-C power", "PD, 12–15 V", True)
port(969, 524, 96, 52, "1G LAN", "home network", True)

r(812, 626, 288, 74, "#FFFFFF", RULE, 10)
icon("plug", 838, 659, PWR, 16)
t(862, 648, "USB-C PD power adapter", 13.5, 800)
t(862, 666, "must list 12 V and 15 V outputs", 11, 400, MUTED)
t(862, 682, "(45 W+ type); a 5/9 V charger may not do", 11, 400, MUTED)

r(610, 712, 480, 84, ORANGE_BG, G4, 12, 1.6)
t(626, 734, "Failover: automatic, nothing to touch", 14, 800, "#B4410B")
for i, line in enumerate(("No internet through the fibre for 3 s: the router uses Phone B's 4G;",
                          "back to the fibre after 10 s of answers. The Test Kit's failover test",
                          "triggers it by itself (failover = pull: you pull cable A on camera).")):
    t(626, 753 + 15.5 * i, line, 11.5, 400, INK)

# ------------------------------------------------------------------ home side: Wi-Fi
r(1150, 180, 600, 230, "#FFFFFF", WIFI, 14, 1.4, "3 5")
icon("wifi", 1176, 208, WIFI, 17)
t(1202, 205, 'Router Wi-Fi "IntentQoS"', 15.5, 800)
t(1202, 223, "2.4 + 5 GHz · WPA2/WPA3 · name and password from IntentQoS Kit Settings.txt", 11.5, 400, MUTED)
t(1112, 290, "Wi-Fi", 12, 700, WIFI, "middle")
cards = [
    (1166, "phone", PURPLE, "Phone A", "household app", None,
     ("SampleNet Home app:", "join this Wi-Fi, scan", "the console's QR code,", "Add to Home screen.",
      "A second phone: Phone B", "stays on mobile data.")),
    (1359, "tv", LANC, "3 TVs or sticks", None, "optional",
     ("YouTube or Netflix,", "4K, all three at once:", "the household's", "streaming load.")),
    (1552, "game", LANC, "Game", None, "optional",
     ("Console, PC or phone", "in an online match", "while the others", "stream and download.")),
]
for x, ic, col, title, sub, tg, lines in cards:
    r(x, 240, 181, 158, "#F8FAFC", RULE, 10)
    icon(ic, x + 24, 268, col, 16)
    t(x + 47, 266, title, 14, 800)
    if sub:
        t(x + 47, 283, sub, 11.5, 600, PURPLE)
    if tg:
        tag(x + 47, 286)
    for i, line in enumerate(lines):
        t(x + 14, 312 + 16 * i, line, 11.5, 400, INK)

# ------------------------------------------------------------------ home side: wired
r(1150, 430, 250, 360, "#FFFFFF", RULE, 12)
icon("switch", 1178, 460, LANC, 18)
t(1204, 458, "5-port switch", 15, 800)
tag(1204, 478)
for i, line in enumerate(("Gigabit, unmanaged,", "e.g. TP-Link TL-SG1005D;", "its own DC power adapter.", "",
                          "No switch? Cable B goes", "straight to Laptop A; the", "others join the Wi-Fi.", "",
                          "Port 5: spare")):
    t(1166, 508 + 17 * i, line, 11.5, 400, INK if i < 3 else MUTED)
port(1162, 696, 74, 36, "port 1", "uplink")
for yy, name in ((498, "port 2"), (627, "port 3"), (733, "port 4")):
    port(1330, yy - 18, 62, 36, name, "")

r(1450, 430, 310, 136, "#F3EEFE", "#C9B6F5", 12)
icon("laptop", 1478, 460, NAVY, 18)
t(1504, 457, "Laptop A", 16, 800)
t(1504, 475, "operator + tests: double-click IntentQoS Start", 11.5, 400, MUTED)
for i, line in enumerate(("IntentQoS Start.exe  (the one double-click)", "starts: Operator Console, Router Setup,",
                          "Test Kit, in order, with a checklist")):
    t(1466, 501 + 17 * i, line, 12.5 if i == 0 else 12, 700 if i == 0 else 400, PURPLE if i == 0 else INK)
t(1466, 556, "console ports 8443, 8088, 8446, UDP 8447, 47815", 10.8, 400, MUTED)

r(1450, 582, 310, 90, "#FFFFFF", RULE, 12)
icon("laptop", 1478, 610, LANC, 18)
t(1504, 607, "Work-call laptop", 15, 800)
tag(1504, 627)
t(1466, 650, "Google Meet or Teams call, on camera", 12, 400, INK)
t(1466, 666, "(Wi-Fi also works)", 11.5, 400, MUTED)

r(1450, 688, 310, 102, "#FFFFFF", RULE, 12)
icon("laptop", 1478, 716, LANC, 18)
t(1504, 713, "Download + backup PC", 15, 800)
tag(1504, 733)
t(1466, 756, "a big download and a cloud backup", 12, 400, INK)
t(1466, 773, "during the call (Wi-Fi also works)", 11.5, 400, MUTED)

# ------------------------------------------------------------------ badges on the cables (on top)
badge(44, 300, "F", FIBRE, dark=True)
badge(430, 452, "A", WANC)
badge(680, 640, "U", USB)
badge(911, 601, "P", PWR)
badge(1118, 632, "B", LANC)
for yy, letter in ((498, "C"), (627, "D"), (733, "E")):
    badge(1421, yy, letter, LANC)

# ------------------------------------------------------------------ cable list
t(30, 842, "CABLE LIST", 13, 800, MUTED, spacing="0.8")
cols = [("Cable", 70), ("Type", 260), ("From (device · port)", 235), ("To (device · port)", 235),
        ("Length", 120), ("Note", 230)]
rows = [
    ("F", FIBRE, True, "Fibre drop, single-mode", "Wall socket / street", "ISP router · PON fibre in", "as installed",
     "The ISP's line: don't touch"),
    ("A", WANC, False, "Ethernet Cat6, RJ45", "ISP router · LAN 1", "OpenWrt One · 2.5G WAN", "1–2 m",
     "Pull it on camera (failover = pull)"),
    ("B", LANC, False, "Ethernet Cat6, RJ45", "OpenWrt One · 1G LAN", "Switch · port 1", "1 m",
     "No switch: to Laptop A instead"),
    ("C", LANC, False, "Ethernet Cat6, RJ45", "Switch · port 2", "Laptop A · Ethernet", "2 m",
     "Laptop A must be on this side"),
    ("D", LANC, False, "Ethernet Cat6, RJ45", "Switch · port 3", "Work-call laptop · Ethernet", "2 m",
     "Optional; Wi-Fi also works"),
    ("E", LANC, False, "Ethernet Cat6, RJ45", "Switch · port 4", "Download PC · Ethernet", "2 m",
     "Optional; Wi-Fi also works"),
    ("P", PWR, False, "USB-C to USB-C, power", "USB-C PD adapter", "OpenWrt One · USB-C power", "1 m",
     "Not the console port; 12/15 V PD"),
    ("U", USB, False, "USB data cable (the phone's)", "Phone B · USB port", "OpenWrt One · USB-A", "1 m",
     "Must carry data, not charge-only"),
]
tx, ty, rh = 30, 852, 32.5
r(tx, ty, 1150, rh, "#E8EEF7", "#E8EEF7", 6, 1)
cx = tx
for name, w in cols:
    t(cx + 12, ty + 21, name, 12, 800, MUTED)
    cx += w
for i, (letter, col, dark, *cells) in enumerate(rows):
    y = ty + rh * (i + 1)
    if i % 2:
        r(tx, y, 1150, rh, "#F6F8FB", "#F6F8FB", 0, 0.5)
    svg.append(f'<path d="M{tx} {y + rh}H{tx + 1150}" stroke="#E5EAF1" stroke-width="1"/>')
    badge(tx + 24, y + rh / 2, letter, col, dark)
    cx = tx + cols[0][1]
    for (name, w), cell in zip(cols[1:], cells):
        bold = name.startswith("From") or name.startswith("To")
        t(cx + 12, y + 21, cell, 12, 600 if bold else 400, INK)
        cx += w

# ------------------------------------------------------------------ addresses and checklist
r(1200, 852, 570, 162, "#FFFFFF", RULE, 12)
t(1218, 876, "ADDRESSES", 13, 800, MUTED, spacing="0.8")
for i, (k, v) in enumerate((("ISP router", "192.168.1.1"),
                            ("Router WAN, normal", "192.168.1.x, from the ISP router"),
                            ("Router home network", "192.168.50.1 if the ISP uses 192.168.1.x"),
                            ("Home devices", "192.168.50.x, from the OpenWrt One"),
                            ("Router WAN, on 4G", "Phone B's tethering network (Android picks it)"),
                            ("Router console", "http://192.168.50.1:8080"))):
    t(1218, 900 + 18.5 * i, k, 12, 600, INK)
    t(1396, 900 + 18.5 * i, v, 12, 400, INK)

r(1200, 1026, 570, 175, "#FFFFFF", RULE, 12)
t(1218, 1050, "BEFORE YOU PRESS RECORD", 13, 800, MUTED, spacing="0.8")
for i, line in enumerate(("Screw on the router's 3 antennas before powering it.",
                          'Every test device on the "IntentQoS" Wi-Fi or the switch, never the ISP\'s Wi-Fi.',
                          "Keep the rest of the home off the line while testing: it shares it and skips IntentQoS.",
                          "Phone B: USB tethering on, Wi-Fi off; the Start checklist shows 4G backup green.",
                          "Film: screen-record Laptop A and Phone A; a second camera films the bench.",
                          "Have ready: 5 Cat6 cables (A–E), the PD adapter and cable P, the phone's cable U.")):
    svg.append(f'<circle cx="1222" cy="{1069 + 21 * i}" r="2.6" fill="{INK}"/>')
    t(1232, 1073 + 21 * i, line, 12, 400, INK)

doc = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
       f'font-family="{FONT}"><rect width="{W}" height="{H}" fill="#FFFFFF"/>' + "".join(svg) + "</svg>")
open(os.path.join(OUT, "IntentQoS_bench_wiring_v2.svg"), "w").write(doc)
page_html = f'<!doctype html><html><head><meta charset="utf-8"><style>html,body{{margin:0;background:#fff}}</style></head><body>{doc}</body></html>'
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=2)
    pg.set_content(page_html)
    pg.wait_for_timeout(300)
    pg.screenshot(path=os.path.join(OUT, "IntentQoS_bench_wiring_v2.png"), clip={"x": 0, "y": 0, "width": W, "height": H})
    pg.pdf(path=os.path.join(OUT, "IntentQoS_bench_wiring_v2.pdf"), width=f"{W}px", height=f"{H}px",
           print_background=True, page_ranges="1")
    b.close()
print("done")
