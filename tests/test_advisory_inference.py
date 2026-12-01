import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask

from exceptions import APIConnectionError, ValidationError
from services.advisory_inference import MODELS, suggest_batch, validate_batch


def allocation():
    return SimpleNamespace(
        advisory_resources_json=json.dumps({"model_profile": "e4b"}),
        purpose="advisory",
        requested_gpu_count=0,
        remote_session_id="cpu-1",
    )


def request(lease, fields=None):
    fields = fields or [{"id": "F1", "label": "Date issued", "value": "2017-04-05", "internal": "private"}]
    rows = [{"fields": fields, "targets": ["publication_date"]}]
    return suggest_batch(lease, model_profile="e4b", profile="zenodo", rows=rows)[0]


def test_multibyte_row_budget_can_be_checked_before_obtaining_a_lease():
    fields = [{"id": f"F{i}", "label": "Text", "value": "字" * 700} for i in [1, 2]]
    with pytest.raises(ValueError, match="row budget"):
        validate_batch(model_profile="e4b", profile="zenodo", rows=[{"fields": fields, "targets": ["title"]}])


def test_authenticated_allocation_only_receives_selected_source_values():
    app = Flask(__name__)
    app.hpc_allocation_service = Mock()
    client = app.hpc_allocation_service._reservation_client.return_value
    item = {
        "profile": "zenodo",
        "model_profile": "e4b",
        "model_sha256": MODELS["e4b"],
        "runtime_sha256": "a" * 64,
        "prompt_sha256": "b" * 64,
        "selections": {"publication_date": "F1"},
    }
    client.post.return_value = {"results": [item]}
    with app.app_context():
        assert request(allocation()) == item
    path, body = client.post.call_args.args
    assert path == "/api/apps/webhdp/sessions/cpu-1/advisory/suggest"
    assert body["rows"][0]["fields"] == [{"id": "F1", "label": "Date issued", "value": "2017-04-05"}]
    assert client.post.call_args.kwargs["timeout"] == 300


def test_wrong_profile_duplicate_ids_and_unverified_result_never_become_proposals():
    app = Flask(__name__)
    app.hpc_allocation_service = Mock()
    client = app.hpc_allocation_service._reservation_client.return_value
    lease = allocation()
    with app.app_context():
        f = {"id": "F1", "label": "Date", "value": "2025-01-01"}
        with pytest.raises(ValueError):
            request(lease, [f, f])
        lease.purpose = "workflow"
        with pytest.raises(ValidationError):
            request(lease)
        client.post.assert_not_called()
        lease.purpose = "advisory"
        client.post.return_value = {"results": [{"selections": {"publication_date": "F99"}}]}
        with pytest.raises(APIConnectionError):
            request(lease)

def test_target_policy_holds_cross_subject_choice_and_preserves_original_model_evidence():
    from services.advisory_inference import apply_target_policy

    fields = [{"id": "F1", "label": "Deposit ID"}, {"id": "F2", "label": "Accession"}]
    reply = {"selections": {"preferred_identifier": "F1", "production_place": "F2", "object_type": "REVIEW"},
             "prompt_sha256": "a" * 64, "model_sha256": "b" * 64}
    reviewed = apply_target_policy("crm", reply, fields, {"crm.preferred_identifier": ["Accession"],
                                                          "crm.production_place": []})
    assert reviewed["model_selections"] == reply["selections"]
    assert reviewed["selections"] == dict.fromkeys(reply["selections"], "REVIEW")
    assert set(reviewed["policy_holds"]) == {"preferred_identifier", "production_place"}
    assert reviewed["policy_holds"]["preferred_identifier"]["model_selection"] == "F1"
    assert reviewed["prompt_sha256"] == reply["prompt_sha256"]
    assert apply_target_policy("crm", reply, fields, {"crm.preferred_identifier": ["Deposit ID"]}) == reply


@pytest.mark.parametrize("status,body", [(504, {"detail":"The advisory worker timed out"}),
                                        (403, {"detail":{"code":"advisory_worker_deadline"}}),
                                        (502, {"detail":{"code":"advisory_worker_deadline"}}),
                                        (504, {"detail":{"code":"unconfirmed"}})])
def test_unconfirmed_gateway_errors_do_not_request_smaller_batches(monkeypatch, status, body):
    from exceptions import AdvisoryWorkerDeadline
    from services.hpc_link_client import HpcLinkClient
    response = SimpleNamespace(status_code=status, json=lambda: body)
    monkeypatch.setattr("services.hpc_link_client.requests.request", lambda **kw: response)
    client = HpcLinkClient(base_url="https://gateway.invalid")
    with pytest.raises(APIConnectionError) as error:
        client.post("/api/apps/webhdp/sessions/one/advisory/suggest", {})
    assert not isinstance(error.value, AdvisoryWorkerDeadline)
