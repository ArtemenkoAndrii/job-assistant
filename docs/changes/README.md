# Changes

Every change that adds or changes product behaviour goes through **intent → spec → plan → execution** ([AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook)). Its artifacts live here, one folder per issue:

```
docs/changes/
  27-vacancy-search/
    intent.md   # what and why, in the originator's words — accepted by the owner
    spec.md     # requirements, acceptance criteria, design — accepted before planning
    plan.md     # files, steps, risks, proof — approved by the owner before code
```

- Folder name: `<issue number>-<short-slug>`.
- Templates: [docs/templates](../templates/).
- Each artifact is committed and reviewed in the same PR as the code, or in an earlier PR when the gate needs a separate approval.
- Plan mode is read-only, so the approved plan exists only in the session until it is written down: the first commit after approval saves it as `plan.md` with Status: Draft, before any code.
- Only the owner sets Accepted, Approved or Rejected, by editing the Status row and committing; Claude keeps Draft and a guard hook blocks it from setting those values (#96).
- If the implementation diverges from `plan.md`, the plan is updated in the same commit.

Not every change needs all three: a bug fix or a small refactor can go straight to a PR with a test; an architecture decision goes to [docs/adr](../adr/).
