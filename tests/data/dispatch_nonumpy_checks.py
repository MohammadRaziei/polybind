"""Run by tests/test_dispatch_headers.py in a fresh interpreter against the module built from dispatch_module.cpp, as if NumPy
were not installed (a None in sys.modules makes `import numpy` fail): the arrays of connective::own_array need none; prints one
JSON object."""
import array
import json
import sys

sys.modules["numpy"] = None  # NumPy "is not installed"

import dispatch_module as d  # noqa: E402


def outcome(f):
    try:
        return f()
    except BaseException as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {str(exc).splitlines()[0]}"


def buffer(code, values, shape):
    return memoryview(array.array(code, values)).cast("B").cast(code, shape)


a32 = buffer("i", range(6), (2, 3))
f64 = buffer("d", [0.5] * 6, (2, 3))
x = d.scaled_raw(a32, 2)
y = d.scaled_raw(f64, 2, mode="each")
mv = memoryview(x)

out = {
    "type": [type(x).__name__, type(x).__module__],
    "int32": [list(x.shape), x.format, x.dtype, x.tolist(), mv.tolist()],
    "sizes": [x.ndim, x.size, x.itemsize, x.nbytes, list(x.strides), len(x), repr(x), x[1, 2]],
    "float64": [list(y.shape), y.format, y.dtype, y.tolist()],
    "input_unchanged": a32.tolist(),
}
x[0, 0] = 7
mv[1, 1] = 9  # the memoryview and the Array are one memory
out["shared_memory"] = [x.tolist(), memoryview(x).tolist()]
caps = [x.__dlpack__(), x.__dlpack__(stream=None, max_version=None)]  # each call makes its own capsule
out["dlpack"] = [[type(c).__name__ for c in caps], list(x.__dlpack_device__())]
out["numpy_method"] = outcome(lambda: x.numpy())
mine = buffer("i", [1, 1, 1, 1, 1, 1], (2, 3))
back = d.add_raw_inplace(mine, 4)
out["inplace"] = [mine.tolist(), memoryview(back).tolist()]
out["round_trip"] = d.scaled_raw(x, 1).tolist()  # an Array is a buffer: it is read back
out["refused"] = {
    "float32": outcome(lambda: d.scaled_raw(buffer("f", range(6), (2, 3)), 1)),
    "list": outcome(lambda: d.scaled_raw([1, 2, 3], 1)),
    "read_only": outcome(lambda: d.add_raw_inplace(memoryview(bytes(24)).cast("i", (2, 3)), 1)),
}
cols = d.by_columns(buffer("i", range(6), (2, 3)))
out["by_columns"] = [list(cols.shape), cols.tolist(), list(cols.strides), cols.format, memoryview(cols).tolist()]
out["numpy_imported"] = sys.modules["numpy"] is not None
json.dump(out, sys.stdout)
