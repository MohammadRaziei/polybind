# connective specification

Status: living document, describes 0.16.0. This document is the contract the code is written against. When code and spec disagree, one of them is a bug and the disagreement is fixed on the spot, in the spec or in the code.

Every rule carries a tag:

| tag | meaning |
|---|---|
| **[done]** | implemented and covered by tests |
| **[decided]** | decided by the project owner, not implemented yet |
| **[proposed]** | proposed while writing this spec, waiting for the owner's yes or no |
| **[open]** | not decided; the options are listed |
| **[unverified]** | rests on documentation or reading, not on a run; must be tested before the code depends on it |

Nothing in this spec has been run on Windows, macOS, or on Python older than 3.12.

## Contents

1. Purpose and scope · 2. Principles · 3. Files and precedence · 4. Version · 5. Dependencies · 6. Optional groups ·
7. Requirements and build plugin · 8. Bundle · 9. Lock · 10. CMake resolver · 11. Command line · 12. Repository and tests ·
13. Milestones · 14. Open questions · 15. Dispatch helpers and vendor · 16. sync, upgrade, repair · 17. deps add and remove ·
18. init · 19. build

Section numbers are referenced by code and tests: do not renumber them.

## 1. Purpose and scope

connective is a small toolbox for **hybrid C++/Python projects** (httpp, mbedtls, liburlparser, libspeech): C++ libraries that ship Python wheels and depend on each other. It sits **on top of** nanobind, pybind11, Cython, cython-cmake and scikit-build-core. It does not replace or wrap any of them.

Tools, each independent of the others and each reading the same settings:

| tool | purpose | state |
|---|---|---|
| `wrap` | one Python class per C++ template group from `.pyi` stubs | exists (`connective wrap INPUT.pyi`; was `gen`, renamed) |
| `version` | one source of truth for the project version, git tags | **[done]** |
| settings | `connective.toml` / `[tool.connective]` | **[done]**, being revised (section 3) |
| `deps` | native dependency declaration, resolution, lock | **[done]**: settings, lock, CMake resolver, record (M2, M3) |
| build plugin | puts the declared dependencies into the build and runtime requirements | **[done]** (section 7.2) |
| `bundle` | ships a dependency's shared library inside our wheel: `connective_install_dep()` in CMake, the report `connective bundle` | **[implemented]** (section 8) |
| `dispatch` | C++ headers: one Python name for a function that works on several kinds of data (section 15) | **[done]**, nanobind backend |
| `vendor` | copies the dispatch headers and their CMake config into a project, with a stamp | **[done]** |
| `sync`, `upgrade`, `repair` | keep the vendored copy and lock current; repair wheels | **[done]** (section 16) |
| `init` | adopts connective in an existing project | **[done]** (section 18) |

Non-goals:

- Pure-Python dependencies (librosa, numpy, pytest, ...). They belong in `pyproject.toml`. A dependency in connective is a native library that has a CMake package. **[decided]**
- Low-level build helpers (`find_package` modules for nanobind, pybind11 or Cython). **[decided]** The target `connective::connective` of section 15 is not one: it adds an include path for connective's own headers and finds or links no binding library.
- Replacing auditwheel, delocate or delvewheel.

## 2. Principles

1. **Python's standard library only**, plus `tomli` on Python older than 3.11. No other runtime dependency. **[decided]**
2. **Tools do not import each other.** They share only the settings loader.
3. **A project that has no connective settings never needs a TOML reader.** `connective version` works there as before.
4. **Every option has a default.** A dependency written as `[deps.liburlparser]` alone is valid. **[decided]**
5. **What is wanted is written by hand, what was done is written by the tool.** Humans write `connective.toml`; only connective writes `connective.lock`. `init` and `deps add/remove` edit the settings on request (sections 17 and 18).
6. **Errors name the file and the key** and suggest the closest valid key. Warnings are for things that can still work.
7. Python: `requires-python >= 3.9`; on Python < 3.11 `tomli` is installed automatically. **[decided]**

## 3. Files and precedence

| file | written by | content |
|---|---|---|
| `connective.toml` | a human | settings and dependencies; keys at top level |
| `[tool.connective]` in `pyproject.toml` | a human | the same keys, one level down |
| `connective.lock` | connective only (`deps record`, `deps remove`, `vendor --deps`, `sync`) | the pinned tag and provider per dependency, resolved settings, vendored file hashes; a separate file, never inside `pyproject.toml` **[decided]** |

Precedence, later wins, merged key by key: `[tool.connective]` < `connective.toml` < command line.

`.connective` (no extension) is **replaced** by `connective.toml` (like `ruff.toml`); nothing was published under the old name. **[decided]**

Key names use dashes (`tag-format`, `version-spec`), like pyproject and ruff. **[decided]**

Top level keys: `schema` (integer, must be `1` when present), and the sections `version`, `wrap`, `deps`, `optional-deps`, `vendor` (section 16). An unknown section or key is an error with a suggestion. **[done]** for the mechanism.

sdist: `pyproject.toml` is always in an sdist; `connective.toml` and `connective.lock` must be listed (scikit-build-core: `sdist.include`), otherwise a build from the sdist loses its requirements. Putting everything in `[tool.connective]` avoids this, except for `connective.lock`.

## 4. `[version]` and `connective version` **[done]**

Source of truth, one of:

- a header with `#define <PREFIX>VERSION_MAJOR`, `..._MINOR`, `..._PATCH` (`(N)` accepted), or
- a Python module with a top-level `__version__ = "X.Y.Z"` (also `VERSION`, any case; quotes, an annotation and a trailing comment stay), the file hatch reads with `[tool.hatch.version] path`, or
- the `version = "X.Y.Z"` of `[package]` in a `Cargo.toml` (`version.workspace = true` follows `[workspace.package]`), or
- a file that holds nothing but `X.Y.Z` (`VERSION`, `version.txt`; a leading `v` and the line ending stay), or
- the static `version = "X.Y.Z"` of `[project]` (or of `[tool.poetry]`) in a `pyproject.toml`.

Keys: `file`, `prefix` (text before `VERSION_MAJOR`; default detected), `tag-format` (default `v%s`).

Detection without settings: one header under `include/` or the root that defines the macros; several is an error; else the `pyproject.toml`: its static `version` (`[project]`, then `[tool.poetry]`), or, when the version is dynamic, the file that the build backend names. The backends are tried in this order and the first one that names a file wins: hatch (`[tool.hatch.version] path`), maturin (`Cargo.toml` next to `pyproject.toml`, or `[tool.maturin] manifest-path`; recognised by `build-backend` or a `[tool.maturin]` table), setuptools (`[tool.setuptools.dynamic] version` with `attr = "pkg.__version__"`, resolved to `pkg/__init__.py` or `pkg.py` in the project or under `src/`, or with `file = "VERSION"`), flit (the module of `[tool.flit.module] name`, else the project name with `-` as `_`), pdm-backend (`[tool.pdm.version] source = "file"` and `path`) and scikit-build-core (`[tool.scikit-build.metadata.version] input`). The named file must exist, and its kind decides the source (`.py`, `Cargo.toml`, a plain version file). A static version wins over all of them. A version made from git tags (setuptools-scm, hatch-vcs, pdm's scm source, versioningit) has no file: the error says so. With no `pyproject.toml`, a `Cargo.toml` is the source. `--file x.py` (or `version.file`) names a source directly, whatever the kind. Everything is found line by line, so no TOML reader is needed. Not read: a backend that has to be run to know the version (pdm's `source = "call"`, a custom regex of hatch); asking the backend through PEP 517 is the open idea for that.

The Python source accepts only `X.Y.Z` (a `1.2.3.dev1` is an error: connective writes three numbers), exactly one top-level assignment (several is an error), and writes only the number, line endings included. The `pyproject.toml` is not changed. `prefix` has no meaning for it.

Commands: `connective version [major|minor|patch [VALUE]]`, `tag`, `tag set`, `tag create [major|minor|patch|X.Y.Z]`, `check`. `VALUE` is a number or an offset (`+`, `-`, `+N`, `-N`, never below 0). Options: `--root`, `--file`, `--prefix`, `--tag-format`, `--dry-run`.

Rules: writing changes only the number, never comments or other tables; `tag create` refuses an existing tag and commits only the version file; `check` exits 1 when the version is not the latest tag; exit code 2 for a user error.

### 4.1 Dynamic version **[done]**

`[project].dynamic = ["version"]` lets a build backend ask connective for the version, so the header stays the only place it is written. The source is the one of section 4 with the same `[version]` settings (`file`, `prefix`), with one difference: it cannot be a `pyproject.toml`, because a dynamic version is not written there (that is an error, not a fallback).

- scikit-build-core: the provider of 7.2 returns `version` when `"version"` is in `[project].dynamic` (`[[tool.dynamic-metadata]] provider = "connective.metadata"`).
- hatch: `[tool.hatch.version] source = "connective"` (entry point group `hatch`, `connective/hatch_plugin.py`, imported only by hatch). `hatch version X.Y.Z` writes the header too.

The source may also be a Python module (`version.file = "pkg/__about__.py"`), so a hatch project that keeps `__version__` in a file works with `connective version` as it is, with hatch's own `path` source left in place and nothing to change in `pyproject.toml`; with `source = "connective"` hatch reads and writes that same file.

Measured: real isolated builds with pypa/build (pip installs connective from a local wheel) with both backends give `demo-1.2.3`, for a header with `1.2.3`; hatch's own build and `set_version` are covered by `tests/test_metadata.py`. Linux only.

### 4.2 Files that must repeat the version: `[[version.sync]]` **[done]**

Some files cannot read the version from the source: `Cargo.toml`, `build.zig.zon`, a Julia `Project.toml`, the install snippets of a README. Each one is a table of `[[version.sync]]` (in `[[tool.connective.version.sync]]` of `pyproject.toml`, or `[[version.sync]]` of `connective.toml`). There are no presets and no file kinds: a file and a regex, nothing else.

| key | type | default | meaning |
|---|---|---|---|
| `file` | string | required | path from the project root |
| `regex` | string | required | Python `re` syntax; must have the named group `(?P<version>...)` around the version text |
| `expect` | integer >= 1 | `1` | how many times the regex must match in the file |

Rules:

1. No flags are added: write `(?m)` for `^` and `$` per line, `(?s)` for `.` across lines.
2. Writing replaces only the text of the `version` group, in every match. Everything else in the file stays byte for byte (line endings too).
3. A match count other than `expect` is an error (exit 2), a file that does not exist too: a regex that stopped matching must not let a file drift. The same file may appear in several tables (a README with two snippets); each regex sees the text the one before it wrote.
4. All files are planned before one is written: when one table fails, no file changes, the version source included.
5. The value written is the version itself (`X.Y.Z`), whatever is around it in the file.
6. A bad table (unknown key, missing `file` or `regex`, a regex that does not compile, no `version` group, `expect` below 1) is a settings error that names the table (its number) and the key.

Commands: `connective version sync` writes the current version into every table (without changing the source). `major|minor|patch VALUE`, `tag set` and `tag create` write the source and then every table. `tag create` stages and commits the source and every file of a table, and nothing else. `check` also compares every table with the source and exits 1 with one line per file that differs (`README.md: 0.8.0 (expected 0.9.0)`), then compares with the latest tag as before. `--dry-run` lists the files that would change.

Example, the four files of ctoon:

```toml
[[tool.connective.version.sync]]
file = "Cargo.toml"
regex = '(?m)^version = "(?P<version>[^"]*)"'

[[tool.connective.version.sync]]
file = "build.zig.zon"
regex = '\.version = "(?P<version>[^"]*)",'

[[tool.connective.version.sync]]
file = "src/bindings/julia/Project.toml"
regex = '(?m)^version = "(?P<version>[^"]*)"'

[[tool.connective.version.sync]]
file = "README.md"
regex = '(?m)^[ \t]*GIT_TAG[ \t]+v(?P<version>\d+\.\d+\.\d+)[ \t]*$'
```

## 5. Dependencies: `[deps.<name>]` **[decided]** unless tagged

A dependency is a native library with a CMake package, usually also a pip package. `<name>` matches `[A-Za-z0-9][A-Za-z0-9._-]*`.

### 5.1 Keys and defaults

| key | type | default | meaning |
|---|---|---|---|
| `description` | string | `""` | free text |
| `version-spec` | string | `""` (any) | comma separated clauses of `~=`, `>=`, `>`, `<=`, `<`, `==`, `!=` and a plain number (`>=2.2.0,<3`); see 5.6 |
| `targets` | list of strings | `["<name>::<name>"]` **[proposed]** | imported targets that must exist after resolving |
| `find-package` | string | the name | argument of `find_package()` |
| `optional` | bool | `false` | may be missing: no error, `CONNECTIVE_DEP_<NAME>_FOUND` is false, the feature is left out |
| `prefer-provider` | string | `""` | order of `auto` (5.3) |
| `runtime` | bool | `false` | also exported to `[project].dependencies` |
| `buildtime` | bool | `true` | added to the build requirements |
| `python.*` | table | absent = provider off | 5.4 |
| `fetch.*` | table | absent = provider off | 5.5 |

Validation (errors unless said otherwise):

1. unknown key, wrong type;
2. `runtime = false` and `buildtime = false` together;
3. `version-spec` must follow 5.6 (no `rc`/`post` suffixes, no `*`);
4. `prefer-provider` is one of `python`, `uv`, `pip`, `fetch`, `system`, or empty;
5. `runtime = true` needs the python provider on, because only a pip package can be a Python requirement **[proposed]**;
6. `bundle` was a setting once; it is an error now (section 8: shipping is written in CMake).

### 5.2 Providers

| provider | what it does |
|---|---|
| `uv` | installs the package with uv into the build tree, never into the user's site-packages |
| `pip` | the same with pip |
| `python` | uv when it is found, else pip |
| `fetch` | `git clone --depth 1` of one tag with FetchContent: no Python, no history; submodules only with `fetch.submodules` |
| `system` | `find_package()` on the normal search path; never part of `auto` |

A dependency that is already importable (installed in the build tree, in the build environment, in a conda environment) is used without installing. With the pin on, an installed version that is not the recorded one is replaced. The query snippets have no `;` in them: it would split the argument (a CMake list).

`CONNECTIVE_DEPS_PYTHON_INSTALLER` does not exist: the installer is part of the provider name. Its old value `none` ("use only what is already importable") is `CONNECTIVE_DEPS_OFFLINE`.

A provider is **on only when its table exists**: any `python.*` key (or `python = {}`) turns on `python`/`uv`/`pip`; `fetch.url` turns on `fetch`. A dependency with neither can only be found by `system` when it is forced.

### 5.3 Selection

1. `CONNECTIVE_DEPS_PROVIDER_<NAME>` or `CONNECTIVE_DEPS_PROVIDER` (not `auto`) forces one provider and nothing else is tried; failing is an error.
   The value `lock` forces what `connective.lock` records (`fetch`, or `python` for `uv`/`pip`); a dependency with no record is an error. It is not a `prefer` value. **[done]**
2. With `auto`, the order is: the preferred provider (the more specific wins: `CONNECTIVE_DEPS_PREFER_PROVIDER_<NAME>`, `CONNECTIVE_DEPS_PREFER_PROVIDER`, then `prefer-provider`), then the provider recorded in `connective.lock` (`fetch` goes first, `uv` and `pip` count as `python`) **[proposed]**, then `python`, then `fetch`. Preferring `uv` or `pip` tries that installer instead of `python`; the others follow. **[done]**
3. `prefer-provider = "python"` when `[deps.X.python]` is absent: a warning, and the order goes on without it.
4. A provider that is off is skipped silently, except in step 3.

### 5.4 python provider

| key | default | meaning |
|---|---|---|
| `python.package` | the name | pip name |
| `python.module` | package with `-` replaced by `_` | module name |
| `python.commands.cmake-dir` | `"<PYTHON> -m <module> --cmake-dir"` | the command that prints the CMake directory: a string (split like a shell would) or a list of non-empty strings; **always the whole command** |
| `python.commands.version` | `"<PYTHON> -m <module> --version"` | the command that prints the version, written the same way; `""` reads the package metadata |

Rules of a command:

1. `<PYTHON>` in a word is the interpreter the resolver found (`CONNECTIVE_DEPS_PYTHON`, or the one it searched for), `<MODULE>` is the module name. Nothing else is replaced. There is no special first word: a first word of `python`, `python3` or `py` is an error that says to write `<PYTHON>` (it would run another interpreter than the one the package was installed for).
2. A command whose first word is not `<PYTHON>` starts a console script of the package, e.g. `"mbedtls-cli --version"`: it is looked for in the scripts directory of the install (`bin`, `Scripts` on Windows) and then on `PATH`.
3. The command runs with the install directory in front of `PYTHONPATH`. It has no `;` in it (a `;` would split the argument: CMake list).
4. The version is the first plain number (a leading `v` dropped) of the first line the command prints, so `0.8.1` and `httpp 0.8.1` (what argparse's `version=` prints) both give 0.8.1; when no word is a number, the last word is used as it is. A version command that fails or prints nothing falls back to the package metadata (a module without a command line needs no setting for that); a CMake-dir command that fails means the package is not usable.

A module without a command line (nanobind, pybind11) names the command that prints its directory:

```toml
[deps.nanobind.python]
commands.cmake-dir = ["<PYTHON>", "-c", "print(__import__('nanobind').cmake_dir())"]
```

httpp: `commands.cmake-dir = "<PYTHON> -m httpp py --cmake-dir"` (`python -m httpp --cmake-dir` does not exist). Known conventions: httpp and pybind11 print the directory with `get_cmake_dir()`, nanobind with `cmake_dir()`.

The keys of 0.3.0 (`module-cli`, `cmake-flag`, `cmake-function`, `version-command`, `version-flag`) are errors that name the key that replaced them.

Verified in httpp's source: `python -m httpp --cmake-dir` does not exist; the CMake dir is printed by `python -m httpp py --cmake-dir`. libspeech reads it with `commands.cmake-dir` of this table.

### 5.5 fetch provider

| key | default | meaning |
|---|---|---|
| `fetch.url` | none | git url; this is what turns the provider on |
| `fetch.tag-format` | `"v%s"` | tag name for a version; must contain `%s` |
| `fetch.build-options` | `{}` | CMake options of the fetched project; string values |
| `fetch.submodules` | `false` | also clone the git submodules of the fetched project, recursively; recorded in the lock only when `true` |

### 5.6 Version check

**[done]** (ported from httpp's `Deps.cmake`, `connective_version_satisfies`). A clause is an operator and a plain number; numbers compare as CMake's `VERSION_*` does, so `1.0` equals `1.0.0`. `~=2.2.1` means `>=2.2.1,<2.3` and `~=2.2` means `>=2.2,<3` (at least two numbers). A version that is not a plain number (`0.0.0+unknown`) satisfies only an empty spec.

A provider whose version is outside `version-spec` has not delivered: the next provider is tried. When the version found is not the version in `connective.lock`, it is a warning, and an error with `CONNECTIVE_DEPS_STRICT`.

## 6. Optional groups: `[optional-deps.<group>.<name>]` **[decided]**

Same keys and same rules as `[deps.<name>]`. The group is a pip extra (`pip install pkg[group]`): an entry with `runtime = true` lands in `[project.optional-dependencies].<group>`.

Not the same as `optional = true`: that is a CMake-level "may be absent", an extra is pip metadata.

**[open]** when the `buildtime` requirements of a group are added:

- (a) only when the group is selected at build time (`--config-settings connective.groups=test` or `CONNECTIVE_GROUPS=test`); this is what the code assumes until told otherwise;
- (b) never: `buildtime` is rejected inside a group.

## 7. Requirements and the build plugin

### 7.1 Requirements **[decided]**, formatting **[proposed]**

`connective deps requirements --kind build|runtime|extra:<group>` prints one PEP 508 requirement per line: `<python.package><version-spec>`, for every dependency with the python provider on and the matching flag set. A dependency without the python provider produces none.

### 7.2 Plugin **[done]**, verified on scikit-build-core 1.1.2 and Linux only

`connective` in `[build-system].requires` is enough to get the requirements of `connective.toml` into the build and into the wheel. It is a **dynamic-metadata provider** for scikit-build-core (`connective/metadata.py`), registered by an entry point (`dynamic_metadata.provider`, named `connective.metadata` like the providers of scikit-build-core itself), so the backend stays `scikit_build_core.build` and no PEP 517 backend of ours is needed:

```toml
[build-system]
requires = ["scikit-build-core", "connective"]
build-backend = "scikit_build_core.build"

[project]
dynamic = ["dependencies"]            # and "optional-dependencies" when there are optional-deps groups

[[tool.dynamic-metadata]]
provider = "connective.metadata"
```

scikit-build-core asks the provider twice. `get_requires_for_dynamic_metadata` returns the `build` requirements of 7.1, and pip installs them into the isolated build environment before the build starts. `dynamic_metadata` returns `dependencies` (kind `runtime`) and `optional-dependencies` (one `extra:<group>` each), for the fields `[project].dynamic` lists. Static values in `[project]` are merged with them (PEP 808, add-only). A requirement with no declared field to go into is an error, never dropped silently. The entry takes no settings.

Measured (pip's isolated environment and `python -m build`, a project whose `connective.toml` has a buildtime-only and a runtime dependency): both build requirements were installed into the build environment and importable by CMake; the wheel metadata has `Requires-Dist` for the runtime one only; the CMake resolver found both with `CONNECTIVE_DEPS_OFFLINE=ON`, so it had to install nothing; building a wheel from the sdist works the same, with `sdist.include = ["connective.toml"]`.

Why it cannot loop (the code keeps these rules):

1. The provider only reads files in the project directory. It never runs pip, uv, cmake or a build, so nothing it does can start another build.
2. It never lists `connective` itself (the line in `[build-system].requires` is the only route to it).
3. Its two answers come from the same files and do not depend on the environment or on each other, so asking twice, in another build state, or from an sdist gives the same lists.
4. The CMake resolver runs after it: what the provider put into the build environment is found there first, and the resolver installs only what is missing and only when it is not offline.

Notes:

- The entry point exists only in an *installed* connective. The release that contains the provider needs a new version number: with `0.1.0` unchanged, pip took the older `0.1.0` from PyPI, which has no provider, and the build failed with `Unknown dynamic-metadata provider 'connective'`.
- `connective.toml` must be in the sdist (`sdist.include`), or keep everything in `[tool.connective]`.
- Not run: Windows, macOS, pip older than the one used, scikit-build-core older than 1.1.2 (`[[tool.dynamic-metadata]]` is its newer interface; the minimum version is not known). Groups selected at build time (section 6, option a) are not supported by the provider: it takes no settings.
- The thin PEP 517 backend and `build.requires` fallbacks were not needed.

### 7.3 `connective deps install` **[done]**

Puts the Python requirements of a project into an environment without installing the project, so a developer (or a non-isolated build) can have nanobind, scikit-build-core, numpy and the native dependencies that are pip packages with one command. **There is no `[python-deps]` section**: pure-Python requirements stay in `pyproject.toml`, the standard place, and connective reads them without changing them **[decided]**. Declaring them a second time would need dynamic metadata and take the static metadata away from tools that read `pyproject.toml` without building.

Sources, merged, `pyproject.toml` first, without duplicates (exact string) and without `connective` itself: `[build-system].requires`, `[project].dependencies`, `[project.optional-dependencies]`, `[dependency-groups]` (PEP 735, `include-group` followed, names normalised, a cycle is an error), and the pip packages among `[deps]` and `[optional-deps]` (7.1).

Kinds: `build`, `runtime`, `extra:<name>`, `group:<name>`, `all`. `--all` is `--kind all`: build, runtime, every extra (of either source) and every dependency group. Default without a kind: `build` and `runtime`. An installed `extra:<name>` also selects the connective group of that name, so its `buildtime` entries join `build` (section 6, option a).

Installer: `--installer auto|uv|pip` (uv when found, else pip), into the environment of `--python` (default: the running interpreter), arguments after `--` go to `uv pip install` / `pip install` (`--target`, `--upgrade`, ...), `--dry-run` shows the requirements and the quoted command, the installer's exit code is the command's. A requirement is passed as one argument, markers included.

**From CMake** (`ConnectiveDeps.cmake`): `connective_python_setup([ROOT] [PYTHON] [EXTRAS ...] [GROUPS ...] [POST_INSTALL <module> ...])` installs what is missing of `[build-system].requires`, `[project].dependencies`, the `python.package` wheels of `[tool.connective.deps]` (a table group goes with the extra of its name) and the named extras and groups; `connective_python_requires(<requirement>... [PYTHON])` of just those. **Neither needs `connective` to be installed** **[decided]**: the check is a short script inside the module, which repeats part of `install.py` (reading `pyproject.toml`) and, unlike `deps install`, treats `connective` as a requirement like any other. It checks name, version, markers and one level of extras with `packaging` or the copy in pip (with neither, the installer gets the whole list). A refused installation is a `FATAL_ERROR` that names the virtual environment; `--break-system-packages` is never passed and no environment is created. Under `SKBUILD` nothing happens; with `CONNECTIVE_DEPS_OFFLINE` the missing ones are only reported. `POST_INSTALL` runs `python -m ...` only after something was installed.

`connective deps requirements --with-pyproject` prints the same list (kinds `group:<name>` and `all` too) for use in a pipeline.

## 8. `bundle` **[implemented]**

Shipping a dependency inside the wheel is not a setting: the project writes it in its CMakeLists, because every project has its own layout and connective should not guess directories in TOML. Calling `connective_install_dep()` is the decision; an `if()` around it is the project's own switch. (The key `bundle` of 0.2 to 0.6 was only recorded; it is an error now.)

```cmake
connective_package(novasvg TARGET novasvg_py)                 # the package directory (a wheel path) and the module targets
connective_resolve_dep(libstb)
connective_install_dep(libstb)                                # RUNTIME and LICENSE, below novasvg/connective_runtime/libstb/
connective_install_dep(libstb RUNTIME DESTINATION novasvg/sdk/lib HEADERS DESTINATION novasvg/sdk/include)

# A C++ installation (not a wheel): the dependency that came from a Python package joins the project's install prefix
if(NOT SKBUILD)
    connective_install_dep(libstb SDK)                        # lib/libstb.so, include/, lib/cmake/libstb/ below the prefix
endif()
```

```python
# novasvg/__init__.py, before the native module
from . import connective_runtime  # noqa: F401
```

- `connective_install_dep(<name> [RUNTIME [DESTINATION d]] [HEADERS [DESTINATION d]] [LICENSE [DESTINATION d]] [SDK [DESTINATION d]])`: no keyword means `RUNTIME` and `LICENSE`. Without `DESTINATION` the files go to `<package>/connective_runtime/<name>/{lib,include,licenses}`; `DESTINATION` needs no `connective_package()`.
  - `RUNTIME`: `install(IMPORTED_RUNTIME_ARTIFACTS ...)` (CMake 3.21) for an imported target, `install(TARGETS ... RUNTIME LIBRARY)` for one the fetch provider built. Targets that are not shared libraries are skipped (a warning when none is).
  - `HEADERS`: `INTERFACE_INCLUDE_DIRECTORIES` without generator expressions (`$<BUILD_INTERFACE:...>` is read, `$<INSTALL_INTERFACE:...>` is skipped).
  - `SDK`: what a C++ installation needs of a dependency that came from a Python package (providers `python`, `uv`, `pip`), below `DESTINATION` (default: the install prefix itself), in the usual layout: the shared library in `lib/` (a DLL in `bin/`, its import library in `lib/`; on Linux also the libraries that auditwheel vendored in the wheel's `<package>.libs/`, beside the copy, whose RPATH is then set to `$ORIGIN`, because the wheel's one points at `../../../<package>.libs`), the include directories of the targets in `include/`, and a CMake package written by connective, `lib/cmake/<name>/<name>Config.cmake` and `<name>ConfigVersion.cmake` (the version of the dependency; for `0.x` only the same minor version is compatible). The installation then holds the project and its dependency side by side, relocatable, and `find_package(<name>)` from that prefix finds the copy. The package is written from the targets as they were resolved (library file, include directory, `INTERFACE_COMPILE_OPTIONS`, `_DEFINITIONS`, `_FEATURES`, `INTERFACE_LINK_OPTIONS`) and not copied from the Python package, because the CMake package of a wheel is relative to the root of the wheel (`site-packages`), not to itself, and would not work from another place. Nothing is installed for `fetch` (the dependency is built in this tree and its own `install()` rules join ours) and for `system` (it stays where it is installed). For a wheel the project does not call it (`if(NOT SKBUILD)`): the wheel depends on the dependency's own wheel.
  - `LICENSE`: `LICENSE*`, `LICENCE*`, `COPYING*`, `NOTICE*` of the fetched source, or of the nearest directory above the package's CMake directory that has them (the `.dist-info` of the Python package included). A warning when there is none: redistributing a library means shipping its license.
  - A dependency that is `runtime = true` and whose `RUNTIME` is installed warns: the wheel then depends on the Python package, which brings its own copy of the library.
- `connective_package(<package-dir> [TARGET t...] [RUNTIME_DIR name])`: once per project, before or after `connective_install_dep()` (the files are written at the end of the top-level CMakeLists). It installs into `<package-dir>/connective_runtime/`:
  - `__init__.py`, the module the package imports first. Windows has no rpath: it calls `os.add_dll_directory()` for every directory with a bundled library that exists, and for the directory with the shared library of every `runtime = true` dependency's Python package (`RUNTIME_DLL_DIRS`, package to directory relative to it, e.g. `libstb` to `sdk/lib`, taken from the imported target's location at build time), and keeps the handles. The package is looked up on `sys.path` (`importlib.machinery.PathFinder`) and not imported: the library is what the module needs, the project works with the package blocked (a test that puts `None` in `sys.modules`), and nothing is paid for loading it. A package that is not installed registers nothing: a build tree has no wheel of the dependency on `sys.path` and finds the library through its runpath. Where `os.add_dll_directory` is missing (everything but Windows; the function is asked for, not the platform) the module does nothing: the rpath finds the libraries there. It has `__version__` (`SKBUILD_PROJECT_VERSION`, else `PROJECT_VERSION`), `DEPS` (name to version), `DLL_DIRS` and `RUNTIME_DLL_DIRS`.
  - `bundle.json`, the report (schema 1): `package`, `version`, `connective` (the version that configured the build), and per resolved dependency `version`, `provider`, `runtime` and `installed`: for each of `runtime`, `headers`, `license` that was installed its `destination`, and for `runtime` the `targets` and `files` (file names are known for imported targets), for `license` the `files`. A dependency that was resolved but not shipped has `"installed": {}`.
  - Every `TARGET` gets an `INSTALL_RPATH` (`$ORIGIN` on Linux, `@loader_path` on macOS) to the bundled library directories, relative to the package directory.
- `connective bundle PATH | --package NAME [--json]` reads the reports: of a `.whl`, of a directory (a package, a site-packages, an unpacked wheel), of a `bundle.json`, or of an importable package (found without importing it), and prints per dependency its version, provider and what of it is inside. Exit 2 when there is no report (the package was not built with `connective_package()`) or its schema is not 1.
- It is a module of the package that connective writes, not a top-level package: two wheels would otherwise install the same directory.

Constraints:

- Two wheels that each bundle the same library load it twice into one process (duplicated state and symbols). Shipping is opt-in per project; libspeech keeps httpp external.
- A fetched dependency's own `install()` rules join ours (it is not `EXCLUDE_FROM_ALL`): with `fetch`, bundling installs what that project installs besides what `connective_install_dep` does. Not designed yet.
- Overlap with auditwheel, delocate and delvewheel: a library inside the wheel is found by them; not run anywhere but Linux. Windows (the `add_dll_directory` branch is tested with a fake `os`) and macOS are unverified.

## 9. `connective.lock` **[decided]**

TOML, separate file at the project root, written only by connective, committed:

```toml
schema = 1

[deps.liburlparser]
tag      = "v2.2.0"
provider = "fetch"
commit   = "1cc8355a90720d282e5b66fdb06063396d9194f4"
```

| key | rule |
|---|---|
| `tag` | required; the tag that passed the tests (`deps record`), or one not yet built (`deps update`); may be a commit id; no version, date or tested-by |
| `provider` | required; `fetch`, `uv` or `pip`, whichever delivered it; `system` is never recorded |
| `commit` | optional; only with `fetch`; when present, a tag that now points elsewhere is an error (`CONNECTIVE_DEPS_PIN`), when absent the check is skipped |

Rules:

- `uv` and `pip` count as one when the lock is read.
- With `uv`/`pip`, the version is the tag with `fetch.tag-format` stripped (`v2.2.0` becomes `2.2.0`). A tag that is a commit id cannot name a pip version, so it works with `fetch` only.
- A lock entry whose dependency is unknown is a warning (stale); a `commit` with `uv`/`pip` is an error.
- Whether a provider mismatch is a warning or an error: warning **[proposed]**.
- Whether the file is TOML or JSON: TOML **[open]**.

The lock names its settings file, relative to itself: `[connective] settings = "pyproject.toml"` (or `connective.toml`). It is set
when the lock is first written: `connective.toml` if present, else `pyproject.toml`. If the named file is missing, or a lock
without the key has no settings file beside it, the commands that write the lock (and `sync --check`) stop with an error and
write nothing. **[done]**

**[proposed]**, for 0.14.0: a `lock` key in the settings for another location, and `--config FILE` for every command; paths are
relative to the file that states them, and a disagreement between the two files is an error. A vendored copy must then record
the lock's relative path, inside the project, because CMake does not read the settings.

## 10. The CMake resolver **[done]**

`connective/cmake/ConnectiveDeps.cmake`, ported from httpp's `Deps.cmake` (`HTTPP_` is `CONNECTIVE_`). The project includes it from the installed connective (resolver distribution (a), decided by writing it that way; (b), copying the file, stays possible):

```cmake
execute_process(COMMAND python -m connective cmake-dir OUTPUT_VARIABLE _d OUTPUT_STRIP_TRAILING_WHITESPACE)
include("${_d}/ConnectiveDeps.cmake")
connective_deps_load()                    # runs `python -m connective deps export`; CMake cannot read TOML
connective_resolve_dep(liburlparser)      # the targets exist afterwards, or configure fails (unless optional)
connective_deps_record_target()           # the target connective_deps_record
```

Python is therefore needed at configure time, and `connective` must be importable by that interpreter (`CONNECTIVE_DEPS_PYTHON` or the one CMake finds).

After a successful resolve: `CONNECTIVE_DEP_<N>_FOUND`, `CONNECTIVE_DEP_<N>_PROVIDER` (`fetch`, `uv`, `pip` or `system`: what really delivered it, never `python`) and `CONNECTIVE_DEP_<N>_VERSION`; `<N>` is the name in upper case with every non-alphanumeric character turned into `_`. For `connective deps record` the resolver writes `<build dir>/connective-deps/<name>.{provider,version,tag,commit}.txt` and `pin.txt`. A python provider has no tag of its own: it is the version written with `fetch.tag-format`. `optional = true` dependencies that were not found (or skipped with `CONNECTIVE_DEPS_SKIP_<N>`) write provider `none`.

`connective deps record --build-dir DIR` writes `connective.lock` from those files. It refuses when the build was pinned (`pin.txt` is ON): a pinned build only used what was already recorded. A dependency that this build left out (`none`) or took from the system (no tag) keeps its old entry; entries of dependencies that are no longer declared are kept too (`deps validate` warns about them).

Fetch with the pin on needs a `tag` in the lock (a configure without a lock fails for a fetch-only dependency); a `tag` that is not made by `fetch.tag-format` (a commit id) is cloned without `--depth 1`.

Tested with real CMake, pip, uv 0.11 and git on Linux; see `tests/test_resolver.py`. Not run on Windows or macOS.

### CMake options (per machine, not in the files)

`CONNECTIVE_DEPS_PROVIDER` (`auto|lock|python|uv|pip|fetch|system`), `CONNECTIVE_DEPS_PROVIDER_<NAME>`, `CONNECTIVE_DEPS_PREFER_PROVIDER[_<NAME>]`, `CONNECTIVE_DEPS_PYTHON` (interpreter), `CONNECTIVE_DEPS_PIN` (ON), `CONNECTIVE_DEPS_STRICT` (OFF), `CONNECTIVE_DEPS_OFFLINE` (OFF), `CONNECTIVE_DEPS_SKIP_<NAME>`. They are httpp's `HTTPP_DEPS_*` options with the prefix changed. **[done]**

## 11. Command line

One parser (`connective/cli.py`); every tool registers itself with `add_parser` in its own module. Rules: every command and sub-command has `-h`; `connective` alone prints the help; there is no command-less form (`connective INPUT.pyi` is an error that says `connective wrap INPUT.pyi`); a mistyped command is suggested; a problem the user can fix is a `ConnectiveError`, printed as `connective: error: ...` with exit 2, and never a traceback. Exit codes: 0 success, 1 a check that did not pass, 2 user error, 3 a bug in the generator.

| command | section |
|---|---|
| `connective init` | 18 |
| `connective build cpp\|python` | 19 |
| `connective version ...` | 4 |
| `connective deps add\|remove\|update` | 17 |
| `connective deps validate\|list\|requirements\|install\|export\|record` | 5 to 7, 9, 10 |
| `connective config` | 3 |
| `connective sync` | 16 |
| `connective upgrade` | 16 |
| `connective repair` | 16 |
| `connective vendor DIR [--check] [--deps]` | 15 |
| `connective bundle` | 8 |
| `connective cmake-dir` | 10 |
| `connective wrap INPUT.pyi` | was `gen` |
| `connective --version` |  |

All are **[done]**.

## 12. Repository and tests

| path in `connective/` | content |
|---|---|
| `cli.py`, `errors.py`, `__main__.py` | command line |
| `config.py`, `edit.py`, `init.py` | settings, editing them, adoption |
| `version.py`, `hatch_plugin.py` | versions |
| `deps.py`, `update.py`, `install.py`, `lock.py`, `metadata.py` | dependencies, lock, build plugin |
| `vendor.py`, `sync.py`, `repair.py`, `bundle.py` | vendoring and wheels |
| `core.py`, `wrap.py` | `wrap` |
| `cmake/`, `include/` | CMake modules and C++ headers |

- Everything is built and run through CMake: `cmake -S . -B build && ctest --test-dir build` runs ruff and pytest. No direct pytest or ruff calls in the workflow.
- Every rule above that says "error" has a test that triggers it.

## 13. Milestones

| | content |
|---|---|
| M1 | version and settings **[done]** |
| M2 | **[done]** settings revision (`connective.toml`, dashes, `schema`), dependency model and validation, lock reading and writing, `deps validate|list|requirements` |
| M3 | CMake resolver with the python (uv, pip), fetch and system providers, `deps export`, `deps record`, `cmake-dir`; tests with local wheels and local git repositories **[done]** |
| M4 | **[done]** the build plugin (7.2): a scikit-build-core dynamic-metadata provider, measured with pip and `python -m build` on Linux |
| M5 | **[done]** `bundle` as CMake functions and a report (section 8); Linux only so far |
| M6 | `[[wrap.stubs]]` for `wrap` |

## 14. Open questions

1. Group build requirements: (a) or (b), section 6.
2. Lock format: TOML or JSON, section 9.
3. ~~Resolver distribution~~ (a) is implemented, section 10; (b) is still possible.
4. `targets` default `<name>::<name>`, section 5.1.
5. `runtime = true` requires the python provider, section 5.1 rule 5.
6. A locked provider that cannot deliver: warning or error, section 9.
7. ~~Does the plugin mechanism of section 7.2 work at all.~~ It does (7.2).
8. ~~`connective build`~~: a thin runner, section 19.

## 15. C++ dispatch helpers and `connective vendor` **[done]**, nanobind backend only

A C++ library has a template or an overload for each kind of data it handles, and a binding library shows every one as a function of its own. `connective wrap` unifies **classes** (`Box__int32`, `Box__float64` -> `Box`) in Python, after the fact, from a stub. This section is the other half, for **functions**, written in C++ and checked by the binding library's own overload resolution (no Python layer per call).

**Headers** (`connective/include/connective/`, header-only, C++17):

- `dispatch.hpp`: the backend-independent core. `connective::kinds<K...>` (the kinds of data a function is made for, in the order their overloads are tried), `connective::def_dispatch(scope, cls, name, kinds, lambda, first_descriptor, extra...)`, `connective::enum_names<E>` (a project specialises it for each enum it takes by name), `connective::named<E>`, `connective::strict<T>`, and the signature probing. It includes no binding library.
- `nanobind.hpp`: the nanobind backend (`connective::nanobind_backend`, the type casters of `named<E>` and `strict<T>`). The project specialises `connective::nanobind_backend::kind<K>` for each kind. pybind11 is a second file with the same shape; Cython has fused types of its own and is not served by these headers; pure CPython would be a small binding library of its own. All **[open]**, low priority.

**The lambda.** One generic lambda for all kinds: `[](auto& x, my::tone_mode mode) -> auto& { return f(x, mode); }`.

- Its signature is read for each kind by taking the address of `operator()<K>` (or `<K, K>` for a lambda with two generic parameters): that gives the types of the other parameters (a binding library needs them to build an overload) and whether the first one is `auto&` (changes its argument) or `const auto&`. `auto&` changes the argument; `const auto&` makes a new value (next point).
- **A function that makes a new value** takes `const auto&` first and returns the value: `[](const auto& x, my::tone_mode m) { return my::equalize(x, m); }`. The argument is only read (an array may be read-only) and never copied or converted (`strict`). The lambda returns a value (not `void`, not a reference) of a type R that has a `kind<R>` (K itself, or another kind: a float array in, a uint8 array out). The backend gives Python a new object with `kind<R>::wrap(R&&)` (called with the GIL held, after it was released around the lambda), typed `kind<R>::new_ret`, with the return policy `kind<R>::new_policy`. A kind may also have `wrap(R&&, const H& like)` (`like` is the const_holder of the argument, tried first): a result that has the shape of the argument (an array (H, W, 1) in, (H, W, 1) out) reads it from `like`. An array kind makes an owning `ndarray<numpy, T>` (a capsule frees the memory); a class kind returns itself by value. The method of the class and the second `const auto&` parameter work as for `auto&`.
- **Ready-made kinds** (connective/nanobind.hpp), so that a project writes as little as it can:
  - a number (`int`, `double`, `bool`, ...) is a kind for the result of a function (an Otsu level, a count): nothing to write;
  - `connective::array_kind<Traits, T>`: a matrix type of the project as a numpy array of `T`, in one line:
    `template <> struct connective::nanobind_backend::kind<my::mat8u> : connective::array_kind<my_traits, std::uint8_t> {};`.
    `Traits` has `matrix<T>` (a view of memory or an owner), `view<T>(array)` (a view over the memory of an ndarray, which checks the
    shape), `data`, `height`, `width`, `channels` and `empty`. It gives the argument (strict, C-contiguous, read-only for reading)
    and a new array that owns its memory (a capsule), with the shape of the argument for one channel and (H, W, C) for more.
  - `connective::array_kind<Traits, T, Framework>`: the third parameter is a nanobind framework (`nanobind::numpy` by default) or `connective::own_array`: connective's own `Array`, which needs no NumPy. nanobind has nothing that does: `nanobind::ndarray<T>` without a framework gives Python a bare DLPack capsule (found by a probe: `memoryview(x)` is a TypeError, no `__dlpack__`) and `nanobind::memview` a `memoryview` (no DLPack, nothing to convert with). An Array is a view of the memory of the result (an owner keeps it alive; no copy) with the buffer protocol (a `Py_bf_getbuffer` slot that delegates to a memoryview of the same memory), DLPack (`__dlpack__` makes a capsule per call, `__dlpack_device__` is `(1, 0)`), `.numpy()` (`numpy.asarray(x)` on request: an `ImportError` that says what to do when numpy is not installed, and nothing imports numpy before) as a PyTorch tensor has, and `shape`, `strides` (bytes), `ndim`, `size`, `itemsize`, `nbytes`, `dtype`, `format`, `tolist()`, `x[i, j]` and `x[i, j] = v`. An Array is a buffer, so a `strict<ndarray<...>>` parameter reads it back. The class is registered once, by the first `make_array` (its `__module__` is `connective`, and the type is shared by every module that uses connective); `inline namespace v1` is the version of its layout. `connective::make_array<T>(data, ndim, shape, owner, strides)` makes an Array from a pointer, for a kind that writes its own result (a matrix that is not `(H, W, C)`, a column-major one with strides, no transposed copy). Consumers other than numpy (torch, jax) were not run in the tests: numpy's `from_dlpack` was.
  - `connective::class_kind<T>`: a class that nanobind binds as a kind, in one line (const/mutable argument, holders, `give_back`, a new value by move).
  What stays in the project: the traits, the result kinds that are specific (a pair of derivatives) and the `enum_names`.
  - Sparse matrices: `connective::sparse_kind<Traits, T>` (Traits: `matrix`, `index`, `format` "csr" or "csc", `compress`, `rows`, `cols`, `nnz`, `values`, `indices`, `indptr`, `view`). A result is a `connective.SparseArray` (`format`, `shape`, `nnz`, `dtype`, `data`, `indices`, `indptr`; the matrix is moved, not copied; `.tocoo()` copies the indices into int64 `rows` and `cols`; `.to_scipy()` imports SciPy on request). An argument is a `SparseArray` or anything with `format`, `shape`, `data`, `indices`, `indptr` (scipy.sparse): the format, dtype and index type must match (no conversion), the indices are checked (`ValueError`), and the arrays are copied into the matrix of the project. With `matmul<T>(m, x, k, y)` in the Traits, `a @ x` takes a dense 1-D or 2-D buffer of the dtype of `a` (x is copied by columns, the matrix is not copied) and gives a new `Array`; without it, and on a `.tocoo()` result, `@` is a `TypeError`. There are no `_inplace` sparse functions. Column indices are not required to be sorted or unique.
- **A method on several classes.** `def_dispatch(scope, cls, ...)` makes the function a method of `cls` when `cls` is the class of one of the kinds. For a library whose kinds have classes of their own (a sparse and a dense graph), `cls` is `connective::in(a, b, ...)` (`connective::classes<...>`): every class that is the class of a kind gets the method of that kind, and the module gets the function for every kind. The helper `detail::def_methods` asks each class in turn (`is_class_of`); `def_dispatch` takes `cls` by forwarding reference so that `in(...)` can be a temporary.
- The first parameter of an in-place lambda changes its argument. The lambda returns `void` or `K&` (the argument): the Python call gives back the same object, so calls chain. Another return type is a compile error; a `K&` that is not the argument is a `std::logic_error` when it runs.
- The other parameters have concrete types (converted from Python before the lambda runs, so the GIL can be released around it: always done). Exceptions: an enum with `enum_names` is a name (any case) or the enum; a `const auto&` second parameter (a lambda with two generic parameters) is a second value of the same kind.
- An array parameter is `connective::strict<nanobind::ndarray<...>>`: no implicit conversion (a float64 array is not turned into uint8, a non-contiguous one is not copied; a read-only one is refused when the function changes it). In nanobind 3 `arg::noconvert()` returns a new type, and a peer parameter has no descriptor to put it on, so strictness is a property of the parameter type.
- A bad enum name throws `std::invalid_argument` from the caster, which is a `ValueError`. The caster's `from_python` is not `noexcept` on purpose: nanobind 3.1 propagates the exception from there (a `noexcept` one terminates the process). Checked by a test.

**Lint** (`CONNECTIVE_LINT`, on by default). When a function is registered its name is checked against its lambda: a name that ends with `_inplace` must be a lambda that changes its argument and the other way round. A mismatch is a `RuntimeWarning` at import (`PyErr_WarnEx`, so the same for every backend, and an error under `-W error`). Not a compiler warning: a project may have a legitimate exception (an in-place function whose name has no suffix), and it must not be silenced with a pragma. `-DCONNECTIVE_LINT=OFF` (a CMake option of the target) defines `CONNECTIVE_LINT=0` and turns this check off; the compile-time checks (the shape of the lambda, its return type) stay.

**CMake.** `connective/cmake/connective-config.cmake` defines `connective::connective` (`INTERFACE IMPORTED GLOBAL`): the include path only, and `CONNECTIVE_LINT=0` when the option is off. It finds the headers next to itself (`../include`, the installed package) or beside it (a vendored copy), so one file serves both. From the installed package: `find_package(connective CONFIG PATHS <connective cmake-dir> NO_DEFAULT_PATH)`, which also works through the resolver of section 10 as a dependency of a project.

**`connective vendor DIR`.** For a build that must not need connective: copies `dispatch.hpp`, `nanobind.hpp` and `connective-config.cmake` to `DIR/connective/` and writes `DIR/connective/VENDORED` (the connective version, then the sha256 of each file). `connective vendor --check DIR` writes nothing; it exits 1 and says why when a file is missing, was edited after the copy (the stamp has another hash), or is whole but not the installed connective's; exit 2 for a directory with no stamp or a damaged one. The project then does `include(DIR/connective/connective-config.cmake)`. With `--deps [--root R]` (R: the project, default cwd) the copy also holds `ConnectiveDeps.cmake`, and the resolved settings of R are written into `R/connective.lock` under `[deps.<name>.settings]` (`connective deps record` writes them too). `connective_deps_load()` runs Python when connective is importable and reads the lock otherwise. The reader accepts only what connective writes: table headers and one `key = <JSON value>` per line. `--check --deps` also exits 1 when the recorded settings differ from the declared ones.

**Tests.** `tests/test_vendor.py`; `tests/test_dispatch_headers.py`: the CMake target by configure only (installed, vendored, lint off), and (marked `native`: CMake, a compiler, nanobind and numpy) a toy module `tests/data/dispatch_module.cpp` compiled against the target in both ways and run by `tests/data/dispatch_checks.py` (and, for the arrays without a framework, by `tests/data/dispatch_nonumpy_checks.py` in an interpreter that never imports numpy). Every test was mutation-checked.

**Measured** (nanobind 3.1, one call, this machine): a function with three overloads costs 62 ns for the first kind, 224 ns for the second and 348 ns for the third, against 201 ns for one overload; a real image operation is 22 us (64 x 64) to 8 ms (1920 x 1080). This was measured on a toy module with plain nanobind overloads, not on the helper itself.

**Open.** pybind11 and CPython backends; `CONNECTIVE_LINT` and the dispatch options as settings of `connective.toml`, passed by the CMake resolver (the plugin of section 7.2 cannot set `cmake.define`: scikit-build-core 1.1.2 has no hook for it); an exemption mark for one function with a legitimate odd name.

## 16. `sync`, `upgrade` and `repair` **[done]**

What is wanted is written by hand, what was done is written by the tool.

```toml
[tool.connective.vendor]   # [vendor] in connective.toml
path = "cmake/vendor"    # inside the project
modules = ["deps"]       # deps, dispatch, nanobind
```

`modules` is required with `path`: a non-empty list of `deps`, `dispatch`, `nanobind` (`nanobind` brings `dispatch`), naming what
is copied. `--no-save` is not affected.

`connective.lock` gets `[connective] version` and `[vendor.files]`, one `"name" = "sha256:..."` per vendored file. It replaces the
`VENDORED` stamp; a stamp that is there is read once and removed. `connective vendor DIR` inside the project saves `[vendor] path`
and `modules` in the settings file, creating `connective.toml` if there is none, then does what `sync` does; a different saved
path is an error, and a failed sync restores the settings file. `--no-save`, or a `DIR` outside the project, only copies.

- `connective sync` writes the copy and the lock. `--check` writes nothing and exits 1 on a difference. A file that is neither what
  the lock records nor what would be written is left alone, and only `--force` overwrites it. Only recorded files are removed.
- `connective upgrade` raises `connective>=`, `==` and `~=` in `pyproject.toml` and `requirements*.txt` to the installed version,
  editing the number only, then syncs. It never installs or downgrades connective. `--dry-run` writes nothing.
- `connective repair -w DIR WHEEL` calls auditwheel, delocate-wheel or delvewheel (extra `connective[repair]`), excluding the
  `runtime_libraries` that the build recorded in `bundle.json`. On macOS it also passes `--require-archs` for the architecture in the wheel's name. A configure with a connective older than `[connective] version` in the lock reads the lock instead. This does not replace those tools (see the non-goals).

## 17. `deps add` and `deps remove` **[done]**

`connective deps add NAME --target T [--version SPEC] [--git URL] [--runtime] [--group G]` writes one table into `connective.toml`
when there is one, else into `[tool.connective]` of `pyproject.toml`; `deps remove NAME` deletes it, and its record in the lock.
Nothing else in the file changes. The result is parsed, validated and compared with what was meant before it is written.
Targets are never guessed: without `--target` the command fails and lists those that an installed package declares.
`add` installs nothing. Not done yet: a package that declares its own targets, git URL and run-time need.

`connective deps update [NAME...] [--dry-run]` locks the newest tag of `fetch.url` that satisfies `version-spec` (with its commit
for provider `fetch`); the recorded provider is kept. It is all or nothing and builds nothing, so such a pin has not passed the
tests yet, unlike one written by `deps record`. **[done]**

## 18. `connective init` **[done]**, run on Linux only

`connective init [--root DIR] [--dry-run] [--no-deps] [--no-dispatch] [--add-missing]`, for a project that has a `pyproject.toml`. With `vendor.path` set it is initialised already: an error unless `--add-missing`. It only inserts text, and refuses a layout it cannot edit safely.

- `connective>=<installed>` in `[build-system].requires`; `[vendor]` (`cmake/vendor`, `modules`: `deps`, `dispatch`, `nanobind`); a commented `[deps.mylib]` template.
- With `--no-deps` there is no template and no cibuildwheel setting. With `--no-dispatch` as well nothing is vendored and no lock is written: only `[tool.connective]` and the version, and the requirement only when the version is read through connective.
- Version: only in a header, it becomes dynamic (scikit-build-core or hatchling). Only in `pyproject.toml`: left there. Both and equal: reported. Both and different: an error, nothing is written.
- With dependencies, cibuildwheel `before-build` and `repair-wheel-command` are added; a table that already has one gets a comment above it.
- CMake files are not edited.

`connective repair` and a wheel without `bundle.json` (section 8), decided by the settings in the current directory: no run-time dependency, repaired silently; one (also in a group), an error; no settings, a warning.

`[connective] declared` is the sha256 of the dependency tables of the settings file, as text: the lines under `[deps...]` or
`[tool.connective.deps...]`, without spaces, tabs, blank and comment lines, with `\` read as `/`. It is written with the
recorded settings. A CMake build that reads the lock compares it and **warns** when it differs; it does not stop.
Dependencies written as inline tables outside those headers are not covered. **[done]**

## 19. `connective build` **[done]**, run on Linux only

`build cpp` runs `cmake` (configure, build) and no tests; `build python` runs `python -m build --wheel` and `connective repair`
(not for a pure wheel). Each command is printed and `--dry-run` runs none. It generates no CMake.
`--provider` sets `CONNECTIVE_DEPS_PROVIDER`; for the wheel it needs scikit-build-core. The extra `build` holds `build`
and the repair tool of the platform. `-j N` (`0`: the number of CPUs) limits the jobs; without it nothing is passed.

`[build] environment`, `[build.cpp] before-build, build-dir, config, cmake-args` and `[build.python] before-build` are optional.
Command line beats the settings, the settings beat the defaults. Hooks run in a shell, in the project directory.

## 20. `connective test` and `connective dist` **[done]**, run on Linux only

`test [cpp|python]` builds and then tests. Without a target: `[test] targets`, else what the project has; `cpp` is skipped when
no `CMakeLists.txt` adds a test. A target named on the command line or in `targets` with no tests is an error.

- `cpp`: `ctest`; `-k` is `-R`.
- `python`: the built wheel is installed in a fresh environment and `pytest` runs against it, not against the sources; `-k` is `-k`.
- `[test.<target>] before-test, test-command, test-args`; `python` also `test-requires`. `test-command` replaces the runner and
  cannot be combined with `test-args`, `-k` or `--`. For `python` it runs in an empty directory; `{project}` is the root.
  `test-command`, `test-requires` and `test-extras` of `[tool.cibuildwheel]` apply unless set here.
- Arguments after `--` go to the runner. One target's failure does not stop the other. A `-k` that matches nothing anywhere fails.

`dist [cpp|python]` builds, tests and packs into `[dist] dir` (default `dist`); nothing is written unless every target succeeds.
`cpp` packs what the `install()` rules install, as `tar.gz` or `zip` (`--dist-format`, `[dist.cpp] dist-format`), not repaired.
`python` ships the very wheel that was tested; `[dist.python] sdist = true` adds an untested sdist. `[dist] needs` defaults to
`["test"]`; written out, a project without tests is an error. `--skip-test` skips them.
