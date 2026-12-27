"""Is a PlayStation on? Asked on the home network, so couch-tv never opens over a game.

A Samsung does not tell the network which HDMI input is on screen: a game looks the same as Samsung's
own home (nothing on screen). The console itself does say whether it is on: it answers the status
question that PlayStation's own remote apps send ("200" on, "620" rest mode). This only asks. It
never wakes, pairs with or controls the console, and the answer (which carries the console's name
and id) is never logged.
"""
import asyncio

# (UDP port, protocol version): PS5, then PS4
ASK = ((9302, "00030010"), (987, "00020020"))


def parse(data):
    """(host id, awake) from one answer, or None for anything else. awake is None when unclear."""
    lines = data.decode("utf-8", "replace").replace("\r", "").split("\n")
    first = lines[0].split()
    if len(first) < 2 or not first[0].startswith("HTTP/"):
        return None
    fields = dict((k.strip().lower(), v.strip()) for k, _, v in (ln.partition(":") for ln in lines[1:]) if v)
    host = fields.get("host-id", "").upper()
    return (host, {"200": True, "620": False}.get(first[1])) if host else None


class _Listen(asyncio.DatagramProtocol):
    def __init__(self, wanted):
        self.wanted, self.found, self.all = wanted, {}, asyncio.Event()

    def datagram_received(self, data, addr):
        got = parse(data)
        if got and got[0] in self.wanted:
            self.found[got[0]] = got[1]
            if len(self.found) == len(self.wanted):
                self.all.set()

    def error_received(self, exc):
        pass


async def awake(host_ids, near, seconds=1.0, tries=3):
    """True when any of these consoles is on, False when all of them say rest mode, None when that is
    not known (a console that is fully off, or unplugged, does not answer). near: the TV's address,
    for the home network's own broadcast address."""
    wanted = {str(h).upper() for h in host_ids}
    to = ["255.255.255.255"] + ([near.rsplit(".", 1)[0] + ".255"] if near and near.count(".") == 3 else [])
    try:
        link, heard = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _Listen(wanted), local_addr=("0.0.0.0", 0), allow_broadcast=True)
    except OSError:
        return None
    try:
        for _ in range(tries):
            for port, version in ASK:
                for host in to:
                    try:
                        link.sendto(f"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:{version}\n".encode(), (host, port))
                    except OSError:
                        pass
            try:
                await asyncio.wait_for(heard.all.wait(), seconds)
                break
            except asyncio.TimeoutError:
                if any(heard.found.values()):
                    break
    finally:
        link.close()
    if any(heard.found.values()):
        return True
    if len(heard.found) == len(wanted) and all(v is False for v in heard.found.values()):
        return False
    return None
