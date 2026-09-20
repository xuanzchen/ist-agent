# Existing environments and reproducibility

The agent executes each configured `numerical_python` directly. It does not install
an environment, require activation or depend on micromamba. Use conda/mamba,
micromamba, venv or another compatible existing environment.

Keep the host separate from numerical methods: Magenta needs Node and a Python
3.11+ interpreter with PyYAML and jsonschema 4.x; legacy PIPEFISH uses Python 3.9, while the tested
PyStar and ClusterMap environments use Python 3.11.

- `pipefish.yml` records direct dependencies; `pipefish-conda.txt` pins Linux conda
  artifacts. Pip dependencies and the pinned starfish fork are installed separately.
- `pystar.yml` and `pystar-pip.txt` describe PyStar dependencies. Install the pinned
  PyStar source with `--no-deps`.
- `clustermap.yml` and `clustermap-pip.txt` describe ClusterMap dependencies. Bind
  its pinned source checkout separately; its legacy packaging is incomplete.

These are development specifications, not a cross-platform, hash-locked release.
An environment manager cannot make incompatible scientific dependencies compatible.
Install through Slurm at this site; record actual sources and package versions in
the pipeline release. Set executable paths in [the site configuration](../config/site/agent.example.json).
