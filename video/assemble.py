#!/usr/bin/env python3
"""Build the Round 2 video from video/edl.json, video/numbers.json and the clips in video/footage/.

    python3 video/assemble.py              # draft: missing clips become marked placeholders (an animatic)
    python3 video/assemble.py --guide      # the same, with the script in large type: play it while recording
                                           #   the presenter, so the take lines up with the cut
    python3 video/assemble.py --final      # the submission: every clip, in-point and number must be there
    python3 video/assemble.py --preview    # same cut, much faster to encode, to check timing and layout

Output in video/build/. The final file is named as the organisers ask (LeaderFirstName_TeamName_InstituteName.mp4),
H.264 + AAC, 1920x1080, 30 fps, two-pass encoded to about 45 MB, and checked to be under 50 MB and 3:00.
Needs ffmpeg, node with Playwright (graphics) and the Carlito and Liberation Serif fonts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
W, H = 1920, 1080
LIMIT_BYTES = 50 * 1024 * 1024
TARGET_BYTES = 45 * 1024 * 1024
MAX_SECONDS = 180
# The presenter's voice is the soundtrack: rumble off, gentle noise reduction, EBU R128 loudness (-16 LUFS suits
# phones and laptops), a short fade at the end. Override with "audio_filter" in edl.json's presenter block, or
# --raw-audio to leave the sound exactly as recorded.
AUDIO_FILTER = "highpass=f=80,afftdn=nr=10:nf=-35,loudnorm=I=-16:TP=-1.5:LRA=11"


def sh(args: list[str]) -> None:
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"command failed: {' '.join(args[:12])} ...\n{r.stderr[-2000:]}")


def font(name: str) -> str:
    return subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True).stdout.strip()


def fill(text: str, nums: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(nums.get(m.group(1)) or f"[{m.group(1)}]"), text)


def find_clip(stem: str) -> str | None:
    for ext in (".mp4", ".mov", ".mkv", ".MP4", ".MOV", ".m4v", ".webm"):
        p = os.path.join(HERE, "footage", stem + ext)
        if os.path.exists(p):
            return p
    return None


def esc(t: str) -> str:
    """drawtext text escaping."""
    return t.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’").replace("%", "\\%")


class Build:
    def __init__(self, args):
        self.a = args
        self.edl = json.load(open(os.path.join(HERE, "edl.json")))
        self.nums = {k: v for k, v in json.load(open(os.path.join(HERE, "numbers.json"))).items() if not k.startswith("_")}
        self.out = os.path.join(HERE, "build")
        self.tmp = os.path.join(self.out, "tmp")
        self.gfx = os.path.join(self.out, "graphics")
        self.cache = os.path.join(self.out, "cache")
        os.makedirs(self.tmp, exist_ok=True)
        os.makedirs(self.cache, exist_ok=True)
        self.fps = self.edl.get("fps", 30)
        self.sans = font("Carlito:bold")
        self.problems: list[str] = []
        self.preset, self.crf = ("ultrafast", "24") if getattr(args, "preview", False) else ("veryfast", "16")

    # ------------------------------------------------------------------ graphics
    def graphics(self) -> None:
        sh(["node", os.path.join(HERE, "graphics", "render.js"), os.path.join(HERE, "numbers.json"), self.gfx])
        blanks = json.load(open(os.path.join(self.gfx, "blanks.json")))
        used = {o["g"] for s in self.edl["segments"] for o in s["overlays"]} | \
               {src["graphic"] for s in self.edl["segments"] for src in s["sources"] if "graphic" in src}
        for g in sorted(used):
            if blanks.get(g):
                self.problems.append(f"graphic {g} has blanks: {' '.join(blanks[g])} (fill numbers.json)")

    # ------------------------------------------------------------------ cache
    # Every piece and every finished segment is cached under build/cache/, keyed by what went into it (the spec, the
    # encode settings, the source file's size and modification time, the graphics' content). Changing one in-point or one
    # label re-encodes only what depends on it; the second build of an unchanged cut takes seconds.
    def _fp(self, path: str) -> str:
        st = os.stat(path)
        return f"{path}:{st.st_size}:{st.st_mtime_ns}"

    def _gfx_hash(self, g: str) -> str:
        with open(os.path.join(self.gfx, g + ".png"), "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()

    def _cached(self, prefix: str, spec) -> tuple[str, bool]:
        key = hashlib.sha1(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:20]
        path = os.path.join(self.cache, f"{prefix}_{key}.mp4")
        return path, os.path.exists(path) and os.path.getsize(path) > 0

    # ------------------------------------------------------------------ pieces
    def piece(self, src: dict) -> str:
        """Encode one source span; returns its (cached) file."""
        clip = find_clip(src["clip"]) if "clip" in src else None
        stand = os.path.join(ROOT, src["stand_in"]) if src.get("stand_in") else None
        spec = {"src": src, "preset": self.preset, "crf": self.crf, "fps": self.fps, "W": W, "H": H,
                "clip": self._fp(clip) if clip else None,
                "gfx": self._gfx_hash(src["graphic"]) if "graphic" in src else None,
                "stand": self._fp(stand) if stand and os.path.exists(stand) else None}
        path, hit = self._cached("p", spec)
        if hit:
            if not (clip and src.get("in") is not None) and "graphic" not in src:
                self._note_placeholder(src, clip)
            return path
        tmp_out = path[:-4] + ".tmp.mp4"
        self._piece(src, tmp_out, clip)
        os.replace(tmp_out, path)
        return path

    def _note_placeholder(self, src: dict, clip) -> None:
        why = "not filmed yet" if not clip else "in-point not set in edl.json"
        self.problems.append(f"{src['clip']} ({src.get('what', '')}): {why}")

    def _piece(self, src: dict, path: str, clip) -> None:
        dur = float(src["dur"])
        vf_fit = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x0d1c2b,"
                  f"setsar=1,fps={self.fps},format=yuv420p")
        common = ["-an", "-c:v", "libx264", "-preset", self.preset, "-crf", self.crf, "-t", f"{dur}", path]
        if "graphic" in src:
            sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x0d1c2b:s={W}x{H}:r={self.fps}",
                "-loop", "1", "-i", os.path.join(self.gfx, src["graphic"] + ".png"),
                "-filter_complex", f"[0][1]overlay=format=auto,{vf_fit}"] + common)
            return
        if clip and src.get("in") is not None:
            speed = float(src.get("speed", 1))
            sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{float(src['in'])}", "-t", f"{dur * speed + 1}", "-i", clip,
                "-vf", f"setpts=PTS/{speed},{vf_fit}{self._zoom(src)},tpad=stop_mode=clone:stop_duration={dur}"] + common)
            return
        self._note_placeholder(src, clip)
        label = esc(f"PLACEHOLDER · {src['clip']}: {src.get('what', '')}")
        banner = (f"drawbox=x=0:y=ih/2-60:w=iw:h=120:color=0xb0301f@0.85:t=fill,"
                  f"drawtext=fontfile={self.sans}:text='{label}':fontcolor=white:fontsize=44:x=(w-tw)/2:y=h/2-24")
        stand = src.get("stand_in")
        if stand and os.path.exists(os.path.join(ROOT, stand)):
            sh(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", os.path.join(ROOT, stand),
                "-vf", f"{vf_fit},eq=brightness=-0.08,{banner}"] + common)
        else:
            sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x26323e:s={W}x{H}:r={self.fps}",
                "-vf", f"{banner},format=yuv420p"] + common)

    def _zoom(self, src: dict) -> str:
        """Zoom into part of a screen so small text reads: "zoom": {"x": 0, "y": 300, "w": 1280} on a source, in the
        1920x1080 frame as it would be without the zoom (the qa_sheet / frame grabs). The height follows from 16:9;
        the box is moved inside the frame if it pokes out. 1.5x (w 1280) keeps a 1080p recording sharp; past 2x
        (w 960) text gets soft. The zoom holds for the whole source: split the source to zoom partway through.
        Blur regions and overlays are placed on the zoomed picture."""
        z = src.get("zoom")
        if not z:
            return ""
        w = int(min(W, max(480, float(z["w"])))) // 2 * 2
        h = int(round(w * H / W)) // 2 * 2
        x = int(min(max(0, float(z.get("x", 0))), W - w))
        y = int(min(max(0, float(z.get("y", 0))), H - h))
        return f",crop={w}:{h}:{x}:{y},scale={W}:{H}:flags=lanczos,setsar=1"

    # ------------------------------------------------------------------ segments
    def segment(self, i: int, seg: dict) -> str:
        total = sum(float(s["dur"]) for s in seg["sources"])
        if abs(total - seg["dur"]) > 0.01:
            sys.exit(f"segment {seg['id']}: sources add up to {total} s, not {seg['dur']} s")
        parts = [self.piece(src) for src in seg["sources"]]
        used = [o["g"] for o in seg["overlays"]]
        spec = {"seg": {k: v for k, v in seg.items() if k != "say"}, "parts": parts, "preset": self.preset, "crf": self.crf,
                "gfx": [self._gfx_hash(g) for g in used], "failover_s": self.nums.get("failover_s") if seg.get("timer") else None}
        out, hit = self._cached("seg", spec)
        if hit:
            return out
        lst = os.path.join(self.tmp, f"s{i:02d}.txt")
        with open(lst, "w") as f:
            f.writelines(f"file '{p}'\n" for p in parts)
        base = os.path.join(self.tmp, f"s{i:02d}_base.mp4")
        sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", base])
        inputs, chain, last = ["-i", base], [], "0:v"
        # blur a region of the footage (a password, key or PIN that slipped into a frame). edl.json: on the segment,
        # "blur": [{"x": 1100, "y": 300, "w": 500, "h": 60, "from": 4.0, "to": 7.5}] in 1920x1080 pixels, seconds
        # from the segment's start. Applied before the graphics, so cards and labels stay sharp.
        for n, bl in enumerate(seg.get("blur", [])):
            chain.append(f"[{last}]split[a{n}][b{n}];[b{n}]crop={bl['w']}:{bl['h']}:{bl['x']}:{bl['y']},boxblur=24:3[c{n}];"
                         f"[a{n}][c{n}]overlay={bl['x']}:{bl['y']}:enable='between(t,{bl['from']},{bl['to']})'[bl{n}]")
            last = f"bl{n}"
        for k, o in enumerate(seg["overlays"]):
            inputs += ["-loop", "1", "-i", os.path.join(self.gfx, o["g"] + ".png")]
            chain.append(f"[{last}][{k + 1}:v]overlay=format=auto:enable='between(t,{o['from']},{o['to']})'[v{k}]")
            last = f"v{k}"
        if seg.get("timer"):
            tm = seg["timer"]
            T = self.nums.get("failover_s")
            label = esc(tm.get("label", ""))
            if tm.get("kind") == "clock":
                # a running clock of real time over a sped-up clip ("speed" = the source's speed-up, "start" = real
                # seconds already gone at "from"): proves one continuous run, e.g. the one-program setup at 4x
                e = "(t-%s)*%s+%s" % (tm["from"], float(tm.get("speed", 1)), float(tm.get("start", 0)))
                mins = "%{eif\\:trunc((" + e + ")/60)\\:d}"
                secs = "%{eif\\:mod(trunc(" + e + ")\\,60)\\:d\\:2}"
                sp = f"  ({float(tm.get('speed', 1)):g}x)" if float(tm.get("speed", 1)) != 1 else ""
                txt = (f"drawtext=fontfile={self.sans}:fontsize=60:fontcolor=white:box=1:boxcolor=0x12263a@0.92:"
                       f"boxborderw=24:x=60:y=140:text='{label} {mins}\\:{secs}{esc(sp)}':"
                       f"enable='between(t,{tm['from']},{tm['to']})'")
            elif T:
                T = float(T)
                e = "min(t-%s\\,%s)" % (tm["from"], T)          # seconds since the pull, stopping at T
                secs = "%{eif\\:trunc(" + e + ")\\:d}"
                tenth = "%{eif\\:mod(trunc(" + e + "*10)\\,10)\\:d}"
                txt = (f"drawtext=fontfile={self.sans}:fontsize=60:fontcolor=white:box=1:boxcolor=0x12263a@0.92:"
                       f"boxborderw=24:x=60:y=140:text='{label} {secs}.{tenth} s':"
                       f"enable='between(t,{tm['from']},{tm['to']})'")
            else:
                txt = (f"drawtext=fontfile={self.sans}:fontsize=60:fontcolor=0xe0574a:box=1:boxcolor=0x12263a@0.92:"
                       f"boxborderw=24:x=60:y=140:text='{label} [failover_s]':enable='between(t,{tm['from']},{tm['to']})'")
            chain.append(f"[{last}]{txt}[vt]")
            last = "vt"
        tmp_out = out[:-4] + ".tmp.mp4"
        if not chain:
            shutil.copy(base, tmp_out)
        else:
            sh(["ffmpeg", "-y", "-loglevel", "error"] + inputs + ["-filter_complex", ";".join(chain), "-map", f"[{last}]",
                "-an", "-c:v", "libx264", "-preset", self.preset, "-crf", self.crf, "-t", str(seg["dur"]), tmp_out])
        os.replace(tmp_out, out)
        return out

    # ------------------------------------------------------------------ captions
    def captions(self, guide: bool) -> str:
        def ts(t: float) -> str:
            return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
        size, align, ml, mr, mv = (54, 5, 80, 600, 60) if guide else (40, 1, 60, 560, 86)
        head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\n\n[V4+ Styles]\n"
                "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, "
                "Shadow, Alignment, MarginL, MarginR, MarginV\n"
                f"Style: Default,Carlito,{size},&H00FFFFFF,&H00000000,&H99000000,1,3,3,0,{align},{ml},{mr},{mv}\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Text\n")
        lines, t0 = [], 0.0
        for k, seg in enumerate(self.edl["segments"]):
            text = fill(seg["say"], self.nums)
            sents = [s for s in re.split(r"(?<=[.!?])\s+", text) if s]
            words = [len(s.split()) for s in sents]
            t = t0
            for s, n in zip(sents, words):
                d = seg["dur"] * n / max(1, sum(words))
                body = s if not guide else f"{{\\fs36}}Segment {k} · {seg['id']} · {seg['dur']} s\\N{{\\fs54}}{s}"
                lines.append(f"Dialogue: 0,{ts(t)},{ts(t + d)},Default,{body}")
                t += d
            t0 += seg["dur"]
        path = os.path.join(self.tmp, "guide.ass" if guide else "captions.ass")
        with open(path, "w", encoding="utf-8") as f:
            f.write(head + "\n".join(lines) + "\n")
        return path

    # ------------------------------------------------------------------ the whole cut
    def run(self) -> None:
        a = self.a
        self.graphics()
        segs = [self.segment(i, s) for i, s in enumerate(self.edl["segments"])]
        total = sum(s["dur"] for s in self.edl["segments"])
        lst = os.path.join(self.tmp, "all.txt")
        with open(lst, "w") as f:
            f.writelines(f"file '{p}'\n" for p in segs)
        timeline = os.path.join(self.tmp, "timeline.mp4")
        sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", timeline])

        pr = self.edl["presenter"]
        bx, by, bw, bh = pr["box"]
        take = find_clip(pr["clip"])
        inputs = ["-i", timeline]
        if take and pr.get("offset") is not None:
            inputs += ["-ss", str(pr["offset"]), "-t", str(total), "-i", take]
            full = "+".join(f"between(t,{s},{e})" for s, e in self._fullframe_spans()) or "0"
            have = self._duration(take) - float(pr["offset"])
            if have < total - 0.3:
                self.problems.append(f"the presenter take has {have:.1f} s after its offset, the cut needs {total:.1f} s: "
                                     "retime the segments in edl.json to the speech, or record a longer take")
            # phones record variable frame rate: normalise it so the box neither stutters nor drifts
            v = (f"[1:v]fps={self.fps},split[p1][p2];"
                 f"[p1]scale={bw - 8}:{bh - 8}:force_original_aspect_ratio=increase,crop={bw - 8}:{bh - 8},"
                 f"pad={bw}:{bh}:4:4:color=white[box];"
                 f"[p2]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}[ff];"
                 f"[0:v][box]overlay={bx}:{by}:enable='not({full})'[v1];[v1][ff]overlay=0:0:enable='{full}'[v2]")
            amap = ["-map", "1:a"]
            af = [] if a.raw_audio else ["-af", pr.get("audio_filter", AUDIO_FILTER) + f",afade=t=out:st={total - 0.4}:d=0.4"]
        else:
            self.problems.append("presenter take not there or its offset not set: a placeholder box and no sound")
            v = (f"[0:v]drawbox=x={bx}:y={by}:w={bw}:h={bh}:color=0x3a4652@1:t=fill,"
                 f"drawbox=x={bx}:y={by}:w={bw}:h={bh}:color=white:t=4,"
                 f"drawtext=fontfile={self.sans}:text='PRESENTER':fontcolor=white:fontsize=46:"
                 f"x={bx}+({bw}-tw)/2:y={by}+{bh}-90[v2]")
            inputs += ["-f", "lavfi", "-t", str(total), "-i", "anullsrc=r=48000:cl=stereo"]
            amap = ["-map", "1:a"]
            af = []
        subs = self.captions(guide=a.guide)
        v += f";[v2]subtitles='{subs}':fontsdir=/usr/share/fonts[vout]"
        name = self._name()
        out = os.path.join(self.out, name)
        if not a.final:
            sh(["ffmpeg", "-y", "-loglevel", "error"] + inputs + ["-filter_complex", v, "-map", "[vout]"] + amap +
               ["-c:v", "libx264", "-preset", "ultrafast" if a.preview else "medium", "-crf", "30" if a.preview else "26",
                "-c:a", "aac", "-b:a", "128k", "-ar", "48000"] + af + ["-movflags", "+faststart", "-t", str(total), out])
        else:
            if self.problems:
                sys.exit("not ready for the final build:\n  " + "\n  ".join(self.problems))
            vk = int(TARGET_BYTES * 8 / total / 1000) - 128
            passlog = os.path.join(self.tmp, "pass")
            base = ["-filter_complex", v, "-map", "[vout]"] + amap + ["-c:v", "libx264", "-preset", "slow", "-b:v", f"{vk}k",
                                                                       "-t", str(total), "-passlogfile", passlog]
            sh(["ffmpeg", "-y", "-loglevel", "error"] + inputs + base + ["-pass", "1", "-an", "-f", "mp4", os.devnull])
            sh(["ffmpeg", "-y", "-loglevel", "error"] + inputs + base + ["-pass", "2", "-c:a", "aac", "-b:a", "128k",
                                                                          "-ar", "48000"] + af + ["-movflags", "+faststart", out])
        self._check(out, total)
        if self.problems:
            print("DRAFT, not ready to submit:\n  " + "\n  ".join(self.problems))

    @staticmethod
    def _duration(path: str) -> float:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True)
        try:
            return float(r.stdout.strip())
        except ValueError:
            return 0.0

    def _qa(self, path: str, total: float) -> None:
        """What a reviewer would check by eye and by ear: stream facts, loudness, and a contact sheet of 12 frames
        (build/qa_sheet.png) to look at for the presenter box, overlays, blanks and any secret on screen."""
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,avg_frame_rate,pix_fmt",
                            "-of", "json", path], capture_output=True, text=True)
        st = json.loads(r.stdout).get("streams", [])
        v = next((x for x in st if x["codec_type"] == "video"), {})
        au = next((x for x in st if x["codec_type"] == "audio"), None)
        print(f"  video {v.get('codec_name')} {v.get('width')}x{v.get('height')} {v.get('avg_frame_rate')} {v.get('pix_fmt')}; "
              f"audio {au['codec_name'] if au else 'NONE'}")
        if au:
            m = subprocess.run(["ffmpeg", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"],
                               capture_output=True, text=True).stderr
            i = re.findall(r"I:\s+(-?[\d.]+) LUFS", m)
            pk = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", m)
            if i:
                print(f"  loudness {i[-1]} LUFS (target -16), true peak {pk[-1] if pk else '?'} dBFS (keep under -1)")
        frames = []
        for k in range(12):
            f = os.path.join(self.tmp, f"qa{k:02d}.png")
            sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{total * (k + 0.5) / 12:.2f}", "-i", path, "-frames:v", "1",
                "-vf", "scale=480:270", f])
            frames.append(f)
        sheet = os.path.join(self.out, "qa_sheet.png")
        lay = "|".join(f"{(k % 4) * 480}_{(k // 4) * 270}" for k in range(12))
        sh(["ffmpeg", "-y", "-loglevel", "error"] + [x for f in frames for x in ("-i", f)] +
           ["-filter_complex", f"xstack=inputs=12:layout={lay}", sheet])
        print(f"  contact sheet: {sheet}")

    def _fullframe_spans(self):
        spans, t = [], 0
        for s in self.edl["segments"]:
            if s["id"] in self.edl["presenter"].get("fullframe_segments", []):
                spans.append((t, t + s["dur"]))
            t += s["dur"]
        return spans

    def _name(self) -> str:
        if self.a.guide:
            return "guide_for_presenter.mp4"
        if not self.a.final:
            return "draft_animatic.mp4"
        clean = lambda s: re.sub(r"[^A-Za-z0-9]+", "", s.title())   # noqa: E731
        first = (self.nums.get("leader_first_name") or "").strip()
        if not first:
            sys.exit("set leader_first_name in numbers.json (the organisers' file name: Leader's First Name_Team Name_Institute Name)")
        return f"{clean(first)}_{clean(self.nums['team'])}_{clean(self.nums['institute'])}.mp4"

    def _check(self, path: str, total: float) -> None:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size", "-of", "json", path],
                           capture_output=True, text=True)
        f = json.loads(r.stdout)["format"]
        dur, size = float(f["duration"]), int(f["size"])
        ok = dur <= MAX_SECONDS and size < LIMIT_BYTES
        verdict = "within the organisers' limits (MP4, under 50 MB, 3 min)" if ok else "OVER THE LIMITS"
        if not self.a.final and (size >= LIMIT_BYTES):
            verdict = "a draft encode: only --final targets 50 MB (two-pass); the length is what to check here"
        print(f"{path}\n  {dur:.1f} s, {size / 1024 / 1024:.1f} MB: {verdict}")
        if not self.a.final and dur > MAX_SECONDS:
            print("  TOO LONG: the organisers allow 3 minutes")
        if not ok and self.a.final:
            sys.exit(1)
        self._qa(path, total)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--final", action="store_true", help="the submission: refuses placeholders and blanks")
    ap.add_argument("--guide", action="store_true", help="the script in large type, to record the presenter against")
    ap.add_argument("--preview", action="store_true", help="fast, low-quality encode to check timing and layout")
    ap.add_argument("--raw-audio", action="store_true", help="do not clean or loudness-normalise the presenter's sound")
    Build(ap.parse_args()).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
