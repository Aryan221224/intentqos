// Render every graphic in graphics.html to a transparent 1920x1080 PNG.
//   node video/graphics/render.js <numbers.json> <out_dir>
// Values missing from numbers.json render as a red [name], so nothing unmeasured can slip into the video.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const IDS = ["G0", "G1", "G2", "G3", "G4", "G5", "G6", "G7", "LIVE", "EMU", "S1", "S2", "S3", "INTENT", "CLASS", "LINUX",
             "X4", "X8", "OFF", "ONL"];

(async () => {
  const [numbersPath, outDir] = process.argv.slice(2);
  const nums = JSON.parse(fs.readFileSync(numbersPath, "utf8"));
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const url = "file://" + path.resolve(__dirname, "graphics.html");
  const blanks = {};
  for (const id of IDS) {
    await page.goto(`${url}?g=${id}&n=${encodeURIComponent(JSON.stringify(nums))}`);
    await page.waitForFunction(() => document.title === "ready");
    await page.evaluate(() => document.fonts.ready);
    blanks[id] = await page.$$eval(`#${id} .blank`, els => els.map(e => e.textContent));
    await page.screenshot({ path: path.join(outDir, `${id}.png`), omitBackground: true });
  }
  await browser.close();
  fs.writeFileSync(path.join(outDir, "blanks.json"), JSON.stringify(blanks, null, 1));
  const missing = Object.entries(blanks).filter(([, v]) => v.length);
  console.log(missing.length ? "graphics with blanks: " + missing.map(([k, v]) => `${k} ${v.join(" ")}`).join("; ")
                             : "all graphics complete");
})();
