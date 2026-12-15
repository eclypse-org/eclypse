# Command reference

Compose and run cloud-edge simulations and emulations.

**Usage**:

```console
$ eclypse [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--version`: Show the ECLYPSE version.
* `--help`: Show this message and exit.

Use --output json on any command for machine-readable results.

**Commands**:

* `list`: List built-in and local component names...
* `describe`: Show a selected component&#x27;s origin,...
* `validate`: Validate an experiment configuration.
* `run`: Compose and run a simulation.
* `schema`: Describe CLI arguments and the machine...
* `studio`: Open Studio locally with an optional...
* `init`: Create a small project with a custom metric.
* `report`: Inspect run results.
* `graph`: Import, export and convert graphs.
* `session`: Control a manual simulation.

## `eclypse list`

List built-in and local component names without importing local files.

**Usage**:

```console
$ eclypse list [OPTIONS] [kind]
```

**Arguments**:

* `kind <str>`

**Options**:

* `--project <path>`: [default: .]
* `--help`: Show this message and exit.

## `eclypse describe`

Show a selected component&#x27;s origin, signature and documentation.

**Usage**:

```console
$ eclypse describe [OPTIONS] {kind} {name}
```

**Arguments**:

* `kind <str>`: [required]
* `name <str>`: [required]

**Options**:

* `--project <path>`: [default: .]
* `--help`: Show this message and exit.

## `eclypse validate`

Validate an experiment configuration.

**Usage**:

```console
$ eclypse validate [OPTIONS]
```

**Options**:

* `--project <path>`: [default: .]
* `--infrastructure <str>`
* `--infrastructure-file <path>`
* `--infrastructure-format <str>`
* `--application <list[str]>`: Application name or ALIAS=NAME.
* `--application-file <list[Path]>`
* `--application-format <str>`
* `--strategy <str>`
* `--default-strategy <str>`
* `--application-strategy <list[str]>`: APP:STRATEGY or STRATEGY for one app.
* `--infrastructure-policy <list[str]>`
* `--application-policy <list[str]>`
* `--node-asset <list[str]>`
* `--edge-asset <list[str]>`
* `--node-assets <list[Path]>`
* `--edge-assets <list[Path]>`
* `--application-node-asset <list[str]>`: Node asset for a named application.
* `--application-edge-asset <list[str]>`: Edge asset for a named application.
* `--path-aggregator <list[str]>`: ASSET=AGGREGATOR.
* `--path-algorithm <str>`
* `--event <list[str]>`
* `--metric <list[str]>`
* `--callback <list[str]>`
* `--set <list[str]>`: COMPONENT.PARAMETER=VALUE; repeatable.
* `--seed <int>`
* `--max-steps <int range>`: [x&gt;=1]
* `--timeout <float range>`: [x&gt;=0.001]
* `--step-every-ms <float range>`: [x&gt;=0.0]
* `--remote / --no-remote`: [default: no-remote]
* `--remote-bootstrap <str>`
* `--ray-address <str>`: Ray address, &#x27;local&#x27; for a new cluster, or &#x27;auto&#x27; to join.
* `--communication <str>`: Communication protocol for named applications.
* `--run-dir <path>`
* `--log-level <str>`: [default: ECLYPSE]
* `--log-to-file / --no-log-to-file`: [default: no-log-to-file]
* `--default-metrics / --no-default-metrics`: [default: no-default-metrics]
* `--report-format <str>`
* `--reporter <list[str]>`
* `--report-backend <str>`
* `--report-chunk-size <int range>`: [default: 100; x&gt;=1]
* `--check-components / --no-check-components`: [default: no-check-components]
* `--help`: Show this message and exit.

## `eclypse run`

Compose and run a simulation.

Example:
  eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
    --application sock_shop --strategy best_fit --max-steps 10

**Usage**:

```console
$ eclypse run [OPTIONS]
```

**Options**:

* `--project <path>`: [default: .]
* `--infrastructure <str>`
* `--infrastructure-file <path>`
* `--infrastructure-format <str>`
* `--application <list[str]>`: Application name or ALIAS=NAME.
* `--application-file <list[Path]>`
* `--application-format <str>`
* `--strategy <str>`
* `--default-strategy <str>`
* `--application-strategy <list[str]>`: APP:STRATEGY or STRATEGY for one app.
* `--infrastructure-policy <list[str]>`
* `--application-policy <list[str]>`
* `--node-asset <list[str]>`
* `--edge-asset <list[str]>`
* `--node-assets <list[Path]>`
* `--edge-assets <list[Path]>`
* `--application-node-asset <list[str]>`: Node asset for a named application.
* `--application-edge-asset <list[str]>`: Edge asset for a named application.
* `--path-aggregator <list[str]>`: ASSET=AGGREGATOR.
* `--path-algorithm <str>`
* `--event <list[str]>`
* `--metric <list[str]>`
* `--callback <list[str]>`
* `--set <list[str]>`: COMPONENT.PARAMETER=VALUE; repeatable.
* `--seed <int>`
* `--max-steps <int range>`: [x&gt;=1]
* `--timeout <float range>`: [x&gt;=0.001]
* `--step-every-ms <float range>`: [x&gt;=0.0]
* `--remote / --no-remote`: [default: no-remote]
* `--remote-bootstrap <str>`
* `--ray-address <str>`: Ray address, &#x27;local&#x27; for a new cluster, or &#x27;auto&#x27; to join.
* `--communication <str>`: Communication protocol for named applications.
* `--run-dir <path>`
* `--log-level <str>`: [default: ECLYPSE]
* `--log-to-file / --no-log-to-file`: [default: no-log-to-file]
* `--default-metrics / --no-default-metrics`: [default: no-default-metrics]
* `--report-format <str>`
* `--reporter <list[str]>`
* `--report-backend <str>`
* `--report-chunk-size <int range>`: [default: 100; x&gt;=1]
* `--report-summary / --no-report-summary`: [default: no-report-summary]
* `--help`: Show this message and exit.

## `eclypse schema`

Describe CLI arguments and the machine response envelope.

**Usage**:

```console
$ eclypse schema [OPTIONS] [command]
```

**Arguments**:

* `command <str>`

**Options**:

* `--help`: Show this message and exit.

## `eclypse studio`

Open Studio locally with an optional graph, project or report directory.

**Usage**:

```console
$ eclypse studio [OPTIONS]
```

**Options**:

* `--open <path>`
* `--port <int range>`: [default: 8765; 0&lt;=x&lt;=65535]
* `--browser / --no-browser`: [default: browser]
* `--help`: Show this message and exit.

## `eclypse init`

Create a small project with a custom metric.

**Usage**:

```console
$ eclypse init [OPTIONS] [directory]
```

**Arguments**:

* `directory <path>`: [default: .]

**Options**:

* `--help`: Show this message and exit.

## `eclypse report`

Inspect run results.

**Usage**:

```console
$ eclypse report [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `summary`: Show run status and report summary.
* `query`: Query a bounded page of metric rows.
* `monitor`: Read service monitoring values.

### `eclypse report summary`

Show run status and report summary.

**Usage**:

```console
$ eclypse report summary [OPTIONS] {run_dir}
```

**Arguments**:

* `run_dir <path>`: [required]

**Options**:

* `--project <path>`: [default: .]
* `--backend <str>`: Backend name in the selected project.
* `--set <list[str]>`: Backend parameter as NAME.KEY=VALUE.
* `--help`: Show this message and exit.

### `eclypse report query`

Query a bounded page of metric rows.

**Usage**:

```console
$ eclypse report query [OPTIONS] {run_dir}
```

**Arguments**:

* `run_dir <path>`: [required]

**Options**:

* `--type <str>`: [required]
* `--metric <list[str]>`
* `--application <list[str]>`
* `--service <list[str]>`
* `--where <list[str]>`: COLUMN=VALUE. Repeat a column to match any of its values.
* `--column <list[str]>`
* `--from-event <int range>`: [default: 0; x&gt;=0]
* `--to-event <int range>`: [default: 9223372036854775807; x&gt;=0]
* `--every <int range>`: [default: 1; x&gt;=1]
* `--limit <int range>`: [default: 100; x&gt;=1]
* `--offset <int range>`: [default: 0; x&gt;=0]
* `--backend <str>`: Backend name in the selected project.
* `--format <str>`
* `--project <path>`: [default: .]
* `--set <list[str]>`: Backend parameter as NAME.KEY=VALUE.
* `--help`: Show this message and exit.

### `eclypse report monitor`

Read service monitoring values.

**Usage**:

```console
$ eclypse report monitor [OPTIONS] {run_dir}
```

**Arguments**:

* `run_dir <path>`: [required]

**Options**:

* `--limit <int range>`: [default: 100; x&gt;=1]
* `--offset <int range>`: [default: 0; x&gt;=0]
* `--help`: Show this message and exit.

## `eclypse graph`

Import, export and convert graphs.

**Usage**:

```console
$ eclypse graph [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `convert`: Convert a graph between IO formats.
* `import`: Import a graph and inspect its identity...
* `export`: Export a named graph component.
* `formats`: List registered import and export formats...

### `eclypse graph convert`

Convert a graph between IO formats.

**Usage**:

```console
$ eclypse graph convert [OPTIONS] {kind} {source} {destination}
```

**Arguments**:

* `kind <str>`: [required]
* `source <path>`: [required]
* `destination <path>`: [required]

**Options**:

* `--from <str>`: Source format. Defaults to suffix inference.
* `--to <str>`: Destination format. Defaults to suffix inference.
* `--help`: Show this message and exit.

### `eclypse graph import`

Import a graph and inspect its identity and size.

**Usage**:

```console
$ eclypse graph import [OPTIONS] {kind} {source}
```

**Arguments**:

* `kind <str>`: [required]
* `source <path>`: [required]

**Options**:

* `--format <str>`: Input format. Defaults to suffix inference.
* `--help`: Show this message and exit.

### `eclypse graph export`

Export a named graph component.

**Usage**:

```console
$ eclypse graph export [OPTIONS] {kind} {name} {destination}
```

**Arguments**:

* `kind <str>`: [required]
* `name <str>`: [required]
* `destination <path>`: [required]

**Options**:

* `--format <str>`: Output format. Defaults to suffix inference.
* `--set <list[str]>`
* `--project <path>`: [default: .]
* `--help`: Show this message and exit.

### `eclypse graph formats`

List registered import and export formats for a graph kind.

**Usage**:

```console
$ eclypse graph formats [OPTIONS] {kind}
```

**Arguments**:

* `kind <str>`: [required]

**Options**:

* `--help`: Show this message and exit.

## `eclypse session`

Control a manual simulation.

**Usage**:

```console
$ eclypse session [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `start`: Start a manual simulation session.
* `list`: List local manual simulations.
* `status`: Show the session state.
* `step`: Request one or more manual steps.
* `trigger`: Request an event with EVENT or SESSION_ID...
* `stop`: Stop the session and flush its reports.

### `eclypse session start`

Start a manual simulation session.

**Usage**:

```console
$ eclypse session start [OPTIONS]
```

**Options**:

* `--project <path>`: [default: .]
* `--infrastructure <str>`
* `--infrastructure-file <path>`
* `--infrastructure-format <str>`
* `--application <list[str]>`: Application name or ALIAS=NAME.
* `--application-file <list[Path]>`
* `--application-format <str>`
* `--strategy <str>`
* `--default-strategy <str>`
* `--application-strategy <list[str]>`: APP:STRATEGY or STRATEGY for one app.
* `--infrastructure-policy <list[str]>`
* `--application-policy <list[str]>`
* `--node-asset <list[str]>`
* `--edge-asset <list[str]>`
* `--node-assets <list[Path]>`
* `--edge-assets <list[Path]>`
* `--application-node-asset <list[str]>`: Node asset for a named application.
* `--application-edge-asset <list[str]>`: Edge asset for a named application.
* `--path-aggregator <list[str]>`: ASSET=AGGREGATOR.
* `--path-algorithm <str>`
* `--event <list[str]>`
* `--metric <list[str]>`
* `--callback <list[str]>`
* `--set <list[str]>`: COMPONENT.PARAMETER=VALUE; repeatable.
* `--seed <int>`
* `--remote / --no-remote`: [default: no-remote]
* `--remote-bootstrap <str>`
* `--ray-address <str>`: Ray address, &#x27;local&#x27; for a new cluster, or &#x27;auto&#x27; to join.
* `--communication <str>`: Communication protocol for named applications.
* `--run-dir <path>`
* `--log-level <str>`: [default: ECLYPSE]
* `--log-to-file / --no-log-to-file`: [default: no-log-to-file]
* `--default-metrics / --no-default-metrics`: [default: no-default-metrics]
* `--report-format <str>`
* `--reporter <list[str]>`
* `--report-backend <str>`
* `--report-chunk-size <int range>`: [default: 100; x&gt;=1]
* `--help`: Show this message and exit.

### `eclypse session list`

List local manual simulations.

**Usage**:

```console
$ eclypse session list [OPTIONS]
```

**Options**:

* `--project <path>`: [default: .]
* `--help`: Show this message and exit.

### `eclypse session status`

Show the session state.

**Usage**:

```console
$ eclypse session status [OPTIONS] [session_id]
```

**Arguments**:

* `session_id <str>`

**Options**:

* `--project <path>`: [default: .]
* `--help`: Show this message and exit.

### `eclypse session step`

Request one or more manual steps.

**Usage**:

```console
$ eclypse session step [OPTIONS] [session_id]
```

**Arguments**:

* `session_id <str>`

**Options**:

* `--count <int range>`: [default: 1; x&gt;=1]
* `--project <path>`: [default: .]
* `--wait / --no-wait`: Wait for steps to complete.  [default: no-wait]
* `--timeout <float range>`: Optional wait limit in seconds.  [x&gt;=0.001]
* `--help`: Show this message and exit.

### `eclypse session trigger`

Request an event with EVENT or SESSION_ID EVENT.

**Usage**:

```console
$ eclypse session trigger [OPTIONS] {session_or_event} [event_name]
```

**Arguments**:

* `session_or_event <str>`: [required]
* `event_name <str>`

**Options**:

* `--project <path>`: [default: .]
* `--help`: Show this message and exit.

### `eclypse session stop`

Stop the session and flush its reports.

**Usage**:

```console
$ eclypse session stop [OPTIONS] [session_id]
```

**Arguments**:

* `session_id <str>`

**Options**:

* `--project <path>`: [default: .]
* `--timeout <float range>`: Optional stop wait limit in seconds.  [x&gt;=0.001]
* `--help`: Show this message and exit.
