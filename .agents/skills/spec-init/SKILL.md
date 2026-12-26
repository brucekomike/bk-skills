---
name: spec-init
description: Initialize a structured specification (SPEC.md, architecture/design notes, and phased TASKS.md) for a new project or feature in a workspace or repository. Use when the user asks to "init a spec", "spec-init", "write a project spec", "bootstrap specs", or start spec-driven development before coding.
compatibility: Read/write access to the target workspace. No network or external API calls required. Never commits or pushes automatically.
---

# Spec Init

Initialize a clear, actionable specification before implementation begins. Scan the existing repo first, resolve only genuine ambiguities, and write concise, verifiable spec documents that fit the workspace's conventions.

## 1. Identify Target & Scan Context

1. Confirm the target directory (current repo, named subfolder, or new project root). If ambiguous, ask before writing.
2. Inspect existing context **read-only**:
   - Project manifests (`README.md`, `AGENTS.md`, `pyproject.toml`, `package.json`, `Cargo.toml`, `*.xcodeproj`, etc.).
   - Existing docs or specs (`docs/`, `SPEC.md`, `DESIGN.md`, `TODO.md`, `.config/.mission-kickoff.sh`).
   - Git state (`git status --short`, current branch) if it is a git repository.
3. Never invent file paths, commands, dependencies, or existing behaviors—cite only what you observed, and mark unknowns as `TBD`.

## 2. Clarify Missing Requirements

Ask concise, targeted questions only for what cannot be inferred from the repo or user prompt:
- **Problem & Goal:** What problem does this solve, and what does "done" look like?
- **Non-Goals:** What is explicitly out of scope for v1?
- **Target Platform / Stack:** Language, framework, runtime, or integration constraints (e.g., existing services or file formats).
- **Acceptance Criteria:** Key user flows, edge cases, and verification commands/tests.
- **Layout Preference:** Default to `docs/spec/` (`SPEC.md`, `TASKS.md`) for multi-file projects, or root `SPEC.md` for small single-purpose repos.

If the user already provided enough detail (or asked for a quick scaffold), propose the layout briefly or proceed directly and highlight any `TBD` items.

## 3. Generate Spec Artifacts

Create only the files needed—avoid boilerplate bloat:

### `SPEC.md`
Include:
1. **Overview & Problem Statement** — 2–4 sentences on why this exists.
2. **Goals & Non-Goals** — bulleted, concrete boundaries.
3. **Requirements** — Functional Requirements (`FR-1`, `FR-2`, …) and Non-Functional Requirements (`NFR-1`, …: performance, offline/security, platform constraints).
4. **Architecture & Interfaces** — key components, data models/formats, CLI/API/UI contracts, and persistence paths.
5. **Edge Cases & Failure Modes** — expected behavior on invalid input, missing config, offline/permission errors.
6. **Acceptance Criteria & Verification** — exact test/build checks that prove the spec is satisfied.
7. **Open Questions (`TBD`)** — anything still needing a decision before or during implementation.

### `TASKS.md` (when implementation spans multiple steps)
Organize into small, verifiable milestones:
- `[ ]` Phase 1: Core models / data layer + unit tests
- `[ ]` Phase 2: Primary workflow / UI / CLI + integration checks
- `[ ]` Phase 3: Edge cases, packaging, and documentation

## 4. Workspace & Skill Integration

- If `.config/.mission-kickoff.sh` exists, note how the new `SPEC.md` / `TASKS.md` align with `mission-kickoff` without overwriting existing config unless asked.
- Follow the workspace `git-policy` (do not commit or push automatically).
- After writing, list the created files and highlight any `TBD` decisions that need user confirmation before coding starts.
