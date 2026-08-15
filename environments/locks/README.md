# Validated Environment Identities

These Linux 64-bit explicit conda URL lists were exported from the exact
environments used by the phase-one compatibility receipts. They complement
the human-maintained direct dependency pins in the parent YAML files.

Packages installed from PyPI are not represented by conda URLs. Their direct
requirements are pinned in the YAML files, and the compatibility receipts
record the runtime versions relevant to each claim. A future release process
must add hash-locked PyPI artifacts and locks for every supported platform.

The lists contain no mutable environment prefix or site-specific data path.
They are evidence of the validated Linux environment, not a claim that every
transitive package is available indefinitely from its original channel.
