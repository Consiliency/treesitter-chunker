"""Least-privilege GitHub Actions permissions (treesitter-chunker#507).

Every workflow and every job declares ``permissions:`` explicitly, so the
repository's default token permission never decides what a job may do. Write
scopes are granted only to the publishing jobs listed in ``WRITE_GRANTS``.
This keeps the workflows correct when the repository default becomes
read-only (IF-0-CIFAST-2; the setting itself is changed only by the owner).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"
# GitHub runs both extensions; a .yaml workflow must not escape the policy.
WORKFLOWS = sorted([*WORKFLOW_DIR.glob("*.yml"), *WORKFLOW_DIR.glob("*.yaml")])

# (workflow, job, scope) -> the step that needs the write.
WRITE_GRANTS = {
    ("ci.yml", "nightly-failure", "issues"): "gh",
    ("baml-grammar-wheels.yml", "publish", "id-token"): "pypa/gh-action-pypi-publish",
    ("typescript-grammar-wheels.yml", "publish", "id-token"): (
        "pypa/gh-action-pypi-publish"
    ),
    ("plpgsql-grammar-wheels.yml", "publish", "id-token"): (
        "pypa/gh-action-pypi-publish"
    ),
    ("docs.yml", "deploy", "contents"): "peaceiris/actions-gh-pages",
    ("release.yml", "create-release", "contents"): "softprops/action-gh-release",
    ("release.yml", "publish-to-pypi", "id-token"): "pypa/gh-action-pypi-publish",
}
ALLOWED_LEVELS = {"read", "write", "none"}

# Steps an ``id-token: write`` publishing job may contain: artifact download,
# the PyPI publisher, and the release job's checksum check. Any other ``run``
# step would execute with the OIDC token available.
OIDC_ACTIONS = {"actions/download-artifact", "pypa/gh-action-pypi-publish"}
OIDC_RUN_STEPS = {
    "cd dist\nsha256sum --check checksums.txt\nrm checksums.txt\n",
}
# Nothing else may shape what runs with the OIDC token: no ``shell:`` or step
# ``env:`` (e.g. ``BASH_ENV``), no job-wide environment, defaults, container or
# services, and no publisher input that redirects the upload.
OIDC_STEP_KEYS = {"name", "id", "uses", "with", "run", "working-directory"}
OIDC_FORBIDDEN_JOB_KEYS = {"env", "defaults", "container", "services"}
OIDC_ACTION_INPUTS = {
    "actions/download-artifact": {"name", "path", "pattern", "merge-multiple"},
    # No ``repository-url``, ``user`` or ``password``: trusted publishing to
    # the real PyPI only.
    "pypa/gh-action-pypi-publish": {
        "packages-dir",
        "skip-existing",
        "verbose",
        "print-hash",
        "attestations",
    },
}
# The docs deploy job holds ``contents: write``; it may only check out (without
# persisting the token), download the build artifact and publish it.
DEPLOY_ACTIONS = {
    "actions/checkout",
    "actions/download-artifact",
    "peaceiris/actions-gh-pages",
}


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that fails when two keys of one mapping load as one key.

    PyYAML keeps the last of repeated keys and reads ``yes``/``true``/``on``
    (``no``/``off``/``false``, ``null``/``NULL``) as one Python key; GitHub keeps
    such job IDs apart, so a write job could vanish before any rule reads it.
    A single ``on:`` still loads as ``True``.
    """

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise yaml.constructor.ConstructorError(
                None, None, "two keys of this mapping load as one", node.start_mark
            )
        return mapping


def _load(path: Path) -> dict:
    # A SafeLoader subclass: it constructs the same plain types as safe_load.
    text = path.read_text(encoding="utf-8")
    return yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506


def _actions(job: dict) -> set[str]:
    return {
        step["uses"].split("@", 1)[0]
        for step in job.get("steps", [])
        if isinstance(step, dict) and "uses" in step
    }


def _scopes(permissions: object, where: str) -> dict[str, str]:
    # ``{}`` grants nothing; a bare ``read-all``/``write-all`` string is never
    # least privilege, so only mappings are accepted.
    assert isinstance(permissions, dict), f"{where}: permissions must be a mapping"
    for scope, level in permissions.items():
        assert level in ALLOWED_LEVELS, f"{where}: {scope}={level!r}"
    return permissions


def test_workflows_exist() -> None:
    assert WORKFLOWS


def _load_text(tmp_path: Path, text: str) -> dict:
    path = tmp_path / "fixture.yml"
    path.write_bytes(text.encode("utf-8"))
    return _load(path)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("yes", "true"),
        ("true", "yes"),
        ("on", "ON"),
        ("off", "false"),
        ("null", "NULL"),
        ("a", "a"),
    ],
)
def test_load_rejects_job_ids_that_load_as_one_key(
    tmp_path: Path, first: str, second: str
) -> None:
    text = (
        "permissions: {}\n"
        "jobs:\n"
        f"  {first}:\n"
        "    permissions:\n"
        "      contents: write\n"
        "    steps:\n"
        "      - uses: ./wrapper\n"
        f"  {second}:\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        "      - run: 'true'\n"
    )
    with pytest.raises(yaml.YAMLError, match="load as one"):
        _load_text(tmp_path, text)


def test_load_rejects_repeated_keys_in_nested_mappings(tmp_path: Path) -> None:
    text = (
        "permissions: {}\n"
        "jobs:\n"
        "  publish:\n"
        "    permissions:\n"
        "      contents: write\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "        with:\n"
        "          persist-credentials: false\n"
        "          persist-credentials: true\n"
    )
    with pytest.raises(yaml.YAMLError, match="load as one"):
        _load_text(tmp_path, text)


def test_load_reads_a_parallel_group_from_yaml_text(tmp_path: Path) -> None:
    text = (
        "permissions: {}\n"
        "jobs:\n"
        "  publish:\n"
        "    permissions:\n"
        "      contents: write\n"
        "    steps:\n"
        "      - run: 'true'\n"
        "      - parallel:\n"
        "          - run: 'true'\n"
        "          - uses: actions/checkout@v4\n"
    )
    workflow = _load_text(tmp_path, text)
    with pytest.raises(AssertionError, match="checkout must set persist"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_load_reads_real_workflows_like_safe_load(path: Path) -> None:
    workflow = _load(path)
    assert workflow == yaml.safe_load(path.read_text(encoding="utf-8"))
    assert True in workflow or "on" in workflow


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_workflow_and_jobs_declare_least_privilege(path: Path) -> None:
    workflow = _load(path)
    assert "permissions" in workflow, f"{path.name}: no workflow permissions"
    top = _scopes(workflow["permissions"], path.name)
    assert "write" not in top.values(), f"{path.name}: workflow-level write"

    for name, job in workflow["jobs"].items():
        where = f"{path.name}:{name}"
        assert "uses" not in job, f"{where}: reusable workflows need a review"
        assert "permissions" in job, f"{where}: no job permissions"
        for scope, level in _scopes(job["permissions"], where).items():
            if level != "write":
                continue
            action = WRITE_GRANTS.get((path.name, name, scope))
            assert action, f"{where}: unlisted {scope}: write"
            if action == "gh":
                runs = " ".join(str(s.get("run", "")) for s in job.get("steps", []))
                assert "gh " in runs, f"{where}: gh not used"
            else:
                assert action in _actions(job), f"{where}: {action} not used"


# Write-checkout policy (treesitter-chunker#576, treesitter-chunker#670). In
# every job that holds a write scope it reads each step the workflow file
# declares: the entries of ``steps`` and the members of a ``parallel`` group.
# It does not open the actions those steps call. Three rules follow:
#
# * every checkout step sets ``persist-credentials: false``, at any position
#   in the job, inside or outside a group, and however ``actions/checkout``
#   is spelled;
# * no step uses an action from this repository by a local form (``./...``,
#   ``.\...`` or ``$/...``). A local composite action could check out with a
#   persisted token where this policy cannot see it, so a wrapper stays
#   rejected until a reviewed change teaches the policy to read it;
# * a step entry the policy does not understand fails. The step forms are
#   those of the workflow parser (``actions/languageservices`` at
#   ``8e5973b4``, ``workflow-parser/src/model/converter/steps.ts``): a
#   ``run`` or ``uses`` step, the control steps ``wait``, ``wait-all`` and
#   ``cancel`` (they name step ids and run nothing), and a ``parallel`` group
#   whose members are ``run`` or ``uses`` steps. A new form must be taught to
#   this policy before a write job may use it.
#
# Not covered: what a remote action does internally (that includes an action
# of this repository named as ``owner/repo/path@ref``), and jobs without a
# write scope. This is not a recursive trust boundary and not a guarantee
# against token exfiltration.
CHECKOUT_ACTION = "actions/checkout"
# Step forms that cannot carry ``uses`` or ``run``.
CONTROL_STEP_KEYS = ("wait", "wait-all", "cancel")


def _action_repository(uses: str) -> str:
    """Return the case-folded ``owner/repo`` of a ``uses:`` value.

    Case, padding, a backslash separator, an empty path segment or a trailing
    slash must not let a checkout skip the rule. The path after ``owner/repo``
    is ignored, so every action in the checkout repository must set the input:
    this policy does not decide which paths (``.``, ``sub/..``) name the root
    action. The match is deliberately wide (fail closed); it does not claim
    that GitHub resolves each spelling.
    """
    path = uses.split("@", 1)[0].strip().casefold().replace("\\", "/")
    return "/".join([part for part in path.split("/") if part][:2])


def _assert_step_is_safe(step: dict, where: str) -> None:
    # No coercion: a step that is not a mapping, or a ``uses`` that is not a
    # string, raises and so fails the policy. ``uses`` is read whatever other
    # keys the step has (``background``, ``wait``, ``parallel``, ...).
    uses = step.get("uses", "")
    # A value starting with a dot (``./``, ``.\``) or a dollar sign (``$/``)
    # is treated as an action from this repository.
    assert not uses.strip().startswith(
        (".", "$")
    ), f"{where}: local action {uses!r} in a write job"
    if _action_repository(uses) == CHECKOUT_ACTION:
        assert (step.get("with") or {}).get(
            "persist-credentials"
        ) is False, f"{where}: checkout must set persist-credentials: false"


def _assert_write_checkouts_do_not_persist(workflow: dict, where: str) -> None:
    for name, job in workflow["jobs"].items():
        # A job mapping replaces the workflow mapping, including an empty one.
        permissions = job.get("permissions", workflow.get("permissions", {}))
        holds_write = permissions == "write-all" or (
            isinstance(permissions, dict) and "write" in permissions.values()
        )
        if not holds_write:
            continue
        for index, step in enumerate(job.get("steps", [])):
            at = f"{where}:{name}"
            _assert_step_is_safe(step, at)
            if "parallel" in step:
                # Checked even when the step also has ``run`` or ``uses``.
                members = step["parallel"]
                assert (
                    isinstance(members, list) and members
                ), f"{at}: step {index}: parallel must be a non-empty list"
                for member in members:
                    assert isinstance(
                        member, dict
                    ), f"{at}: step {index}: parallel member must be a mapping"
                    assert (
                        "parallel" not in member
                    ), f"{at}: step {index}: nested parallel group"
                    assert (
                        "run" in member or "uses" in member
                    ), f"{at}: step {index}: parallel member needs run or uses"
                    _assert_step_is_safe(member, at)
            else:
                assert any(
                    key in step for key in ("run", "uses", *CONTROL_STEP_KEYS)
                ), f"{at}: step {index}: unknown step form {list(step)}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_write_jobs_do_not_persist_checkout_credentials(path: Path) -> None:
    _assert_write_checkouts_do_not_persist(_load(path), path.name)


@pytest.mark.parametrize("inherited", [False, True])
@pytest.mark.parametrize(
    "permissions", [{"contents": "write"}, {"issues": "write"}, "write-all"]
)
@pytest.mark.parametrize(
    "setting", [{}, {"persist-credentials": True}, {"persist-credentials": "false"}]
)
def test_write_checkout_policy_rejects_persisted_credentials(
    inherited: bool, permissions: object, setting: dict
) -> None:
    workflow = {
        "permissions": permissions if inherited else {},
        "jobs": {
            "publish": {
                "steps": [{"uses": "actions/checkout@pin", "with": setting}],
            }
        },
    }
    if not inherited:
        workflow["jobs"]["publish"]["permissions"] = permissions
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize("job_permissions", [None, {}, {"contents": "read"}])
def test_write_checkout_policy_accepts_safe_checkout(
    job_permissions: dict | None,
) -> None:
    job = {
        "steps": [
            {"uses": "actions/checkout@pin", "with": {"persist-credentials": False}}
        ]
    }
    if job_permissions is not None:
        job["permissions"] = job_permissions
        # Explicit read/empty job permissions override workflow write scopes.
        job["steps"][0].pop("with")
    _assert_write_checkouts_do_not_persist(
        {"permissions": {"contents": "write"}, "jobs": {"publish": job}}, "fixture.yml"
    )


SAFE_CHECKOUT = {"uses": "actions/checkout@pin", "with": {"persist-credentials": False}}
UNSAFE_CHECKOUT = {"uses": "actions/checkout@pin"}


def _write_job(steps: object, permissions: object = None) -> dict:
    # ``None`` means the default; an explicit ``{}`` is kept as given.
    if permissions is None:
        permissions = {"contents": "write"}
    job = {"permissions": permissions, "steps": steps}
    return {"permissions": {}, "jobs": {"publish": job}}


@pytest.mark.parametrize(
    "spelling",
    [
        "Actions/Checkout@pin",
        "ACTIONS/CHECKOUT@pin",
        "actions/Checkout@pin",
        " actions/checkout@pin",
        "actions/checkout/@pin",
        "actions/checkout/sub@pin",
        "actions/checkout/.@pin",
        "actions\\checkout@pin",
        "actions//checkout@pin",
        "/actions/checkout@pin",
    ],
)
def test_write_checkout_policy_normalizes_action_spelling(spelling: str) -> None:
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(
            _write_job([{"uses": spelling}]), "fixture.yml"
        )
    safe = {"uses": spelling, "with": {"persist-credentials": False}}
    _assert_write_checkouts_do_not_persist(_write_job([safe]), "fixture.yml")


@pytest.mark.parametrize(
    "uses",
    [
        "actions/checkout-extra@pin",
        "other/checkout@pin",
        "actions/setup-python@pin",
        "checkout@pin",
    ],
)
def test_write_checkout_policy_ignores_other_actions(uses: str) -> None:
    _assert_write_checkouts_do_not_persist(_write_job([{"uses": uses}]), "fixture.yml")


@pytest.mark.parametrize(
    "steps",
    [
        [SAFE_CHECKOUT, {"run": "true"}, UNSAFE_CHECKOUT],
        [UNSAFE_CHECKOUT, {"run": "true"}, SAFE_CHECKOUT],
        [SAFE_CHECKOUT, UNSAFE_CHECKOUT, SAFE_CHECKOUT],
    ],
    ids=["safe-first-unsafe-later", "unsafe-first-safe-later", "unsafe-between-safe"],
)
def test_write_checkout_policy_checks_every_checkout_step(steps: list) -> None:
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


def test_write_checkout_policy_accepts_several_safe_checkouts() -> None:
    steps = [SAFE_CHECKOUT, {"run": "true"}, SAFE_CHECKOUT]
    _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


@pytest.mark.parametrize("inherited", [False, True])
@pytest.mark.parametrize(
    "uses",
    [
        "./.github/actions/checkout-wrapper",
        "./",
        " ./padded",
        "../outside",
        ".\\windows",
        "$/.github/actions/checkout-wrapper",
    ],
)
def test_write_checkout_policy_rejects_local_actions(
    inherited: bool, uses: str
) -> None:
    workflow = _write_job([SAFE_CHECKOUT, {"uses": uses}], {"id-token": "write"})
    if inherited:
        workflow["permissions"] = workflow["jobs"]["publish"].pop("permissions")
    with pytest.raises(AssertionError, match="local action"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize("permissions", [{}, {"contents": "read"}])
@pytest.mark.parametrize("uses", ["./.github/actions/setup", "$/examples/hello-world"])
def test_write_checkout_policy_ignores_local_actions_without_write(
    permissions: dict, uses: str
) -> None:
    job = {"permissions": permissions, "steps": [{"uses": uses}]}
    _assert_write_checkouts_do_not_persist(
        {"permissions": {"contents": "write"}, "jobs": {"build": job}}, "fixture.yml"
    )


@pytest.mark.parametrize(
    "steps",
    [
        ["actions/checkout@pin"],
        [None],
        [{"uses": None}],
        [{"uses": 7}],
        [{"uses": "actions/checkout@pin", "with": None}],
        [{"uses": "actions/checkout@pin", "with": "persist-credentials"}],
        None,
    ],
    ids=[
        "step-is-a-string",
        "step-is-null",
        "uses-is-null",
        "uses-is-a-number",
        "with-is-null",
        "with-is-a-string",
        "steps-is-null",
    ],
)
def test_write_checkout_policy_fails_closed_on_malformed_steps(steps: object) -> None:
    with pytest.raises((AssertionError, AttributeError, TypeError)):
        _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


def _group(*members: object) -> dict:
    return {"parallel": list(members)}


LOCAL_USES = [
    "./.github/actions/checkout-wrapper",
    ".\\windows",
    "$/.github/actions/checkout-wrapper",
]


@pytest.mark.parametrize(
    "members",
    [
        [SAFE_CHECKOUT, {"run": "true"}, UNSAFE_CHECKOUT],
        [UNSAFE_CHECKOUT, {"run": "true"}, SAFE_CHECKOUT],
        [SAFE_CHECKOUT, UNSAFE_CHECKOUT, SAFE_CHECKOUT],
        [{"uses": "Actions\\Checkout@pin"}],
        [{"uses": "actions/checkout@pin", "with": {"persist-credentials": "false"}}],
    ],
    ids=[
        "unsafe-last-member",
        "unsafe-first-member",
        "unsafe-between-safe",
        "respelled",
        "string-false",
    ],
)
@pytest.mark.parametrize("inherited", [False, True])
def test_write_checkout_policy_checks_every_parallel_member(
    inherited: bool, members: list
) -> None:
    workflow = _write_job([_group(*members)])
    if inherited:
        workflow["permissions"] = workflow["jobs"]["publish"].pop("permissions")
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize(
    "steps",
    [
        [SAFE_CHECKOUT, {"run": "true"}, _group(UNSAFE_CHECKOUT)],
        [_group(UNSAFE_CHECKOUT), {"run": "true"}, SAFE_CHECKOUT],
        [_group(SAFE_CHECKOUT), UNSAFE_CHECKOUT],
        [UNSAFE_CHECKOUT, _group(SAFE_CHECKOUT)],
        [_group(SAFE_CHECKOUT), _group(UNSAFE_CHECKOUT)],
        [_group(UNSAFE_CHECKOUT), _group(SAFE_CHECKOUT)],
    ],
    ids=[
        "safe-direct-then-unsafe-group",
        "unsafe-group-then-safe-direct",
        "safe-group-then-unsafe-direct",
        "unsafe-direct-then-safe-group",
        "safe-group-then-unsafe-group",
        "unsafe-group-then-safe-group",
    ],
)
def test_write_checkout_policy_checks_groups_at_every_position(steps: list) -> None:
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


def test_write_checkout_policy_accepts_safe_parallel_members() -> None:
    steps = [
        SAFE_CHECKOUT,
        _group(SAFE_CHECKOUT, {"run": "true"}, {"uses": "other/action@pin"}),
        _group(
            {"uses": "Actions/Checkout@pin", "with": {"persist-credentials": False}}
        ),
        SAFE_CHECKOUT,
    ]
    _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


@pytest.mark.parametrize("inherited", [False, True])
@pytest.mark.parametrize("uses", LOCAL_USES)
@pytest.mark.parametrize("position", ["first", "last"])
def test_write_checkout_policy_rejects_local_actions_in_parallel_groups(
    position: str, uses: str, inherited: bool
) -> None:
    members = [{"run": "true"}, SAFE_CHECKOUT]
    members.insert(0 if position == "first" else len(members), {"uses": uses})
    workflow = _write_job([SAFE_CHECKOUT, _group(*members)], {"id-token": "write"})
    if inherited:
        workflow["permissions"] = workflow["jobs"]["publish"].pop("permissions")
    with pytest.raises(AssertionError, match="local action"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize("permissions", [{}, {"contents": "read"}])
@pytest.mark.parametrize(
    "step",
    [
        _group({"uses": "./.github/actions/setup"}),
        _group(UNSAFE_CHECKOUT),
        _group(_group(UNSAFE_CHECKOUT)),
        {"parallel": None},
        {"name": "no run and no uses"},
    ],
    ids=["local-action", "unsafe-checkout", "nested", "null-group", "unknown-form"],
)
def test_write_checkout_policy_ignores_groups_and_forms_without_write(
    permissions: dict, step: dict
) -> None:
    job = {"permissions": permissions, "steps": [step]}
    _assert_write_checkouts_do_not_persist(
        {"permissions": {"contents": "write"}, "jobs": {"build": job}}, "fixture.yml"
    )


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"parallel": UNSAFE_CHECKOUT}, "parallel must be a non-empty list"),
        ({"parallel": "actions/checkout@pin"}, "parallel must be a non-empty list"),
        ({"parallel": None}, "parallel must be a non-empty list"),
        ({"parallel": []}, "parallel must be a non-empty list"),
        ({"parallel": 7}, "parallel must be a non-empty list"),
        (_group("actions/checkout@pin"), "parallel member must be a mapping"),
        (_group(None), "parallel member must be a mapping"),
        (_group([UNSAFE_CHECKOUT]), "parallel member must be a mapping"),
        (_group(SAFE_CHECKOUT, "run"), "parallel member must be a mapping"),
        (_group(_group(UNSAFE_CHECKOUT)), "nested parallel group"),
        (_group(_group({"run": "true"})), "nested parallel group"),
        (
            _group({"run": "true", "parallel": [UNSAFE_CHECKOUT]}),
            "nested parallel group",
        ),
        (
            _group({"uses": "other/action@pin", "parallel": [{"run": "true"}]}),
            "nested parallel group",
        ),
        (_group({"wait": "build"}), "parallel member needs run or uses"),
        (_group({"wait-all": True}), "parallel member needs run or uses"),
        (_group({"cancel": "build"}), "parallel member needs run or uses"),
        (_group({"name": "nothing"}), "parallel member needs run or uses"),
        (_group({}), "parallel member needs run or uses"),
        (_group({"run": "true"}, {"Uses": "x/y@pin"}), "parallel member needs run"),
    ],
    ids=[
        "group-is-a-mapping",
        "group-is-a-string",
        "group-is-null",
        "group-is-empty",
        "group-is-a-number",
        "member-is-a-string",
        "member-is-null",
        "member-is-a-list",
        "later-member-is-a-string",
        "nested-unsafe",
        "nested-harmless",
        "nested-beside-run",
        "nested-beside-uses",
        "member-is-wait",
        "member-is-wait-all",
        "member-is-cancel",
        "member-has-no-form",
        "member-is-empty",
        "member-key-case",
    ],
)
def test_write_checkout_policy_fails_closed_on_malformed_groups(
    step: dict, message: str
) -> None:
    with pytest.raises(AssertionError, match=f"fixture.yml:publish: step 1: {message}"):
        _assert_write_checkouts_do_not_persist(
            _write_job([SAFE_CHECKOUT, step]), "fixture.yml"
        )


@pytest.mark.parametrize(
    "member",
    [{"uses": None}, {"uses": 7}, {"uses": ["actions/checkout@pin"]}],
    ids=["uses-is-null", "uses-is-a-number", "uses-is-a-list"],
)
def test_write_checkout_policy_fails_closed_on_malformed_member_uses(
    member: dict,
) -> None:
    with pytest.raises(AttributeError):
        _assert_write_checkouts_do_not_persist(
            _write_job([_group(member)]), "fixture.yml"
        )


@pytest.mark.parametrize(
    "step",
    [
        {},
        {"name": "nothing to run"},
        {"with": {"persist-credentials": False}},
        {"Uses": "actions/checkout@pin"},
        {"background": True},
        {"steps": [UNSAFE_CHECKOUT]},
        {"group": [UNSAFE_CHECKOUT]},
    ],
    ids=[
        "empty",
        "name-only",
        "with-only",
        "key-case",
        "background-only",
        "steps-key",
        "invented-group-key",
    ],
)
def test_write_checkout_policy_rejects_unknown_step_forms(step: dict) -> None:
    with pytest.raises(
        AssertionError, match="fixture.yml:publish: step 2: unknown step form"
    ):
        _assert_write_checkouts_do_not_persist(
            _write_job([SAFE_CHECKOUT, {"run": "true"}, step]), "fixture.yml"
        )


def test_write_checkout_policy_accepts_every_known_step_form() -> None:
    steps = [
        {"run": "true", "id": "build", "background": True},
        {**SAFE_CHECKOUT, "id": "fetch", "background": True},
        {"wait": "build"},
        {"wait": ["build", "fetch"]},
        {"cancel": "fetch"},
        {"wait-all": True},
        {"wait-all": None},
        _group({"run": "true"}, SAFE_CHECKOUT),
    ]
    _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({**UNSAFE_CHECKOUT, "background": True}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "wait": "build"}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "wait-all": True}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "cancel": "build"}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "run": "true"}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "parallel": [{"run": "true"}]}, "checkout must set"),
        ({"run": "true", "parallel": [UNSAFE_CHECKOUT]}, "checkout must set persist"),
        ({"wait": "build", "parallel": [UNSAFE_CHECKOUT]}, "checkout must set"),
        ({"uses": "./local", "background": True}, "local action"),
        ({"uses": "./local", "wait": "build"}, "local action"),
        ({"uses": "$/local", "cancel": "build"}, "local action"),
        ({"run": "true", "parallel": [{"uses": "./local"}]}, "local action"),
    ],
    ids=[
        "checkout-background",
        "checkout-beside-wait",
        "checkout-beside-wait-all",
        "checkout-beside-cancel",
        "checkout-beside-run",
        "checkout-beside-group",
        "group-beside-run",
        "group-beside-wait",
        "local-background",
        "local-beside-wait",
        "local-beside-cancel",
        "local-group-beside-run",
    ],
)
def test_write_checkout_policy_reads_uses_in_every_step_form(
    step: dict, message: str
) -> None:
    with pytest.raises(AssertionError, match=message):
        _assert_write_checkouts_do_not_persist(_write_job([step]), "fixture.yml")


def test_every_write_grant_is_still_needed() -> None:
    granted = {
        (path.name, name, scope)
        for path in WORKFLOWS
        for name, job in _load(path)["jobs"].items()
        for scope, level in (job.get("permissions") or {}).items()
        if level == "write"
    }
    assert granted == set(WRITE_GRANTS)


def test_oidc_publishing_runs_only_behind_an_environment() -> None:
    for path in WORKFLOWS:
        for name, job in _load(path)["jobs"].items():
            if (job.get("permissions") or {}).get("id-token") != "write":
                continue
            where = f"{path.name}:{name}"
            assert job.get("environment"), where
            assert not OIDC_FORBIDDEN_JOB_KEYS & set(job), (where, sorted(job))
            for step in job["steps"]:
                assert set(step) <= OIDC_STEP_KEYS, (where, step)
                if "uses" in step:
                    action = step["uses"].split("@", 1)[0]
                    assert action in OIDC_ACTIONS, (where, step)
                    assert set(step.get("with") or {}) <= OIDC_ACTION_INPUTS[action], (
                        where,
                        step,
                    )
                else:
                    assert step.get("run") in OIDC_RUN_STEPS, (where, step)


@pytest.mark.parametrize("grammar", ["baml", "typescript", "plpgsql"])
def test_grammar_package_is_published_only_from_its_own_tag(grammar) -> None:
    workflow = _load(WORKFLOW_DIR / f"{grammar}-grammar-wheels.yml")
    tag = f"{grammar}-grammar-v"
    # ``on:`` loads as True.
    assert workflow[True]["push"] == {"tags": [f"{tag}*"]}
    jobs = workflow["jobs"]
    publish = jobs["publish"]
    assert publish["if"] == f"startsWith(github.ref, 'refs/tags/{tag}')"
    assert publish["environment"] == f"{grammar}-grammar-pypi"
    # Every other job must pass first.
    assert set(publish["needs"]) == set(jobs) - {"publish"}
    downloads = [step["with"] for step in publish["steps"] if "with" in step]
    assert [d.get("pattern", d.get("name")) for d in downloads] == [
        f"{grammar}-wheel-*",
        f"{grammar}-sdist",
    ]
    (check,) = [
        step
        for step in jobs["source"]["steps"]
        if step.get("name") == "Check release tag matches package version"
    ]
    assert check["if"] == publish["if"]
    assert f"packages/{grammar}-grammar/pyproject.toml" in check["run"]
    assert f'"refs/tags/{tag}$version"' in check["run"]


def test_docs_build_never_holds_a_write_token() -> None:
    """Pull-request docs builds install the checkout; only deploy may write.

    The build job never gets ``contents: write`` back, even as a rollback
    (treesitter-chunker#507): the deploy job is fixed forward instead.
    """
    jobs = _load(ROOT / ".github/workflows/docs.yml")["jobs"]
    assert jobs["docs"]["permissions"] == {"contents": "read"}
    deploy = jobs["deploy"]
    assert deploy["needs"] == "docs"
    assert deploy["if"] == (
        "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    )
    assert not any(
        "run" in step for step in deploy["steps"] if isinstance(step, dict)
    ), "deploy must not run repository code"
    # No local action (``uses: ./...``) either: only the three pinned actions.
    assert not any(
        step.get("uses", "").startswith("./") for step in deploy["steps"]
    ), "deploy must not run repository actions"
    assert _actions(deploy) == DEPLOY_ACTIONS
    checkouts = [
        step
        for step in deploy["steps"]
        if step.get("uses", "").startswith("actions/checkout@")
    ]
    # The write token must not persist into the deploy job's git config.
    assert checkouts
    assert all(
        (step.get("with") or {}).get("persist-credentials") is False
        for step in checkouts
    )


def test_ci_read_permissions_and_nightly_issue_isolation() -> None:
    jobs = _load(ROOT / ".github/workflows/ci.yml")["jobs"]
    for name in (
        "changes",
        "ci-gate",
        "policy",
        "docs",
        "test",
        "platform",
        "controlled-linux",
    ):
        assert jobs[name]["permissions"] == {"contents": "read"}
    assert jobs["nightly-decision"]["permissions"] == {
        "contents": "read",
        "actions": "read",
    }
    assert [name for name, job in jobs.items() if "actions" in job["permissions"]] == [
        "nightly-decision"
    ]
    nightly = jobs["nightly-failure"]
    assert nightly["permissions"] == {"issues": "write"}
    assert nightly["needs"] == "ci-gate"
    assert (
        nightly["if"]
        == "${{ always() && github.event_name == 'schedule' && needs.ci-gate.result == 'failure' }}"
    )
    assert not _actions(nightly)
    assert "nightly-failure" not in jobs["ci-gate"]["needs"]
    assert _load(ROOT / ".github/workflows/language-pack-cache.yml")["jobs"]["warm"][
        "permissions"
    ] == {"contents": "read"}
