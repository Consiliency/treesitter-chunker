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

Read the section of the phase to implement, and the rows of that phase in the "Lane Plans" table. Base the tasks on the lane plans in `plans/` that the table links.

## Instructions

You are a Claude Code custom slash command designed to help break down a problem into parallel tasks and manage the development process. Your goal is to guide the implementation of the next phase of development based on the roadmap `specs/phase-plans-v5.md` above.

The phase to implement is: **$ARGUMENTS**

Follow these steps:

### 1. Ultra-think about the next phase
- Analyze the "$ARGUMENTS" phase and corresponding details from the roadmap content above
- Develop a comprehensive understanding of the phase's objectives and requirements
- Consider dependencies, constraints, and expected outcomes

### 2. Break down the phase into separable, non-interfering tasks
- Identify tasks that can be worked on independently without creating merge conflicts
- Focus on clear interface boundaries between components
- Ensure these tasks align with the phase objectives from the roadmap

### 3. Create concrete interface implementations first
- Generate actual interface code files (not just TypeScript definitions)
- Create stub implementations with clear method signatures
- Each method should return a valid default of its declared return type (see the stub template below)
- Commit these on a task branch and merge it to main through a pull request before creating the task worktrees (main is protected and requires `CI gate`)
- This ensures all teams work from the same concrete implementation

### 4. Write and commit integration tests first
- Create comprehensive integration tests that define expected behavior
- Tests should cover all cross-component interactions
- Tests must pass with the stub implementations, and still pass with the real ones
- Merge the tests to main through the same pull request
- Each team's success is measured by making these tests pass

### 5. Create work trees and launch sub-agents
- Verify interfaces and tests exist in main branch before proceeding
- For each identified task, create a separate git worktree in the folder that "Worktrees" in `CONTRIBUTING.md` gives for this host, written `[worktrees]` below
- Use naming convention: `[worktrees]/treesitter-chunker-{name}` for worktree directories
- Use the Agent tool to spawn Claude agents for each worktree
- Include explicit references to interface files and integration tests in agent prompts

### 6. Merging and integration plan
- Define the order and process for merging completed work
- Include commands for creating and merging pull requests
- Specify integration test execution steps
- Verify all integration tests pass before final merge

### 7. Documentation updates
- Identify documentation that needs updating
- Prepare for the next development phase

## Output Format

Structure your response as follows:

### Phase Analysis
Provide comprehensive analysis of the "$ARGUMENTS" phase including:
- Key objectives and requirements
- Dependencies and constraints
- Expected outcomes
- Risk factors and mitigation strategies

### Task Breakdown
List separable tasks with clear boundaries:
1. **Task Name**: Description
   - Interface boundaries: [specific files/modules]
   - Dependencies: [what it needs from other tasks]
   - Deliverables: [what it provides]

### Contract Definitions
Create concrete contract files AND stub implementations, and merge them to main before parallel work:

    ```python
    # File: chunker/contracts/[component]_contract.py
    # Purpose: Define the boundary between components
    # Team responsible: [Team Name]
    
    from abc import ABC, abstractmethod
    from typing import Any, Dict, List, Optional, Tuple, Union
    
    class [ComponentContract](ABC):
        """Abstract contract defining component interface"""
        
        @abstractmethod
        def method_name(self, param1: Type1, param2: Type2) -> ReturnType:
            """Document expected behavior
            
            Args:
                param1: Description of parameter 1
                param2: Description of parameter 2
                
            Returns:
                Description of return value
                
            Preconditions:
                - What must be true before calling
                
            Postconditions:
                - What will be true after calling
            """
            pass
    
    # File: chunker/contracts/[component]_stub.py
    # Purpose: Concrete stub implementation for testing
    
    class [ComponentStub]([ComponentContract]):
        """Stub implementation that can be instantiated and tested"""
        
        def method_name(self, param1: Type1, param2: Type2) -> ReturnType:
            """Stub that returns valid default values"""
            # Return appropriate default for the return type
            # This ensures integration tests use correct types
            if ReturnType is str:
                return "Not implemented - [Team] will implement"
            elif ReturnType is dict:
                return {"status": "not_implemented", "team": "[Team]"}
            elif ReturnType is bool:
                return False
            elif ReturnType is list:
                return []
            elif ReturnType is tuple:
                return (False, {"message": "Not implemented"})
            else:
                raise NotImplementedError("[Team] will implement")
    ```

### Integration Test Specifications
Define expected behavior using ACTUAL stub implementations (NOT mocks!):

    ```python
    # File: tests/test_[phase]_integration.py
    # Test: [Integration Scenario Name]
    # Components involved: [List components]
    # Expected behavior: [Description]
    
    # CRITICAL: Import stub implementations, not Mock!
    from chunker.contracts.[component1]_stub import [Component1Stub]
    from chunker.contracts.[component2]_stub import [Component2Stub]
    
    def test_[scenario]_integration():
        """Test integration between components using real stubs"""
        # Arrange: Create real stub instances (NOT Mock()!)
        component1 = [Component1Stub]()
        component2 = [Component2Stub]()
        
        # Act: Execute cross-component operation
        result = component1.method_name(param1, param2)
        processed = component2.process(result)
        
        # Assert: Verify return types and structure
        # These assertions will FAIL if stubs don't match contracts!
        assert isinstance(result, expected_type), f"Expected {expected_type}, got {type(result)}"
        assert isinstance(processed, expected_type2)
        
        # Verify the structure matches contract expectations
        if isinstance(result, dict):
            assert 'required_field' in result
        
        # This ensures implementations will work when integrated
    ```

### Contract Compliance Tests
Create tests that verify implementations match contracts exactly:

    ```python
    # File: tests/test_contract_compliance.py
    
    import inspect
    
    import pytest

    from chunker.contracts.[component]_contract import [ComponentContract]
    from chunker.contracts.[component]_stub import [ComponentStub]

    # Add the real implementation to this list when it exists
    @pytest.mark.parametrize("implementation_class", [[ComponentStub]])
    def test_[component]_contract_compliance(implementation_class):
        """Verify implementation matches contract exactly"""
        contract = [ComponentContract]
        
        # Check all abstract methods are implemented
        assert issubclass(implementation_class, contract)
        assert not implementation_class.__abstractmethods__, \
            f"Missing implementations: {set(implementation_class.__abstractmethods__)}"

        # Verify signatures match exactly: parameters, defaults and annotations
        for method_name in contract.__abstractmethods__:
            contract_sig = inspect.signature(getattr(contract, method_name))
            impl_sig = inspect.signature(getattr(implementation_class, method_name))
            assert contract_sig == impl_sig, \
                f"Signature mismatch for {method_name}: {contract_sig} != {impl_sig}"
    ```

### Permissions Setup

The tracked `.claude/settings.json` already allows the git, worktree, test and sub-agent commands under `permissions.allow`, next to a `deny` list and hooks. Do not replace the file. If a rule is missing, add it to that list:

    ```json
    {
      "permissions": {
        "allow": [
          "Bash(git worktree:*)"
        ]
      }
    }
    ```

To give a session file access to worktrees outside its project directory, start it with `claude --add-dir [worktrees]`.

### Work Tree Setup Commands

**Step 0: Create and Merge Contracts First**

    ```bash
    # CRITICAL: Merge contract files and tests BEFORE creating the task worktrees
    # This ensures all teams work from the same interface definitions
    git fetch origin
    git worktree add [worktrees]/treesitter-chunker-[phase]-contracts -b feature/[phase]-contracts origin/main
    cd [worktrees]/treesitter-chunker-[phase]-contracts
    
    # Create contract files using the Write tool
    # Create integration test files using the Write tool
    
    # Verify stubs work with integration tests
    uv run --locked --all-extras pytest tests/test_[phase]_integration.py tests/test_contract_compliance.py -v
    # These should pass with stub implementations!

    # Commit contracts AND stub implementations
    git add chunker/contracts/[component]_contract.py chunker/contracts/[component]_stub.py
    git commit -m "feat: define component contracts and stub implementations"
    
    # Commit integration tests (using stubs, not mocks!)
    git add tests/test_[phase]_integration.py tests/test_contract_compliance.py
    git commit -m "test: add integration tests with real stub implementations"
    
    # Main is protected: open a pull request and merge it when it is approved and `CI gate` is green
    # This is REQUIRED before creating the task worktrees
    git push -u origin feature/[phase]-contracts
    gh pr create --base main --title "[title]" --body "[summary]"
    ```

**Step 1: Create Task Work Trees**

    ```bash
    # NOW create worktrees - they will inherit the contracts from main
    git fetch origin
    
    # One worktree and one branch per task (replace with actual task names)
    git worktree add [worktrees]/treesitter-chunker-[name1] -b feature/[name1] origin/main
    git worktree add [worktrees]/treesitter-chunker-[name2] -b feature/[name2] origin/main
    git worktree add [worktrees]/treesitter-chunker-[name3] -b feature/[name3] origin/main
    
    # Verify creation
    git worktree list
    ```

**Step 2: Launch Sub-Agents Using the Agent Tool**

**IMPORTANT**: Use the Agent tool to spawn agents - do NOT use manual `claude -p` commands which can incorrectly charge API keys instead of using your Max subscription. The Agent tool runs sub-agents within the current Claude session, so no manual terminal navigation is required.

### Sub-Agent Task Spawning

#### Task 1: [Component Name]
    ```
    Agent("You are working on [Component Name] in the [worktrees]/treesitter-chunker-[name1] directory.

    **Working Directory**: [worktrees]/treesitter-chunker-[name1]
    **Phase**: $ARGUMENTS
    **Your Component Boundaries**: [List the specific areas this component owns]
    
    **Contract to Implement**: 
    - Review the contract file: [path to contract file]
    - You must implement ALL methods defined in the contract
    - Do NOT change method signatures - they are frozen
    - Your implementation must make the integration tests pass
    
    **Integration Tests to Pass**:
    - Review test file: [path to integration test file]
    - These tests define the expected behavior
    - Run them frequently to verify your implementation

    **Dependencies Available**: 
    - [List shared resources/utilities]
    - Other component contracts (use their interfaces, not implementations)

    **Your Objectives**:
    1. Implement all methods in your contract
    2. Make all related integration tests pass
    3. Add unit tests for your implementation
    4. Handle all error cases gracefully
    5. Document your component's behavior

    **Critical Constraints**:
    - Work ONLY within your worktree directory
    - NEVER modify the contract signatures
    - Reference other components only through their contracts
    - If integration tests fail, fix YOUR implementation, not the tests
    - Commit frequently with clear messages
    
    **Contract Compliance Requirements**:
    - Your implementation MUST have the EXACT same method signatures as the contract
    - Run contract compliance tests frequently: uv run --locked --all-extras pytest tests/test_contract_compliance.py
    - If compliance tests fail, fix YOUR implementation signature to match
    - Do NOT modify return type annotations or parameter types
    - Return actual values of the correct type, not Mock objects
    - Ensure all return values match the contract's type hints exactly

    **Workflow**:
    1. Navigate to worktree: cd [worktrees]/treesitter-chunker-[name1]
    2. Review the contract file
    3. Review integration tests to understand expected behavior
    4. Implement contract methods one by one
    5. Run integration tests frequently
    6. Add unit tests for your implementation
    7. Document your component

    Begin by examining your contract and understanding what needs to be implemented.")
    ```

#### Task 2: [Component Name]
    ```
    Agent("You are working on [Component Name] in the [worktrees]/treesitter-chunker-[name2] directory.

    **Working Directory**: [worktrees]/treesitter-chunker-[name2]
    **Phase**: $ARGUMENTS
    **Your Component Boundaries**: [Specific areas this component owns]
    
    **Contract to Implement**: 
    - Contract file: [path to contract]
    - Integration tests: [path to tests]
    - Follow the contract EXACTLY - no modifications allowed
    
    **Your Implementation Focus**:
    - [Key responsibility 1]
    - [Key responsibility 2]
    - [Key responsibility 3]

    Remember: The integration tests define success. Make them pass.")
    ```

#### Task 3: [Component Name]
    ```
    Agent("You are working on [Component Name] in the [worktrees]/treesitter-chunker-[name3] directory.

    **Phase**: $ARGUMENTS
    **Contract**: [path to contract file]
    **Tests**: [path to integration tests]
    
    Focus on making the integration tests pass while staying within your component boundaries.")
    ```

### Agent Management Commands

**Monitor All Worktree Progress**:
    ```bash
    # Check status across all worktrees
    echo "=== WORKTREE STATUS OVERVIEW ==="
    git worktree list
    
    echo -e "\n=== INDIVIDUAL WORKTREE STATUS ==="
    for worktree in [worktrees]/treesitter-chunker-*/; do
        if [ -d "$worktree" ]; then
            echo "--- $(basename "$worktree") ---"
            git -C "$worktree" status --short
        fi
    done
    
    echo -e "\n=== RECENT COMMITS ==="
    git log --oneline --graph --all -10
    ```

**Check Individual Worktree**:
    ```bash
    # Check specific worktree (replace auth-system with actual name)
    git -C [worktrees]/treesitter-chunker-auth-system status
    git -C [worktrees]/treesitter-chunker-auth-system log --oneline -5
    ```

### Merge and Integration Plan

**Pre-merge Checklist**:
   - [ ] Contract compliance tests pass (signatures match exactly)
   - [ ] Integration tests pass with REAL implementations (no mocks)
   - [ ] All stub methods have been replaced with real implementations
   - [ ] Return types match contract specifications exactly
   - [ ] No Mock objects in production code
   - [ ] All integration tests pass (these were written BEFORE implementation)
   - [ ] Contract methods are fully implemented (no "Not implemented" errors remain)
   - [ ] Unit tests added for implementation details
   - [ ] No modifications made to contract signatures
   - [ ] Code review completed focusing on contract compliance
   - [ ] No conflicts with main branch

**Integration Sequence** (one pull request per task, foundational tasks first):

    ```bash
    # In the worktree of the task: bring the branch up to date, main requires it
    git fetch origin
    git merge origin/main
    
    # Run the tests after EVERY update from main
    [test command]
    [integration test command]
    
    # Open the pull request
    git push -u origin feature/[branch-name]
    gh pr create --base main --title "feat: integrate [component description]" --body "[summary]"
    
    # Merge it when it is approved and `CI gate` is green, then repeat for the next task
    gh pr checks
    gh pr merge --merge
    ```

**Integration Testing Commands**:
    ```bash
    # Run the affected tests frequently during development
    uv run --locked --all-extras pytest tests/test_[phase]_integration.py
    
    # Verify contract compliance
    uv run --locked --all-extras pytest tests/test_contract_compliance.py
    ```

Before pushing, also run the local checks in "Validate locally before pushing" in `CONTRIBUTING.md`.

### Worktree Cleanup

**After Successful Integration**:
    ```bash
    # List all worktrees to confirm what exists
    git worktree list
    
    # Remove completed worktrees (they're now integrated)
    git worktree remove [worktrees]/treesitter-chunker-auth-system
    git worktree remove [worktrees]/treesitter-chunker-api-endpoints
    git worktree remove [worktrees]/treesitter-chunker-frontend-components
    
    # Clean up any stale references
    git worktree prune
    
    # Optionally remove feature branches (they're merged)
    git branch -d feature/auth-system
    git branch -d feature/api-endpoints
    git branch -d feature/frontend-components
    
    echo "=== Cleanup Complete ==="
    git status
    ```

### Documentation Updates
- Files to update: [list with paths]
- New documentation needed: [list]
- Archive: [what to archive]  
- Next phase preparation: [steps]

## Important Notes

**Permissions**: The rules in `.claude/settings.json` let the allowed commands run without manual approval prompts. `gh` commands are not among them.

**Agent Tool Usage**: Use the Agent tool to spawn sub-agents rather than manual terminal commands. This ensures proper session management and Max subscription usage.

**Directory Structure**: All parallel work happens in separate worktrees, in the folder that `CONTRIBUTING.md` gives for this host.

**Integration Strategy**: Merge in dependency order (foundational components first) with comprehensive testing after each integration.

**Error Recovery**: If a sub-agent encounters issues, the main Claude session can inspect the worktree and provide guidance.

## Interface Testing Best Practices

Based on real-world experience, follow these practices for successful parallel development:

1. **Concrete Stubs Are Essential**
   - Abstract interfaces alone will cause integration failures
   - Always create instantiable stub implementations
   - Stubs must return correct types, not Mock objects

2. **Test With Real Objects**
   - Integration tests using Mock() hide type mismatches
   - Use actual stub implementations in all integration tests
   - This ensures components will integrate properly

3. **Contract Compliance Testing**
   - Create separate tests to verify signatures match
   - Run these before any integration attempts
   - Fail fast when contracts are violated

4. **Type Safety at Boundaries**
   - Return types must match contract specifications exactly
   - Use type hints and runtime validation
   - Component boundaries are where most integration failures occur

5. **Pre-Integration Verification**
   - Run all integration tests with stubs before creating worktrees
   - Ensure stubs pass all integration tests
   - This validates your interface design early

Remember: The goal is to enable truly parallel development with minimal merge conflicts through proper interface design and automated agent orchestration.

## Usage Examples

    ```bash
    # In Claude Code main project directory:
    /phase-breakdown Phase 5: Workflow and CI policy (WFPOL)
    /phase-breakdown "Phase 6: Lint, type and packaging gates (GATES)"
    ```
