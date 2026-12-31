"""Somebody who answers DNS queries at the given addresses, for the networks of the lab that let no ping through (IQ_REFLECTORS=dns). What
the answer says does not matter to the engine, only when it comes.

    python3 -m testbed.names 203.0.113.11 203.0.113.12      (inside the servers' namespace)
"""
from __future__ import annotations

import select
import socket
import sys


def main(addresses: list[str]) -> None:
    socks = []
    for a in addresses:
        socks.append(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        socks[-1].bind((a, 53))
    while True:
        for s in select.select(socks, [], [])[0]:
            q, who = s.recvfrom(600)
            if len(q) >= 12:
                s.sendto(q[:2] + bytes([q[2] | 0x80, 0x83]) + q[4:], who)           # no such name


if __name__ == "__main__":
    main(sys.argv[1:])
