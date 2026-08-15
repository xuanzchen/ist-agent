#!/bin/bash
#SBATCH --job-name=ist-formats
#SBATCH --partition=xiaojie
#SBATCH --time=01:30:00
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G

set -euo pipefail

repository_root="${IST_AGENT_REPOSITORY_ROOT:-${SLURM_SUBMIT_DIR:?Submit this job from the repository root}}"
cd "$repository_root"

export PYTHONPATH="$repository_root/src"

micromamba_executable="${IST_AGENT_MAMBA_EXE:-micromamba}"
environment_key="$(sha256sum environments/formats.yml | cut -c1-16)"
environment_root="${IST_AGENT_MAMBA_ROOT_PREFIX:-/tmp/ist-agent-mamba-${SLURM_JOB_ID:?Missing scheduler job ID}}"
export MAMBA_ROOT_PREFIX="$environment_root"
export CONDA_PKGS_DIRS="$environment_root/pkgs"
export PIP_CACHE_DIR="$environment_root/pip-cache"
environment_prefix="${IST_AGENT_FORMATS_ENV:-$environment_root/envs/formats-$environment_key}"
run_root="$repository_root/.artifacts/probes/formats-${SLURM_JOB_ID:?Missing scheduler job ID}"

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
    --file environments/formats.yml
  touch "$environment_prefix/.ist-agent-ready"
fi

mkdir -p "$repository_root/.artifacts" "$repository_root/.artifacts/probes"
"$micromamba_executable" list --prefix "$environment_prefix" --explicit \
  | sed -e '/^List of packages in environment:/d' -e '/^[[:space:]]*$/d' \
  > "$repository_root/.artifacts/formats-$environment_key-explicit.txt"
status=0
for entry in \
  "native-ome:ist_agent.compat.native_ome" \
  "ome-zarr:ist_agent.compat.ome_zarr" \
  "spatialdata:ist_agent.compat.spatialdata_snapshot" \
  "count-integrity:ist_agent.compat.count_integrity" \
  "metadata-crosswalk:ist_agent.compat.metadata_crosswalk" \
  "tool-contract:ist_agent.compat.tool_contract" \
  "provenance:ist_agent.compat.provenance"
do
  probe_id="${entry%%:*}"
  probe_module="${entry#*:}"
  "$micromamba_executable" run --prefix "$environment_prefix" \
    python -m "$probe_module" \
    --work-dir "$run_root/$probe_id" || status=1
done
exit "$status"
