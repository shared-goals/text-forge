import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"

common_spec = importlib.util.spec_from_file_location(
    "hindsight_common", SCRIPTS / "hindsight_common.py"
)
hindsight_common = importlib.util.module_from_spec(common_spec)
sys.modules["hindsight_common"] = hindsight_common
common_spec.loader.exec_module(hindsight_common)

spec = importlib.util.spec_from_file_location(
    "hindsight_mental_models", SCRIPTS / "hindsight-mental-models.py"
)
hindsight_mental_models = importlib.util.module_from_spec(spec)
sys.modules["hindsight_mental_models"] = hindsight_mental_models
spec.loader.exec_module(hindsight_mental_models)


SAMPLE_YAML = """\
models:
- id: calling
  name: "Призвание"
  source_query: "Что такое призвание?"
  tags:
  - wtd
  - "concept:Призвание"
  max_tokens: 2000
  related_canons:
  - "concept:Призвание"
  anchors:
  - "p1-020-call#calling"
- id: faith
  name: "Вера"
  source_query: "Что такое вера?"
  tags: [wtd]
"""


def test_load_models_parses_and_keeps_service_fields(tmp_path):
    f = tmp_path / "MentalModels.yaml"
    f.write_text(SAMPLE_YAML, encoding="utf-8")
    models = hindsight_mental_models.load_models(f)
    assert [m["id"] for m in models] == ["calling", "faith"]
    assert models[0]["name"] == "Призвание"
    assert models[0]["related_canons"] == ["concept:Призвание"]


def test_build_payload_omits_service_fields():
    model = {
        "id": "calling",
        "name": "Призвание",
        "source_query": "q",
        "tags": ["wtd"],
        "max_tokens": 2000,
        "related_canons": ["concept:Призвание"],
        "anchors": ["p1-020-call#calling"],
    }
    payload = hindsight_mental_models.build_payload(model)
    assert payload == {
        "id": "calling",
        "name": "Призвание",
        "source_query": "q",
        "tags": ["wtd"],
        "max_tokens": 2000,
    }
    assert "related_canons" not in payload
    assert "anchors" not in payload
    assert "trigger" not in payload  # manual refresh by default


def test_validate_rejects_bad_ids(tmp_path):
    f = tmp_path / "MentalModels.yaml"
    f.write_text(
        'models:\n- id: "Bad_ID"\n  name: x\n  source_query: q\n',
        encoding="utf-8",
    )
    try:
        hindsight_mental_models.load_models(f)
    except ValueError as e:
        assert "Bad_ID" in str(e)
    else:
        raise AssertionError("expected ValueError for invalid id")


def test_validate_rejects_missing_source_query(tmp_path):
    f = tmp_path / "MentalModels.yaml"
    f.write_text('models:\n- id: ok-id\n  name: x\n', encoding="utf-8")
    try:
        hindsight_mental_models.load_models(f)
    except ValueError as e:
        assert "source_query" in str(e)
    else:
        raise AssertionError("expected ValueError for missing source_query")


def test_select_to_create_skips_existing():
    models = [{"id": "a"}, {"id": "b"}]
    todo = hindsight_mental_models.select_to_create(models, existing_ids={"a"})
    assert [m["id"] for m in todo] == ["b"]
