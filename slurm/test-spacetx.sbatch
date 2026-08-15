#!/bin/bash
#SBATCH --job-name=ist-spacetx
#SBATCH --partition=xiaojie
#SBATCH --time=01:00:00
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G

set -euo pipefail

repository_root="${IST_AGENT_REPOSITORY_ROOT:-${SLURM_SUBMIT_DIR:?Submit this job from the repository root}}"
cd "$repository_root"

export PYTHONPATH="$repository_root/src"

micromamba_executable="${IST_AGENT_MAMBA_EXE:-micromamba}"
environment_key="$(sha256sum environments/spacetx.yml | cut -c1-16)"
environment_root="${IST_AGENT_MAMBA_ROOT_PREFIX:-/tmp/ist-agent-mamba-${SLURM_JOB_ID:?Missing scheduler job ID}}"
export MAMBA_ROOT_PREFIX="$environment_root"
export CONDA_PKGS_DIRS="$environment_root/pkgs"
export PIP_CACHE_DIR="$environment_root/pip-cache"
environment_prefix="${IST_AGENT_SPACETX_ENV:-$environment_root/envs/spacetx-$environment_key}"
run_root="$repository_root/.artifacts/probes/spacetx-${SLURM_JOB_ID:?Missing scheduler job ID}"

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
    --file environments/spacetx.yml
  touch "$environment_prefix/.ist-agent-ready"
fi

mkdir -p "$repository_root/.artifacts" "$repository_root/.artifacts/probes"
"$micromamba_executable" list --prefix "$environment_prefix" --explicit \
  | sed -e '/^List of packages in environment:/d' -e '/^[[:space:]]*$/d' \
  > "$repository_root/.artifacts/spacetx-$environment_key-explicit.txt"
"$micromamba_executable" run --prefix "$environment_prefix" \
  python -m ist_agent.compat.spacetx \
  --work-dir "$run_root/spacetx"
