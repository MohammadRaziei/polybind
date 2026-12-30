"""Run by tests/test_dispatch_headers.py against the module built from dispatch_module.cpp: connective.SparseArray and
connective::sparse_kind, without NumPy and SciPy; prints one JSON object."""
import array
import json
import sys
from types import SimpleNamespace

sys.modules["numpy"] = sys.modules["scipy"] = None

import dispatch_module as d  # noqa: E402


def outcome(f):
    try:
        return f()
    except BaseException as exc:  # noqa: BLE001
        return type(exc).__name__


def csr(indices, indptr, code="d", fmt="csr"):
    return SimpleNamespace(format=fmt, shape=(2, 3), data=array.array(code, [1, 2]),
                           indices=array.array("i", indices), indptr=array.array("i", indptr))


def parts(a):
    return [a.format, list(a.shape), a.nnz, a.data.tolist(), a.indices.tolist(), a.indptr.tolist()]


good = d.times(csr([2, 0], [0, 1, 2]), 2.0)
coo = good.tocoo()
e = d.eye(3)
def vec(values, code="d"):
    return memoryview(array.array(code, values))


square = vec([1, 2, 3, 4, 5, 6]).cast("B").cast("d", [3, 2])  # by rows: [[1, 2], [3, 4], [5, 6]]

print(json.dumps({
    "matvec": (good @ vec([1, 2, 3])).tolist(),
    "matmat": (good @ square).tolist(),
    "bad_length": outcome(lambda: good @ vec([1, 2])),
    "bad_dtype": outcome(lambda: good @ vec([1, 2, 3], "f")),
    "not_a_buffer": outcome(lambda: good @ None),
    "coo_has_none": outcome(lambda: coo @ vec([1, 2, 3])),
    "good": parts(good),
    "again": parts(d.times(good, 3.0)),
    "eye": parts(e),
    "empty": parts(d.eye(0)),
    "coo": [coo.format, coo.rows.tolist(), coo.cols.tolist(), coo.data.tolist()],
    "view": e.data.memoryview().obj is not None,
    "index_out_of_range": outcome(lambda: d.times(csr([3, 0], [0, 1, 2]), 1.0)),
    "indptr_not_monotonic": outcome(lambda: d.times(csr([2, 0], [0, 3, 2]), 1.0)),
    "indptr_short": outcome(lambda: d.times(csr([2, 0], [0, 2]), 1.0)),
    "other_dtype": outcome(lambda: d.times(csr([2, 0], [0, 1, 2], code="f"), 1.0)),
    "other_format": outcome(lambda: d.times(csr([2, 0], [0, 1, 2], fmt="csc"), 1.0)),
    "no_scipy": outcome(lambda: good.to_scipy()),
}))
