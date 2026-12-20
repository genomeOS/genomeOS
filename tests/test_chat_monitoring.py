"""The restart seed reads only Vertex AI token counts, read-only; design §7.7 option (b)."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from genomeos.chat.monitoring import TokenCountReader


def reader(handler, project="test-project"):
    instance = TokenCountReader(project)
    instance._token = staticmethod(lambda: "test-only-token")  # type: ignore[method-assign]
    instance._client = lambda: httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[method-assign]
    return instance


def test_the_day_is_summed_from_the_publisher_token_metric():
    seen: list[httpx.Request] = []

    def handle(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "timeSeries": [
                    {"points": [{"value": {"int64Value": "1200"}}, {"value": {"int64Value": "300"}}]},
                    {"points": [{"value": {"doubleValue": 500.0}}]},
                ]
            },
        )

    assert reader(handle)(date(2027, 3, 4)) == 2000
    url = str(seen[0].url)
    assert "/v3/projects/test-project/timeSeries" in url
    assert "publisher%2Fonline_serving%2Ftoken_count" in url
    assert "2027-03-04T00%3A00%3A00Z" in url and "2027-03-05T00%3A00%3A00Z" in url
    assert seen[0].method == "GET"
    assert seen[0].headers["authorization"] == "Bearer test-only-token"


def test_an_error_or_unreadable_answer_raises_so_the_budget_fails_closed():
    with pytest.raises(httpx.HTTPStatusError):
        reader(lambda request: httpx.Response(403, json={"error": "denied"}))(date(2027, 3, 4))
    with pytest.raises(ValueError):
        reader(lambda request: httpx.Response(200, json={"timeSeries": "not a list"}))(date(2027, 3, 4))


def test_the_project_cannot_be_redirected_by_configuration():
    with pytest.raises(ValueError):
        TokenCountReader("https://attacker.invalid")
