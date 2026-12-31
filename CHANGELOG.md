# Changelog

All notable changes to connective (formerly polybind). The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the
version numbers follow [Semantic Versioning](https://semver.org/) (while the major version is 0, a minor release may change
the settings files).

## [Unreleased]

## [0.18.0]

**Upgrading from 0.17:** run `connective upgrade` to get the fixes into the vendored `ConnectiveDeps.cmake`. A CMake file
that calls `connective_deps_load()` without `ROOT` below a nested `project()`, and means the top project's settings, now
passes `ROOT "${CMAKE_SOURCE_DIR}"`.

### Fixed
- A fetched dependency that uses connective no longer redefines the resolver's functions or replaces the settings of the
  project that fetches it: the copy loaded first serves the whole configure, also when the dependency vendors an older one.
- `connective_deps_load()` without `ROOT` reads the settings of the current CMake project (`PROJECT_SOURCE_DIR`), not of the
  top one.

### Changed
- A sync that deletes vendored files (also through `upgrade`, `init` and `vendor`) names them and the modules chosen.

## [0.17.1]

### Changed
- `connective upgrade` with nothing to change says whether the project has a versioned connective requirement at all, which
  connective is running and from where, and that it installs nothing.

## [0.17.0]

**Upgrading from 0.16:** first remove `deps` from the `[vendor]` settings. A project that uses the dispatch helpers also sets
`modules`, for example `["deps", "nanobind"]`. Then run `connective upgrade`.

### Added

- `vendor.modules` chooses what the vendored copy holds: `"deps"` (`ConnectiveDeps.cmake`), `"dispatch"` (`dispatch.hpp`,
  `connective-config.cmake`), `"nanobind"` (`nanobind.hpp`, which brings `dispatch`). `connective sync` removes the files
  that are no longer chosen.
- `connective init --vendor MODULE...` and `connective vendor DIR --modules MODULE...`.

### Changed

- **Breaking:** the vendored copy holds only `deps` by default. Before, it always held the dispatch helpers.
- **Breaking:** `connective init` vendors `deps` by default, and `--vendor none` vendors nothing. It no longer looks for
  pybind11.
- **Breaking:** `connective.vendor.vendor()` takes the modules as its second argument.

### Removed

- **Breaking:** the `vendor.deps` setting (now an unknown key); use `vendor.modules`.
- **Breaking:** `connective init --no-deps` and `--no-dispatch`; use `--vendor`.
- **Breaking:** `connective vendor --deps`; use `--modules`.

## [0.16.1]

### Added

- `connective.SparseArray` has `@` with a dense vector or matrix when the `Traits` of `sparse_kind` have `matmul`.

## [0.16.0]

### Added

- `fetch.submodules = true` clones the git submodules of a fetched dependency. Run `cnv sync` to update a vendored copy.

### Changed

- `connective init --no-deps` adds no cibuildwheel settings; with `--no-dispatch` too it vendors nothing and adds no
  build requirement unless the version is read through connective.

## [0.15.2]

### Added

- `connective/nanobind.hpp`: `connective::sparse_kind<Traits, T>` and `connective.SparseArray`, a sparse matrix in csr or csc
  form made of `Array`s (views of the result, no copy), with `.tocoo()` and `.to_scipy()`. A `scipy.sparse` matrix of the same
  format, dtype and index type is taken as an argument. Neither NumPy nor SciPy is needed unless asked for.

## [0.15.1]

- `connective_python_setup()` also installs what the tests import: `[project].dependencies` and the wheels of
  `[tool.connective.deps]`.

## [0.15.0]

- `connective_python_setup()` and `connective_python_requires()` in `ConnectiveDeps.cmake`: a development build installs
  the Python requirements it lacks (`[build-system].requires`, chosen extras and dependency groups, an optional
  `POST_INSTALL` module), and stops with a virtual-environment hint when the interpreter refuses. `connective` itself
  does not have to be installed.
- The vendored files and `connective.lock` start with a note not to edit them and the command to use instead.

### Fixed

- A build without Python warns when the dependencies changed after `connective.lock` was written (run `connective sync`,
  then `connective upgrade` in projects with a vendored copy).
- `test --dry-run` no longer reports "passed"; a python `test-command` runs outside the sources, as in cibuildwheel.

### Changed

- **Breaking:** `connective build cpp` no longer runs `ctest`; use `connective test cpp`.

### Added

- `connective test` and `connective dist`.
- `-j` / `--jobs` for `build`, `test` and `dist`. Without it nothing runs in parallel unless the
  environment or the generator says so.
- `[tool.connective.build]`, `[tool.connective.test]` and `[tool.connective.dist]` settings.

## [0.14.0]

### Changed

- **Breaking:** renamed from polybind to connective: package, command (also `cnv`), `[tool.connective]`,
  `connective.toml`, `connective.lock`, the CMake files, functions, variables and targets, and the C++ namespace.
  There is no compatibility layer: rename these in your project.

## [0.13.2] - 2026-12-28

### Deprecated

- polybind is renamed to [connective](https://github.com/zerocost-dev/connective). This is the last release; it only adds the warnings.

## [0.13.1] - 2026-12-28

### Security

- The fetch provider checks the commit recorded in `polybind.lock` before the dependency's CMake code runs, not after.
  A moved tag could run its code before the build stopped. Projects with a vendored copy: run `polybind upgrade`.

### Fixed

- The "no tag" message of a pinned build says how to make the first lock entry.
- Windows: redirected output of the CLI is UTF-8 (`wrap` failed on cp1252).
- Windows with Python 3.9: `polybind vendor DIR` saves its settings for a relative `DIR` that does not exist yet.
- `[[version.sync]]` regexes with `$` match in files with CRLF line ends.
- `polybind build python` no longer takes a `build/` directory for the `build` package.

## [0.13.0] - 2026-12-27

### Added

- `polybind build cpp` and `polybind build python`, with the extra `build`.
- `POLYBIND_DEPS_PROVIDER[_<NAME>]=lock`: use only the provider recorded in `polybind.lock`.
- `polybind deps update [NAME...]`: lock the newest git tag that `version-spec` allows.
- `polybind vendor DIR` saves its settings (creating `polybind.toml` if needed) and writes `polybind.lock`; `--no-save` only copies, `--force` overwrites files edited by hand.
- `polybind.lock` records its settings file; writing a lock whose settings file is missing is an error.
- `polybind init`: adopt polybind in an existing project. It adds the build requirement, the settings, a commented template for a native dependency, the cibuildwheel commands and, when the version is only in a header, a dynamic version; then it runs `sync` and prints the CMake lines (without the dispatch helpers for a pybind11 project). Nothing written by hand is changed. An initialised project is refused; `--add-missing` adds what is not there.
- `polybind deps add --runtime` prints the CMake lines a run-time dependency needs.

### Changed

- **Breaking:** Python 3.9 or newer is required. On 3.8 `deps export` and `wrap` crashed.
- README, `spec.md` and `handoff.md` rewritten and brought up to date.
- CMake also honours the legacy `-DPYTHON_EXECUTABLE=<path>` when choosing the Python to ask.
- When CMake falls back to `polybind.lock`, the message names the Python it asked and why (not installed, or older), and how to choose another one.
- `polybind repair` accepts a wheel without `polybind_runtime/bundle.json` when the settings have no run-time dependency. With one it still fails; without settings in the current directory it warns.

## [0.12.1] - 2026-12-27

### Fixed

- A CMake configure with an installed polybind older than the one that wrote `polybind.lock` failed (`unknown section 'vendor'`); it now reads the lock.

### Changed

- `polybind repair` asks delocate for the architectures of the wheel by itself, so one `repair-wheel-command` serves all systems.

## [0.12.0] - 2026-12-26

### Added

- `polybind sync` and `polybind upgrade`, with `[tool.polybind.vendor]` for what is wanted and `polybind.lock` for what was written (version and sha256 of every file). The lock replaces the `VENDORED` stamp; `polybind vendor --check` still works on such a copy. Change a CI step that reads the version from `VENDORED` to read `[polybind] version` in the lock.
- `polybind deps add` and `polybind deps remove`: declare or delete one dependency without touching the rest of the settings file.
- `polybind repair` and the extra `polybind[repair]`: the wheel repair tool of the platform, without the run-time libraries, whose names the build now records in `bundle.json`.

## [0.11.1] - 2026-12-25

### Fixed

- **`polybind::own_array`: `std::bad_cast` now and then.** The type of `Array` was registered in a temporary module that nothing held, so while no `Array` was alive the garbage collector could free the type, also in the middle of making one. The module is now kept for the life of the process.

## [0.11.0] - 2026-12-24

### Changed

- **A configure without Python reads `polybind.lock`.** The resolved settings are recorded there under `[deps.<name>.settings]` (by `polybind deps record` and `polybind vendor --deps`), and `polybind_deps_load()` reads them when there is no Python or no polybind. polybind 0.10 cannot read such a lock.
- `polybind vendor --deps` no longer writes `deps.json`; `--check --deps` compares the settings in the lock. `polybind_deps_load(JSON <file>)` still reads a JSON file.

## [0.10.1] - 2026-12-18

### Fixed

- **`polybind_install_dep(<dep> SDK)` on Linux: the libraries that auditwheel vendored work in the installation.** A repaired wheel (always on musllinux: `libstdc++-<hash>.so`, `libgcc_s-<hash>.so`) keeps them in `<package>.libs/` beside the package, and its shared library finds them at `$ORIGIN/../../../<package>.libs`. SDK copied only the library, so the installed copy failed to load (`Error loading shared library libstdc++-85f2cd6d.so.6.0.33`). They are now installed beside the copy, whose RPATH is set to `$ORIGIN` (CMake 3.21 or newer; with an older one they are installed and a warning says the RPATH is not set). Nothing changes for a wheel without a `<package>.libs/` directory.

## [0.10.0] - 2026-12-18

### Added

- **`polybind vendor --deps [--root DIR]`: resolve native dependencies with no Python at configure time.** Besides the dispatch helpers it copies `PolybindDeps.cmake` and writes `deps.json`, the settings and the lock of the project (what `polybind deps export` prints; CMake cannot read TOML), to `DIR/polybind/`, and stamps both in `VENDORED`. In CMake: `include(.../polybind/PolybindDeps.cmake)` and `polybind_deps_load(JSON .../polybind/deps.json)`. The fetch and system providers then need nothing else (the python providers are off without an interpreter); `polybind_deps_record_target()` adds no target. `polybind vendor --check --deps` also compares `deps.json` with the settings now, so a changed `pyproject.toml` or a new `polybind.lock` shows as stale.
- **`polybind::own_array`: arrays that need no NumPy, with DLPack and `.numpy()`.** The third parameter of `array_kind` takes it: a result is polybind's own `Array`, a view of the memory of the result (an owner keeps it alive; no copy) with
  - the buffer protocol: `memoryview(x)`, `numpy.asarray(x)` (no copy) and whatever else reads a buffer;
  - DLPack: `x.__dlpack__()` (a capsule per call) and `x.__dlpack_device__()`: `numpy.from_dlpack(x)`, `torch.from_dlpack(x)`...;
  - `x.numpy()`, as a PyTorch tensor has: `numpy.asarray(x)` on request; without numpy an `ImportError` that says so. Nothing imports numpy before it is called;
  - `shape`, `strides` (bytes), `ndim`, `size`, `itemsize`, `nbytes`, `dtype`, `format`, `tolist()`, `x[i, j]` and `x[i, j] = v`.
  An Array is a buffer, so a function that takes `strict<ndarray<...>>` reads it back. The class is registered once, by the first `make_array`, and shared by every module that uses polybind (`inline namespace v1` is the version of its layout). Tested in an interpreter where `import numpy` fails (`sys.modules["numpy"] = None`) and with numpy installed (`.numpy()`, `numpy.asarray`, `numpy.from_dlpack`); torch and jax were not run. Checked by mutation (DLPack without strides, a copying `.numpy()`).
- `polybind::make_array<T>(data, ndim, shape, owner, strides)`: an Array from a pointer, strides in elements, for a kind that writes its own result (a column-major matrix seen as it is, with no transposed copy). The Array of a result keeps the memory of `owner`.

### Removed

- `polybind::no_framework` and `polybind::make_buffer`, which were in 0.9.0 and 0.9.1 only: they copied the result into a `bytearray` because `nanobind::ndarray<T>` without a framework gives Python a bare DLPack capsule (no buffer, no methods) and nanobind's `memview` framework a `memoryview` (no DLPack, nothing to convert with). `own_array` replaces them, with no copy.

## [0.9.1] - 2026-12-17

### Fixed

- `tests/data/dispatch_nonumpy_checks.py` was missing from 0.9.0 (a new file that did not get into the patch): the three `TestNoFramework` tests, which run the arrays of `polybind::no_framework` in an interpreter that never imports numpy, could not start. Only the tests were affected; the headers of 0.9.0 are as released.

## [0.9.0] - 2026-12-17

### Added

- **`polybind::in(a, b, ...)`: one function as a method of several classes.** `def_dispatch(m, polybind::in(sparse_cls, dense_cls), "laplacian", kinds, ...)` gives each class the method of its own kind (the class whose type is the kind) and leaves the others alone; the function of the module is registered for every kind as before. A single class works as it always did (`def_dispatch(m, image_cls, ...)`): its method for its kind only. `def_dispatch` takes the class by forwarding reference so that `polybind::in(...)` can be a temporary.
- **`polybind::class_kind<T>`: a class of the project as a kind, in one line.** `template <> struct polybind::nanobind_backend::kind<my::Graph> : polybind::class_kind<my::Graph> {};` replaces the 25 lines a class kind needed (`const_arg`, `mutable_arg`, `holder`, `const_holder`, `give_back`, `new_ret`, `wrap`); a function that changes it gets the Python object and gives it back, one that makes a new value returns `T` by value (a move constructor is enough, a graph that cannot be copied works).
- **`polybind::array_kind<Traits, T, polybind::no_framework>`: arrays without numpy.** The third parameter of `array_kind` is the framework of the arrays it makes (default `nanobind::numpy`, nothing changes). With `no_framework` a result is a `memoryview` of the standard library over a fresh `bytearray`, with the shape and the format of the result (`tolist()`, `numpy.asarray(x)` and every consumer of the buffer protocol read it); nothing imports numpy, scipy or torch. A plain `nanobind::ndarray<T>` was tried first and cannot be used: without a framework nanobind gives Python a DLPack capsule that only a framework can read. The result is copied once; the arguments of such a kind are received as before (any C-contiguous buffer of exactly the type: a numpy array, an `array.array` seen through `memoryview.cast`). The helper `polybind::make_buffer<T>(data, shape, ndim)` makes such a memoryview from a pointer, for a kind that writes its own result (a matrix that is not `(H, W, C)`).

Tests: `tests/data/dispatch_module.cpp` has two classes (`Box`, `Crate`) and two arrays without a framework; `dispatch_checks.py` runs them with numpy, and `dispatch_nonumpy_checks.py` in an interpreter that never imports numpy (`numpy` is not in `sys.modules` afterwards). Checked by mutation: giving the method to the first class only fails the test.

## [0.8.2] - 2026-12-13

### Added

- **`polybind_install_dep(<name> SDK [DESTINATION <dir>])`: a project's own installation holds what it needs of a dependency that came from a Python package.** For the providers `python`, `uv` and `pip` it installs, below `DESTINATION` (default: the install prefix), the shared library (`lib/`, a DLL in `bin/`), the headers (`include/`) and a CMake package that polybind writes (`lib/cmake/<name>/<name>Config.cmake` and its version file), in the usual layout, so `cmake --install` of a C++ project leaves the project and its dependency side by side (relocatable) and `find_package(<name>)` from that prefix works, instead of leaving binaries that point into the site-packages of the build. The package is written from the resolved targets (library, include directory, interface compile and link options), not copied: the one in a wheel is relative to the root of the wheel and does not work from another place. Nothing is installed for `fetch` (the dependency's own `install()` rules join the project's) and `system` (it stays where it is installed). `SDK` is not part of the default pair of keywords (`RUNTIME` and `LICENSE`).

## [0.8.1] - 2026-12-05

### Added

- **`polybind version` follows the build backend to a dynamic version.** When `[project]` says `dynamic = ["version"]` and there is no static version, polybind reads the backend's own setting for where the version lives, so no `--file` is needed: hatch (`[tool.hatch.version] path`, as before), **maturin** (`version` of `[package]` in `Cargo.toml`, or the file of `[tool.maturin] manifest-path`), **setuptools** (`[tool.setuptools.dynamic] version` with `attr = "pkg.__version__"`, found as `pkg/__init__.py` or `pkg.py` in the project or under `src/`, or with `file = "VERSION"`), **flit** (the module of `[tool.flit.module] name`, else the project name), **pdm-backend** (`[tool.pdm.version] source = "file"` and `path`) and **scikit-build-core** (`[tool.scikit-build.metadata.version] input`). Poetry's static `version` in `[tool.poetry]` is read too. Two new kinds of source files are understood, also through `--file` or `[version] file`: `Cargo.toml` (`[package] version`, or `[workspace.package]` when the crate says `version.workspace = true`; a project with only a `Cargo.toml` is detected) and a file with nothing but `X.Y.Z` (`VERSION`, `version.txt`; a leading `v` and the line ending stay). A version made from git tags (setuptools-scm, hatch-vcs, pdm's scm source) has no file to edit, and the error now says so. Show, `major|minor|patch [VALUE]`, `set`, `tag create`, `sync` and `check` all work on every one of them; only the number is rewritten and `pyproject.toml` is left alone. A static `[project] version`, a header under `include/` and `--file` keep their priority. The dynamic version of 4.1 accepts them too. Measured on mmdr (maturin, `0.4.2`), pip-size (hatch, `0.7.0`) and polybind itself (`0.8.0`): `polybind version` reads each one from its unchanged tree; 385 tests pass. Not read yet: a version a backend has to compute (pdm's `source = "call"`, a custom hatch regex).

## [0.8.0] - 2026-12-04

### Added

- **`polybind version` works on a hatch project whose version is a `__version__` in a Python module.** The source of the version can now be `__version__ = "X.Y.Z"` at the top level of a `.py` file (`VERSION` and any case are accepted, as in hatch's default pattern), besides a header and the static `version` of `pyproject.toml`. With no settings, `polybind version` follows `[tool.hatch.version] path` of `pyproject.toml` when the version is dynamic (a static `[project] version` still wins, and a header under `include/` still comes first); `--file pkg/__about__.py` or `[version] file` names the module directly. Show, `major|minor|patch [VALUE]`, `set`, `tag create`, `sync` and `check` all work on it, only the number is rewritten (quotes, annotation, comment and line endings stay), `pyproject.toml` is not touched, and `tag create` commits the module. The dynamic version of 4.1 accepts it too, so `[tool.hatch.version] source = "polybind"` can read and write a `.py` file. Only `X.Y.Z` is accepted (a `1.2.3.dev1` is an error) and exactly one top-level assignment (several is an error). Measured on pip-size: `polybind version`, `minor +` and `set` give the right results on its unchanged tree, and a real hatchling build reports the version of the module. Spec 4.

## [0.7.3] - 2026-12-03

### Fixed

- **`polybind_runtime/__init__.py` registers the DLL directory of a `runtime = true` dependency's Python package without importing the package.** It imported the package to let that package register its own DLLs. A project that must also work with the package blocked (`sys.modules["libstb"] = None` in a test, which is what proves that novasvg needs libstb's library and not its Python module) then could not find `stb.dll` on Windows: `ImportError: DLL load failed while importing novasvg_py`. The build now records where the library sits inside the package (`RUNTIME_DLL_DIRS`, e.g. `libstb` to `sdk/lib`, from the imported target's location), and on Windows the module finds the package on `sys.path` with `importlib.machinery.PathFinder`, which a `sys.modules` entry cannot hide, and calls `os.add_dll_directory()` for that directory. A package that is not installed registers nothing; nothing is imported on any platform.

## [0.7.2] - 2026-12-03

### Fixed

- **`polybind_runtime/__init__.py` imports the Python package of a `runtime = true` dependency only where there is no rpath.** 0.7.1 imported it on every platform, so on Linux and macOS `import <project>` loaded a package that only Windows needs: a project that deliberately does not import the dependency off Windows (novasvg's `test_import_registers_the_libstb_dll_directory_only_where_there_is_one`) failed on macOS. Now the whole of the module's work, the bundled DLL directories and the imports, runs only if `os.add_dll_directory` exists (the function is asked for, not the platform), as the rest of the module already did for the directories.

## [0.7.1] - 2026-12-02

### Fixed

- **`polybind_runtime/__init__.py` no longer fails when the Python package of a `runtime = true` dependency is not installed.** It did a plain `import <package>`, so a build tree (the install tree of a CMake-driven build, a sanitizer build), where the dependency's wheel is not on `sys.path`, could not `import` the project at all. A missing package is skipped; any other error is still raised.

## [0.7.0] - 2026-12-02

### Added

- **Shipping a dependency inside the wheel.** `polybind_install_dep(<name> [RUNTIME [DESTINATION d]] [HEADERS [DESTINATION d]] [LICENSE [DESTINATION d]])` does the `install()` of the shared library, the headers and the license files of a dependency; calling it is the decision, there is no setting. `polybind_package(<package-dir> [TARGET t...])` installs `<package-dir>/polybind_runtime/__init__.py`, which the package imports first (`from . import polybind_runtime`): it registers the bundled DLL directories with `os.add_dll_directory()` on Windows, imports the Python package of every `runtime = true` dependency, and has `__version__`, `DEPS` and `DLL_DIRS`; the module targets get an `$ORIGIN` / `@loader_path` rpath to the bundled libraries. It also installs `polybind_runtime/bundle.json`, the report of what the build resolved and what went into the wheel.
- **`polybind bundle`** reads that report from a wheel, a directory or an importable package (`polybind bundle PATH | --package NAME [--json]`). Spec 8.

### Removed

- The dependency key `bundle`, which was only recorded and never did anything; it is an error now (ship with `polybind_install_dep()` in CMake).

## [0.6.4] - 2026-11-28

### Fixed

- **The `fetch` provider hides our own `CMAKE_MODULE_PATH` entries from the project it fetches.** A fetched project that has a module with the same name as one of ours (`Startup`, `Optimize`, `DynamicVersion`, ...) and appends its own `cmake/` after ours found OUR file on `include()`, and was then built with our flags. The entries inside the source or build tree of the project that resolves the dependency are hidden while the fetched project configures; entries outside them (a package manager's or a toolchain's modules) stay. The value is changed inside the provider function only, so the caller's `CMAKE_MODULE_PATH` is untouched.

## [0.6.3] - 2026-11-27

### Fixed

- **`polybind/dispatch.hpp` compiles with MSVC.** `make_overload` and `make_new_overload` used a local `constexpr bool peers` in the parameter list of the lambda they return; MSVC reports it as `error C3493: 'peers' cannot be implicitly captured because no default capture mode has been specified`. It is now the variable template `detail::has_peers_v<S>`, which needs no capture. Nothing changes for GCC and Clang.

## [0.6.2] - 2026-11-25

### Added

- **Ready-made kinds for the nanobind backend.** `polybind::array_kind<Traits, T>` makes a matrix type of the project a numpy array of `T` in one line (the argument that is read or changed, strict and C-contiguous, and a new array that owns its memory with the shape of the argument); `Traits` says what the matrix is (`matrix<T>`, `view<T>(array)`, `data`, `height`, `width`, `channels`, `empty`). A number (`int`, `double`, `bool`, ...) is a kind for the result of a function. `kind` got a second, defaulted template parameter (existing specialisations are not affected). Spec 15.

## [0.6.1] - 2026-11-25

### Added

- **`polybind version set X.Y.Z`** sets the whole version at once (a leading `v` is fine), in the source and in every `[[version.sync]]` file, like the part commands; `--dry-run` writes nothing.
- **A result can read the argument it came from.** The `wrap` of a kind that makes a new value may be `wrap(R&&, const H& like)`, where `like` is the const_holder of the argument (the plain `wrap(R&&)` is the fallback). An array result can then have the shape of its argument, for example (H, W, 1) in and (H, W, 1) out.

## [0.6.0] - 2026-11-24

### Added

- **`def_dispatch` for functions that make a new value.** A lambda whose first parameter is `const auto&` and that returns a value: `[](const auto& x, my::tone_mode m) { return my::equalize(x, m); }`. The argument is only read (an array may be read-only) and never converted; the result is a new Python object made by `kind<R>::wrap(R&&)` (`R` is what the lambda returns: the same kind or another one, a `new_ret`, a `new_policy`), with the GIL released around the lambda. The lint also reports an `*_inplace` name on such a lambda. Spec 15.
- **C++ dispatch helpers: `polybind/dispatch.hpp` and `polybind/nanobind.hpp`.** One Python name for a function that works on several kinds of data (a class, a `uint8` array, a `float32` array), registered from one generic lambda: `polybind::def_dispatch(m, cls, "equalize_inplace", my_kinds, [](auto& x, my::tone_mode m) -> auto& {...}, ...)`. One overload per kind, array arguments received without conversion (`polybind::strict<...>`: a float64 array is a `TypeError`, not a silent cast), the same object given back so calls chain, enums by name (`polybind::enum_names<E>`, a bad name is a `ValueError`), the GIL released around the lambda, and a lint at import (`POLYBIND_LINT`, a `RuntimeWarning`) that the name `*_inplace` and the lambda agree. nanobind only. Spec 15.
- **`polybind::polybind`**, a CMake target in `polybind/cmake/polybind-config.cmake`: only the include path, from the installed package (`find_package(polybind CONFIG PATHS $(polybind cmake-dir))`) or from a vendored copy (`include()`); it finds and links no binding library. Option `POLYBIND_LINT`.
- **`polybind vendor DIR [--check]`**: copies the headers and the CMake config to `DIR/polybind/` with a `VENDORED` stamp (version, sha256 of each file); `--check` exits 1 for a missing, edited or out-of-date copy.
- pytest marker `native` for the tests that compile a C++ module.

## [0.5.0] - 2026-11-15

### Changed (breaking)

- **`python.commands.cmake-dir` and `python.commands.version` replace `python.module-cli`, `python.cmake-flag`,
  `python.cmake-function` and `python.version-command`.** Three ways to ask a package something (arguments after
  `python -m <module>`, a function call, a whole command) became one: a command, written out whole, as a string or a list.
  `<PYTHON>` in it is the interpreter the resolver found and `<MODULE>` the module name; a first word that is not `<PYTHON>`
  is a console script of the package (it was `python` before, which could not be told from another interpreter, so a first
  word of `python`, `python3` or `py` is now an error). Defaults are what `module-cli = true` did: `<PYTHON> -m <MODULE>
  --cmake-dir` and `<PYTHON> -m <MODULE> --version`; `commands.version = ""` still reads the package metadata, and a version
  command that fails still falls back to it. The old keys are errors that name the key that replaced them. To migrate:
  `cmake-flag = ["py", "--cmake-dir"]` of httpp is `commands.cmake-dir = "<PYTHON> -m httpp py --cmake-dir"`; a module
  without a command line (`module-cli = false`) writes `commands.cmake-dir = ["<PYTHON>", "-c", "print(__import__('nanobind').cmake_dir())"]`
  (no `;` in a command). The CMake side reads `cmake_dir_command` and `version_command` of `polybind deps list --json` instead
  of `module_cli`, `cmake_flag` and `cmake_function`. Spec 5.4.

## [0.4.0] - 2026-11-15

### Added

- **`[[version.sync]]`: files that repeat the version.** `Cargo.toml`, `build.zig.zon`, a Julia `Project.toml` or the
  install snippets of a README cannot read the version from the header. Each is a table with a `file` and a `regex` that has
  the named group `(?P<version>...)` (and an optional `expect`, the number of matches, default 1); there are no presets
  and no file kinds. Commands that write the version (`major|minor|patch VALUE`, `tag set`, `tag create`) write these files
  too, `tag create` commits them with the source, and the new `polybind version sync` writes them without changing the
  source. `polybind version check` compares every file with the source (one line per file that differs, exit 1) and then
  with the latest tag. All files are planned before one is written: a regex that stopped matching, or a file that is
  missing, is an error (exit 2) and nothing changes, the source included. Only the text of the group is replaced, line
  endings stay. Spec 4.2. Measured on ctoon's real tree: `polybind version minor +` with four tables gives the same files as
  its `version.py`.

### Changed (breaking)

- **`polybind gen` is now `polybind wrap`.** `gen` did not say what it makes: the input is a `.pyi` stub, the output is one
  Python class that stands for the C++ template variants (`Box__int32`, `Box__float64` become `Box`). The module is
  `polybind/wrap.py` (was `gen.py`) and the settings section is `[wrap]` (was `[gen]`, reserved, no keys yet). To migrate,
  write `polybind wrap INPUT.pyi` where you wrote `polybind gen INPUT.pyi`. `polybind INPUT.pyi` still gets the hint, now
  pointing at `wrap`. The Python API (`PolybindGenerator`) is unchanged.
- The one-line description in `polybind -h` and in `pyproject.toml` no longer says "wrappers for nanobind, pybind11 and
  Cython" first: polybind is a helper for hybrid C++/Python projects (version, native dependencies) and `wrap` is one of its
  commands. `polybind -h` and the README now list `version`, `deps`, `config`, `cmake-dir` first and `wrap` last.

## [0.3.0] - 2026-11-13

The command line is reorganised into real sub-commands and the package gets a working Python API. Both change how polybind
is called, hence the minor release (while the major version is 0, a minor release may break). To migrate, write
`polybind gen INPUT.pyi` where you wrote `polybind INPUT.pyi`; the dependency and settings files are unchanged.

### Changed (breaking)

- **The command line is one parser with real sub-commands.** `polybind INPUT.pyi` is now `polybind gen INPUT.pyi`; the old
  form is an error that says what to type. `polybind -h` lists `gen`, `version`, `deps`, `config` and `cmake-dir` (it showed
  only `gen` before), and every command and sub-command has its own `-h`. `polybind` alone prints the help.
- Problems the user can fix are one exception, `PolybindError`, printed as `polybind: error: ...` with exit 2. `gen` used
  to exit 1 for a missing file; it exits 2 now. A mistyped command is suggested (`did you mean 'version'?`).
- The tools no longer have their own `main()` / `python -m polybind.version`; each registers with `add_parser`.

### Fixed

- **`import polybind` had no API.** The package's `__init__.py` was empty; the one with `PolybindGenerator` and
  `__version__` sat in the repository root, outside the wheel (and made the root look like a package, so `python -m polybind`
  failed from the parent directory). The API is now in `polybind/__init__.py`, imported on first use so that
  `import polybind` stays cheap. The root `__init__.py` and the unused `requirements.txt` are gone; the test tools are the
  `test` extra of `pyproject.toml`, and CI runs `ctest` like a local checkout does.
- **`python.version-command` may print more than the number.** `python -m httpp --version` prints `httpp 0.8.1`, which the
  resolver took as the version and refused (`>=0.8,<0.9` not satisfied). The version is now the first plain number of the
  first line.

### Notes

- Checked on Linux with Python 3.12 and CMake 3.21, 3.28, 3.31 and 4.4 (the resolver runs on all of them). Windows, macOS and
  Python 3.8 to 3.11 have not been run locally; CI runs Python 3.11 on Linux.
- `bundle` and `[[gen.stubs]]` are still not done (see 0.2.0).

## [0.2.0] - 2026-11-12

polybind grows from a stub generator into a helper for hybrid C++/Python projects: one version, the native
dependencies, and the requirements of a project in one place. The design is in `spec.md`.

### Added

- **`polybind version`** (`major|minor|patch [VALUE]`, `tag`, `tag set`, `tag create`, `check`): the version comes from a
  `*VERSION_MAJOR/MINOR/PATCH` header or from a static `version` in `pyproject.toml`. Writing changes only the number.
  `check` exits 1 when the version is not the latest tag.
- **Settings files**: `polybind.toml` and `[tool.polybind]` in `pyproject.toml` (the first wins, key by key), with a
  `schema` key, dashes in key names, and errors that suggest the key you meant. `polybind config` shows the effective
  settings and where each came from.
- **Native dependencies**, `[deps.<name>]` and `[optional-deps.<group>.<name>]`: `version-spec`, `targets`, `find-package`,
  `optional`, `prefer-provider`, `runtime` / `buildtime`, `bundle` (recorded, not implemented yet), and the provider tables
  `python.*` and `fetch.*`.
- **`polybind.lock`**: the pinned tag, provider and commit per dependency, written only by `polybind deps record`.
- **CMake resolver** (`PolybindDeps.cmake`, found with `polybind cmake-dir`): `polybind_deps_load()`,
  `polybind_resolve_dep(<name>)` and the `polybind_deps_record` target. Providers: `python` (installed with uv or pip),
  `fetch` (git, newest tag in range, moved-tag check by commit) and `system`. Options: `POLYBIND_DEPS_PROVIDER`,
  `POLYBIND_DEPS_PREFER_PROVIDER`, `POLYBIND_DEPS_PYTHON`, `POLYBIND_DEPS_PIN`, `POLYBIND_DEPS_STRICT`,
  `POLYBIND_DEPS_OFFLINE`. After a resolve, `POLYBIND_DEP_<N>_FOUND`, `_PROVIDER` and `_VERSION` are set.
- **`polybind deps`**: `validate`, `list`, `requirements`, `install`, `export` and `record`.
- **`python.version-command`**: how the version of a Python dependency is found. By default `python -m <module>
  --version`; a string or a list; `""` reads the package metadata; a first word other than `python` runs a console script
  of the package. A command that fails falls back to the package metadata.
- **Build plugin for scikit-build-core**: a dynamic-metadata provider, so that with `polybind` in
  `[build-system].requires` and `[[tool.dynamic-metadata]] provider = "polybind.metadata"`, the build requirements of
  `polybind.toml` are installed into the isolated build environment and the runtime ones (and extras) go into the wheel
  metadata. See `spec.md` 7.2 and the README.
- **Dynamic version**: with `dynamic = ["version"]` the version is read from the header, by the scikit-build-core provider
  and by a hatch version source (`[tool.hatch.version] source = "polybind"`, `hatch version X.Y.Z` writes the header). A
  `pyproject.toml` cannot be the source of a dynamic version.
- Tests that run the real CMake, pip, uv and git, and a real scikit-build-core build (`tests/test_resolver.py`,
  `tests/test_metadata.py`).

### Changed

- `.polybind` is replaced by `polybind.toml`.
- The tests no longer hard-code the repository's own version.

### Notes

- Checked on Linux with Python 3.12, CMake 4.4, uv 0.11, pip 26 and scikit-build-core 1.1.2 only. Windows, macOS, Python
  3.8 to 3.11 and older scikit-build-core releases have not been run, so `requires-python >= 3.8` is still a claim, not
  a measurement.
- The build plugin takes no settings: groups cannot be selected at build time.
- `bundle` (shipping a dependency's shared library inside the wheel) and `[[gen.stubs]]` are not done.
- 0.1.0 on PyPI has no build plugin: use 0.2.0 or later in `[build-system].requires`.

[0.3.0]: https://github.com/mohammadraziei/polybind/releases/tag/v0.3.0
[0.2.0]: https://github.com/mohammadraziei/polybind/releases/tag/v0.2.0
