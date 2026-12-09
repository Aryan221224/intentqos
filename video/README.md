# Round 2 video: production kit

| File | What |
|---|---|
| [`SHOTLIST.md`](SHOTLIST.md) | What to film, how, the presenter script, and what changed from the 5 Dec list |
| [`edl.json`](edl.json) | The cut as data: 11 segments, 2:58, every clip, overlay and line |
| [`numbers.json`](numbers.json) | The measured numbers and names; anything left blank shows as a red `[name]` and blocks `--final` |
| [`graphics/`](graphics/) | Title, lower third, bench legend, results, AI-vs-rules, Tata Elxsi fit, end card, labels (HTML → PNG) |
| [`assemble.py`](assemble.py) | Builds the MP4 from `footage/` |
| `footage/` | Your clips go here (not committed) |
| `build/` | Outputs (not committed) |

```bash
python3 video/assemble.py --guide     # build/guide_for_presenter.mp4: play it while recording the presenter
python3 video/assemble.py             # build/draft_animatic.mp4: the cut, placeholders where clips are missing
python3 video/assemble.py --preview   # the same cut, faster to encode, to check timing and layout
python3 video/assemble.py --final     # the submission, refused until every clip, in-point and number is there
```

Every build writes `build/qa_sheet.png` (12 frames to look at), prints stream facts and loudness, and caches encoded pieces under
`build/cache/` so a second build only re-encodes what changed. The presenter's sound is denoised and normalised to -16 LUFS
(`--raw-audio` to skip). `edl.json` segments accept a `blur` list to hide a secret that slipped into a frame.
A source accepts `"zoom": {"x": 0, "y": 300, "w": 1280}` (1.5x onto that area, so small text reads) and `"speed"`; a segment's
`"timer"` is the failover timer by default, or `{"kind": "clock", "speed": 4, ...}` for a running clock of real time over a
sped-up clip (proof that it is one continuous run).
`docs/LOCAL_SESSION_VIDEO.md` is the full brief for the session that assembles the real video on the machine holding the footage.

Needs ffmpeg, node with Playwright, and the fonts Carlito and Liberation Serif (`apt install fonts-crosextra-carlito fonts-liberation`).
