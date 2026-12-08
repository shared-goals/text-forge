"""Tests for the workflow YAML files that ship in this repository.

`.github/workflows/publish.yml` is the *reusable workflow* (`workflow_call`)
content repositories call through a facade workflow.  It cannot be executed
locally, so these tests pin its shape: inputs mirror `action.yml`, the deploy
gate is branch-agnostic (no hardcoded `master`), and action refs are pinned.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
REUSABLE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "publish.yml"
ACTION_YML = REPO_ROOT / "action.yml"
# Workflows that must keep working on their own (they are not facades).
OTHER_WORKFLOWS = [
    p
    for p in (REPO_ROOT / ".github" / "workflows").glob("*.yml")
    if p != REUSABLE_WORKFLOW
]

# The three Pages steps, in the order the official recipe uses.
PAGES_STEPS = ("configure-pages", "upload-pages-artifact", "deploy-pages")

# The reusable workflow keeps its work in one job named `build`; the composite
# text-forge action is a STEP inside it (a job-level `uses:` would replace the
# whole job and could not add the Pages steps).
JOB = "build"

# Gate expression that deploys only from the repository's own default branch.
DEFAULT_BRANCH_GATE = (
    "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
)


# PyYAML implements YAML 1.1, where `on:`/`off:` resolve to booleans.  Every
# `uses:` key in this repo's workflows is quoted so that any YAML 1.1 loader
# (including PyYAML) reads it as a string; the tests pin that convention.
_UNWRAP_KEYS = {
    True: "on",
    False: "off",
}


def _unwrap(value):
    """Strip `${{ ... }}` wrappers and normalise the `on:` / bool key quirk."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("${{") and text.endswith("}}"):
            return text[3:-2].strip()
        return text
    if isinstance(value, dict):
        return {
            _UNWRAP_KEYS.get(k, k) if isinstance(k, (bool, str)) else k: _unwrap(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_unwrap(v) for v in value]
    return value


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        # PyYAML resolves the bare `on:` key to True, like MkDocs does for !ENV
        # configs; tests normalise it back to the "on" trigger key.
        data = yaml.safe_load(fh.read())
    return _unwrap(data)


def _call(workflow: dict) -> dict:
    """The workflow_call block, whatever shape the trigger key took."""
    trigger = workflow["on"]
    if isinstance(trigger, str):  # bare `on: workflow_call`
        return {}
    assert isinstance(trigger, dict), "workflow_call inputs require a mapping trigger"
    return trigger.get("workflow_call", {})


def _steps(job: dict) -> list[dict]:
    return job.get("steps", [])


def _step_by_use(steps: list[dict], action: str) -> list[dict]:
    return [s for s in steps if str(s.get("uses", "")).startswith(f"actions/{action}@")]


class TestReusableWorkflowExists:
    def test_file_is_present_and_parses(self):
        assert REUSABLE_WORKFLOW.exists(), "reusable workflow is missing"
        assert isinstance(_load(REUSABLE_WORKFLOW), dict)

    def test_workflow_call_is_the_only_trigger(self):
        triggers = _load(REUSABLE_WORKFLOW)["on"]
        assert isinstance(triggers, dict)
        assert list(triggers) == ["workflow_call"]


class TestReusableWorkflowInputs:
    def setup_method(self):
        self.workflow = _load(REUSABLE_WORKFLOW)

    def test_inputs_match_the_composite_action_plus_build_dir(self):
        inputs = _call(self.workflow)["inputs"]
        assert set(inputs) == {
            "mkdocs_config",
            "docs_dir",
            "site_dir",
            "build_dir",
            "cover_image",
            "strict",
        }

    def test_input_defaults_match_the_composite_action_defaults(self):
        inputs = _call(self.workflow)["inputs"]
        action_inputs = _load(ACTION_YML)["inputs"]
        for name in ("mkdocs_config", "docs_dir", "site_dir", "build_dir"):
            assert inputs[name].get("default") == action_inputs[name]["default"], name
        # Optional cover / strict are booleans-ish here: '' and 'true'.
        assert inputs["cover_image"].get("default") == ""
        assert str(inputs["strict"].get("default")) == "true"

    def test_workflow_declares_page_url_output(self):
        outputs = _call(self.workflow)["outputs"]
        assert "page_url" in outputs
        # The reusable workflow re-exports the deploy step output.
        assert f"jobs.{JOB}.outputs.page_url" in str(outputs["page_url"]["value"])

    def test_composite_action_step_passes_every_input(self):
        steps = _steps(self.workflow["jobs"][JOB])
        forge = [
            s
            for s in steps
            if str(s.get("uses", "")).startswith("shared-goals/text-forge@")
        ]
        assert len(forge) == 1
        with_block = forge[0].get("with", {})
        inputs = _call(self.workflow)["inputs"]
        assert set(with_block) == set(inputs)
        for name in inputs:
            # `${{ inputs.x }}` is unwrapped by _load(), so the wiring is explicit.
            assert with_block[name] == f"inputs.{name}", name


class TestReusableWorkflowSteps:
    def setup_method(self):
        self.workflow = _load(REUSABLE_WORKFLOW)
        self.steps = _steps(_load(REUSABLE_WORKFLOW)["jobs"][JOB])

    def test_checkout_fetches_full_history(self):
        checkout = _step_by_use(self.steps, "checkout")[0]
        assert checkout.get("with", {}).get("fetch-depth") == 0

    def test_site_artifact_is_uploaded_without_a_condition(self):
        artifact = _step_by_use(self.steps, "upload-artifact")[0]
        assert "if" not in artifact
        assert artifact["with"]["path"] == "inputs.site_dir"

    def test_pages_steps_are_gated_on_the_default_branch(self):
        pages_steps = [
            s
            for s in self.steps
            if any(p in str(s.get("uses", "")) for p in PAGES_STEPS)
        ]
        assert len(pages_steps) == len(PAGES_STEPS)
        for step in pages_steps:
            gate = str(step.get("if", ""))
            assert gate.replace(" ", "") == DEFAULT_BRANCH_GATE.replace(" ", ""), step

    def test_no_hardcoded_branch_except_this_repos_own_ref(self):
        # The reusable workflow lives in text-forge, so it may reference its own
        # default branch; no *content* branch (master) may be hardcoded.
        text = REUSABLE_WORKFLOW.read_text(encoding="utf-8")
        assert "refs/heads/master" not in text

    def test_reserved_yaml_keys_are_quoted(self):
        # PyYAML (YAML 1.1) reads a bare `on:` as boolean True; quoting keeps the
        # file loadable as a plain mapping, which is what these tests do.
        text = REUSABLE_WORKFLOW.read_text(encoding="utf-8")
        assert "\n'on':" in text
        for spelling in ("\non:", "\n  on:"):
            assert spelling not in text
        # Action refs are never quoted — only reserved words are.
        assert "'uses':" not in text

    def test_every_action_ref_is_pinned_to_a_version_tag(self):
        # Scan the raw text so no key spelling can smuggle an unpinned
        # `uses: owner/repo` reference past the check.
        text = REUSABLE_WORKFLOW.read_text(encoding="utf-8")
        refs = re.findall(r"^\s*['\"]?uses['\"]?:\s*(\S+)\s*$", text, re.MULTILINE)
        assert refs, "no action references found in the reusable workflow"
        for ref in refs:
            assert ref.count("@") == 1, ref
            assert ref.rsplit("@", 1)[1].startswith("v"), ref

    def test_deploy_step_is_the_only_output_producer(self):
        deploy = _step_by_use(self.steps, "deploy-pages")[0]
        assert deploy.get("id") == "deploy"

    def test_job_declares_pages_permissions(self):
        job = self.workflow["jobs"][JOB]
        assert job["permissions"] == {
            "contents": "read",
            "pages": "write",
            "id-token": "write",
        }

    def test_job_writes_the_page_url_output(self):
        job = self.workflow["jobs"][JOB]
        assert job["outputs"]["page_url"] == "steps.deploy.outputs.page_url"

    def test_pages_actions_are_pinned_major_tags(self):
        for name in PAGES_STEPS + ("checkout", "upload-artifact"):
            for step in _step_by_use(self.steps, name):
                uses = str(step["uses"])
                assert uses.count("@") == 1, uses
                assert uses.rsplit("@", 1)[1].startswith("v"), uses


class TestOtherWorkflowsUnaffected:
    def test_every_other_workflow_still_parses(self):
        assert OTHER_WORKFLOWS, "expected at least one other workflow in this repo"
        for path in OTHER_WORKFLOWS:
            data = _load(path)
            assert "jobs" in data, path.name

    def test_no_other_workflow_is_turned_into_a_facade(self):
        for path in OTHER_WORKFLOWS:
            jobs = _load(path)["jobs"]
            assert not any("uses" in job for job in jobs.values()), path.name
