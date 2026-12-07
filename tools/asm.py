"""StreamCore assembler. See docs/streamcore_spec.md.

    python tools/asm.py programs/rsa.s            # prints listing + sizes
    from asm import assemble; prog = assemble(text)

Syntax (one instruction per line, ';' starts a comment):
    label:
    ADD  r1, r0, 0        ; rd, rs, rt-or-imm5
    CMP  r0, r7
    LDI  r3, -1
    SKIP lt
    JMP  label
    IN   r7, X            ; port name or number
    OUT  S, r0
    HALT
Labels `rr:` and `ctrl:` mark the RR and CTRL entry points; RESP starts at 0.
"""

import re
import sys

OPS = {"HALT": 0, "LDI": 1, "ADD": 2, "SUB": 3, "AND": 4, "OR": 5, "XOR": 6,
       "MIN": 7, "MAX": 8, "SHL": 9, "SHR": 10, "CMP": 11, "SKIP": 12, "JMP": 13,
       "IN": 14, "OUT": 15}
ALU = ("ADD", "SUB", "AND", "OR", "XOR", "MIN", "MAX", "SHL", "SHR")
CONDS = {"lt": 0, "ge": 1, "eq": 2, "ne": 3, "gt": 4, "le": 5}
IN_PORTS = {"X": 0, "RR": 1, "L": 2, "H": 3, "CTRL": 4,
            "O_RSA": 16, "O_AVG": 17, "O_COUNT": 18, "O_S": 19, "O_STAT": 20, "O_HIST": 21}
OUT_PORTS = {"RSA": 0, "AVG": 1, "COUNT": 2, "S": 3, "STAT": 4, "HIST": 5}
PC_BITS = 7


class AsmError(Exception):
    pass


def _reg(tok):
    m = re.fullmatch(r"r([0-7])", tok.strip().lower())
    if not m:
        raise AsmError(f"bad register {tok!r}")
    return int(m.group(1))


def _int(tok, lo, hi):
    v = int(tok.strip().lstrip("#"), 0)
    if not lo <= v <= hi:
        raise AsmError(f"immediate {v} out of range {lo}..{hi}")
    return v


def _src(tok):
    """Returns (i_bit, field5)."""
    tok = tok.strip()
    if re.fullmatch(r"r[0-7]", tok.lower()):
        return 0, _reg(tok)
    return 1, _int(tok, -16, 15) & 0x1F


def _port(tok, table):
    tok = tok.strip()
    return table[tok] if tok in table else _int(tok, 0, 31)


def assemble(text):
    """Returns dict(words=[...], entries={'resp':0,'rr':..,'ctrl':..}, listing=[...])."""
    lines = []
    labels = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split(";", 1)[0].strip()
        while ":" in line:
            label, line = line.split(":", 1)
            labels[label.strip()] = len(lines)
            line = line.strip()
        if line:
            lines.append((lineno, line))

    words, listing = [], []
    for pc, (lineno, line) in enumerate(lines):
        parts = line.split(None, 1)
        mnem = parts[0].upper()
        args = [a.strip() for a in parts[1].split(",")] if len(parts) > 1 else []
        try:
            op = OPS[mnem]
            if mnem == "HALT":
                w = 0
            elif mnem == "LDI":
                w = (_reg(args[0]) << 9) | (_int(args[1], -256, 255) & 0x1FF)
            elif mnem in ALU:
                i, f = _src(args[2])
                w = (_reg(args[0]) << 9) | (_reg(args[1]) << 6) | (i << 5) | f
            elif mnem == "CMP":
                i, f = _src(args[1])
                w = (_reg(args[0]) << 6) | (i << 5) | f
            elif mnem == "SKIP":
                w = CONDS[args[0].lower()]
            elif mnem == "JMP":
                target = labels[args[0]] if args[0] in labels else _int(args[0], 0, 127)
                w = target
            elif mnem == "IN":
                w = (_reg(args[0]) << 9) | _port(args[1], IN_PORTS)
            elif mnem == "OUT":
                w = (_reg(args[1]) << 6) | _port(args[0], OUT_PORTS)
            word = (op << 12) | w
        except (KeyError, IndexError, ValueError, AsmError) as e:
            raise AsmError(f"line {lineno}: {line!r}: {e}") from None
        words.append(word)
        listing.append(f"{pc:3d}  {word:04x}  {line}")

    if len(words) > (1 << PC_BITS):
        raise AsmError(f"program is {len(words)} words, PC is {PC_BITS} bits")
    entries = {"resp": 0, "rr": labels.get("rr", 0), "ctrl": labels.get("ctrl", 0)}
    return {"words": words, "entries": entries, "labels": labels, "listing": listing}


def load_writes(prog):
    """Bus writes (addr, data) that load `prog` through PROG_DATA/PROG_CTRL."""
    writes = [(7, 0x00)]
    for w in prog["words"]:
        writes += [(6, w & 0xFF), (6, w >> 8)]
    for name, cmd in (("rr", 0x80), ("ctrl", 0x81)):
        writes += [(7, prog["entries"][name]), (7, cmd)]
    return writes


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        p = assemble(f.read())
    print("\n".join(p["listing"]))
    print(f"\n{len(p['words'])} words; entries {p['entries']}")
