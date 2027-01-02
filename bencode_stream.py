from __future__ import annotations


class BencodeError(ValueError):
    pass


class Reader:
    def __init__(self, stream):
        self.stream = stream

    def _byte(self):
        value = self.stream.read(1)
        if not value:
            raise BencodeError("Unexpected end of bencode")
        return value

    def _read_until(self, stop):
        data = bytearray()
        while True:
            value = self._byte()
            if value == stop:
                return bytes(data)
            data.extend(value)

    def _length(self):
        raw = self._read_until(b":")
        if not raw or not raw.isdigit():
            raise BencodeError("Invalid byte-string length")
        return int(raw)

    def string(self):
        return self.stream.read(self._length())

    def integer(self):
        if self._byte() != b"i":
            raise BencodeError("Invalid integer prefix")
        raw = self._read_until(b"e")
        try:
            return int(raw)
        except ValueError as exc:
            raise BencodeError("Invalid integer") from exc

    def skip_string(self):
        length = self._length()
        self.stream.seek(length, 1)

    def skip(self):
        token = self._byte()
        if token == b"i":
            self._read_until(b"e")
        elif token == b"l":
            while self._byte() != b"e":
                self.stream.seek(-1, 1)
                self.skip()
        elif token == b"d":
            while self._byte() != b"e":
                self.stream.seek(-1, 1)
                self.skip_string()
                self.skip()
        elif token and token.isdigit():
            self.stream.seek(-1, 1)
            self.skip_string()
        else:
            raise BencodeError(f"Unknown bencode token {token!r}")


def _read_path(reader):
    parts = []
    while True:
        token = reader._byte()
        if token == b"e":
            return "/".join(parts)
        if token == b"l":
            parts.append(_read_path(reader))
            continue
        if not token.isdigit():
            raise BencodeError("Invalid path string")
        reader.stream.seek(-1, 1)
        parts.append(reader.string().decode("utf-8", "replace"))


def _read_file_entry(reader):
    length = 0
    path = ""
    while True:
        token = reader._byte()
        if token == b"e":
            return path, length
        reader.stream.seek(-1, 1)
        key = reader.string()
        if key == b"length":
            length = reader.integer()
        elif key == b"path":
            if reader._byte() != b"l":
                raise BencodeError("path is not a list")
            path = _read_path(reader)
        else:
            reader.skip()


def _read_files(reader):
    files = []
    while True:
        token = reader._byte()
        if token == b"e":
            return files
        if token != b"d":
            raise BencodeError("File entry is not a dictionary")
        files.append(_read_file_entry(reader))


def _read_info(reader):
    name = ""
    single_length = None
    files = None
    while True:
        token = reader._byte()
        if token == b"e":
            break
        reader.stream.seek(-1, 1)
        key = reader.string()
        if key == b"name":
            name = reader.string().decode("utf-8", "replace")
        elif key == b"name.utf-8":
            name = reader.string().decode("utf-8", "replace")
        elif key == b"length":
            single_length = reader.integer()
        elif key == b"files":
            if reader._byte() != b"l":
                raise BencodeError("files is not a list")
            files = _read_files(reader)
        else:
            reader.skip()
    if files is None:
        if single_length is None:
            raise BencodeError("Torrent info has neither length nor files")
        files = [(name, single_length)]
    return name, files


def piece_length(path):
    with open(path, "rb") as stream:
        reader = Reader(stream)
        for name in (b"info", b"piece length"):
            if reader._byte() != b"d":
                raise BencodeError("Torrent must be a dictionary")
            while reader.string() != name:
                reader.skip()
        return reader.integer()


def read_torrent(path):
    with open(path, "rb") as stream:
        reader = Reader(stream)
        if reader._byte() != b"d":
            raise BencodeError("Torrent must be a dictionary")
        info = None
        while True:
            token = reader._byte()
            if token == b"e":
                break
            reader.stream.seek(-1, 1)
            key = reader.string()
            if key == b"info":
                if reader._byte() != b"d":
                    raise BencodeError("info is not a dictionary")
                info = _read_info(reader)
            else:
                reader.skip()
    if info is None:
        raise BencodeError("Torrent has no info dictionary")
    return info
