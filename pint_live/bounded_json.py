"""Bounded JSON transport for encrypted workspaces. No I/O."""
import json
import math
import re

MAX_BYTES = 16 * 1024 * 1024
MAX_DEPTH = 32
MAX_ITEMS = 4_000_000   # Includes keys and container nodes. A real poll reaches MAX_BYTES first.
MAX_TEXT = 64 * 1024
MAX_NUMBER = 64
MIN_INT, MAX_INT = -(1 << 63), (1 << 64) - 1
_STRING_MARK = re.compile(r'["\\]')
_ATOM = re.compile(r'[^ \r\n\t\[\]{},:"]{1,65}')
_SPACE = re.compile(r'[ \t\r\n]+')


class TooLarge(ValueError):
    """Nothing wrong with the content except its size."""


def check(ok):
    if not ok:
        raise ValueError("Invalid workspace data")


def _fits(ok):
    if not ok:
        raise TooLarge("Workspace data over the size limit")


def _text(value):
    check(type(value) is str and len(value) <= MAX_TEXT and
          len(value.encode("utf-8")) <= MAX_TEXT)


def _number(value):
    if type(value) is int:
        check(MIN_INT <= value <= MAX_INT)
    else:
        check(type(value) is float and math.isfinite(value))
    return value


class _Writer:
    """Per-call state. No recursive closure to keep plaintext alive."""

    def __init__(self):
        self.remaining = MAX_ITEMS
        self.out = bytearray()

    def emit(self, part):
        _fits(len(part) <= MAX_BYTES - len(self.out))
        self.out.extend(part)

    def write(self, value, depth):
        self.remaining -= 1
        _fits(self.remaining >= 0)
        kind = type(value)
        if kind is list or kind is dict:
            obj = kind is dict
            check(depth < MAX_DEPTH)
            _fits(len(value) * (2 if obj else 1) <= self.remaining)
            self.emit(b'{' if obj else b'[')
            for i, item in enumerate(value.items() if obj else value):
                if i:
                    self.emit(b',')
                if obj:
                    key, item = item
                    check(type(key) is str)
                    self.write(key, depth + 1)
                    self.emit(b':')
                self.write(item, depth + 1)
            self.emit(b'}' if obj else b']')
            return
        if kind is str:
            _text(value)
        elif value is not None and kind is not bool:
            _number(value)
        self.emit(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))


def encode(tree):
    writer = _Writer()
    try:
        writer.write(tree, 0)
        return bytes(writer.out)
    finally:
        # Drop the staging contents even on partial encoding. No secure erase claim.
        writer.out.clear()


def _preflight(text):
    # Bound tokens and nesting before the standard decoder builds a tree.
    # This pass never accepts a document on its own.
    i = depth = count = 0
    while i < len(text):
        char = text[i]
        if char in ' \t\r\n':
            i = _SPACE.match(text, i).end()
            continue
        i += 1
        if char in ']}':
            depth -= 1
            check(depth >= 0)
            continue
        if char in ',:':
            continue
        count += 1
        check(count <= MAX_ITEMS)
        if char in '[{':
            depth += 1
            check(depth <= MAX_DEPTH)
        elif char == '"':
            start = i
            while True:
                mark = _STRING_MARK.search(text, i, start + 6 * MAX_TEXT + 1)
                check(mark is not None)
                i = mark.end()
                if mark[0] == '"':
                    break
                i += 1
            string, end = json.decoder.scanstring(text, start, True)
            check(i == end)
            _text(string)
        else:
            atom = _ATOM.match(text, i - 1)
            check(atom is not None and atom.end() - (i - 1) <= MAX_NUMBER)
            i = atom.end()
    check(depth == 0)


def _pairs(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


def decode(data):
    check(type(data) is bytes and 0 < len(data) <= MAX_BYTES)
    text = data.decode("utf-8")
    _preflight(text)
    return json.loads(text, object_pairs_hook=_pairs,
                      parse_constant=lambda _: check(False),
                      parse_int=lambda n: _number(int(n)),
                      parse_float=lambda n: _number(float(n)))
