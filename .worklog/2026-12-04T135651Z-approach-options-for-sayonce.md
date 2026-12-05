**Their words:**

This project is about developing a Claude plugin (call it sayonce), to give Claude a project memory to capture decisions and rules as one works, end or flag them when they stop to be true, bring them back only where they apply, learn from failed commands, block a rule that keeps getting broken, and keep instruction files clean. I want you to read the project's README.md, CLAUDE.md, check, and try-plugin first. Please also read the links given under the readme (i.e. the "Helpful guides"). Do not rely on memory for how Claude Code plugins and hooks work. Rather use those pages. Then recommend an engineering approach (option) for developing the plugin.  For each of the six jobs and for the secret rule, give the options you considered, their trade-offs, and the one you recommend. Say where the plugin stores what it keeps and why. List every assumption you have not verified and how you would test it.  Do not write any code or an implementation plan yet because I will first need to read the options and approve your recommendation. Write the result to ../sayonce-approach.md

**What I did:**

- I read README.md, CLAUDE.md, check, try-plugin, the plugin manifest, the marketplace file and the project settings.
- Four helper agents fetched the Helpful guides pages and reported back to me: the hooks reference and hooks guide; the plugins overview and manifest reference (they also read the components, loading and CLI reference pages those link to); the memory page; and the five Proxify pages. One said the last part of the CLI reference came back only as a summary.
- I wrote the approach document with the options, trade-offs and a recommendation for the overall approach, storage, each of the six jobs and the secret rule, plus 23 unverified assumptions with tests and five decisions for you. I noted where the Proxify pages disagree with the official docs, and which pages I did not read (skills, subagents, plugin security, permissions).
- No code and no implementation plan.

**Files changed:**

- `../sayonce-approach.md` (new, outside this repo)
- this log entry

**Where it stands:** waiting for them: they need to read the options and approve or change the recommendation (decisions listed in section 6 of the document).
