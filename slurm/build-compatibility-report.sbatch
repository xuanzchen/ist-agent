#!/bin/bash
#SBATCH --job-name=ist-report
#SBATCH --partition=xiaojie
#SBATCH --time=00:10:00
#SBATCH --cpus-per-task=1
#SBATCH --mem=2G

set -euo pipefail

repository_root="${IST_AGENT_REPOSITORY_ROOT:-${SLURM_SUBMIT_DIR:?Submit this job from the repository root}}"
cd "$repository_root"

formats_job_id="${IST_AGENT_FORMATS_JOB_ID:?Set the passing formats job ID}"
spacetx_job_id="${IST_AGENT_SPACETX_JOB_ID:?Set the passing SpaceTx job ID}"
model_job_id="${IST_AGENT_MODEL_JOB_ID:?Set the passing BioImage.IO model job ID}"

export PYTHONPATH="$repository_root/src"
micromamba_executable="${IST_AGENT_MAMBA_EXE:-micromamba}"
environment_key="$(sha256sum environments/core.yml | cut -c1-16)"
environment_root="${IST_AGENT_MAMBA_ROOT_PREFIX:-/tmp/ist-agent-mamba-${SLURM_JOB_ID:?Missing scheduler job ID}}"
export MAMBA_ROOT_PREFIX="$environment_root"
export CONDA_PKGS_DIRS="$environment_root/pkgs"
export PIP_CACHE_DIR="$environment_root/pip-cache"
environment_prefix="${IST_AGENT_CORE_ENV:-$environment_root/envs/core-$environment_key}"
report_root="$repository_root/.artifacts/reports/compatibility-${SLURM_JOB_ID}"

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

mkdir -p "$report_root"
receipt_arguments=()
for probe_id in \
  native-ome \
  ome-zarr \
  spatialdata \
  count-integrity \
  metadata-crosswalk \
  tool-contract \
  provenance
do
  receipt_arguments+=(
    --receipt
    ".artifacts/probes/formats-${formats_job_id}/${probe_id}/receipt.json"
  )
done
receipt_arguments+=(
  --receipt
  ".artifacts/probes/spacetx-${spacetx_job_id}/spacetx/receipt.json"
  --receipt
  ".artifacts/probes/model-${model_job_id}/bioimageio-model/receipt.json"
)

"$micromamba_executable" run --prefix "$environment_prefix" \
  python -m ist_agent.compat.report \
  --catalog config/compatibility-probes.toml \
  "${receipt_arguments[@]}" \
  --json "$report_root/report.json" \
  --markdown "$report_root/report.md" \
  --require-passed
