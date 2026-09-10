# GitHub-Based Workspace Migration

The main repository is `git@github.com:xuanzchen/ist-agent.git`. The transfer
includes Git history, current implementation, English documentation, environment
specifications, and compact validation evidence. It does not include raw data,
installed environments, secrets, `.local/`, or the large ignored `.artifacts/`
tree. The recorded evidence is not a complete scientific release archive.

## Restore on the destination server

Choose a destination workspace with adequate quota. For example:

```bash
mkdir -p /your/workspace/iSTAgent
git clone git@github.com:xuanzchen/ist-agent.git /your/workspace/iSTAgent/ist-agent
cd /your/workspace/iSTAgent/ist-agent
bash scripts/restore-references.sh /your/workspace/iSTAgent
```

The restore script clones eight external repositories at the exact commits in
`config/external-repositories.tsv`. All eight source checkouts were clean when
the migration inventory was recorded. It never resets or overwrites an existing
checkout. A failed clone/fetch remains visible for diagnosis. Git LFS artifacts,
submodules, runtime packages, and model weights, if required by a chosen method,
need their own qualification; cloning alone does not establish runtime readiness.

Access to Minions-Land repositories requires the destination SSH identity to
have the corresponding GitHub permissions. Do not copy a private key into this
repository. No authentication restrictions are bypassed by the restore script.

## Site setup still required

1. Rebuild runtimes with micromamba on a destination compute node; do not copy
   the source server's binary environments.
2. Create ignored `.local/site-registry.toml` and `.local/states-site.toml` from
   their checked-in examples, pointing to the destination's data and checkouts.
3. Adapt Slurm partitions, account/QOS, resource limits, and MATLAB module names
   to the destination site's policy. Existing scripts target the source site's
   `xiaojie`/`owners` partitions, not verified PKU partitions.
4. Re-run preflight before numerical processing. A successful source-server
   receipt is not a destination-server validation.

The laboratory `STATES_source_snapshot` is a separate non-Git input containing
the codebook, `decon_mod.py`, its INI configuration, and historical segmentation
provenance. It is **not bundled by the external Git restore script**. Its code
and metadata must be located on the destination or transferred separately with
appropriate publication/distribution permission; the source identities needed
by preflight are retained in `config/states-pilot.toml` and the evidence index.
No raw acquisition transfer is requested for this migration.

## Legacy work is not merged or deleted

StarLoom and cellseg-benchmark remain independent projects, not contents of this
repository. The external restore script does not restore either project.

StarLoom's local development snapshot was committed and pushed to its existing
repository on 2026-09-09. Restore it separately:

```bash
git clone git@github.com:xuanzchen/starloom.git /your/workspace/iSTAgent/starloom
git -C /your/workspace/iSTAgent/starloom checkout --detach f116cdb7f903485324250538980e01ec2111498f
```

This snapshot includes the English conversion, documentation reorganization,
and existing local development changes. Its offline core tests reported 193
passed and 2 skipped on the source site's CPU allocation. This does not qualify
the numerical pipeline or destination environment. Generated outputs and
installed environments were excluded. No local project was deleted.

After the user created the remote, cellseg-benchmark's complete local commit
history and current development snapshot were pushed on 2026-09-09 to
`git@github.com:xuanzchen/cellseg-benchmark.git`, preserving its `master` branch.
Restore it separately:

```bash
mkdir -p /your/workspace/iSTAgent/cellseg-benchmark
git clone git@github.com:xuanzchen/cellseg-benchmark.git /your/workspace/iSTAgent/cellseg-benchmark/repo
git -C /your/workspace/iSTAgent/cellseg-benchmark/repo checkout --detach 8303108d7a03440c3bb9447354be640f8c6217f6
```

This snapshot includes code, configs, tests, synthetic fixtures, workflow rules,
environment recipes, project memory, and design documentation, but no raw data,
generated benchmark results, model weights, or installed environments. The
offline tests reported 159 passed and 3 skipped, and CLI help succeeded on the
source CPU allocation with `LC_ALL=C LANG=C`. The initial test run had two
failures caused by the unavailable inherited `C.UTF-8` locale emitting stderr
warnings; rerunning with the valid locale required no source changes. These
checks do not validate external numerical methods or the destination runtime.
