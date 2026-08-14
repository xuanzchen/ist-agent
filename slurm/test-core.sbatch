#!/bin/bash
#SBATCH --job-name=ist-agent-core
#SBATCH --partition=xiaojie
#SBATCH --time=00:10:00
#SBATCH --cpus-per-task=2
#SBATCH --mem=4G

set -euo pipefail

repository_root="${IST_AGENT_REPOSITORY_ROOT:-${SLURM_SUBMIT_DIR:?Submit this job from the repository root}}"
cd "$repository_root"

export PYTHONPATH="$repository_root/src"
export IST_AGENT_SITE_REGISTRY="$repository_root/.local/site-registry.toml"

environment_prefix="${IST_AGENT_CORE_ENV:-$repository_root/.artifacts/envs/core}"
micromamba_executable="${IST_AGENT_MAMBA_EXE:-micromamba}"

if [[ ! -x "$environment_prefix/bin/python" ]]; then
  "$micromamba_executable" create \
    --yes \
    --prefix "$environment_prefix" \
    --file environments/core.yml
fi

"$micromamba_executable" list --prefix "$environment_prefix" --explicit \
  > "$repository_root/.artifacts/core-environment-explicit.txt"

"$micromamba_executable" run --prefix "$environment_prefix" \
  python -m unittest discover -s tests -v
"$micromamba_executable" run --prefix "$environment_prefix" \
  python -m ist_agent.registry \
  --catalog config/datasets.toml \
  --site-registry "$IST_AGENT_SITE_REGISTRY" \
  --require-exists
