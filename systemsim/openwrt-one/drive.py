"""Drive Router Setup's real page in hands-off mode, as the team would: double-click and watch. The one click it
gets is the firmware button, when the page asks for it. Screenshots and the job log go to OUT.
usage: drive.py URL OUT [--expect-firmware]"""
import json, os, sys, time
from playwright.sync_api import sync_playwright

URL, OUT = sys.argv[1], sys.argv[2]
EXPECT_FW = "--expect-firmware" in sys.argv
os.makedirs(OUT, exist_ok=True)
t0 = time.time()
log = open(os.path.join(OUT, "timeline.txt"), "w")


def note(s):
    line = f"{time.time() - t0:7.1f}s  {s}"
    print(line, flush=True); log.write(line + "\n"); log.flush()


def visible(page, sel):
    try:
        return page.is_visible(sel)
    except Exception:
        return False


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 900, "height": 1100})
    page.on("pageerror", lambda e: note("PAGE ERROR " + str(e)[:200]))
    page.goto(URL)
    shots, seen_banner, clicked = 0, "", False

    def shot(name):
        global shots
        shots += 1
        page.screenshot(path=os.path.join(OUT, f"{shots:02d}-{name}.png"), full_page=True)

    deadline = time.time() + 60 * 60
    last_lines = 0
    shot("start")
    while time.time() < deadline:
        time.sleep(2)
        banner = page.inner_text("#auto") if visible(page, "#auto") else ""
        if banner and banner != seen_banner:
            seen_banner = banner
            note("banner: " + banner.replace("\n", " ")[:220])
        if visible(page, "#p3") and not os.path.exists(os.path.join(OUT, ".facts")):
            open(os.path.join(OUT, ".facts"), "w").close()
            note("router card: " + page.inner_text("#facts").replace("\n", " | ")[:600])
            shot("router-card")
        try:
            j = page.evaluate("fetch('/api/job').then(r => r.json())")
        except Exception:
            j = {}
        lines = j.get("lines") or []
        for ln in lines[last_lines:]:
            note("job: " + ln)
        last_lines = len(lines) if len(lines) >= last_lines else 0
        if visible(page, "#fw4") and not clicked:
            plan = page.inner_text("#fwplan4")
            if "checking" in plan:
                continue
            note("firmware offered: " + plan)
            shot("firmware-offered")
            page.click("#fwgo4"); clicked = True; last_lines = 0
            note("clicked: " + page.inner_text("#fwgo4"))
            continue
        if visible(page, "#p5"):
            time.sleep(2)
            note("done card: " + page.inner_text("#done").replace("\n", " | ")[:900])
            shot("done")
            json.dump(page.evaluate("fetch('/api/job').then(r => r.json())"), open(os.path.join(OUT, "job.json"), "w"), indent=1)
            break
        if visible(page, "#err4") and not visible(page, "#fw4") and j.get("done") and not j.get("ok"):
            note("STOPPED: " + page.inner_text("#err4")); shot("stopped")
            json.dump(j, open(os.path.join(OUT, "job.json"), "w"), indent=1)
            break
    else:
        note("TIMEOUT"); shot("timeout")
    b.close()
ok = os.path.exists(os.path.join(OUT, "job.json")) and json.load(open(os.path.join(OUT, "job.json"))).get("ok")
sys.exit(0 if ok and (clicked or not EXPECT_FW) else 1)
