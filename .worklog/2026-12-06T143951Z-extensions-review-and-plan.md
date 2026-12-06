# Extensions review and Phase 9 plan

## Their words

I tried to check the extensions you claimed to be developed. But I don't think you have developed all the extensions that you mentioned in the readme. Here is my assessment, and you may correct me if I'm wrong.
- Failing commands becoming instructions -> done
- Backing an instruction with a check -> partially done. Sayonce's own checks exist, but nothing seems to create a test or a rule in the project.
- Retiring instructions that never matter (no usage counting) -> not done. The readme describes end conditions, but that is basically job 2, so it overclaims. Fix the wording first, and update the decisions doc U19, which still mentions a tidy skill
- Replay -> not done

If you agree with my assessment, please give me an implementation plan with the following order. Each one will be a phase on its own:
1. Retire unused rules. Per-person counters in local/ for delivered, matched and breached. review and the SessionStart summary suggest ending rules not seen in 10 sessions; Claude asks, nothing is removed automatically.
2. Back a rule with a project check. For a rule with a content or command check, a skill has Claude propose the project's own check (a lint rule, a test or a pre-commit hook), written by Claude and accepted by me as a diff.
3. A new extension `/sayonce:why` that lists the rules claude was shown or held to this session, with who, when and why
4. Another extension `sayonce changes --since <ref>` to list rule changes on a branch for a PR description

It looks to me that replay can get a bit complex, especially for fuzzy/generic ones. Hence, I prefer to implement that later.

## What I did

- Checked the assessment against the code and the brief's extension list: agreed on all four points. The session record already tracks rules shown and matched, but nothing counts use across sessions.
- Rewrote the README's Extensions section to say what is built and list what isn't.
- Fixed the U19 row in DECISIONS.md (no `tidy` skill), and recorded the overclaim and the Phase 9 order.
- Updated the approach doc's extensions section (8.5) with the status and the 9a–9d order.
- Wrote the overall Phase 9 plan (9a–9d) with six questions.

## Files changed

- README.md
- DECISIONS.md
- Outside the repo: the approach doc, the new Phase 9 plan

## Where it stands

Wording fixed, not committed. Phase 9 overall plan waiting for approval and answers to Q1–Q6.
