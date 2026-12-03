# Run examples

MPI and REST require Ray. If you installed with `uv tool install .`, include
Ray in the same tool environment with `uv tool install . --with 'ray[default]'`.
For Python environment setup, see [Remote emulation](../overview/getting-started/remote-emulation.md).

With `run --remote` or `session start --remote`, use `--ray-address local`
to start a dedicated cluster, `--ray-address auto` to join an existing cluster,
or give the cluster address directly. Omitting the flag keeps Ray's normal
cluster selection, including the `RAY_ADDRESS` environment variable.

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

Replace `run` with `validate` to check component references and `--set` targets. Add
`--check-components` to build the selected components without starting the
simulation. See the [command reference](commands.md) for the full set of flags.
