# Command line interface

Compose an ECLYPSE experiment from named components, run it, then query its
reports. Use the same commands in a terminal or from an automation agent.

## Install and explore

```bash
uv tool install .
eclypse --version
eclypse list strategies
eclypse describe infrastructure hierarchical
```

Run the install command from a checkout that contains the CLI. Add
`--output json` to `list` or `describe` for machine-readable discovery.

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

Choose a new `--run-dir` each time or omit it to let ECLYPSE choose one.
The JSON result includes the effective directory as `data.run_dir`.
Logs go to stderr. Check the exit code and the `ok` field before using the result.
Non-finite measurements such as an infinite response time appear as `null` in JSON.
If execution fails after creating the run directory, `error.details` includes
`run_dir` and `manifest`. The manifest records the failure and the run directory
keeps any reports already written.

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

Report commands reuse the recorded backend when it is built in. For a custom
backend, report commands default to pandas. Select the custom backend with
`--project PATH --backend NAME` on
`report summary` or `report query`. Pass constructor parameters with
`--set NAME.PARAMETER=VALUE`.

With pandas, each `report query` loads the report before paging. For large
CSV or Parquet reports, use `--backend polars_lazy` with Polars installed.
It applies filters, column selection and pagination before collecting the page.
`report monitor` reads the service JSONL for each page to preserve timestamp
order. Use a valid run directory even when no service measurements were recorded.

## Add a project component

Create `policies/cpu_decay.py` in your project:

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

The CLI looks in the current project first, then in the built-ins.
Use `--project PATH` to select another project. Run `eclypse list` to find
categories and names. `list` discovers local names without importing the files.
`describe` and `run` load selected Python components.

Assets supplied with `--application-node-asset` or `--application-edge-asset`
apply to named `--application` components. Applications loaded with
`--application-file` keep their imported asset definitions.

## Control a manual session

```bash
eclypse session start --infrastructure hierarchical --set infrastructure.n=20 \
  --application sock_shop --strategy best_fit --metric alive_nodes
```

Start returns an ID immediately with status `starting`. Check
`eclypse session status` until it reports `running`. If startup fails,
status shows the error and the path to the worker log.

When exactly one session is active in the project, omit its ID:

```bash
eclypse session step --count 3 --wait
eclypse session trigger EVENT_NAME
eclypse session status
```

When multiple sessions are active, use the returned ID:

```bash
eclypse session step SESSION_ID --count 3 --wait
eclypse session status SESSION_ID
eclypse session stop SESSION_ID
```

Sessions use a local Unix socket. `status` reports requested and completed steps.
`step --wait` waits for completion, including queued callbacks. Add
`--timeout SECONDS` to limit the wait. A timeout leaves the requested steps
active. In JSON, an incomplete wait returns `ok: false` with code
`step_incomplete`. Read the requested and completed counts and the reason from
`error.details`. Check `status` before requesting more. `trigger` acknowledges
scheduling. A manually triggered event has no parent event. For a simulation
callback that also runs in response to another event, declare its argument as
`event=None`. `stop` waits for reporters to finish writing. Add `--timeout SECONDS`
to stop waiting for the reply. Check `status` for `stopping`, `stopped` or
`failed`. A failed session keeps the failure message and is no longer selected
when you omit the session ID.

See [Run examples](run.md) for local, MPI and REST commands.
See the [command reference](commands.md) for all options, or run
`eclypse schema "report query" --output json` to inspect arguments from an agent.
