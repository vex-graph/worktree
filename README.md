# Vexgraph Worktree

The shared development root, build tooling, and local CI gate for the Vexgraph C23 ecosystem.

```bash
./tools/b assembly
./tools/b build <target>
./tools/shell/test.sh
./tools/orchestrator ci
```

## About

The workspace is structured as three nested levels:

1. **Hub (`~v/`)**, Personal notes, agent harnesses, and universal preference gists under `metadata/gists/`.
2. **Worktree (`worktree/`)**, This repository. Holds the build tool (`./tools/b`), local CI orchestrator, test runners, IDE helpers, and shared scripts.
3. **Shared stack (`worktree/vex/`)**, Independent git checkouts for every library and tool across layers R1–R6. Commit inside each repo directly rather than from the worktree root.

Two subdirectories under `vex/` are tracked directly by this repository: `vex/annotation/` and `vex/vex-test/`. Everything else under `vex/` is its own git checkout.

## Build and test

`./tools/b` is the only build system. `CMakeLists.txt` exists strictly as CLion IDE metadata (`.idea/cmake-build-debug`) and intentionally defines no executable or test targets.

- **Build and run**:
  ```bash
  ./tools/b generate          # refresh build metadata
  ./tools/b assembly          # assemble workspace targets
  ./tools/b build <target>    # compile a specific target
  ./tools/b run <target>      # build and execute a target
  ```
- **Run tests**:
  ```bash
  ./tools/shell/test.sh            # run all test suites
  ./tools/shell/test.sh <substr>   # filter suites by substring
  ```
- **Local CI gate**:
  ```bash
  ./tools/orchestrator ci
  ```
- **CLion run configurations**:
  ```bash
  python3 tools/ide/runners.py          # generate .idea/runConfigurations/
  python3 tools/ide/runners.py --check  # verify configurations are up to date
  ```
- **Bootstrap the 3-level ecosystem**:
  ```bash
  ./tools/shell/clone-ecosystem.sh <dest>            # dry-run plan
  ./tools/shell/clone-ecosystem.sh <dest> --execute  # clone all three levels
  ```

## Conventions and references

- Short library names are used in includes and references: `vex/re` (`re`, remote `vex-lib/relational-engine`) and `vex/darling` (`darling`, remote `vex-lib/darling-framework`).
- [Constitution gist](https://gist.github.com/vex-graph/4132a6c45cb6d3797c3e8eff2e94035a), Universal coding laws, memory model, and naming rules.
- [Readiness gist](https://gist.github.com/vex-graph/6943f92acb931b25dad1073c46da6ce7), Release and verification readiness criteria.
- See [`vex/README.md`](vex/README.md) for the full map of shared libraries and applications.

## Scope and Limitations

- **macOS arm64 first**: Build scripts, sanitizers, and native test harnesses are verified on Apple Silicon macOS. Linux and Windows ports are tracked per-library.
- **No CMake execution**: Never invoke `cmake --build` to compile or test targets; use `./tools/b` and `./tools/shell/test.sh`.
- **Independent checkouts**: Git operations at the worktree root do not stage or commit changes inside `vex/<repo>/` checkouts.
