"""A router runs for months. Whatever the engine remembers must have a limit: everything that still grows once the home is
warm is found here by walking through the whole engine, and has to be on the list of things with a stated maximum."""
import collections
import json
import os
import random
import unittest

from engine_harness import LAN, Home

LAN6 = "fd00:50::/64"
# what may still be filling up after the first hours, and how far it may go
LIMITS = {"eng.diary.rows": 1440, "eng.history.buf": 1200, "eng.events.buf": 500, "eng.apply_log": 200, "eng.apps.seen": 4097, "eng.table._lan_cache": 4097,
          "eng.usage.days": 35}


def sizes(root) -> collections.Counter:
    """path -> how many things are kept there, all containers of the engine and its parts together."""
    out, seen = collections.Counter(), set()

    def walk(o, path, depth):
        if depth > 9 or isinstance(o, (str, bytes, int, float, bool, type(None))) or id(o) in seen:
            return
        seen.add(id(o))
        if isinstance(o, dict):
            out[path] += len(o)
            for v in list(o.values()):
                walk(v, path + "{}", depth + 1)
        elif isinstance(o, (list, tuple, set, frozenset, collections.deque)):
            out[path] += len(o)
            for v in list(o):
                walk(v, path + "[]", depth + 1)
        elif type(o).__module__.startswith("intentqos"):
            for k, v in list(vars(o).items()) if hasattr(o, "__dict__") else [(s, getattr(o, s, None)) for s in getattr(type(o), "__slots__", ())]:
                walk(v, f"{path}.{k}", depth + 1)
    walk(root, "eng", 0)
    return out


def hours(h: Home, rounds: int, rnd: random.Random) -> None:
    """A minute and a half a round: new servers, new connections, new private addresses, a call, a game, a download, a boost."""
    devs, e = [f"192.168.50.{k}" for k in range(10, 18)], h.eng
    for r in range(rounds):
        far = lambda: ".".join(str(rnd.randint(11, 220)) for _ in range(4))                                              # noqa: E731
        mine = f"fd00:50::{rnd.randrange(1 << 16):x}:{rnd.randrange(1 << 16):x}"
        flows = [h.flow(rnd.choice(devs), far(), 6, 443, rnd.uniform(5, 60), 1200, rnd.uniform(3, 30), 80, syn=True) for _ in range(12)]
        flows += [h.flow(mine, f"2001:db8::{rnd.randrange(1 << 16):x}", 6, 443, 40, 1200, 20, 90, syn=True) for _ in range(3)]
        flows += [h.call(rnd.choice(devs), far()), h.download(rnd.choice(devs), 8, far()), h.flow(devs[5], far(), 17, 27015, 30, 120, 60, 90)]
        with h.clock():
            got = e.intents.request({"target": rnd.choice(devs), "goal": "low_latency", "duration_s": 60 + r % 60, "requester": rnd.choice(["asha", "ravi"])}, 90000, 18000)
            e.qod.create({"device": {"ipv4Address": {"privateAddress": rnd.choice(devs)}}, "applicationServer": {"ipv4Address": far()}, "qosProfile": "QOS_E", "duration": 60})
            if r % 3 == 0 and got.get("ok"):
                e.intents.cancel(got["intent"]["id"])
        h.run(2)
        for f in flows:
            h.stop(f)
        h.run(1)
        h.now += 90
        h.run(1)


class LongRun(unittest.TestCase):
    def test_nothing_grows_without_a_limit(self):
        rnd = random.Random(1)
        with Home(interfaces={"lan": "lan0", "wan": "wan0", "lan_subnets": [LAN, LAN6], "lan_ipv6_auto": False}) as h:
            hours(h, 70, rnd)
            early = sizes(h.eng)
            hours(h, 70, rnd)
            late = sizes(h.eng)
            grown = {}
            for path, n in late.items():
                top = next((v for k, v in LIMITS.items() if path == k), None)
                part_of = any(path.startswith(k) and path != k for k in LIMITS)
                if top is not None:
                    self.assertLessEqual(n, top, path)
                elif not part_of and n > 1.25 * early[path] and n - early[path] >= 12:
                    grown[path] = (early[path], n)
            self.assertEqual(grown, {}, "kept forever")

    def test_the_event_log_on_disk_stays_small(self):
        from intentqos.metrics import Events
        with Home() as h:
            ev = Events(os.path.join(h.dir, "ev.jsonl"))
            for i in range(20000):
                ev.emit("policy", f"change number {i}: " + "x" * 80)
            files = [os.path.join(h.dir, f) for f in os.listdir(h.dir) if f.startswith("ev.jsonl")]
            self.assertLess(sum(os.path.getsize(f) for f in files), 1_100_000)
            with open(os.path.join(h.dir, "ev.jsonl")) as f:
                rows = [json.loads(line) for line in f]
            self.assertEqual(rows[-1]["seq"], 20000, "the newest are kept")
            with open(os.path.join(h.dir, "ev.jsonl.1")) as f:
                older = [json.loads(line) for line in f]
            self.assertEqual(rows[0]["seq"], older[-1]["seq"] + 1, "and nothing is missing in between")
            self.assertGreater(len(rows) + len(older), 2000, "enough of them to look back")


if __name__ == "__main__":
    unittest.main()
