import hashlib
import io
import json
import os
import socket
import struct
import tempfile
import threading
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import sg_worker

BLOCK = 1000
BLOCKS = 9


class Files:
    def __init__(self, sizes):
        self.sizes = sizes

    def file_size(self, index):
        return self.sizes[index]

    def file_offset(self, index):
        return sum(self.sizes[:index])

    def file_path(self, index):
        return f"book-{index}"


class Info:
    def __init__(self, _path):
        self.sizes = [2500, 4200, 1900]

    def files(self):
        return Files(self.sizes)

    def num_files(self):
        return len(self.sizes)

    def piece_length(self):
        return BLOCK

    def num_pieces(self):
        return BLOCKS

    def piece_size(self, piece):
        return min(BLOCK, sum(self.sizes) - piece * BLOCK)


class Handle:
    def __init__(self, params, world):
        self.params, self.world = params, world
        self.loaded = 0
        self.starts = 0
        self.wanted = [piece for piece, rank in enumerate(params.piece_priorities) if rank]
        self.load = sum(params.ti.piece_size(piece) for piece in self.wanted)

    def set_piece_deadline(self, piece, _milliseconds):
        self.world["deadlines"].append(piece)

    def pause(self):
        pass

    def resume(self):
        self.starts += 1

    def status(self):
        stops_at = self.world["stops_at"]
        step = self.world["step"]
        if stops_at is None or self.loaded < stops_at or self.starts > self.world["starts_needed"]:
            self.loaded = min(self.load, self.loaded + step)
        if self.loaded == self.load:
            self.write()
        return types.SimpleNamespace(total_wanted_done=self.loaded)

    def have_piece(self, piece):
        return piece in self.wanted and self.loaded == self.load

    def write(self):
        for index, size in enumerate(self.params.ti.sizes):
            (Path(self.params.save_path) / f"book-{index}").write_bytes(text_of(index, size))


def text_of(index, size):
    return bytes((index * 31 + at) % 251 for at in range(size))


def libtorrent(world):
    class Session:
        def __init__(self, settings):
            world["settings"] = settings

        def add_torrent(self, params):
            world["handle"] = Handle(params, world)
            return world["handle"]

        def remove_torrent(self, *_args):
            pass

        def pause(self):
            pass

    flags = types.SimpleNamespace(auto_managed=1, paused=2)
    return types.SimpleNamespace(
        torrent_info=Info, session=Session, torrent_flags=flags,
        storage_mode_t=types.SimpleNamespace(storage_mode_sparse=1),
        add_torrent_params=lambda: types.SimpleNamespace(flags=1),
        options_t=types.SimpleNamespace(delete_files=1),
    )


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Ranges(unittest.TestCase):
    def run_range(self, offset, length, stall=0, timeout=3600, **world):
        world = {"stops_at": None, "starts_needed": 0, "step": 300, "deadlines": [], **world}
        clock = Clock()
        events = []
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            out = types.SimpleNamespace(buffer=io.BytesIO())
            fake_time = types.SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep, time=lambda: clock.now)
            request = {"manifest": b"x", "index": 2, "offset": offset, "length": length, "timeout": timeout, "stall_seconds": stall}
            with patch.dict("sys.modules", libtorrent=libtorrent(world)), patch.object(sg_worker, "time", fake_time), \
                    patch.object(sg_worker, "emit", lambda event, **fields: events.append((event, fields))), \
                    patch.object(sg_worker.sys, "stdout", out):
                code = sg_worker._run_range(request, work, {"signal": None})
        return code, events, out.buffer.getvalue(), world

    def test_only_the_blocks_of_the_book_are_loaded(self):
        code, events, data, world = self.run_range(600, 1500)
        self.assertEqual(code, 0)
        self.assertEqual(world["handle"].params.piece_priorities, [0, 0, 0, 7, 7, 0, 0, 0, 0])
        self.assertEqual(data, text_of(1, 4200)[600:2100])
        self.assertEqual(sorted(world["deadlines"]), [3, 4])

    def test_the_progress_moves_before_the_block_is_complete(self):
        _, events, _, _ = self.run_range(600, 300, step=50)
        done = [fields["done"] for event, fields in events if event == "progress"]
        self.assertGreater(len(set(done)), 5)
        self.assertEqual(done, sorted(done))
        self.assertLess(done[-2], 300)

    def test_a_transfer_that_stands_still_gets_a_fresh_start(self):
        code, _, data, world = self.run_range(600, 1500, stall=300, stops_at=900, starts_needed=1)
        self.assertEqual((code, len(data)), (0, 1500))
        self.assertGreaterEqual(world["handle"].starts, 2)

    def test_slow_loading_inside_one_block_is_not_silence(self):
        code, _, data, world = self.run_range(600, 300, stall=5, step=1)
        self.assertEqual((code, len(data)), (0, 300))
        self.assertEqual(world["handle"].starts, 1)

    def test_silence_ends_the_transfer(self):
        code, events, data, world = self.run_range(600, 300, stall=60, stops_at=0, starts_needed=99)
        self.assertEqual((code, data), (125, b""))
        self.assertEqual(events[-1][1]["kind"], "stalled")
        self.assertEqual(world["handle"].starts, 1)

    def test_the_disk_queue_holds_more_than_the_default(self):
        _, _, _, world = self.run_range(0, 100)
        self.assertGreaterEqual(world["settings"]["max_queued_disk_bytes"], 16 * 1024**2)


class Tracker(threading.Thread):
    def __init__(self, drop=0, refuse=False):
        super().__init__(daemon=True)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.settimeout(20)
        self.drop, self.refuse = drop, refuse
        self.sessions, self.sizes = [], []

    @property
    def address(self):
        return self.socket.getsockname()

    def run(self):
        while True:
            try:
                data, sender = self.socket.recvfrom(4096)
            except OSError:
                return
            if self.drop:
                self.drop -= 1
                continue
            head, action, ticket = data[:8], struct.unpack("!i", data[8:12])[0], data[12:16]
            if self.refuse:
                self.socket.sendto(struct.pack("!i", 3) + ticket + b"no", sender)
            elif action == 0:
                self.sessions.append(os.urandom(8))
                self.socket.sendto(struct.pack("!i", 0) + b"xxxx" + bytes(8), sender)
                self.socket.sendto(struct.pack("!i", 0) + ticket + self.sessions[-1], sender)
            elif head == self.sessions[-1]:
                names = [data[at : at + 20] for at in range(16, len(data), 20)]
                self.sizes.append(len(names))
                rows = b"".join(struct.pack("!iii", name[0], name[1], name[2]) for name in names)
                self.socket.sendto(struct.pack("!i", 2) + ticket + rows, sender)


class Seeds(unittest.TestCase):
    def count(self, names, **tracker):
        server = Tracker(**tracker)
        server.start()
        self.addCleanup(server.socket.close)
        events = []
        out = types.SimpleNamespace(buffer=io.BytesIO())
        with tempfile.TemporaryDirectory() as folder, patch.object(sg_worker, "TRACKER", server.address), \
                patch.object(sg_worker, "_public_address", lambda host, port, family: host), \
                patch.object(sg_worker, "TRACKER_WAIT", 0.3), patch.object(sg_worker.sys, "stdout", out), \
                patch.object(sg_worker, "emit", lambda event, **fields: events.append((event, fields))):
            code = sg_worker._run_seeds({"hashes": b"".join(names), "timeout": 60}, Path(folder), {"signal": None})
        return code, events, out.buffer.getvalue(), server

    def names(self, count):
        return [hashlib.sha1(str(at).encode()).digest() for at in range(count)]

    def test_each_release_gets_its_own_counts(self):
        names = self.names(150)
        code, _, data, server = self.count(names)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(data), {name.hex(): [name[0], name[1], name[2]] for name in names})
        self.assertEqual(server.sizes, [70, 70, 10])
        self.assertEqual(len(server.sessions), 1)

    def test_a_lost_answer_is_asked_again(self):
        code, _, data, _ = self.count(self.names(3), drop=2)
        self.assertEqual((code, len(json.loads(data))), (0, 3))

    def test_a_tracker_that_refuses_gives_an_error_and_no_counts(self):
        code, events, data, _ = self.count(self.names(3), refuse=True)
        self.assertEqual((code, data), (1, b""))
        self.assertEqual(events[-1][1]["kind"], "transfer")

    def request(self, head, blob):
        raw = json.dumps({"v": 1, "mode": "seeds", "timeout": 60, **head}).encode() + b"\n" + blob
        with patch.object(sg_worker.sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(raw))):
            return sg_worker._request()

    def test_the_request_holds_whole_names_only(self):
        blob = b"".join(self.names(2))
        self.assertEqual(self.request({"count": 2}, blob)["hashes"], blob)
        for head in ({"count": 3}, {"count": 0}, {"count": sg_worker.MAX_RELEASES + 1}, {}):
            with self.subTest(head), self.assertRaises(ValueError):
                self.request(head, blob)

    def test_counting_takes_no_place_of_a_transfer(self):
        raw = json.dumps({"v": 1, "mode": "seeds", "timeout": 60, "count": 1}).encode() + b"\n" + self.names(1)[0]
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, SWARMHOLLER_WORKER_TMP=folder), \
                patch.object(sg_worker, "_sweep_stale"), patch.object(sg_worker, "_acquire_slot") as slot, \
                patch.object(sg_worker, "_run", return_value=0), redirect_stderr(io.StringIO()), \
                patch.object(sg_worker.sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(raw))):
            self.assertEqual(sg_worker.main(), 0)
        slot.assert_not_called()


class Places(unittest.TestCase):
    def setUp(self):
        self.held, self.free = set(), 1024 ** 3
        lock = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=self.flock)
        folder = tempfile.TemporaryDirectory()
        self.root = folder.name
        self.streams = []
        self.addCleanup(folder.cleanup)
        self.addCleanup(lambda: [stream.close() for stream in self.streams])
        for context in (patch.dict("sys.modules", fcntl=lock), patch.object(sg_worker, "_free_memory", lambda: self.free)):
            self.enterContext(context)

    def flock(self, number, _how):
        name = os.fstat(number).st_ino
        if name in self.held:
            raise BlockingIOError("held")
        self.held.add(name)

    def take(self):
        self.streams.append(sg_worker._acquire_slot(self.root))

    def test_four_transfers_have_a_place_and_the_fifth_is_told_to_wait(self):
        for _ in range(4):
            self.take()
        with self.assertRaisesRegex(RuntimeError, "worker is busy"):
            self.take()

    def test_with_little_memory_only_two_have_a_place(self):
        self.free = sg_worker.MEMORY_FOR_MORE - 1
        self.take()
        self.take()
        with self.assertRaisesRegex(RuntimeError, "worker is busy"):
            self.take()
        self.free = sg_worker.MEMORY_FOR_MORE
        self.take()


class Memory(unittest.TestCase):
    def test_the_free_memory_is_read_in_bytes_and_unknown_is_none(self):
        with tempfile.TemporaryDirectory() as folder:
            told = Path(folder, "meminfo")
            told.write_text("MemTotal:  972800 kB\nMemFree:  46312 kB\nMemAvailable:  480512 kB\n", encoding="ascii")
            self.assertEqual(sg_worker._free_memory(told), 480512 * 1024)
            told.write_text("MemTotal:  972800 kB\n", encoding="ascii")
            self.assertEqual([sg_worker._free_memory(told), sg_worker._free_memory(Path(folder, "none"))], [0, 0])


if __name__ == "__main__":
    unittest.main()
