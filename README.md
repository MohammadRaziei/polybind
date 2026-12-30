# connective

> Python-powered. Python-optional.

**Reproducible C++ dependencies and builds, no server of our own.** The command is `connective`, or `cnv` for short.
Formerly `polybind`.

Share native C++ libraries through PyPI or Git, and use them from plain CMake.

[![CI](https://github.com/zerocost-dev/connective/actions/workflows/wheel.yaml/badge.svg)](https://github.com/zerocost-dev/connective/actions/workflows/wheel.yaml)
[![PyPI](https://img.shields.io/pypi/v/connective)](https://pypi.org/project/connective/)
[![Downloads](https://img.shields.io/pypi/dm/connective)](https://pypi.org/project/connective/)
[![Python](https://img.shields.io/pypi/pyversions/connective)](https://pypi.org/project/connective/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/zerocost-dev/connective/blob/master/LICENSE.txt)
[![CMake](https://img.shields.io/badge/CMake-native-064F8C?logo=cmake&logoColor=white)](#resolve-in-cmake)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**Docs:** this README (usage) · [specification](https://github.com/zerocost-dev/connective/blob/master/spec.md) (exact rules) ·
[changelog](https://github.com/zerocost-dev/connective/blob/master/CHANGELOG.md)

C++ libraries that depend on each other, and ship Python wheels too, tend to repeat the same work: versions in several
files, hand-written `FetchContent` blocks, and shared libraries that must be found at run time. connective handles that:

- **Declare a dependency once.** What was resolved is recorded in `connective.lock`.
- **No Python needed to consume.** A vendored CMake resolver reads the lock.
- **One version** across your C++, Python and Cargo files.
- **Keeps your tools.** It works alongside scikit-build-core, nanobind, pybind11 and Cython and replaces none of them.
  Each part is independent: use only the one you need.

## Python-powered, Python-optional

| you build with | where a dependency comes from | Python at configure time |
|---|---|---|
| connective installed | a PyPI wheel (uv or pip), a Git tag, or the system | required |
| a vendored copy | a Git tag or the system, as recorded in `connective.lock` | not required |

Bindings are optional too: a dependency is any native library with a CMake package.

## Contents

[Example](#example-depend-on-a-library-build-without-python) · [Quick start](#quick-start) ·
[Native dependencies](#native-dependencies) · [Without Python](#building-without-python) ·
[Wheels](#shipping-libraries-in-wheels) · [Bindings](#bindings-optional) · [Versions](#versions) · [Commands](#commands) ·
[Projects](#projects-using-connective) · [Limitations](#limitations) · [Contributing](#contributing)

## Example: depend on a library, build without Python

**Library author** (has Python). In a project with a `pyproject.toml`:

```bash
pip install connective
connective init
```

Declare a dependency in `pyproject.toml` (use your own repository; it needs a CMake target and tags like `v1.0.0`):

```toml
[tool.connective.deps.mylib]
version-spec = "~=1.0"
targets = ["mylib::mylib"]

[tool.connective.deps.mylib.fetch]
url = "https://github.com/user/mylib.git"
```

Add to `CMakeLists.txt`:

```cmake
include("${CMAKE_CURRENT_SOURCE_DIR}/cmake/vendor/connective/ConnectiveDeps.cmake")
connective_deps_load(ROOT "${CMAKE_CURRENT_SOURCE_DIR}")
connective_resolve_dep(mylib)
connective_deps_record_target()
```

Link `mylib::mylib` to your target as usual. Then make the first lock entry and commit the result:

```bash
connective sync
cmake -S . -B build -DCONNECTIVE_DEPS_PIN=OFF     # first time only: nothing is locked yet
cmake --build build --target connective_deps_record
git add pyproject.toml CMakeLists.txt connective.lock cmake/vendor
git commit -m "Add mylib with connective"
```

**Consumer** (CMake 3.19+, Git and a compiler; no Python, no connective):

```bash
cmake -S . -B build
cmake --build build
```

## Quick start

```bash
pip install connective
connective init --dry-run     # show what would change
connective init               # [--add-missing] [--vendor MODULE...] [--root DIR]
```

`--vendor` takes `deps` (the default), `dispatch`, `nanobind` (which brings `dispatch`) or `none`.

`init` works on a project with a `pyproject.toml`. It adds the build requirement, the `[vendor]` settings, a commented
dependency template and the cibuildwheel commands, makes a header-only version dynamic, runs `sync` and prints the CMake
lines to add. For a project that only wants the `version`, `build`, `test` and `dist` commands, use
`connective init --vendor none`: it vendors nothing. It only inserts text and never edits CMake files. An initialised project is refused unless you pass
`--add-missing`.

Settings live in `connective.toml` or in `[tool.connective]` of `pyproject.toml` (same keys, `schema = 1`). Precedence, lowest
first: `pyproject.toml`, `connective.toml`, command line. `connective config` shows the result.

## Native dependencies

### Declare

```bash
connective deps add fmt --target fmt::fmt --no-python --git https://github.com/fmtlib/fmt.git
connective deps remove fmt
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
`buildtime`, `python.package`, `python.module`, `python.commands.version`, `fetch.tag-format`, `fetch.build-options`,
`fetch.submodules` (also clone the submodules of the dependency; off by default).
Groups go into `[optional-deps.<group>.<name>]`.

### Resolve in CMake

```cmake
execute_process(COMMAND "${Python_EXECUTABLE}" -m connective cmake-dir
                OUTPUT_VARIABLE _d OUTPUT_STRIP_TRAILING_WHITESPACE)
include("${_d}/ConnectiveDeps.cmake")
connective_deps_load()
connective_resolve_dep(liburlparser)      # the targets exist afterwards
connective_deps_record_target()           # cmake --build . --target connective_deps_record
```

Per-machine CMake options: `CONNECTIVE_DEPS_PROVIDER[_<NAME>]`, `CONNECTIVE_DEPS_PREFER_PROVIDER[_<NAME>]`,
`CONNECTIVE_DEPS_PYTHON`, `CONNECTIVE_DEPS_PIN` (ON), `CONNECTIVE_DEPS_STRICT`, `CONNECTIVE_DEPS_OFFLINE`,
`CONNECTIVE_DEPS_SKIP_<NAME>`.

With `auto` (the default), the order is the preferred provider, the one in the lock, then uv or pip, then Git. Provider
values are `auto`, `lock`, `python`, `uv`, `pip`, `fetch` and `system`. `lock` takes the recorded provider and nothing
else, for CI and releases. A per-dependency variable wins over the general one:

```bash
cmake -S . -B build -DCONNECTIVE_DEPS_PROVIDER=lock -DCONNECTIVE_DEPS_PROVIDER_LIBSTB=auto
```

### Lock

`connective.lock` records the tag and provider that passed, and is committed. `deps record` writes it from an unpinned
build. With `CONNECTIVE_DEPS_PIN=ON` (the default) a fetch-only dependency needs a lock entry, so the first build of such a
project uses `-DCONNECTIVE_DEPS_PIN=OFF` and then records.

### Python requirements

With scikit-build-core, the build and runtime requirements can come from these settings:

```toml
[build-system]
requires = ["scikit-build-core", "connective"]
build-backend = "scikit_build_core.build"

[project]
dynamic = ["dependencies"]              # add "version" and "optional-dependencies" as needed

[[tool.dynamic-metadata]]
provider = "connective.metadata"

[tool.scikit-build]
sdist.include = ["connective.toml", "connective.lock"]
```

To install them into an environment without building the project:

```bash
connective deps install                   # build and runtime
connective deps install --all             # also every extra and dependency group
connective deps requirements --kind build # build | runtime | extra:<group> [--with-pyproject]
```

### Update the pins

```bash
connective deps update [NAME...] [--dry-run]
```

For dependencies with `fetch.url`, this locks the newest git tag that `version-spec` allows. The settings do not change
and nothing is built, so configure and test before committing the lock. A dependency locked to uv or pip keeps its
provider, so check that the same version is on the package index. (`upgrade` raises connective itself, not dependencies.)

Also: `deps validate`, `deps list [--json]`, and `deps export` (the JSON the resolver reads).

### Set up a development build from CMake

```cmake
include(cmake/vendor/connective/ConnectiveDeps.cmake)
if(NOT SKBUILD)
    connective_python_setup(EXTRAS test)
endif()
```

It installs what is missing of `[build-system].requires` and the `test` extra. For a short list of your own:
`connective_python_requires(nanobind "pytest>=8")`. For a step after an installation:
`connective_python_setup(EXTRAS browser POST_INSTALL playwright install chromium)`. Use a virtual environment when the
system manages your Python.

## Building without Python

A build without Python uses what `connective.lock` recorded and cannot tell that the settings changed afterwards. Run
`connective sync --check` in CI so a stale lock is caught before it is committed.


```bash
connective vendor cmake/vendor            # copy, save the settings, write connective.lock
```

This writes the following settings, in `connective.toml` if there is one, else in `pyproject.toml`, else in a new
`connective.toml`:

```toml
[tool.connective.vendor]                  # [vendor] in connective.toml
path = "cmake/vendor"
modules = ["deps"]
```

`modules` lists what is copied, and is `["deps"]` when left out: `deps` is `ConnectiveDeps.cmake`, `dispatch` is
`dispatch.hpp` and `connective-config.cmake`, `nanobind` is `nanobind.hpp` (and brings `dispatch`). Choose others with
`connective vendor DIR --modules deps nanobind`, or edit the list and run `connective sync`.

`connective.lock` records which file it belongs to; if that file is missing, commands that write the lock refuse to run.

```bash
connective sync                           # write the vendored copy and record it in connective.lock
connective sync --check                   # for CI: exit 1 on any difference
connective upgrade                        # raise the connective requirement, then sync (--dry-run to look)
```

The project includes `cmake/vendor/connective/ConnectiveDeps.cmake` and calls `connective_deps_load()`. Without an importable
connective, it reads `connective.lock`. Files changed by hand are left alone unless you pass `--force`.

For a copy only, with no settings and no lock: `connective vendor DIR [--modules ...] --no-save`. A `DIR` outside the project is
never saved. `connective vendor --check DIR` writes nothing.

## Shipping libraries in wheels

```cmake
connective_package(mylib TARGET mylib_py)     # once per project
connective_resolve_dep(liburlparser)
connective_install_dep(liburlparser)          # no keyword: RUNTIME and LICENSE
```

```python
# mylib/__init__.py, before importing the native module
from . import connective_runtime  # noqa: F401
```

| keyword of `connective_install_dep` | installs |
|---|---|
| `RUNTIME` | the shared libraries |
| `HEADERS` | the include directories |
| `LICENSE` | the license files |
| `SDK` | libraries, headers and a relocatable CMake package, for a C++ installation |

Each takes an optional `DESTINATION`. Inspect the result with `connective bundle dist/mylib.whl [--json]` or
`connective bundle --package mylib`. Repair wheels without pulling in the run-time libraries of other wheels:

```bash
pip install "connective[repair]"
connective repair -w dist wheel.whl [--tool-arg ARG]
```

```toml
[tool.cibuildwheel]
before-build = 'pip install "connective[repair]"'
repair-wheel-command = "connective repair -w {dest_dir} {wheel}"
```

## Build

```bash
connective build cpp                      # cmake configure and build
connective build cpp --provider lock      # with CONNECTIVE_DEPS_PROVIDER=lock
connective build cpp --dry-run            # print the real commands
pip install "connective[build]"
connective build python                   # build the wheel into dist/, then repair it
```

`cpp` needs `cmake` on `PATH`; options: `--build-dir`, `--config`, `-j N` (`0`: the number of CPUs), `-D VAR=VALUE`.

## Test and dist

```bash
connective test                           # ctest, and pytest against the installed wheel
connective test cpp -k parser -- -j4      # arguments after -- go to ctest or pytest
connective dist                           # build, test, pack into dist/
connective dist cpp --dist-format zip
```

`dist` packs the wheel that was tested, and for C++ what the `install()` rules install. The C++ archive is not repaired:
shared libraries it depends on are not copied into it.

```toml
[tool.connective.dist]
needs = ["test"]        # written out: a project without tests is an error
dir = "dist"

[tool.connective.dist.cpp]
dist-format = "tar.gz"

[tool.connective.dist.python]
sdist = true            # the sdist itself is not tested
```

Hooks and arguments, all optional (names as in cibuildwheel):

```toml
[tool.connective.build]
environment = { OMP_NUM_THREADS = "1" }

[tool.connective.build.cpp]
before-build = "python scripts/gen.py"
build-dir = "build"
config = "Release"
cmake-args = ["-DBUILD_TESTING=ON"]

[tool.connective.test.cpp]
test-args = ["-j4"]                  # or test-command, which replaces ctest

[tool.connective.test.python]
before-test = "echo ready"
test-requires = ["numpy"]
test-command = "pytest {project}/tests"
```

`test-command`, `test-requires` and `test-extras` of `[tool.cibuildwheel]` are used unless set here. Hooks and commands
run in a shell, so their syntax differs between Windows and Linux. There are no per-platform tables yet.
`python` takes `--outdir`, `--no-repair` and `--no-isolation`; `--provider` and `-D` need scikit-build-core.
Nothing is generated: your `CMakeLists.txt` and build backend stay in charge.

## Bindings (optional)

### C++ functions: `connective/dispatch.hpp`

One Python name for a function that works on several kinds of data, from one generic lambda (nanobind backend):

```cpp
#include <connective/nanobind.hpp>

connective::def_dispatch(m, image_cls, "equalize_inplace", my_kinds,
    [](auto& x, my::tone_mode mode) -> auto& { return my::equalize_inplace(x, mode); },
    "img"_a, "mode"_a = "luma", "doc");
```

- One overload per kind in `connective::kinds<...>`, tried in order. Arrays are never converted or copied.
- `auto&` changes the argument and returns it, so calls chain. `const auto&` makes a new value.
- The GIL is released around the call. Enums with `connective::enum_names<E>` are passed by name.
- Ready-made kinds: numbers, `class_kind<T>`, `array_kind<Traits, T>` (NumPy), and
  `array_kind<Traits, T, connective::own_array>` (buffer protocol, DLPack and `.numpy()`, no NumPy needed).
- `connective::in(a_cls, b_cls)` adds the method to several classes.
- A name ending in `_inplace` must change its argument, and the reverse; a mismatch warns (`CONNECTIVE_LINT`).

```cpp
template <> struct connective::nanobind_backend::kind<my::Graph> : connective::class_kind<my::Graph> {};
template <> struct connective::nanobind_backend::kind<my::mat8u> : connective::array_kind<my_traits, std::uint8_t> {};
```

```cmake
execute_process(COMMAND "${Python_EXECUTABLE}" -m connective cmake-dir
                OUTPUT_VARIABLE _d OUTPUT_STRIP_TRAILING_WHITESPACE)
find_package(connective CONFIG REQUIRED PATHS "${_d}" NO_DEFAULT_PATH)
target_link_libraries(my_module PRIVATE connective::connective)   # include path only
```

With a vendored copy, use `include(<dir>/connective/connective-config.cmake)` instead.

### C++ template classes: `connective wrap`

Binding tools expose every specialisation as its own class (`Box__int32`, `Box__float64`). `wrap` reads the `.pyi` stub
and writes one Python class:

```bash
python -m nanobind.stubgen -m _mylib -o _mylib.pyi     # pybind11: pybind11-stubgen
connective wrap _mylib.pyi                               # writes mylib.py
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
from connective import ConnectiveGenerator

ConnectiveGenerator(Path("_mylib.pyi")).run(output_path=Path("mylib.py"))
```

## Versions

```bash
connective version                    # show X.Y.Z
connective version minor +            # also: -, +N, -N, N
connective version set 1.2.3
connective version tag                # show the latest git tag
connective version tag set            # take the version from the latest tag
connective version tag create minor   # bump, commit, tag vX.Y.Z (also: major, patch, X.Y.Z)
connective version sync               # write the version into the files that repeat it
connective version check              # exit 1 if a synced file or the latest tag differs
```

Options: `--root`, `--file`, `--prefix`, `--tag-format`, `--dry-run`.

The source of truth is one of: a header with `<PREFIX>VERSION_MAJOR|MINOR|PATCH`, a Python module with `__version__`,
`[package]` of a `Cargo.toml` (workspace included), a file holding only `X.Y.Z`, or a static version in `pyproject.toml`.
It is detected, or set with `[version]`:

```toml
[tool.connective.version]
file = "include/mylib/version.h"
prefix = "MYLIB_"
tag-format = "v%s"
```

With `dynamic = ["version"]`, connective follows the build backend to the right file: hatch, maturin, setuptools, flit,
pdm and scikit-build-core. Versions made from Git tags (setuptools-scm, hatch-vcs) have no file and are reported as such.

A backend can also read the version through connective:

```toml
[tool.hatch.version]
source = "connective"         # for scikit-build-core, use the provider shown below
```

Files that cannot read the source are listed with a regex that has a `version` group. Either all files change or none.

```toml
[[tool.connective.version.sync]]
file = "Cargo.toml"
regex = '(?m)^version = "(?P<version>[^"]*)"'
# expect = 1                # how many matches are required
```

## Commands

| command | purpose |
|---|---|
| `init` | adopt connective in an existing project |
| `version` | show, change, tag, sync and check the version |
| `deps` | add, remove, update, validate, list, requirements, install, export, record |
| `config` | effective settings and their sources |
| `sync`, `upgrade` | keep the vendored copy and the lock up to date |
| `vendor` | vendor a copy and save it in the settings |
| `build cpp`, `build python` | build with CMake; build and repair the wheel |
| `test`, `dist` | build and test; build, test and pack |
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

## Projects using connective

| project | how |
|---|---|
| [libgsp](https://github.com/MohammadRaziei/libgsp) | vendored copy, depends on httpp, `dispatch.hpp` |
| [novasvg](https://github.com/MohammadRaziei/novasvg) | vendored copy, depends on libstb |
| [libstb](https://github.com/MohammadRaziei/libstb) | vendored copy, `dispatch.hpp` |
| [libspeech](https://github.com/MohammadRaziei/libspeech) | native dependency on httpp |

These ship a CMake package in their wheel, found through `--cmake-dir` or `get_cmake_dir()`:
[httpp](https://github.com/MohammadRaziei/httpp), [liburlparser](https://github.com/MohammadRaziei/liburlparser),
[mbedtls-python](https://github.com/MohammadRaziei/mbedtls-python).

## Coming from polybind

```bash
scripts/migrate-from-polybind.sh --dry-run path/to/project   # list what would change
scripts/migrate-from-polybind.sh path/to/project             # a clean git work tree
cd path/to/project && pip install -U connective && cnv upgrade
```

## Contributing

```bash
pip install -e ".[test]"
cmake -S . -B build
ctest --test-dir build --output-on-failure      # ruff, then pytest
```

[`spec.md`](https://github.com/zerocost-dev/connective/blob/master/spec.md) is the contract: change it together with the
code. See the [changelog](https://github.com/zerocost-dev/connective/blob/master/CHANGELOG.md).

## License

MIT © [Mohammad Raziei](https://github.com/mohammadraziei)
