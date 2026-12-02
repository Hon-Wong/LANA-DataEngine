# code/pretrain/scrub_secrets

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain (L2 rule + L3 model)  
**Status:** planned (before dedup_code output is delivered)

Remove credentials and repetitive configuration content from all code categories: API keys / tokens / private keys /
passwords (pattern + entropy detectors, then redact or drop the file), proxy / connection / deployment config blocks
that repeat across repositories (near-dup clusters of config files keep one copy), lock files and generated config.

Why: the SII 801-30B report (2026, section 4) traced a model that emitted an API-key-like secret followed by repeated
proxy-configuration blocks to insufficiently cleaned configuration files in its code corpus. Our corpora
(snapshots, ghhist HEAD trees, commit and PR diffs, threads) contain the same kind of files.

Detectors and their versions are registered in `registry/components.yaml` with an evaluation set; a new version must
not regress before it is deployed.

Planned components (registry/components.yaml v0): `code.scrub_secrets.secret_scan` (detector, L2), `code.scrub_secrets.config_neardup` (detector, L2); gate precision >= deployed version and >= 0.95; rows stamped `component: <id>@<version>`.
