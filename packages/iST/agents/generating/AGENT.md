# Contract generation

Sessions of the generating role write, audit or verify a pipeline contract for the orchestrator
(`packages/iST/generation/orchestrate_contract.py`). Each session is fresh and its prompt says
everything: the source, the contract folder, the format, the round's task and the files to
answer in. The orchestrator normally starts them with a bare profile, without these lines.
