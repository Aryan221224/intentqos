# Security

What IntentQoS protects, against whom, how it is checked, and what is still open. Written for a reviewer who wants to
try it: every claim below names the code, and most have an attack that you can run yourself.

## What is worth protecting

| | Why |
|---|---|
| Control of the home's line | whoever holds the router key can pause devices, take the bandwidth, switch the shaping off |
| What people do at home | which device is on, which kind of app runs, when nobody is home |
| The router itself | it is root on a device that sees all traffic |
| The operator's reach into many homes | one signed instruction can change thousands of routers |

Assumed attackers: another device on the home network (a hijacked camera, a guest), a page open in somebody's browser, a
person on the path between router and operator, a stolen operator key, a copy of the kit in the wrong hands. Not covered:
somebody with a screwdriver, and a compromised OpenWrt or kernel underneath us.

## How it is done

| Boundary | Protection | Code |
|---|---|---|
| Home network → router page and API | The router key is **never sent**. A browser proves it against a one-time challenge and signs every later request with a key derived from that; programs sign every request (HMAC-SHA256 over method, path, body, time and nonce). A captured request cannot be changed, repeated or used for another call | `intentqos/apiauth.py`, `api.py` |
| Test Kit → router | A key of its own that opens the test calls only and expires after a week; it cannot read the household's data or change settings | `apiauth.py`, `kit/auth.go` |
| Kit programs ↔ operator console, first contact | The six-digit PIN is proved with SRP-6a (RFC 5054, 3072 bits) and never sent. Both proofs cover the TLS certificate each side sees, so a fake console learns nothing and a relay is noticed. Five wrong PINs lock the device out, twenty an hour lock pairing for all | `intentqos/srp.py`, `kit/srp.go`, `controller/kit.py` |
| Router → operator | Outbound HTTPS only, checked against the operator's CA; every request signed with the device's own secret, with a time and a nonce | `intentqos/agent.py`, `controller/security.py` |
| Operator → router | Settings, models, software and orders carry an Ed25519 signature, the number of the one gateway they are for, a counter that only grows and a short expiry. Models can ask for k of n release keys. Unsigned, stale, replayed or misdirected: refused and logged | `intentqos/release.py`, `ed25519.py` |
| New software on the router | Checked (signature, hash, size), then **tried, not trusted**: it has to answer and really shape traffic three times in a row, otherwise the old version comes back by itself, also after a power cut | `intentqos/trial.sh`, `remote.py` |
| Remote care | A restart waits for the end of a call; logs leave the home only with consent and without device names, passwords, visited names and full addresses; every access is written down and visible to the household | `remote.py`, `controller/core.py` |
| A slow or hostile client | TLS handshakes run in the connection's own thread, silent connections are closed, connections are limited per address, bodies are limited in size | `intentqos/httpd.py` |
| A web page of somebody else | Writes need JSON and a signature, so a foreign form cannot make one; the console refuses names that are not its own (DNS rebinding); cookies are HttpOnly and SameSite=Strict | `api.py`, `controller/server.py` |
| Hijacked devices at home | Optional guard: connections to networks on two public lists of criminal infrastructure are blocked and the household hears which device tried. The lists are checked before use and can never block the home or more than a sliver of the internet | `intentqos/guard.py` |

## Privacy

* Packets: at most the first 96 bytes are looked at, headers only; no names, no web addresses, no DNS questions, no
  content. With the counter inside the kernel not even headers are copied.
* App names come from who owns the server's address (public routing data), not from reading traffic.
* What leaves the home is chosen by the household: *basic* (totals only), *standard* (devices), *diagnostic* (flows,
  for an hour at most). Whether anybody is home, questions asked and the diary of the day never leave the router.
* The router itself asks four public name servers (1.1.1.1, 8.8.8.8, 9.9.9.9, 208.67.220.220; `reflectors` in its settings)
  for the delay: a ping, or, where the network lets none through, the name `localhost` or a connection that it drops at once.
  They learn that a router at this address is switched on, and nothing about the home.
* Fleet statistics are sent as two secret shares and released only as totals of five homes or more
  (`intentqos/privagg.py`).

## Check it yourself

```
python3 scripts/security_check.py --router http://192.168.1.1:8080 --key XXXX-XXXX-XXXX-XXXX
python3 scripts/security_check.py --console https://192.168.1.20:8443
python3 -m unittest tests.test_security tests.test_security_check tests.test_web_auth
python3 scripts/sbom.py            # parts list (CycloneDX 1.6) of everything shipped or installed
```

`security_check.py` tries to break in the way another device at home could (no key, repeated and changed requests, the test
key used for something else, oversized and broken requests, files outside the web folder, DNS rebinding, old TLS versions,
PIN guessing, silent connections) and says what held. It changes nothing in the home. On 30 December 2026 all eighteen attacks
on an emulated OpenWrt One and on the kit's Operator Console were stopped ([the output](test-results/security-check.txt)).

## What is still open

* **The router's page is plain HTTP on the home network**, as on most routers. The key and the session cannot be taken from
  it, and requests cannot be changed, but another device on the same cable or an open Wi-Fi can *read* what the page shows.
  HTTPS would need a certificate browsers trust, which a home router cannot get by itself.
* **The engine runs as root**, because `tc`, `nftables` and raw sockets need it. A product would split off a small
  privileged helper.
* **Keys in files.** The operator's release key is a file on the console computer; a product keeps it in an HSM. Staff
  sign-in has no second factor.
* **The kit's settings file contains the team's router and Wi-Fi passwords.** Keep a built kit inside the team.
* The programs for Windows are not signed.
* Nobody from outside has audited this code. Static analysis (`bandit`, `govulncheck`) and the attacks above are what has
  been done.
