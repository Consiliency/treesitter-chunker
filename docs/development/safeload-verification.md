# SAFELOAD successor verification record

Maintainer/internal documentation. This page is intentionally omitted from public navigation.

Status: historical record. The implementation merged in treesitter-chunker#510
(`dba196f7`, 2026-10-25) after manual code review, a separate final review and
passing hosted CI on `4adb64eb`; that pull request records the final results.
The text below was written before the merge, except notes with a later date. Its
review counters, "remain required" lists and pending verifications describe that
time. `IF-0-SAFELOAD-1` is deferred future automation and remains unproduced;
agent-harness#1271 does not gate this repair and no formal approval is claimed.

Update, 2026-12-01: treesitter-chunker#508 and treesitter-chunker#509 are closed
as not reproduced, as treesitter-chunker#389 has been since 2026-10-31. The
original causes of treesitter-chunker#508 and treesitter-chunker#509 remain
unknown. Reopen an issue if its failure happens again.

## Owner-approved assessment of unresolved failures

The owner permits final assessment with the documented causes of
treesitter-chunker#508 and treesitter-chunker#509 still unresolved. Both issues
and their original failures remain open review inputs. The six subsequent
43-test prefixes passed without recurrence, but their diagnostic plugin nested
wrappers across test boundaries; journal rows are not distinct production-call
counts, and identical scheduling is not claimed. Those passes do not erase the
failed Windows 3.13 suite or explain either issue.

All four CODE reviewers and separate independent Astra acceptance must explicitly
approve these residual risks and candidate behavior; any HOLD blocks landing.
Required CI and all provenance/containment criteria remain mandatory. The narrow
exception applies only to the two recorded observations, not future unexplained
failures, changed assertions, operation retries or policy bypasses. See the
owner-approved amendment in `plans/phase-plan-v3-SAFELOAD.md` and the private
`native-owner-risk-assessment-amendment-r1/` decision packet.

## Design authority and preserved limits

The independent corrected-design recheck approves the bounded design only:
SHA-256 `f1aab68cdbf5579b1688170e33c2984ee47baee1609d4f5cf136e102b1a99983`,
opinion `9e24ca41b579a446ec44ef3929c25ad6c81be4519549e960fadc960871ad80b5`.
The original design HOLD and treesitter-chunker#159 / treesitter-chunker#372
exhausted 3/3 histories remain intact. Missing historical full opinions remain
missing. Native successor CODE is 0/3; separate final acceptance is 0/1.
Parent owns review, eventual publication and manual acceptance. No formal
Harness qualification or runner-owned state change is implied.

## Source and runner evidence

Fresh integration uses accepted main
`b3c43b6c006e944fe01d05e6f59b1e521bb7b4f3` after treesitter-chunker#506.
The frozen native tree `cb35c540083512f62eddffd4fb8ffe18594eb9c2` and its
verification attribution below remain historical. New integrated-source receipts
belong only to `pr-recovery-20261021/native-integration-after506-r1/`.
Accepted wheel verification and its packaging runtime dependency are preserved.
The actual-worker survivor requirement now has the controlled diagnostic evidence
below, awaiting independent assessment; it is not accepted. Native CODE 0/3,
final 0/1 and the product correctness holds are unchanged. The separate Windows
manager admission failure in treesitter-chunker#508 remains unexplained.

The implementation freeze is local commit `6f9f838f` on
`t3/integrate-native-after506`, whose parent is that accepted main. Its identities
remain in `pr-recovery-20261021/native-review-freeze-r1/`. The reviewed tip adds
only the documentation recording the owner amendment; its exact commit/tree and
unchanged production/test/lock bindings belong to the CODE packet. Existing
execution receipts retain their actual original commit/tree labels. The merged
head `4adb64eb` also contains four later repairs: `9446dee9`, `9d030920`,
`1c702a6b` and `4adb64eb`.

The earlier assigned branch was fast-forwarded from old parent `b9be38a3` to
accepted base `8547f7b7afd90f7e86cf396e52c0b00a70c86dfb` before source edits.
That campaign created no candidate commit. Its evidence belongs only to the
private campaign `pr-recovery-20261021/native-implementation-r1/`.

Public `phase_loop_runtime.verification_evidence.run_verification` receipts and
raw logs live inside immutable private candidate snapshots. Each snapshot has
all-source before/after inventories, base actual HEAD, prospective tree and
patch hash independently compared with the assigned uncommitted candidate.
Ignored environments/build/cache outputs are private and excluded from the
tracked-source inventory. Consult those receipts and the final handoff for
exact command results, source hashes, mutation bytes/restoration and platform
limitations. Presence of a log or this page does not establish a passing gate.
The original external-run-directory rejection and subsequent failed attempts
remain preserved. No exemption, handwritten seal or private binder supplies
missing evidence.

The first SL-1 public focused run passed 103 tests on Linux/Python 3.12, including
real BAML parsing, unknown metadata, both consumer revalidations, all four
downloader handle cases, startup uncertainty and independent native-open
liveness controls. Later source trees require their own receipts.

## Required falsification and platform evidence

Retain baseline, path-entered, mutation failure and restored results for all nine
original mutations: `bypass_native_provenance`, `accept_exit_zero_without_ack`,
`reload_original_after_verify`, `reuse_language_only_health` (analyzer and
manager), `inspect_original_after_probe`, `accept_partial_inspection`,
`inherit_candidate_import_path`, `unchanged_update_skips_validation`, and
`terminate_launcher_only`. Also require `empty_scan_means_quiescent` and
`launcher_zero_means_worker_zero`. The latter two do not replace old mutations.

C1–C3 cover pre-ready cancellation/loss and creation across discovery/stop;
C4 covers lifecycle faults and interrupted cleanup; C5 rejects forged records
without targeting an unrelated sentinel; C6/C8 distinguish actual worker status
from launcher zero and unavailable status; C7 requires normal real BAML success;
C9 covers unarmed handle acquisition/validation/transfer before start.

Linux/macOS/Windows locked Python 3.12 checks and separate affected Windows
3.13.15 redirector evidence remain required. (Since 7.0.0 the main
package requires Python 3.14 and its CI runs only that version.) The native
constructor opens its own private snapshot without Windows delete sharing; external path/PID/hash
markers and independently retained observer handles record liveness before
production cleanup and at return, before emergency cleanup.
`terminate_launcher_only` must leave the actual worker alive at those assertions.
A generic error, retained root, unlink failure or PID existence is insufficient.
Missing runtime/compiler/control evidence is unresolved, never a passing skip.

Unknown startup workers may outlive bounded failure with retained roots. These
cases demonstrate truthful retention and no digest, not containment qualification.
No Jobs, process groups, arbitrary topology support or ABI security claim is added.
Standing main preflights are supplemental; primary and held checkouts stay intact.
Manual acceptance requires parent-owned exact-commit review, independent final
acceptance and complete product verification. Green local receipts do not waive
the unresolved Windows findings. A supported Harness evidence mechanism is an
optional future integration and is not required for current manual landing.

## Controlled Windows survivor diagnostics (treesitter-chunker#389)

These private cases ran the unchanged original fixture,
`test_native_probe_worker_exits_before_snapshot_cleanup`, through the public probe
in a genuine CPython 3.13.15 stock venv redirector on one known Windows host and
runtime. To reach the original native-open faults deterministically they used an
explicit schedule: debugger attach, a `CREATE_SUSPENDED` launch and one guarded
monitoring-register write per helper. This is supplemental controlled scheduling.
It is not ordinary-launch equivalence, a historical-cause attribution or acceptance.

Executed code identity is historical. Frozen prospective tree
`64668248b23d2e9ed55780ee5dfce1fe450a07d1` (source archive SHA-256
`dc06bcb00a851cef6e0fe45aa0dde6f375cb561de928d4d49c5659b83d4fc3bb`, 1688
files) is the executed product and fixture identity, not the reviewed commit.
Production `chunker/grammar/integrity.py` is
`aa72e0389ccbfbe1b0db5658c88b6b7b1d917429c15411a6917f597a140d2e2a` and the
fixture test file is
`50e23a6510817b1e00ddcf6f51aff3988a88eab24b6f50155174a4d1bf43cecd`. The retained
`terminate_launcher_only` mutant
`40600b71f3d82b7a6ff7fb7b64127af2357df0ac205d2d32ee869a78794c860c` differs only
in `_stop_child`. One helper EXE
(`398fc5dd034967dcc98576a940d68c6757df5708774fddfce425be518da0afc2`, from C
source `db07df3580b253e0c0c0e09c67a8db71374136ca8395c5686d2c6f5fb987e212`) was
reused unchanged.

The private test-only bridge evolved twice:
- the original `18ef3e57…` bridge;
- the finish-record reader `b6fb6cdd…`;
- the returned-record reader
  `71773fbc1da477216aa6969cac93bce2ab9ed1a0aceaf032b2c33ffca33fadd7`.

Each change bounded a retry of a helper-written record read after a
PermissionError, at the unchanged 11 s and 2 s budgets. The reads do not resample
liveness, change observations, add predicates or alter deadlines. The overflow
plugins differ from the original plugin only in their target literal.

Every passing case shares these observations. Independent helper and fixture
process handles both observed the actual worker alive at entry. Both observed it
dead before the real snapshot cleanup and at the public-return barrier, before
controller exit or emergency cleanup. The private snapshot was opened without
delete sharing, with PID, creation, path and pin joins. The launcher was reaped,
no digest was returned, the snapshot root was removed and the source library was
renamed and unlinked. Actual pytest and supervisor exit was 0. Count, phase,
hardware and query guards passed, and the unchanged helper held-handle death wait
completed. Numeric helper exit codes were not captured.

Packets are under `pr-recovery-20261021/`:

| Packet | Case | Result | Binding (SHA-256) |
| --- | --- | --- | --- |
| `native389-worker-query-right-execution-r1` | timeout baseline | PASS, 1 passed; worker 63976; `timeout`, no digest | HANDOFF `66f61113…` |
| `native389-launcher-only-triplet-completion-r1` | timeout `terminate_launcher_only` mutant | QUALIFIED: worker 48596 alive at real return; unchanged liveness assertion failed | HANDOFF `e2e8decb…` |
| `native389-launcher-only-triplet-completion-r1` | original timeout restoration | FAILED: controls passed, teardown `finished.json` PermissionError; helper death unknown | HANDOFF `e2e8decb…` |
| `native389-finish-reader-successor-restoration-r1` | timeout restoration, finish reader | PASS, 1 passed; worker 64788 | SEAL `51a4ead9…` |
| `native389-regenesis-opus-overflow-retry-r1` | stdout_overflow positive | PASS, 1 passed; worker 33516; `ack_invalid`, no digest | SEAL `26fbd75a…` |
| `native389-regenesis-opus-overflow-retry-r1` | stdout_overflow mutant | FAILED before native-open: strict Job hit with P/C true, B/X false (`initialization_incomplete_at_checkpoint`, helper error 13); not qualified | SEAL `26fbd75a…` |
| `native389-stderr-positive-r1` | stderr_overflow positive | PASS, 1 passed; worker 35480 (`01dd62ff91b2de28`); `ack_invalid`, no digest; 109 helper rows `2fe57e3b…` | SEAL `c51a94cd…` |
| `native389-finish-record-repair-r1` | finish-reader correction | 22 local and Windows file controls PASS | SEAL `37277ea1…` |
| `native389-overflow-readonly-recovery-r1` | old stdout baseline (`native389-overflow-triplets-r1`) | FAILED: `returned.json` PermissionError; correction proposed | SEAL `50284aec…` |
| `native389-returned-reader-overflow-r2` | returned-reader correction | static proof, 22 finish and 23 returned controls PASS | `static-proof.json` `c3811bab…` |

These failures remain failures and are not corrected by later passes:
- the original timeout restoration;
- the old stdout baseline;
- the stdout mutant.

These remain unknown and untouched:
- the historical PermissionError cause;
- old helper deaths;
- the stdout mutant's possible unknown worker and retained root
  `chunker-native-probe-ops69put`.

Historical counters are 12 helper compiles and 19 fixture compiles. Original
timeout baselines number 12: 11 failed and 1 passed.

## Windows ready-record open repair controls — 2026-10-23

The owner-approved narrow repair treats only a Windows `PermissionError` from
opening `.native-probe-worker.json` for binary reading as pending under the
existing parent deadline. Local controls first failed against the unchanged
`9446dee9` behavior (5 failed, 4 passed, 1 skipped), then passed with the scoped
repair (9 passed, 1 skipped). The connected public-probe cases cover transient
denial followed by a valid record, persistent denial through the shared
deadline, and malformed, wrong-nonce, invalid-PID and invalid-FILETIME records
published after an initial denial. They assert no native entry, start grant,
accepted digest or safe-cleanup claim before full registration.

Boundary controls preserve the exact exception object for stream-read,
stream-close, non-Windows open and cancellation failures. Direct and connected
controls additionally combine one original read cancellation with a failing
stream disposal, requiring the original object and traceback, one close attempt,
no registration or native entry, incomplete discovery and retained uncertainty.
The Windows-only exclusive-sharing case passed with an actual file handle on
exact commit `9d030920`; that remains historical impact evidence after this
source change, and the changed head requires fresh parent-owned Windows
verification. Persistent denial records an internal timeout but remains public
`child_failed` because startup is incomplete and cleanup is unsafe. These local
results neither repair nor reclassify the earlier Windows core and diagnostic
failures, and do not provide platform acceptance.

## Snapshot I/O cancellation repair controls — 2026-10-23

The owner-authorized exception after CODE3 is limited to parent-owned snapshot
I/O disposal in `verify_artifact` and `probe_native_grammar`. Connected controls
combine read, write, flush, fsync, acquisition and final-hash/source-descriptor
failures with an `OSError` or a distinct cancellation during disposal. They
require the original operation object and traceback, one disposal attempt per
owned resource, continued disposal of independent resources, no pre-verification
native launch or inspection, and permitted removal of the prelaunch root.
Successful-operation controls retain ordinary close failures, and a handled
caller exception cannot be mistaken for an active snapshot-operation failure.
This repair changes no ready-open polling, worker lifecycle, deadline, status,
start-gate, digest-admission or public-reason precedence. Fresh platform
verification and the exceptional CODE4 remain parent-owned; prior review holds
and historical treesitter-chunker#508/#509 unknown causes are unchanged.

## Criterion interpretation for independent review

Frozen treesitter-chunker#389 acceptance (the plan's deterministic verification
proposal and the required falsification section above) requires all three
positive native-open fault modes and a retained
`terminate_launcher_only` falsifier. The timeout, stdout and stderr positives are
listed above. The parent treats the qualified timeout survivor mutant, with its
successor restoration, as that launcher-only discriminator. It does not require a
separate mutant for each output mode. This interpretation is recorded in
`native389-overflow-criterion-parent-r1/CRITERION-MAPPING-AND-STDERR-DISPATCH.json`
(`222afdc0…`). Independent reviewers must assess it rather than inherit it. No
product criterion is waived. The acceptance boxes, budgets, original conditions
and design/HOLD histories are unchanged, and native CODE 0/3 and final 0/1
remain unused.

Update, 2026-10-31: on main `98129bde`, a Windows 11 host with CPython 3.13.14
passed the timeout, stdout and stderr cases. With a launcher-only mutation no
worker survived there in any of the three, so that run did not reproduce the
survivor recorded above (treesitter-chunker#389).

## treesitter-chunker#508

treesitter-chunker#508 remains independently UNEXPLAINED and its required
acceptance is unchanged. The preserved-byte crossover
(`native508-preserved-byte-crossover-r1/HANDOFF.txt`, `b734c63a…`) made four
current Windows calls. All four failed with correlated Code Integrity policy
denials of the snapshot loads. That does not explain the original failure. No
timeout or policy cause is inferred retroactively, and no waiver, closure or
production repair is claimed.
