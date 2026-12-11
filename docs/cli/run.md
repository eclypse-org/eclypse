# Run examples

Run Sock Shop as a local simulation or emulate it with MPI or REST. Both
emulation modes require Ray.

=== "Local"

    ```bash
    eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
      --application sock_shop --strategy best_fit --metric alive_nodes --max-steps 10
    ```

=== "MPI"

    ```bash
    eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
      --application sock_shop --strategy best_fit --metric alive_nodes --max-steps 10 \
      --remote --communication mpi
    ```

=== "REST"

    ```bash
    eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
      --application sock_shop --strategy best_fit --metric alive_nodes --max-steps 10 \
      --remote --communication rest
    ```

Replace `run` with `validate` to check component references and `--set` targets.
Add `--check-components` to build the selected components without starting the
simulation. See the [command reference](commands.md) for all flags.

## Set up Ray for emulation

If you installed ECLYPSE with `uv tool install .`, add Ray to the tool
environment with `uv tool install . --with 'ray[default]'`. For Python environment
setup, see [Remote emulation](../overview/getting-started/remote-emulation.md).

On `run --remote` and `session start --remote`, pass `--ray-address local` to
start a dedicated cluster or `--ray-address auto` to join an existing one. You
can also pass the cluster address directly. If you omit the flag, Ray selects
the cluster using its defaults, including the `RAY_ADDRESS` environment variable.

## Infrastructure-only runs

Omit application and strategy options to study infrastructure metrics and policies.

```bash
eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
  --metric alive_nodes --max-steps 10
```

## WfCommons workflows

Install `wfcommons` in the same Python environment as ECLYPSE. The workflow
builder generates application graphs for local simulation.

```bash
eclypse run --infrastructure hierarchical --set infrastructure.n=20 \
  --application workflow --set application.workflow=montage \
  --set application.num_tasks=25 --strategy best_fit --max-steps 10
```
