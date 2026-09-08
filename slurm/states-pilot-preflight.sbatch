#!/bin/bash
# Submit from the repository root. Raw sources are read, never modified.
# The default scope is one known development FOV, not the reserved units.
#SBATCH --job-name=ist-states-preflight
#SBATCH --partition=xiaojie
#SBATCH --time=00:45:00
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --output=.artifacts/slurm/%x-%j.out
#SBATCH --error=.artifacts/slurm/%x-%j.err

set -euo pipefail
repository_root="${IST_AGENT_REPOSITORY_ROOT:-${SLURM_SUBMIT_DIR:?Submit from the repository root}}"
cd "$repository_root"
job_id="${SLURM_JOB_ID:?Missing scheduler allocation}"
if [[ "${SLURM_JOB_PARTITION:-}" != "xiaojie" ]]; then
    echo "STATES source preflight requires the xiaojie CPU partition" >&2
    exit 2
fi

export PYTHONPATH="$repository_root/src"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1
export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1
environment_root="$(mktemp -d /tmp/ist-states-preflight-${job_id}-XXXXXXXX)"
export MAMBA_ROOT_PREFIX="$environment_root"
export CONDA_PKGS_DIRS="$environment_root/pkgs"
export PIP_CACHE_DIR="$environment_root/pip-cache"
export XDG_CACHE_HOME="$environment_root/cache"
environment_prefix="$environment_root/env"
micromamba_executable="${IST_AGENT_MAMBA_EXE:-micromamba}"
build_root="$repository_root/.artifacts/states-pilot-build-$job_id"
mkdir "$build_root"
# Keep build failures and identities. The job-local runtime is disposable;
# no shared environment is modified and no recursive cleanup is attempted.
"$micromamba_executable" create --yes --prefix "$environment_prefix" \
    --file environments/states-preflight.yml > "$build_root/build.log" 2>&1
"$micromamba_executable" list --prefix "$environment_prefix" --explicit \
    > "$build_root/conda-explicit.txt"
sha256sum environments/states-preflight.yml > "$build_root/spec.sha256"

"$environment_prefix/bin/python" -m unittest discover -s tests -v
"$environment_prefix/bin/python" -m ist_agent.states_pilot \
    --fov "${IST_AGENT_STATES_FOV:-1}" \
    --output "$repository_root/.artifacts/states-pilot-$job_id"
