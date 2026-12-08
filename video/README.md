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
python3 video/assemble.py --guide   # build/guide_for_presenter.mp4: play it while recording the presenter
python3 video/assemble.py           # build/draft_animatic.mp4: the cut, placeholders where clips are missing
python3 video/assemble.py --final   # the submission, refused until every clip, in-point and number is there
```

Needs ffmpeg, node with Playwright, and the fonts Carlito and Liberation Serif (`apt install fonts-crosextra-carlito fonts-liberation`).
