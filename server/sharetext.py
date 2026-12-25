"""BNGE_SHARE_TEXTS (fork experiment, off): one Python string for a text that many remembered tables hold. Each table made
its own ("paved" 63,000 times in one road process, a road's id in ten tables): two thirds of a process's text were copies.
Shared through Python's own table of interned strings, which lets a text go with its last holder. The values are the same."""
import os
import sys

ON = os.environ.get("BNGE_SHARE_TEXTS", "0") == "1"


def one(s):
    """s, or the same text shared (a str alone: numpy's and other kinds stay as they are)."""
    return sys.intern(s) if ON and type(s) is str else s


def row(v):
    """The list v with its texts shared."""
    if not ON or type(v) is not list:
        return v
    return [sys.intern(s) if type(s) is str else s for s in v]


def tags(d):
    """The dict d of texts with them shared."""
    if not ON:
        return d
    return {one(k): one(v) for k, v in d.items()}
