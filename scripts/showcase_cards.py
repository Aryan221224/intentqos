#!/usr/bin/env python3
"""The nine card pictures of the showcase, taken from the built site itself (needs Playwright with Chromium, and Pillow).

    python3 scripts/build_showcase.py --out site
    python3 scripts/showcase_cards.py site          # writes showcase/img/*.jpg; build the site again afterwards
"""
from __future__ import annotations

import functools
import http.server
import io
import os
import sys
import threading
import time

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "showcase", "img")
# (picture, page, width, height, colour scheme, seconds to wait, second of the recorded evening)
CARDS = [
    ("router-console", "router-console.html#monitor", 1440, 900, "dark", 9, 55), ("household-view", "router-console.html#home", 1440, 900, "dark", 7, 78),
    ("phone-app", "phone-app.html", 412, 900, "light", 6, 55), ("operator-overview", "operator-console.html#overview", 1440, 900, "light", 4),
    ("operator-rollouts", "operator-console.html#rollouts", 1440, 900, "light", 4), ("operator-home", "operator-console.html#home/1", 1440, 900, "light", 5),
    ("router-setup", "router-setup.html", 1100, 688, "light", 6), ("test-kit", "test-kit.html", 1100, 688, "light", 5),
    ("kit-console", "kit-console.html", 1280, 800, "light", 5),
]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main() -> int:
    site = sys.argv[1] if len(sys.argv) > 1 else "site"
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=site))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, page, w, h, scheme, wait, *at in CARDS:
            ctx = b.new_context(viewport={"width": w, "height": h}, color_scheme=scheme, device_scale_factor=1)
            pg = ctx.new_page()
            if at:                                                 # (the page plays the second that its clock says, modulo the length)
                shift = 1000 * int((at[0] - time.time() - wait) % 150)
                pg.add_init_script(f"const real = Date.now.bind(Date); Date.now = () => real() + {shift};")
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/{page}")
            pg.wait_for_timeout(1000 * wait)
            pg.evaluate("document.querySelectorAll('a').forEach(a => { if (/back to the tour/.test(a.textContent)) a.style.display = 'none'; })")
            im = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
            if w < 600:                                            # a phone stands on a quiet ground
                im = im.resize((round(w * 430 / h), 430), Image.LANCZOS)
                card = Image.new("RGB", (720, 450), (231, 235, 243))
                card.paste(im, ((720 - im.width) // 2, 10))
            else:
                card = im.resize((720, 450), Image.LANCZOS)
            card.save(os.path.join(OUT, name + ".jpg"), quality=82, optimize=True)
            print(name, os.path.getsize(os.path.join(OUT, name + ".jpg")) // 1024, "KB")
            ctx.close()
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
