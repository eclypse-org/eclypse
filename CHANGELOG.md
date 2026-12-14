## 0.12.1 (2026-12-14)

### Fix

- Allow CSV schema overrides in Polars
- Preserve report value types in Polars

### Compatibility

The `polars` and `polars_lazy` report backends preserve numeric-looking
strings such as `"4.5"` in JSONL and Parquet reports. If you previously
relied on automatic conversion to floats, cast the `value` column explicitly
before aggregating.

## 0.12.0 (2026-12-11)

### Feat

- Add the ECLYPSE command-line interface

### Fix

- Align CLI behaviour with the Python API

## 0.11.0 (2026-11-24)

### BREAKING CHANGE

- RouteNotFoundError and its public export are removed.
Check request.ok and protocol-specific response codes for routing failures.
- Missing REST routes and unavailable recipients return
503 responses with error and message fields instead of raising delivery
exceptions. Disconnected REST recipients return 503 instead of 500.
Read request.ok after completion; pending requests raise RuntimeError.
- Missing MPI routes return ROUTE_NOT_FOUND instead of raising RouteNotFoundError. Callers must check delivery responses before waiting for application replies. REST keeps its existing exception contract.
- MPI recv returns Message(source, data). Use source
instead of sender_id for receive filters and data instead of body for
send and broadcast arguments. Direct receivers must read message.data;
exchange handlers retain their positional source and data arguments.

### Feat

- **remote**: Let services push values to the simulator
- Align REST failures and add request checks
- Return explicit MPI delivery outcomes
- Add selective MPI receive

### Fix

- Handle simulator shutdown during stop requests
- Narrow the service interface type for mypy
- Connect services when they are deployed
- Preserve MPI send timestamps
- Prevent local metrics from running twice
- Prevent crashed services blocking cleanup
- Prevent report failures blocking shutdown
- Reuse docs Makefile on Read the Docs

### Refactor

- Remove obsolete routing exceptions
- Drop cross-thread notification from MPI queue
- Remove redundant checks and copying

### Perf

- Reuse Ray clusters across tests
- Reduce documentation sidebar depth

## 0.10.0 (2026-11-02)

### Feat

- Add an optional timeout to EclypseMPI.recv (#27)
- Refocus homepage on Cloud-Edge scenarios
- Add interactive cloud network background
- Redesign documentation landing page

### Fix

- Lint the tests in pre-commit as in CI (#37)
- Keep uv.lock in sync on version bumps (#37)
- Remove the example console scripts from the package (#37)

## 0.9.1 (2026-10-22)

### Feat

- Add asset_init policy and make it the default (#26)
- Add IO round trip example
- Add graph import and export package
- Add cost_attr in infrastructure path search
- Make scheduled event decorators step based
- Replace poetry command with uv ones

### Fix

- Let each simulation set its own runtime variables (#29)
- Attribute remote service results to the service that produced them (#28)
- Apply graph init policies to added nodes and edges (#26)
- Deliver same-node messages through the Ray object store (#25)
- Measure message size from the Ray object store (#25)
- Add default aggregators to io_round_trip example
- Forward node args to remote nodes
- Invalidate infrastructure caches on direct updates
- Correct max_triggers default value for 'after' decorator
- Preserve infrastructure metadata in available view
- Make IO asset defaults explicit
- Make application asset defaults explicit
- Report missing optional replay dependencies clearly
- Preserve Ray runtime environment defaults

### Refactor

- Keep size-based cost as the only Route cost (#25)
- Rename the remote _node package to node
- Simplify policy catalogue
- Remove GML reporter support

## 0.9.0 (2026-04-28)

### Breaking changes

- Remove the `remote` and `tboard` extras. Install the required dependencies
  directly instead of relying on optional extras.
- Replace the generic event decorator workflow with the scheduled helpers
  (`every`, `after`, `once_at`, and related wrappers). For more specialised
  event behaviour, extend `EclypseEvent` directly.

### Added

- Add new built-in policy families: `compose`, `schedule`, `constraints`,
  `topology`, and `workload`.
- Expand built-in policies across the existing families, including new failure,
  noise, distribution, replay, and degrade policies.
- Add runnable packaged examples through `project.scripts`.
- Add infrastructure builder presets and families, workflow builders, benchmark
  application builders, and DeathStarBench application builders.

### Changed

- Improve simulation runtime, reporting, graph ergonomics, and placement
  quality-of-life behaviour.
- Standardise policy helper structure and reduce duplication across failure and
  workload policies.
- Harmonise validation and typing around graph assets, placement, logging, and
  bootstrap handling.
- Align examples and service flows, including the Sock Shop example suite.

### Fixed

- Correct logging exports and constant documentation.

### Migration notes

- Replace older generic event-decorator usage with the new scheduled helpers in
  user code, documentation snippets, and examples.
- If a workflow requires more specific event semantics than the built-in
  helpers provide, implement a custom `EclypseEvent` subclass.
- Update installation and CI scripts that previously depended on the removed
  extras.

## 0.8.5 (2026-04-16)

### Feat

- Add additional noise policies
- Add distribution-based update policies
- Add an off-the-shelf example
- Add built-in update policies

### Fix

- Restore Python 3.11 compatibility
- Improve report and simulation compatibility

### Refactor

- Improve runtime logging across simulation components
- Simplify degrade policy primitives
- Rename policy families and simplify degradation helpers
- Simplify the policies public API
- Simplify distribution policy selection
- Remove the shared tools module
- Refine built-in policy APIs
- Organise shared utility declarations
- Expose stateful replay policies as callable classes
- Expose scheduled policies as callable classes
- Unify update policies

## 0.8.4 (2026-04-07)

### Fix

- Keep services running on missing routes
- Add context to remote operation failures

### Refactor

- Centralise shared defaults and type aliases
- Convert remote value objects to dataclasses
- Introduce explicit event roles and report queries
- Rename report schema module
- Modernise typing annotations across the codebase
- Simplify builder exports and restore link naming
- Align remote communication naming and request handling
- Use explicit placement reset and deployment state
- Simplify report frame loading and reporter initialization
- Separate runtime preparation from simulation configuration
- Clarify event payload helpers and simulator attachment

## 0.8.3 (2026-03-27)

### BREAKING CHANGE

- path() return type changed. Use processing_time() for total processing time.

### Feat

- Add selectable report dataframe backend

### Fix

- Improve simulation interrupt handling
- Add check in placement view when src and dst node are the same
- update callers of path() method after refactor
- handle zero cached costs correctly in path recomputation logic Introduced `_cost_changed` helper function to properly detect cost changes, minor changes in the docstring
- **infrastructure**: replace manual subgraph patching with nx.subgraph_view
- **infrastructure**: invalidate path/cost cache on topology changes _paths, _costs and _available were never cleared when nodes or edges were added or removed, causing stale cached paths to be returned. Added overrides which clears both caches and resets the available view.
- **infrastructure**: correct path aggregator validation
- prevent silent overwriting and raise quick fail instead

### Refactor

- Remove unused code
- Separate configuration defaults from shared constants
- Make report backends load frames from configurable report formats
- decouple path() and processing_time() methods
- **infrastructure**: separate processing time from path cost caching

### Perf

- Flatten callback metric payloads into tuple rows for reporting
- Streamline reporter streaming and persistent writer handling
- Stream report traversal and filter events by range
- Cache remote actor handles and bound step buffers
- Reduce residual rebuilds and placement mapping overhead
- Cache path resources and simplify default flow generation
- Cache event ordering in local simulator loop
- optimize has_logic memory usage

## 0.8.2 (2026-01-26)

This release tag was created on a side branch and does not correspond to a
separate linear release section in the main changelog history.

## 0.8.1 (2025-11-06)

### BREAKING CHANGE

- Import paths and dependencies have changed.

### Feat

- **core**: Integrate eclypse_core into eclypse and remove the external core dependency

### Fix

- Remove batch_mapping_phase and fix placement_view build
- Switch ruff check and format in pre-commit
- Correct prune_asset in sock_shop builder
- Reintroduce shield_interrupt decorator to catch CTRL-C
- Move nx import to make random generator working correctly

### Refactor

- Merge core files into public code
- Remove placement view residual usage

## 0.8.0 (2025-11-03)

This release is preserved for completeness. No grouped changelog entries were
recovered for this tagged version.

## 0.7.4 (2025-06-27)

This release is preserved for completeness. No grouped changelog entries were
recovered for this tagged version.

## 0.7.3 (2025-06-26)

This release is preserved for completeness. No grouped changelog entries were
recovered for this tagged version.

## 0.7.2 (2025-06-25)

### Fix

- Add activates_on to event decorator

## 0.7.1 (2025-06-10)

This release is preserved for completeness. No grouped changelog entries were
recovered for this tagged version.

## 0.7.0 (2025-06-10)

### Feat

- Add "strict" flag to infrastructure builders
- Add fat_tree generator
- Add Orion CEV infrastructure builder
- Remove group as default asset

### Fix

- Apply dfs_data generalisation to csv reporter
- JSON reporter now keeps callback.data structures untouched
- Remove remote node metric
- Correct default value for bandwidth asset
- Prune edge assets in sock_shop builder
- Add default values to off-the-shelf assets
- Correct merge of user-defined and default path assets aggregators
- Rename "dispatch" into "step" method, in examples

### Refactor

- Change examples according to new interface
- Use new DRIVING_EVENT constant
- Copy core utils module structure
- Remove EclypseCallback and change EclypseEvent management
- Redefine imports in examples after package structure changes
- Copy same core import structure for communication package
- Rewrite examples removing node group
- Rename report and step parameters to avoid pylint warning
- Merge echo example notebooks into a single one
