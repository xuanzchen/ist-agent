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

micromamba_executable="${IST_AGENT_MAMBA_EXE:-micromamba}"
environment_key="$(sha256sum environments/core.yml | cut -c1-16)"
environment_root="${IST_AGENT_MAMBA_ROOT_PREFIX:-/tmp/ist-agent-mamba-${SLURM_JOB_ID:?Missing scheduler job ID}}"
export MAMBA_ROOT_PREFIX="$environment_root"
export CONDA_PKGS_DIRS="$environment_root/pkgs"
export PIP_CACHE_DIR="$environment_root/pip-cache"
environment_prefix="${IST_AGENT_CORE_ENV:-$environment_root/envs/core-$environment_key}"

cleanup_environment() {
  expected_root="/tmp/ist-agent-mamba-${SLURM_JOB_ID}"
  if [[ -z "${IST_AGENT_MAMBA_ROOT_PREFIX:-}" && "$environment_root" == "$expected_root" ]]; then
    rm -rf -- "$environment_root"
  fi
}
trap cleanup_environment EXIT

if [[ ! -f "$environment_prefix/.ist-agent-ready" ]]; then
  "$micromamba_executable" create \
    --yes \
    --prefix "$environment_prefix" \
    --file environments/core.yml
  touch "$environment_prefix/.ist-agent-ready"
fi

"$micromamba_executable" list --prefix "$environment_prefix" --explicit \
  | sed -e '/^List of packages in environment:/d' -e '/^[[:space:]]*$/d' \
  > "$repository_root/.artifacts/core-environment-explicit.txt"

"$micromamba_executable" run --prefix "$environment_prefix" \
  python -m unittest discover -s tests -v
"$micromamba_executable" run --prefix "$environment_prefix" \
  python -m ist_agent.registry \
  --catalog config/datasets.toml \
  --site-registry "$IST_AGENT_SITE_REGISTRY" \
  --require-exists
