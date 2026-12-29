"""Is an iPhone in the home network? A sleeping iPhone ignores a ping, but it answers the question who has its address (ARP).
The kernel asks that by itself as soon as a packet is to go there; afterwards its neighbour table tells the answer. No root needed.
Works only when LoxBerry and iPhone are in the same network."""
import ipaddress
import os
import re
import shutil
import socket
import subprocess

EVERY_S = 30
ANSWER_S = 7                  # an entry that has got old is only checked after 5 s
HOLD_S = 600                  # a sleeping iPhone may stay silent for a few minutes
NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def address(text):
    """IPv4 address of a home network, otherwise None: nothing is ever sent to the outside"""
    try:
        ip = ipaddress.IPv4Address(text)
    except ValueError:
        return None
    return str(ip) if any(ip in n for n in NETS) else None


def knock(ips):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for ip in ips:
            try:
                s.sendto(b"\0", (ip, 5353))
            except OSError:
                pass


def parse(text):
    """output of "ip neigh" -> {address: hardware address} of those that have just answered"""
    out = {}
    for line in text.splitlines():
        m = re.match(r"(\S+) .*\blladdr ([0-9a-f:]{17})\b.* REACHABLE\s*$", line)
        if m:
            out[m[1]] = m[2]
    return out


def answered():
    ip = shutil.which("ip", path=os.environ.get("PATH", "") + ":/usr/sbin:/sbin")
    if not ip:
        raise OSError("Programm ip fehlt")
    return parse(subprocess.run([ip, "-4", "neigh", "show"], capture_output=True, text=True, timeout=10, check=True).stdout)
