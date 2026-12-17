"""Run by tests/test_dispatch_headers.py in a fresh interpreter against the module built from dispatch_module.cpp: arrays made with
polybind::no_framework are plain buffers, so nothing here imports numpy; prints one JSON object."""
import array
import json
import sys

import dispatch_module as d


def outcome(f):
    try:
        return f()
    except BaseException as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {str(exc).splitlines()[0]}"


def buffer(code, values, shape):
    return memoryview(array.array(code, values)).cast("B").cast(code, shape)


a32 = buffer("i", range(6), (2, 3))
f64 = buffer("d", [0.5] * 6, (2, 3))
r32 = d.scaled_raw(a32, 2)
r64 = d.scaled_raw(f64, 2, mode="each")
m32, m64 = memoryview(r32), memoryview(r64)

out = {
    "int32": [list(m32.shape), m32.format, m32.tolist()],
    "float64": [list(m64.shape), m64.format, m64.tolist()],
    "type": type(r32).__name__,
    "input_unchanged": a32.tolist(),
}
mine = buffer("i", [1, 1, 1, 1, 1, 1], (2, 3))
back = d.add_raw_inplace(mine, 4)
out["inplace"] = [mine.tolist(), memoryview(back).tolist()]
out["refused"] = {
    "float32": outcome(lambda: d.scaled_raw(buffer("f", range(6), (2, 3)), 1)),
    "list": outcome(lambda: d.scaled_raw([1, 2, 3], 1)),
    "read_only": outcome(lambda: d.add_raw_inplace(memoryview(bytes(24)).cast("i", (2, 3)), 1)),
}
out["numpy_imported"] = "numpy" in sys.modules
json.dump(out, sys.stdout)
