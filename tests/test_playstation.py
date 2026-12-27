"""Asking a PlayStation whether it is on (bridge/playstation.py), against a stand-in console.

Run: python3 -m unittest tests/test_playstation.py
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))
import playstation  # noqa: E402

ON = b"HTTP/1.1 200 Ok\nhost-id:AB12\nhost-type:PS5\nhost-name:x\n"
REST = b"HTTP/1.1 620 Server Standby\nhost-id:CD34\nhost-type:PS5\n"


class Console(asyncio.DatagramProtocol):
    def __init__(self, *answers):
        self.answers, self.asked = answers, []

    def connection_made(self, link):
        self.link = link

    def datagram_received(self, data, addr):
        self.asked.append(data)
        for a in self.answers:
            self.link.sendto(a, addr)


def ask(ids, *answers):
    async def go():
        loop = asyncio.get_running_loop()
        console = Console(*answers)
        link, _ = await loop.create_datagram_endpoint(lambda: console, local_addr=("127.0.0.1", 0))
        port = link.get_extra_info("sockname")[1]
        make = loop.create_datagram_endpoint

        async def local(factory, **kw):
            out, proto = await make(factory, local_addr=("127.0.0.1", 0))

            class Wire:
                def sendto(self, data, addr): out.sendto(data, ("127.0.0.1", port))
                def close(self): out.close()
            return Wire(), proto
        with patch.object(loop, "create_datagram_endpoint", local):
            got = await playstation.awake(ids, "192.0.2.5", seconds=0.1, tries=2)
        link.close()
        return got, console.asked
    return asyncio.run(go())


class PlayStationTests(unittest.TestCase):
    def test_on_rest_and_silent(self):
        self.assertIs(ask(["ab12"], ON, REST)[0], True)
        self.assertIs(ask(["CD34"], ON, REST)[0], False)     # the other console being on is no matter
        self.assertIsNone(ask(["EF56"], ON, REST)[0])
        self.assertIs(ask(["AB12", "CD34"], ON, REST)[0], True)
        self.assertIsNone(ask(["CD34", "EF56"], REST)[0])

    def test_it_only_asks(self):
        for data in ask(["AB12"], ON)[1]:
            self.assertTrue(data.startswith(b"SRCH "))

    def test_other_answers_are_ignored(self):
        for junk in (b"", b"\xff\xfe", b"HTTP/1.1", b"HTTP/1.1 200 Ok\n", b"NOTIFY * HTTP/1.1\nhost-id:AB12"):
            self.assertIn(playstation.parse(junk), (None,))


if __name__ == "__main__":
    unittest.main()
