"""Type a shell script into the router's serial console verbatim (a quoted here-document, so nothing is expanded
or escaped on the way), run it, and print its output up to an end marker.
usage: sendscript.py SOCK SCRIPT [timeout]"""
import re, socket, sys, time

sock, path = sys.argv[1], sys.argv[2]
timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 120
s = socket.socket(socket.AF_UNIX); s.connect(sock); s.settimeout(0.3)


def drain(t=0.5):
    out, end = b"", time.time() + t
    while time.time() < end:
        try:
            out += s.recv(65536)
        except socket.timeout:
            pass
    return out


s.sendall(b"\x03\n"); got = drain(1.5)
for _ in range(20):                       # a console just after boot needs Enter before it has a shell
    if b"root@" in got:
        break
    s.sendall(b"\n"); got = drain(1.5)
s.sendall(b"stty -echo 2>/dev/null; cat > /tmp/rig-step.sh <<'RIGEOF'\n")
for line in open(path, encoding="utf-8").read().splitlines():
    s.sendall(line.encode() + b"\n"); time.sleep(0.05); drain(0.02)
s.sendall(b"RIGEOF\n"); drain(0.8)
s.sendall(b"sh /tmp/rig-step.sh; echo RIG-EXIT=$?; stty echo 2>/dev/null\n")
buf, t0 = b"", time.time()
while time.time() - t0 < timeout:
    try:
        buf += s.recv(65536)
    except socket.timeout:
        pass
    m = re.search(rb"RIG-EXIT=(\d+)", buf)
    if m:
        text = buf.decode("utf-8", "replace")
        text = text.split("rig-step.sh; echo RIG-EXIT=$?", 1)[-1]
        print(re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text).strip())
        sys.exit(int(m.group(1)))
print(buf.decode("utf-8", "replace")[-2000:]); print("TIMEOUT"); sys.exit(99)
