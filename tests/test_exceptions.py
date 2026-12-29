import httpx
import pytest

from replicate.exceptions import ReplicateError


@pytest.mark.parametrize("body", ['["oops"]', '"oops"', "123", "null"])
def test_from_response_with_non_object_json(body):
    response = httpx.Response(
        502, content=body, headers={"content-type": "application/json"}
    )

    error = ReplicateError.from_response(response)

    assert error.status == 502
    assert error.detail is None
