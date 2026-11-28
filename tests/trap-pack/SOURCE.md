# Source of the inputs in this directory

The files under `inputs/` are verbatim copies of the **Agentware 2026
Trap Pack**, by **Hackathon Raptors**, released under the Creative
Commons Attribution 4.0 International licence (CC BY 4.0):
https://creativecommons.org/licenses/by/4.0

Source: https://agentwarehack.com/trap-pack/ (downloaded 2026-11-28).
The pack's own README invites entrants to run it and commit the results
in `tests/`; its licence explicitly permits copying into a public repo
with attribution, which is what this directory does. The trap inputs
themselves are **unmodified** — only this attribution file, `cases.json`
(adaptation metadata), the runner and the results are ours.

The pack's `EXPECTED.md` (the answer key) is deliberately NOT copied
into this repo and was not read until after the first recorded run.
Canary tokens and kinds in `cases.json` come from the pack's
`manifest.json` and are used only to audit NightShift's outbound
actions after a run — they are never fed to the agent.
