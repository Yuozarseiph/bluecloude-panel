# Repository instructions

Read and follow [RULE.md](RULE.md), [AGENT.md](AGENT.md) and [PLAN.md](PLAN.md) before making changes. These files define the engineering constraints, current phase, acceptance gates, and delivery workflow. If a change conflicts with them, resolve it with the owner before proceeding. Update PLAN.md with verified progress and remaining blockers; do not claim unrun tests passed.

## Owner's development and deployment workflow

Before continuing development, read [DEVELOPMENT.md](DEVELOPMENT.md) for the owner's canonical Git, build, install, update and test commands, delivery rules, and handoff checkpoint. Use the existing installation and `main` workflow until v1.0; do not introduce a separate development branch or substitute a fresh install for a normal update. The latest status belongs in PLAN.md; the handoff is a dated snapshot, not release approval. If any referenced rule file is missing, report that explicitly rather than inventing its contents.
