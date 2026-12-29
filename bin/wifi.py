"""Is a phone in the home network? A sleeping iPhone ignores a ping, but it answers the question who has its address (ARP).
The kernel asks that by itself as soon as a packet is to go there; afterwards its neighbour table tells the answer. No root needed.
Phones are recognised by their hardware address (MAC), so it does not matter which IP address the router gives them.
Works only when LoxBerry and phone are in the same network."""
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

EVERY_S = 30
ANSWER_S = 7                  # an entry that has got old is only checked after 5 s
HOLD_S = 600                  # a sleeping iPhone may stay silent for a few minutes
SWEEP_S = 600                 # the whole network is only asked this often, while a phone is missing
MOST = 4                      # hardware addresses per device
PHONE_PORT = 62078            # iPhones and iPads listen here
NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def macs(text):
    """"AA-BB-CC-DD-EE-FF, ..." -> ["aa:bb:cc:dd:ee:ff", ...]; ValueError when something else is in it"""
    out = []
    for part in re.split(r"[\s,;]+", text.strip().lower()):
        if part:
            plain = re.sub(r"[:.-]", "", part)
            if not re.fullmatch(r"[0-9a-f]{12}", plain) or int(plain[:2], 16) & 1 or not int(plain, 16):
                raise ValueError(part)
            mac = ":".join(plain[i:i + 2] for i in range(0, 12, 2))
            if mac not in out:
                out.append(mac)
    if len(out) > MOST:
        raise ValueError("zu viele")
    return out


def private(mac):
    """made up by the device itself, as phones do"""
    return bool(int(mac[:2], 16) & 2)


def knock(ips):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for ip in ips:
            try:
                s.sendto(b"\0", (ip, 5353))
            except OSError:
                pass


def parse(text):
    """output of "ip neigh" -> {hardware address: IP address} of those that have just answered"""
    out = {}
    for line in text.splitlines():
        m = re.match(r"(\S+) .*\blladdr ([0-9a-f:]{17})\b.* REACHABLE\s*$", line)
        if m:
            out[m[2]] = m[1]
    return out


def look(ips):
    """asks the addresses -> {hardware address: IP address}. The table is read twice: an answer from a moment before may expire while waiting"""
    knock(ips)
    out = answered()
    time.sleep(ANSWER_S)
    return dict(out, **answered())


def _ip(*args):
    ip = shutil.which("ip", path=os.environ.get("PATH", "") + ":/usr/sbin:/sbin")
    if not ip:
        raise OSError("Programm ip fehlt")
    return subprocess.run([ip, "-4", *args], capture_output=True, text=True, timeout=10, check=True).stdout


def answered():
    return parse(_ip("neigh", "show"))


def hosts(own, prefix):
    """all other addresses of the home network, at most 254. Nothing is ever sent to the outside"""
    ip = ipaddress.ip_address(own)
    if not any(ip in n for n in NETS):
        return []
    return [str(x) for x in ipaddress.ip_network("%s/%d" % (own, max(24, prefix)), strict=False).hosts() if x != ip]


def network():
    """addresses of the network with the way to the internet, not those of containers"""
    route = _ip("route", "show", "default").split()
    if "dev" not in route:
        return []
    m = re.search(r"\binet ([\d.]+)/(\d+)", _ip("-o", "addr", "show", "dev", route[route.index("dev") + 1], "scope", "global"))
    return hosts(m[1], int(m[2])) if m else []


def phones(ips):
    """those of the addresses that behave like an iPhone or iPad"""
    def ask(ip):
        try:
            with socket.create_connection((ip, PHONE_PORT), 3):
                return True
        except OSError:
            return False
    with ThreadPoolExecutor(32) as p:
        return {ip for ip, yes in zip(ips, p.map(ask, ips)) if yes}


if __name__ == "__main__":
    print(json.dumps({"hosts": len(network()), "answered": len(answered())}))
