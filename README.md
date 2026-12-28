> [!WARNING]
> polybind is renamed to [connective](https://github.com/zerocost-dev/connective) and is no longer supported.

# polybind

> Python-powered. Python-optional.

Share native C++ libraries through PyPI or Git, and use them from plain CMake.

[![CI](https://github.com/mohammadraziei/polybind/actions/workflows/wheel.yaml/badge.svg)](https://github.com/mohammadraziei/polybind/actions/workflows/wheel.yaml)
[![PyPI](https://img.shields.io/pypi/v/polybind)](https://pypi.org/project/polybind/)
[![Downloads](https://img.shields.io/pypi/dm/polybind)](https://pypi.org/project/polybind/)
[![Python](https://img.shields.io/pypi/pyversions/polybind)](https://pypi.org/project/polybind/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/mohammadraziei/polybind/blob/master/LICENSE.txt)
[![CMake](https://img.shields.io/badge/CMake-native-064F8C?logo=cmake&logoColor=white)](#resolve-in-cmake)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**Docs:** this README (usage) · [specification](https://github.com/mohammadraziei/polybind/blob/master/spec.md) (exact rules) ·
[changelog](https://github.com/mohammadraziei/polybind/blob/master/CHANGELOG.md)

C++ libraries that depend on each other, and ship Python wheels too, tend to repeat the same work: versions in several
files, hand-written `FetchContent` blocks, and shared libraries that must be found at run time. polybind handles that:

- **Declare a dependency once.** What was resolved is recorded in `polybind.lock`.
- **No Python needed to consume.** A vendored CMake resolver reads the lock.
- **One version** across your C++, Python and Cargo files.
- **Keeps your tools.** It works alongside scikit-build-core, nanobind, pybind11 and Cython and replaces none of them.
  Each part is independent: use only the one you need.

## Python-powered, Python-optional

| you build with | where a dependency comes from | Python at configure time |
|---|---|---|
| polybind installed | a PyPI wheel (uv or pip), a Git tag, or the system | required |
| a vendored copy | a Git tag or the system, as recorded in `polybind.lock` | not required |

Bindings are optional too: a dependency is any native library with a CMake package.

## Contents

[Example](#example-depend-on-a-library-build-without-python) · [Quick start](#quick-start) ·
[Native dependencies](#native-dependencies) · [Without Python](#building-without-python) ·
[Wheels](#shipping-libraries-in-wheels) · [Bindings](#bindings-optional) · [Versions](#versions) · [Commands](#commands) ·
[Projects](#projects-using-polybind) · [Limitations](#limitations) · [Contributing](#contributing)

## Example: depend on a library, build without Python

**Library author** (has Python). In a project with a `pyproject.toml`:

```bash
pip install polybind
polybind init
```

Declare a dependency in `pyproject.toml` (use your own repository; it needs a CMake target and tags like `v1.0.0`):

```toml
[tool.polybind.deps.mylib]
version-spec = "~=1.0"
targets = ["mylib::mylib"]

[tool.polybind.deps.mylib.fetch]
url = "https://github.com/user/mylib.git"
```

Add to `CMakeLists.txt`:

```cmake
include("${CMAKE_CURRENT_SOURCE_DIR}/cmake/vendor/polybind/PolybindDeps.cmake")
polybind_deps_load(ROOT "${CMAKE_CURRENT_SOURCE_DIR}")
polybind_resolve_dep(mylib)
polybind_deps_record_target()
```

Link `mylib::mylib` to your target as usual. Then make the first lock entry and commit the result:

```bash
polybind sync
cmake -S . -B build -DPOLYBIND_DEPS_PIN=OFF     # first time only: nothing is locked yet
cmake --build build --target polybind_deps_record
git add pyproject.toml CMakeLists.txt polybind.lock cmake/vendor
git commit -m "Add mylib with polybind"
```

**Consumer** (CMake 3.19+, Git and a compiler; no Python, no polybind):

```bash
cmake -S . -B build
cmake --build build
```

## Quick start

```bash
pip install polybind
polybind init --dry-run     # show what would change
polybind init               # [--add-missing] [--no-deps] [--no-dispatch] [--root DIR]
```

`init` works on a project with a `pyproject.toml`. It adds the build requirement, the `[vendor]` settings, a commented
dependency template and the cibuildwheel commands, makes a header-only version dynamic, runs `sync` and prints the CMake
lines to add. It only inserts text and never edits CMake files. An initialised project is refused unless you pass
`--add-missing`.

Settings live in `polybind.toml` or in `[tool.polybind]` of `pyproject.toml` (same keys, `schema = 1`). Precedence, lowest
first: `pyproject.toml`, `polybind.toml`, command line. `polybind config` shows the result.

## Native dependencies

### Declare

```bash
polybind deps add fmt --target fmt::fmt --no-python --git https://github.com/fmtlib/fmt.git
polybind deps remove fmt
```

`add` needs `--target` and also takes `--version`, `--git`, `--package`, `--no-python`, `--cmake-dir-command`,
`--find-package`, `--description`, `--runtime`, `--group` and `--dry-run`; `remove` takes `--group` and `--dry-run`.

or by hand:

```toml
[deps.liburlparser]
version-spec = ">=2.2.0,<3"
targets      = ["liburlparser::urlparser"]
runtime      = false                    # true: the wheel also needs it at run time
python.commands.cmake-dir = "<PYTHON> -m <MODULE> --cmake-dir"
fetch.url    = "https://github.com/mohammadraziei/liburlparser.git"
```

A `python.*` table turns on the uv and pip providers, `fetch.url` turns on the Git provider, and `system` (plain
`find_package`) is used only when forced. Other keys: `description`, `find-package`, `optional`, `prefer-provider`,
`buildtime`, `python.package`, `python.module`, `python.commands.version`, `fetch.tag-format`, `fetch.build-options`.
Groups go into `[optional-deps.<group>.<name>]`.

### Resolve in CMake

```cmake
execute_process(COMMAND "${Python_EXECUTABLE}" -m polybind cmake-dir
                OUTPUT_VARIABLE _d OUTPUT_STRIP_TRAILING_WHITESPACE)
include("${_d}/PolybindDeps.cmake")
polybind_deps_load()
polybind_resolve_dep(liburlparser)      # the targets exist afterwards
polybind_deps_record_target()           # cmake --build . --target polybind_deps_record
```

Per-machine CMake options: `POLYBIND_DEPS_PROVIDER[_<NAME>]`, `POLYBIND_DEPS_PREFER_PROVIDER[_<NAME>]`,
`POLYBIND_DEPS_PYTHON`, `POLYBIND_DEPS_PIN` (ON), `POLYBIND_DEPS_STRICT`, `POLYBIND_DEPS_OFFLINE`,
`POLYBIND_DEPS_SKIP_<NAME>`.

With `auto` (the default), the order is the preferred provider, the one in the lock, then uv or pip, then Git. Provider
values are `auto`, `lock`, `python`, `uv`, `pip`, `fetch` and `system`. `lock` takes the recorded provider and nothing
else, for CI and releases. A per-dependency variable wins over the general one:

```bash
cmake -S . -B build -DPOLYBIND_DEPS_PROVIDER=lock -DPOLYBIND_DEPS_PROVIDER_LIBSTB=auto
```

### Lock

`polybind.lock` records the tag and provider that passed, and is committed. `deps record` writes it from an unpinned
build. With `POLYBIND_DEPS_PIN=ON` (the default) a fetch-only dependency needs a lock entry, so the first build of such a
project uses `-DPOLYBIND_DEPS_PIN=OFF` and then records.

### Python requirements

With scikit-build-core, the build and runtime requirements can come from these settings:

```toml
[build-system]
requires = ["scikit-build-core", "polybind"]
build-backend = "scikit_build_core.build"

[project]
dynamic = ["dependencies"]              # add "version" and "optional-dependencies" as needed

[[tool.dynamic-metadata]]
provider = "polybind.metadata"

[tool.scikit-build]
sdist.include = ["polybind.toml", "polybind.lock"]
```

To install them into an environment without building the project:

```bash
polybind deps install                   # build and runtime
polybind deps install --all             # also every extra and dependency group
polybind deps requirements --kind build # build | runtime | extra:<group> [--with-pyproject]
```

### Update the pins

```bash
polybind deps update [NAME...] [--dry-run]
```

For dependencies with `fetch.url`, this locks the newest git tag that `version-spec` allows. The settings do not change
and nothing is built, so configure and test before committing the lock. A dependency locked to uv or pip keeps its
provider, so check that the same version is on the package index. (`upgrade` raises polybind itself, not dependencies.)

Also: `deps validate`, `deps list [--json]`, and `deps export` (the JSON the resolver reads).

## Building without Python

A build without Python uses what `polybind.lock` recorded and cannot tell that the settings changed afterwards. Run
`polybind sync --check` in CI so a stale lock is caught before it is committed.


```bash
polybind vendor cmake/vendor --deps     # copy, save the settings, write polybind.lock
```

This writes the following settings, in `polybind.toml` if there is one, else in `pyproject.toml`, else in a new
`polybind.toml`:

```toml
[tool.polybind.vendor]                  # [vendor] in polybind.toml
path = "cmake/vendor"
deps = true
```

`polybind.lock` records which file it belongs to; if that file is missing, commands that write the lock refuse to run.

```bash
polybind sync                           # write the vendored copy and record it in polybind.lock
polybind sync --check                   # for CI: exit 1 on any difference
polybind upgrade                        # raise the polybind requirement, then sync (--dry-run to look)
```

The project includes `cmake/vendor/polybind/PolybindDeps.cmake` and calls `polybind_deps_load()`. Without an importable
polybind, it reads `polybind.lock`. Files changed by hand are left alone unless you pass `--force`.

For a copy only, with no settings and no lock: `polybind vendor DIR [--deps] --no-save`. A `DIR` outside the project is
never saved. `polybind vendor --check DIR` writes nothing.

## Shipping libraries in wheels

```cmake
polybind_package(mylib TARGET mylib_py)     # once per project
polybind_resolve_dep(liburlparser)
polybind_install_dep(liburlparser)          # no keyword: RUNTIME and LICENSE
```

```python
# mylib/__init__.py, before importing the native module
from . import polybind_runtime  # noqa: F401
```

| keyword of `polybind_install_dep` | installs |
|---|---|
| `RUNTIME` | the shared libraries |
| `HEADERS` | the include directories |
| `LICENSE` | the license files |
| `SDK` | libraries, headers and a relocatable CMake package, for a C++ installation |

Each takes an optional `DESTINATION`. Inspect the result with `polybind bundle dist/mylib.whl [--json]` or
`polybind bundle --package mylib`. Repair wheels without pulling in the run-time libraries of other wheels:

```bash
pip install "polybind[repair]"
polybind repair -w dist wheel.whl [--tool-arg ARG]
```

```toml
[tool.cibuildwheel]
before-build = 'pip install "polybind[repair]"'
repair-wheel-command = "polybind repair -w {dest_dir} {wheel}"
```

## Build

```bash
polybind build cpp                      # cmake configure and build, then ctest
polybind build cpp --provider lock      # with POLYBIND_DEPS_PROVIDER=lock
polybind build cpp --dry-run            # print the real commands
pip install "polybind[build]"
polybind build python                   # build the wheel into dist/, then repair it
```

`cpp` needs `cmake` and `ctest` on `PATH`; options: `--build-dir`, `--config`, `--no-test`, `-D VAR=VALUE`.
`python` takes `--outdir`, `--no-repair` and `--no-isolation`; `--provider` and `-D` need scikit-build-core.
Nothing is generated: your `CMakeLists.txt` and build backend stay in charge.

## Bindings (optional)

### C++ functions: `polybind/dispatch.hpp`

One Python name for a function that works on several kinds of data, from one generic lambda (nanobind backend):

```cpp
#include <polybind/nanobind.hpp>

polybind::def_dispatch(m, image_cls, "equalize_inplace", my_kinds,
    [](auto& x, my::tone_mode mode) -> auto& { return my::equalize_inplace(x, mode); },
    "img"_a, "mode"_a = "luma", "doc");
```

- One overload per kind in `polybind::kinds<...>`, tried in order. Arrays are never converted or copied.
- `auto&` changes the argument and returns it, so calls chain. `const auto&` makes a new value.
- The GIL is released around the call. Enums with `polybind::enum_names<E>` are passed by name.
- Ready-made kinds: numbers, `class_kind<T>`, `array_kind<Traits, T>` (NumPy), and
  `array_kind<Traits, T, polybind::own_array>` (buffer protocol, DLPack and `.numpy()`, no NumPy needed).
- `polybind::in(a_cls, b_cls)` adds the method to several classes.
- A name ending in `_inplace` must change its argument, and the reverse; a mismatch warns (`POLYBIND_LINT`).

```cpp
template <> struct polybind::nanobind_backend::kind<my::Graph> : polybind::class_kind<my::Graph> {};
template <> struct polybind::nanobind_backend::kind<my::mat8u> : polybind::array_kind<my_traits, std::uint8_t> {};
```

```cmake
execute_process(COMMAND "${Python_EXECUTABLE}" -m polybind cmake-dir
                OUTPUT_VARIABLE _d OUTPUT_STRIP_TRAILING_WHITESPACE)
find_package(polybind CONFIG REQUIRED PATHS "${_d}" NO_DEFAULT_PATH)
target_link_libraries(my_module PRIVATE polybind::polybind)   # include path only
```

With a vendored copy, use `include(<dir>/polybind/polybind-config.cmake)` instead.

### C++ template classes: `polybind wrap`

Binding tools expose every specialisation as its own class (`Box__int32`, `Box__float64`). `wrap` reads the `.pyi` stub
and writes one Python class:

```bash
python -m nanobind.stubgen -m _mylib -o _mylib.pyi     # pybind11: pybind11-stubgen
polybind wrap _mylib.pyi                               # writes mylib.py
```

```python
from mylib import Box, Pair

Box(10).value()                              # 10, and type(Box(10)) is Box
Pair(3.14, 5).first()                        # dispatches on both types
Box(1, dtypes=["float64"])                   # force a variant
Pair(1.0, 2, dtypes={"first": "float64"})    # the rest is detected
Box["int32"]                                 # the raw C++ class
```

Class names follow `[_]Base__T1[__T2...]` with the suffixes `int8`–`int64`, `uint8`–`uint64`, `float32`, `float64`,
`bool_`, `str_`, `bytes_` (or `int`, `float`, `bool`, `str`). `dtypes` also accepts NumPy dtypes, and a list is required
when there are more template parameters than constructor arguments. The wrapper keeps docstrings, dunders, static
methods, class methods and properties, and `isinstance` also works on raw C++ objects.

Options: `-o`, `-m/--module-name`, `--dry-run`, `-v`. From Python:

```python
from pathlib import Path
from polybind import PolybindGenerator

PolybindGenerator(Path("_mylib.pyi")).run(output_path=Path("mylib.py"))
```

## Versions

```bash
polybind version                    # show X.Y.Z
polybind version minor +            # also: -, +N, -N, N
polybind version set 1.2.3
polybind version tag                # show the latest git tag
polybind version tag set            # take the version from the latest tag
polybind version tag create minor   # bump, commit, tag vX.Y.Z (also: major, patch, X.Y.Z)
polybind version sync               # write the version into the files that repeat it
polybind version check              # exit 1 if a synced file or the latest tag differs
```

Options: `--root`, `--file`, `--prefix`, `--tag-format`, `--dry-run`.

The source of truth is one of: a header with `<PREFIX>VERSION_MAJOR|MINOR|PATCH`, a Python module with `__version__`,
`[package]` of a `Cargo.toml` (workspace included), a file holding only `X.Y.Z`, or a static version in `pyproject.toml`.
It is detected, or set with `[version]`:

```toml
[tool.polybind.version]
file = "include/mylib/version.h"
prefix = "MYLIB_"
tag-format = "v%s"
```

With `dynamic = ["version"]`, polybind follows the build backend to the right file: hatch, maturin, setuptools, flit,
pdm and scikit-build-core. Versions made from Git tags (setuptools-scm, hatch-vcs) have no file and are reported as such.

A backend can also read the version through polybind:

```toml
[tool.hatch.version]
source = "polybind"         # for scikit-build-core, use the provider shown below
```

Files that cannot read the source are listed with a regex that has a `version` group. Either all files change or none.

```toml
[[tool.polybind.version.sync]]
file = "Cargo.toml"
regex = '(?m)^version = "(?P<version>[^"]*)"'
# expect = 1                # how many matches are required
```

## Commands

| command | purpose |
|---|---|
| `init` | adopt polybind in an existing project |
| `version` | show, change, tag, sync and check the version |
| `deps` | add, remove, update, validate, list, requirements, install, export, record |
| `config` | effective settings and their sources |
| `sync`, `upgrade` | keep the vendored copy and the lock up to date |
| `vendor` | vendor a copy and save it in the settings |
| `build cpp`, `build python` | build and test with CMake; build and repair the wheel |
| `repair`, `bundle` | repair a wheel; report what it carries |
| `cmake-dir` | directory of the CMake modules |
| `wrap` | one Python class per template group |

Every command has `-h`. Exit codes: `0` success, `1` a check did not pass, `2` a problem you can fix, `3` a bug.

## Limitations

- **Platforms:** CI runs on Linux with Python 3.11. Windows and macOS behaviour, shipping libraries in particular, is not
  verified.
- **Versions:** plain `X.Y.Z` only, in the project version and in `version-spec`; no `rc`, `dev` or `post`. Versions made
  from Git tags (setuptools-scm, hatch-vcs) are not supported.
- **ABI:** version ranges and the lock pin versions, not compiler, C++ standard library or runtime compatibility.
- **Duplicate libraries:** two wheels that bundle the same library load it twice in one process.
- **Backends:** `dispatch.hpp` supports nanobind only.
- **Pre-1.0:** a minor release may change the settings files.

## Projects using polybind

| project | how |
|---|---|
| [libgsp](https://github.com/MohammadRaziei/libgsp) | vendored copy, depends on httpp, `dispatch.hpp` |
| [novasvg](https://github.com/MohammadRaziei/novasvg) | vendored copy, depends on libstb |
| [libstb](https://github.com/MohammadRaziei/libstb) | vendored copy, `dispatch.hpp` |
| [libspeech](https://github.com/MohammadRaziei/libspeech) | native dependency on httpp |

These ship a CMake package in their wheel, found through `--cmake-dir` or `get_cmake_dir()`:
[httpp](https://github.com/MohammadRaziei/httpp), [liburlparser](https://github.com/MohammadRaziei/liburlparser),
[mbedtls-python](https://github.com/MohammadRaziei/mbedtls-python).

## Contributing

```bash
pip install -e ".[test]"
cmake -S . -B build
ctest --test-dir build --output-on-failure      # ruff, then pytest
```

[`spec.md`](https://github.com/mohammadraziei/polybind/blob/master/spec.md) is the contract: change it together with the
code. See the [changelog](https://github.com/mohammadraziei/polybind/blob/master/CHANGELOG.md).

## License

MIT © [Mohammad Raziei](https://github.com/mohammadraziei)
