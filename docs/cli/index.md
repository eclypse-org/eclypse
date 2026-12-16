# Command line interface

Use `eclypse run` to select an infrastructure, applications, and metrics by name.
Use `eclypse report` to inspect the results. Automation agents can pass
`--output json` to the same commands.

## Install and explore

Try the published CLI with `uvx` from any directory.

```bash
uvx eclypse --version
uvx eclypse list strategies
```

Run `uv tool install eclypse` to make the `eclypse` command available on your
PATH. If you're working from a source checkout, install that copy with
`uv tool install .`. Then look up a component.

```bash
eclypse describe infrastructure hierarchical
```

Add `--output json` to `list` or `describe` to read component names and
parameters from a script.

## Run and read a report

=== "Terminal"

    ```bash
    eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
      --application sock_shop --strategy best_fit --metric alive_nodes \
      --seed 42 --max-steps 10 --run-dir runs/baseline
    ```

=== "Agent"

    ```bash
    eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
      --application sock_shop --strategy best_fit --metric alive_nodes \
      --seed 42 --max-steps 10 --run-dir runs/baseline --output json
    ```

Choose a new `--run-dir` each time or let ECLYPSE choose one. In JSON, get the
directory from `data.run_dir` and check the exit code and `ok` before using the
result. Logs go to stderr. Non-finite measurements, such as an infinite response
time, appear as `null` in JSON.

If a run fails after creating its directory, look for `run_dir` and `manifest`
in `error.details`. The manifest records the failure, and you can still inspect
any reports written before it.

### Query the run directory

=== "Terminal"

    ```bash
    eclypse report summary runs/baseline
    eclypse report query runs/baseline --type infrastructure --metric alive_nodes
    ```

=== "Agent"

    ```bash
    eclypse report summary runs/baseline --output json
    eclypse report query runs/baseline --type infrastructure --metric alive_nodes \
      --limit 10 --output json
    ```

Filter rows with `--where COLUMN=VALUE`. For example,
`eclypse report query RUN_DIR --type node --where node_id=edge-1` returns metrics
for `edge-1`. A row must match each filtered column. If you repeat a column, any
of its supplied values can match.

Report commands reuse the built-in backend recorded for the run. If the run used
a custom backend, they default to pandas. To use the custom backend again, pass
`--project PATH --backend NAME` to `report summary` or `report query`. Set its
constructor parameters with `--set NAME.PARAMETER=VALUE`.

With pandas, each `report query` loads the report before selecting a page. For
large CSV or Parquet reports, install Polars and pass `--backend polars_lazy` to
apply filters, column selection, and pagination before collecting the page.

Polars infers one type per CSV column. If the first sampled `value` entries
are numeric, a later placement such as `edge-a` can cause a parse error.
Read the whole column as strings to keep both `"2.5"` and `"edge-a"`:

```bash
eclypse report query runs/baseline --type service --format csv \
  --backend polars_lazy --column value \
  --set 'polars_lazy.schema_overrides={"value":"String"}'
```

`report monitor` reads the service JSONL for each page to keep entries in
timestamp order. Pass an existing run directory even when the run recorded no
service measurements.

## Add a project component

Save this function in `policies/cpu_decay.py` to add a named infrastructure
policy.

```python
from eclypse.policies.degrade import reduce


def cpu_decay(factor: float = 0.95, epochs: int = 5):
    return reduce(factor=factor, epochs=epochs, node_assets=["cpu"])
```

```bash
eclypse describe policy cpu_decay
eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
  --set infrastructure.include_default_assets=true \
  --application sock_shop --strategy best_fit \
  --infrastructure-policy cpu_decay --set cpu_decay.factor=0.9 \
  --metric alive_nodes --max-steps 10
```

`eclypse list` shows component categories and names without importing project
files. `describe` and `run` load selected Python components. The CLI looks in the
current project first, then checks the built-ins. Point it at another project
with `--project PATH`.

To combine policies, define a function in `policies/` that passes the Python
callables to `compose.chain`. Select that function by name.

### Target an application

Use `APP:NAME` to assign a strategy or policy to one application. Set `APP` to the
graph ID or the alias you gave with `--application ALIAS=NAME`. To verify graph
IDs, run `validate --check-components`, which loads the graphs.

Use the alias with `--application-node-asset` or `--application-edge-asset` to
pass assets to a named application's constructor. Applications loaded with
`--application-file` use the asset definitions in the file.

## Open Studio

Studio is an optional browser workspace. While its first release is pending,
build the frontend and install both local checkouts in the same environment.
From the core checkout, with `eclypse-studio` in the same parent directory, run

```bash
make -C ../eclypse-studio setup build
uv pip install --no-config -e . -e ../eclypse-studio
.venv/bin/eclypse studio --open ../eclypse-studio/fixtures/infrastructure.json
```

Omit `--open` for an empty project. You can also pass a Studio project file or
a run directory. Use `--no-browser` to print the local URL and `--port 0` for
an available port. Keep the URL private. Ctrl+C stops the viewer.

The wheel declares the `studio` extra. The development lock temporarily
excludes the unpublished dependency. After a clean `uv sync`, repeat the
local installation. Once both distributions are published, use
`pip install "eclypse[studio]"`.

## Import and convert graphs

`graph import`, `graph export`, and `graph convert` can infer formats from file
paths. Run `eclypse graph formats application` or `eclypse graph formats infrastructure`
to check which formats each graph supports. This command converts JSON to GraphML.

```bash
eclypse graph convert infrastructure network.json network.graphml
```

When a saved infrastructure references a custom path aggregator, select its
Python implementation with `--path-aggregator ASSET=NAME`. The selector or its
alias must match the aggregator name stored in the graph.

## Control a manual session

```bash
eclypse session start --infrastructure hierarchical --set infrastructure.n=20 \
  --application sock_shop --strategy best_fit --metric alive_nodes
```

`session start` returns an ID immediately with status `starting`. Use
`eclypse session status` to check when the session reaches `running`. If startup
fails, `status` shows the error and the path to the worker log.

When exactly one session is active in the project, you can omit its ID.

```bash
eclypse session step --count 3 --wait
eclypse session trigger EVENT_NAME
eclypse session status
```

When multiple sessions are active, pass the ID returned by `session start`.

```bash
eclypse session step SESSION_ID --count 3 --wait
eclypse session status SESSION_ID
eclypse session stop SESSION_ID
```

Sessions use a local Unix socket. Use `status` to see how many steps you
requested and how many have finished.

`step --wait` returns after the requested steps and queued callbacks finish.
Use `--timeout SECONDS` to limit how long the command waits. The worker keeps
processing the requested steps after a timeout, so check `status` before asking
for more. For an incomplete wait, JSON returns `ok: false` and code
`step_incomplete`. Read the counts and the reason from `error.details`.

`trigger` confirms scheduling. A manually triggered event has no parent event,
so declare `event=None` if the same simulation callback also handles another
event.

`stop` waits for reporters to finish writing. With `--timeout SECONDS`, the
command can return while the worker is still stopping. Check `status` for
`stopping`, `stopped`, or `failed`. If the session fails, pass its ID to
`status` to retrieve the saved error.

Session runs write a manifest in the run directory. `report summary` reads it
for the session outcome and the recorded built-in backend.

See [Run examples](run.md) for local, MPI, and REST commands and the
[command reference](commands.md) for all options. For machine-readable
arguments, run `eclypse schema "report query" --output json`.
