---
description: Break down a development phase into parallel tasks with clear interface boundaries
argument-hint: [phase-name]
---

# phase-breakdown.md - Custom Slash Command for Claude Code

## Context

Current git status: !`git status`
Current branch: !`git branch --show-current`
Existing worktrees: !`git worktree list`

## Roadmap Content

Phases in `specs/phase-plans-v5.md`, with line numbers:

!`grep -nE '^(## Lane Plans|### Phase )' ./specs/phase-plans-v5.md`

Read the status in "Context", the section of the phase to implement, and the rows of that phase in the "Lane Plans" table. Then read the lane plans in `plans/` that the table links.

## Instructions

Guide the implementation of this phase: **$ARGUMENTS**

The lane plans decide. Take the tasks, files, interfaces, order, tests, gates and acceptance criteria from them, and do not add deliverables that they do not name. Skip lanes that have landed.

### 1. Ultra-think about the phase
- Understand its objectives and requirements
- Consider dependencies, constraints, risks and expected outcomes

### 2. Break it down into separable, non-interfering tasks
- Use one task per open lane whose prerequisites for the implementation are met. Follow the order in the lane plan, and meet the "Gate before merge" column before you merge
- Report pending `[owner]` and `[executive]` steps. Stop where the lane plan requires them; do not clear them yourself
- Check "File Ownership and Serialization" in the roadmap: lanes that write the same file run one after the other

### 3. Settle shared interfaces first
- Follow the interface freezes of the roadmap ("Top Interface-Freeze Gates") and of the lane plans
- Merge a lane that others depend on to main before you start those others
- Create a separate contract pull request only if a lane plan asks for one (see "Contract pull request" below)

### 4. Write the tests first
- Where the lane plan calls for new tests, write them before the implementation, with real objects and not `Mock()`, because mocks hide type mismatches
- Otherwise run the existing tests and the checks that the lane plan names. Keep the fixtures and stubs that it needs

### 5. Create worktrees and launch sub-agents
- Create one worktree and one branch per task, in the folder that "Worktrees" in `CONTRIBUTING.md` gives for this host, written `[worktrees]` below
- Spawn the sub-agents with the Agent tool, not with manual `claude -p` commands, which can charge an API key
- Name the lane plan, the owned files, and any interface files and tests in each prompt

### 6. Merge and integrate
- Open one pull request per task and merge in dependency order (main is protected and requires `CI gate`)
- Run the tests again after every update from main

### 7. Update the documentation
- Make the changes under "Documentation impact" in the lane plan
- Prepare the next phase

## Output Format

Structure your response as follows:

### Phase Analysis
- Key objectives and requirements
- Dependencies and constraints
- Expected outcomes
- Risk factors and mitigation strategies

### Task Breakdown
1. **Lane and issue**: description
   - Lane plan: [path]
   - Interface boundaries: [files that the lane owns]
   - Dependencies: [what it needs from other lanes, and its gate]
   - Deliverables: [what it provides]
   - Tests: [commands from "Verification" in the lane plan]

### Worktree Setup

    ```bash
    git fetch origin
    git worktree add [worktrees]/treesitter-chunker-[name] -b feature/[name] origin/main
    git worktree list
    ```

The tracked `.claude/settings.json` lets the usual git, uv and sub-agent commands run without a prompt; `gh` commands are not among them. If a rule is missing, add it to `permissions.allow` and do not replace the file. To give a session file access to worktrees outside its project directory, start it with `claude --add-dir [worktrees]`.

### Sub-Agent Prompts

One prompt per task:

    ```
    Agent("You are working on [lane] in the [worktrees]/treesitter-chunker-[name] directory.

    **Phase**: $ARGUMENTS
    **Lane plan**: [path]. Follow it exactly.
    **Files you own**: [list from the lane plan]
    **Interfaces you depend on**: [paths]. Use other components only through them.
    **Tests to pass**: [paths and commands]

    **Critical Constraints**:
    - Work ONLY within your worktree directory and on the files you own
    - NEVER change a frozen interface: signatures, parameter types and return annotations stay as they are
    - If a test that defines the interface fails, fix YOUR implementation, not the test
    - Return actual values of the declared types, never Mock objects
    - Add error handling, tests and documentation where the lane plan asks for them
    - Run the affected tests often: uv run --locked --all-extras pytest [paths]
    - Commit frequently with clear messages

    Begin by reading the lane plan and the interface files.")
    ```

### Progress

    ```bash
    git worktree list
    git -C [worktrees]/treesitter-chunker-[name] status --short
    git -C [worktrees]/treesitter-chunker-[name] log --oneline -5
    ```

If a sub-agent encounters issues, inspect its worktree and give guidance.

### Merge and Integration Plan

**Pre-merge checklist**:
   - [ ] Acceptance criteria of the lane plan are met
   - [ ] All tests and checks that the lane plan names pass
   - [ ] Frozen interfaces are unchanged, and only files that the lane may change are changed
   - [ ] The implementation, tests and documentation that the lane plan asks for are complete
   - [ ] Local checks in "Validate locally before pushing" in `CONTRIBUTING.md` pass
   - [ ] Code review completed
   - [ ] No conflicts with main

**Integration sequence** (foundational tasks first):

    ```bash
    # In the worktree of the task: bring the branch up to date, main requires it
    git fetch origin
    git merge origin/main

    # Run the tests of the lane after EVERY update from main
    [test commands]

    git push -u origin feature/[name]
    gh pr create --base main --title "[title]" --body "[summary]"

    # Merge when it is approved and `CI gate` is green, then continue with the next task
    gh pr checks
    gh pr merge --merge
    ```

### Worktree Cleanup

After the pull request is merged:

    ```bash
    git worktree remove [worktrees]/treesitter-chunker-[name]
    git worktree prune
    git branch -d feature/[name]
    ```

### Documentation Updates
- Files to update: [list with paths]
- New documentation needed: [list]
- Archive: [what to archive]
- Next phase preparation: [steps]

## Contract pull request

Only if a lane plan asks for shared contract files before the parallel work:

- Write the contract as code, with a stub implementation that can be instantiated. Each stub method returns a valid value of its declared return type
- Add integration tests that use the stubs, and a test that compares the signatures of each implementation with the contract. They must pass with the stubs, and later with the real implementations
- A new Python file in `chunker/` changes the wheel. Update the inventory `_REQUIRED_WHEEL_PAYLOAD` in `chunker/build/builder.py` and its count and digest in `tests/test_supported_wheel_verification.py` in the same pull request
- Merge this pull request to main before you create the task worktrees

## Usage Examples

    ```bash
    # In Claude Code main project directory:
    /phase-breakdown Phase 7: Typing-only import classification (TCIMPORT)
    /phase-breakdown "Phase 8: Native policy records (NATPOL)"
    ```
