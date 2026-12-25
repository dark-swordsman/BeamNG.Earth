"""BNGE_TAG_GROUPS (fork experiment, off): a planet-wide parquet's row groups (overture.parquet_row_groups) as one packed
row each. Parsed into dictionaries, lists and tuples they are ~150,000 Python objects a file (every column's byte ranges in
each of ~500 row groups), kept in every process for each of its readers, to look up the few row groups under a place.
Groups reads as that dictionary does; a row group is unpacked when it is asked for, the same values."""
import marshal
import os
from collections.abc import Mapping

import numpy as np

ON = os.environ.get("BNGE_TAG_GROUPS", "0") == "1"
_BOX = (("xmin", 0, -1e9), ("xmax", 1, 1e9), ("ymin", 0, -1e9), ("ymax", 1, 1e9))


def _stat(g, leaf, i, default):
    try:
        return float(g["bbox"][leaf][i])
    except (KeyError, TypeError, ValueError):
        return default


class Groups(Mapping):
    def __init__(self, groups):
        self._rows = {rg: marshal.dumps(g) for rg, g in groups.items()}
        self._order = np.array(sorted(groups), np.int64)
        self._boxes = np.array([[_stat(groups[rg], *b) for b in _BOX] for rg in self._order.tolist()],
                               np.float64).reshape(-1, 4)

    def __getitem__(self, rg):
        return marshal.loads(self._rows[rg])

    def __iter__(self):
        return iter(self._rows)

    def __len__(self):
        return len(self._rows)

    def near(self, bounds):
        """The row groups whose box touches bounds (lon0, lat0, lon1, lat1), ascending: osmtags' and picnicsource's
        _candidates."""
        lon0, lat0, lon1, lat1 = bounds
        b = self._boxes
        return self._order[(b[:, 0] <= lon1) & (b[:, 1] >= lon0) & (b[:, 2] <= lat1) & (b[:, 3] >= lat0)].tolist()


def lean(groups):
    """groups as Groups when the switch is on; as they are when a value has no packed form."""
    if not ON:
        return groups
    try:
        return Groups(groups)
    except (ValueError, TypeError):
        return groups
