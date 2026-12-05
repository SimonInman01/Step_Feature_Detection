"""ISO 10303-21 (STEP physical file) reader.

Reads the DATA section into a table of raw records and parses each record's
arguments on demand. Handles simple and complex (multi-supertype) entities.
Standard library only, so it runs anywhere Python 3.8+ does.

Parsed values:
    #123            -> Ref(123)
    'text'          -> str
    .ENUM.          -> Enum('ENUM')
    1.5, 2, 1.E-3   -> float / int
    $  *            -> None / '*'
    (a, b)          -> list
    TYPE(args)      -> Typed('TYPE', [args])   (typed parameter, e.g. LENGTH_MEASURE(1.))
"""
import re

__all__ = ["Ref", "Enum", "Typed", "Entity", "StepFile", "read"]


class Ref(int):
    __slots__ = ()

    def __repr__(self):
        return "#%d" % int(self)


class Enum(str):
    __slots__ = ()

    def __repr__(self):
        return ".%s." % str(self)


class Typed(object):
    __slots__ = ("type", "args")

    def __init__(self, type_, args):
        self.type = type_
        self.args = args

    def __repr__(self):
        return "%s(%r)" % (self.type, self.args)


class Entity(object):
    """One instance. For a simple entity `parts` has one (TYPE, args) pair; for a
    complex entity it holds every supertype in file order."""
    __slots__ = ("id", "parts")

    def __init__(self, id_, parts):
        self.id = id_
        self.parts = parts

    @property
    def type(self):
        return self.parts[0][0] if len(self.parts) == 1 else "+".join(p[0] for p in self.parts)

    @property
    def args(self):
        return self.parts[0][1]

    def has(self, type_):
        return any(p[0] == type_ for p in self.parts)

    def part(self, type_):
        for t, a in self.parts:
            if t == type_:
                return a
        return None

    def __repr__(self):
        return "#%d=%s%r" % (self.id, self.type, self.args if len(self.parts) == 1 else self.parts)


_STMT = re.compile(r"'(?:[^']|'')*'|;|/\*.*?\*/", re.S)
_HEAD = re.compile(r"\s*#(\d+)\s*=\s*", re.S)
_TYPE = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*)")
_TOKEN = re.compile(
    r"\s*(?:"
    r"(?P<ref>#\d+)"
    r"|(?P<str>'(?:[^']|'')*')"
    r"|(?P<enum>\.[A-Za-z_0-9]+\.)"
    r"|(?P<num>[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)"
    r"|(?P<kw>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<p>[(),$*])"
    r"|(?P<bin>\"[0-9A-Fa-f]*\")"
    r")",
    re.S,
)


def _parse_args(text, pos):
    """Parse a parenthesised list starting at text[pos] == '('. Returns (list, newpos)."""
    out = []
    stack = [out]
    m = _TOKEN.match(text, pos)
    if not m or m.group("p") != "(":
        raise ValueError("expected '(' at %d: %r" % (pos, text[pos:pos + 40]))
    pos = m.end()
    pending_kw = None
    while stack:
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError("bad token at %d: %r" % (pos, text[pos:pos + 40]))
        pos = m.end()
        cur = stack[-1]
        if m.group("ref"):
            cur.append(Ref(int(m.group("ref")[1:])))
        elif m.group("str") is not None:
            s = m.group("str")[1:-1].replace("''", "'")
            cur.append(s)
        elif m.group("enum"):
            cur.append(Enum(m.group("enum")[1:-1]))
        elif m.group("num"):
            n = m.group("num")
            cur.append(float(n) if ("." in n or "e" in n or "E" in n) else int(n))
        elif m.group("kw"):
            pending_kw = m.group("kw")
            # typed parameter: KW( ... )
            m2 = _TOKEN.match(text, pos)
            if m2 and m2.group("p") == "(":
                lst = []
                cur.append(Typed(pending_kw, lst))
                stack.append(lst)
                pos = m2.end()
            else:
                cur.append(Enum(pending_kw))
            pending_kw = None
        elif m.group("bin"):
            cur.append(m.group("bin"))
        else:
            p = m.group("p")
            if p == "(":
                lst = []
                cur.append(lst)
                stack.append(lst)
            elif p == ")":
                stack.pop()
            elif p == "$":
                cur.append(None)
            elif p == "*":
                cur.append("*")
            # ',' is a separator: nothing to do
    return out, pos


def _parse_record(body):
    """body is the text after '#n =' up to (not including) ';'."""
    m = _TYPE.match(body)
    if m:  # simple entity
        args, _ = _parse_args(body, m.end())
        return [(m.group(1).upper(), args)]
    # complex entity: ( A(..) B(..) ... )
    pos = body.index("(") + 1
    parts = []
    while True:
        m = _TYPE.match(body, pos)
        if not m:
            break
        args, pos = _parse_args(body, m.end())
        parts.append((m.group(1).upper(), args))
    return parts


class StepFile(object):
    def __init__(self, header, raw):
        self.header = header          # list of (TYPE, args) from the HEADER section
        self._raw = raw               # id -> body text
        self._cache = {}
        self._by_type = None

    def __len__(self):
        return len(self._raw)

    def __contains__(self, i):
        return int(i) in self._raw

    def get(self, i):
        i = int(i)
        e = self._cache.get(i)
        if e is None:
            body = self._raw.get(i)
            if body is None:
                return None
            e = Entity(i, _parse_record(body))
            self._cache[i] = e
        return e

    __getitem__ = get

    def _index_types(self):
        idx = {}
        for i, body in self._raw.items():
            m = _TYPE.match(body)
            if m:
                idx.setdefault(m.group(1).upper(), []).append(i)
            else:
                for t in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", body):
                    idx.setdefault(t.upper(), []).append(i)
        self._by_type = idx

    def ids_of(self, type_):
        if self._by_type is None:
            self._index_types()
        return self._by_type.get(type_, [])

    def of_type(self, type_):
        return [self.get(i) for i in self.ids_of(type_)]

    @property
    def schema(self):
        for t, a in self.header:
            if t == "FILE_SCHEMA" and a and a[0]:
                return a[0][0]
        return None

    @property
    def originating_system(self):
        for t, a in self.header:
            if t == "FILE_NAME" and len(a) >= 6:
                return a[5]
        return None


def read(path):
    with open(path, "r", encoding="latin-1", errors="replace") as f:
        text = f.read()
    return parse(text)


def parse(text):
    hs = text.find("HEADER;")
    ds = text.find("DATA;")
    if ds < 0:
        raise ValueError("no DATA section: not a STEP Part 21 file")
    header = []
    for stmt in _split(text[hs + 7:ds] if hs >= 0 else ""):
        stmt = stmt.strip()
        if not stmt or stmt.startswith("ENDSEC"):
            continue
        try:
            header.extend(_parse_record(stmt))
        except Exception:
            pass
    raw = {}
    for stmt in _split(text[ds + 5:]):
        m = _HEAD.match(stmt)
        if m:
            raw[int(m.group(1))] = stmt[m.end():]
    return StepFile(header, raw)


def _split(section):
    """Split on ';' outside strings and comments."""
    out = []
    start = 0
    buf = []
    for m in _STMT.finditer(section):
        tok = m.group(0)
        if tok == ";":
            buf.append(section[start:m.start()])
            out.append("".join(buf))
            buf = []
            start = m.end()
        elif tok.startswith("/*"):
            buf.append(section[start:m.start()])
            start = m.end()
    return out
