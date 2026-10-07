# iST Agent

Follow [docs/DESIGN.md](docs/DESIGN.md). Use English in the repository and the
user's language in conversation.

Ask the user before:
- changing the contract format, a tool interface or the directory layout;
- adding a document, a contract field or a new term;
- deleting anything that is not in Git.

Work in small tasks. Before starting, state what "done" means as a concrete check
(for example: "for the GBM010 config, the pre-run check reports these problems").
Keep output short; delete what does not help an agent use the pipeline.

Keep contract and memory separate: the contract holds what reading the source shows,
including known issues; memory holds only experience from running, naming native keys,
files or error text rather than contract ids. Mixing them breaks the memory on/off
comparison.

Preserve native pipeline code, raw data and source provenance. Changed inputs,
parameters or code need a new run identity. Python, tests and numerical work run
through Slurm on this cluster (example in [operations](docs/OPERATIONS.md)).
Local workspaces go in `.local/workspaces/`, check logs in `.local/checks/`;
credentials, settings and run outputs stay out of the repository.
