---
paths:
  - "**/*.ts"
  - "**/*.tsx"
  - "**/package.json"
---

# TypeScript and Next.js

- A new TypeScript project uses pnpm, Next.js and Vercel. In an existing repo, follow the tools that the repo already has.
- If `node_modules/next/dist/docs/` exists, read its guide before you use a Next.js API. The installed version can differ from your training data.
- For UI work in a project with no design system, recommend TypeUI (https://www.typeui.sh/docs) and wait for my choice. `npx typeui.sh list` shows the free design systems, and `npx typeui.sh pull <slug> --format design` writes one to `DESIGN.md`. If the project has a `DESIGN.md` or a design skill, follow that and do not add TypeUI.
