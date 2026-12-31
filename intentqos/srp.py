"""SRP-6a: prove a short PIN to each other without ever sending it (RFC 5054, RFC 2945).

The kit's programs pair with the Operator Console using the six digits on its screen. Sending those digits, even
inside TLS, is not safe at that moment: the program does not know the console's certificate yet, so a fake console
on the home network could take the PIN and pass it on. With SRP a listener or a fake console learns nothing it
could test PINs against later; it gets one guess per attempt, and wrong attempts are counted and locked.

Both proofs also cover the TLS certificate each side sees. A relay that sits between the two shows the program its
own certificate, so the proofs do not match and pairing stops before anything secret is sent.

`Server` runs in the controller (controller/kit.py), `Client` is the reference for the Go programs (kit/srp.go);
tests/test_security.py checks both against the published RFC 5054 vector. Standard library only.
"""
from __future__ import annotations

import hashlib
import hmac
import os

IDENTITY = "intentqos-kit"


class Group:
    """An SRP group (safe prime N, generator g) with its hash."""

    def __init__(self, N: int, g: int, hash_=hashlib.sha256):
        self.N, self.g, self.hash = N, g, hash_
        self.size = (N.bit_length() + 7) // 8
        self.k = self.H(self.pad(N), self.pad(g))

    def pad(self, x: int) -> bytes:
        return x.to_bytes(self.size, "big")

    def H(self, *parts: bytes) -> int:
        h = self.hash()
        for p in parts:
            h.update(p)
        return int.from_bytes(h.digest(), "big")

    def x(self, salt: bytes, identity: str, password: str) -> int:
        inner = self.hash(f"{identity}:{password}".encode()).digest()
        return self.H(salt, inner)

    def u(self, A: int, B: int) -> int:
        return self.H(self.pad(A), self.pad(B))

    def client_secret(self, B: int, a: int, x: int, u: int) -> int:
        return pow((B - self.k * pow(self.g, x, self.N)) % self.N, a + u * x, self.N)

    def server_secret(self, A: int, b: int, v: int, u: int) -> int:
        return pow(A * pow(v, u, self.N) % self.N, b, self.N)


# the 3072-bit MODP group (RFC 3526 group 15) with g = 5, as in RFC 5054
PAIRING = Group(int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B"
    "302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7EDEE386BFB5A899FA5AE9F24117C4B1FE6"
    "49286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB9ED529077096966D"
    "670C354E4ABC9804F1746C08CA18217C32905E462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
    "3995497CEA956AE515D2261898FA051015728E5A8AAAC42DAD33170D04507A33A85521ABDF1CBA64ECFB850458DBEF0A8AEA71575D060C7D"
    "B3970F85A6E1E4C7ABF5AE8CDB0933D71E8C94E04A25619DCEE3D2261AD2EE6BF12FFA06D98A0864D87602733EC86A64521F2B18177B200C"
    "BBE117577A615D6C770988C0BAD946E208E24FA074E5AB3143DB5BFCE0FD108E4B82D120A93AD2CAFFFFFFFFFFFFFFFF", 16), 5)


def _proof(key: bytes, who: bytes, *parts: bytes) -> bytes:
    h = hmac.new(key, who, hashlib.sha256)
    for p in parts:
        h.update(len(p).to_bytes(4, "big") + p)
    return h.digest()


def message_mac(key: bytes, purpose: str, body: bytes) -> str:
    """Authenticates what is sent after the exchange with the session key both sides now share."""
    return _proof(key, purpose.encode(), body).hex()


class Server:
    def __init__(self, pin: str, group: Group = PAIRING):
        self.G = group
        self.salt = os.urandom(16)
        self.v = pow(group.g, group.x(self.salt, IDENTITY, pin), group.N)
        self.b = int.from_bytes(os.urandom(32), "big")
        self.B = (group.k * self.v + pow(group.g, self.b, group.N)) % group.N
        self.A = 0
        self.K: bytes | None = None

    def begin(self, A: int) -> None:
        G = self.G
        if not 0 < A < G.N:                      # 0 or a multiple of N would fix the shared secret at 0
            raise ValueError("bad public value")
        self.A = A
        S = G.server_secret(A, self.b, self.v, G.u(A, self.B))
        self.K = hashlib.sha256(G.pad(S)).digest()

    def check(self, m1: bytes, cert_fp: bytes) -> bool:
        """The program's proof: it knows the PIN and saw exactly this certificate."""
        want = _proof(self.K, b"client", self.salt, self.G.pad(self.A), self.G.pad(self.B), cert_fp)
        return hmac.compare_digest(want, m1 or b"")

    def proof(self, m1: bytes) -> bytes:
        return _proof(self.K, b"server", m1)


class Client:
    def __init__(self, pin: str, group: Group = PAIRING):
        self.G, self.pin = group, pin
        self.a = int.from_bytes(os.urandom(32), "big")
        self.A = pow(group.g, self.a, group.N)
        self.B, self.salt, self.K, self.m1 = 0, b"", None, b""

    def answer(self, salt: bytes, B: int) -> None:
        G = self.G
        if not 0 < B < G.N:
            raise ValueError("bad public value")
        self.salt, self.B = salt, B
        S = G.client_secret(B, self.a, G.x(salt, IDENTITY, self.pin), G.u(self.A, B))
        self.K = hashlib.sha256(G.pad(S)).digest()

    def proof(self, cert_fp: bytes) -> bytes:
        self.m1 = _proof(self.K, b"client", self.salt, self.G.pad(self.A), self.G.pad(self.B), cert_fp)
        return self.m1

    def check(self, m2: bytes) -> bool:
        return hmac.compare_digest(_proof(self.K, b"server", self.m1), m2 or b"")
