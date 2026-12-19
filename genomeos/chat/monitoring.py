"""Read-only Cloud Monitoring reader for the day's Gemini tokens; design §7.7 option (b).

The daily budget seeds from this so a scale-to-zero restart does not start the day again at zero
spend. It reads one metric for one project and writes nothing: the runtime service account needs
``roles/monitoring.viewer`` and nothing more. A failed read raises, and the budget then fails closed
for that interval (genomeos/chat/limits.py).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

#: Vertex AI's published token counter, summed over its model and type labels.
METRIC = "aiplatform.googleapis.com/publisher/online_serving/token_count"
TIMEOUT_S = 10


class TokenCountReader:
    """``reader(day)`` is the project's Gemini token count for that UTC day."""

    def __init__(self, project: str) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,61}[a-z0-9]", project):
            raise ValueError("A Google Cloud project ID is required")
        self.url = f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries"

    @staticmethod
    def _token() -> str:
        import google.auth
        from google.auth.transport.requests import Request

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/monitoring.read"]
        )
        transport = Request()
        credentials.refresh(
            lambda *args, **kwargs: transport(*args, **{**kwargs, "timeout": TIMEOUT_S})
        )
        if not credentials.token:
            raise RuntimeError("ADC did not supply an access token")
        return credentials.token

    @staticmethod
    def _client():
        import httpx

        return httpx.Client(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False)

    def __call__(self, day: date) -> int:
        start = datetime.combine(day, datetime.min.time(), tzinfo=UTC)
        parameters = {
            "filter": f'metric.type="{METRIC}"',
            "interval.startTime": _stamp(start),
            "interval.endTime": _stamp(start + timedelta(days=1)),
            "aggregation.alignmentPeriod": "86400s",
            "aggregation.perSeriesAligner": "ALIGN_SUM",
            "aggregation.crossSeriesReducer": "REDUCE_SUM",
            "view": "FULL",
        }
        token = self._token()
        with self._client() as client:
            response = client.get(
                self.url, params=parameters, headers={"Authorization": f"Bearer {token}"}
            )
            response.raise_for_status()
            payload = response.json()
        return _total(payload)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _total(payload: Any) -> int:
    series = payload.get("timeSeries", []) if isinstance(payload, dict) else None
    if not isinstance(series, list):
        raise ValueError("The token metric answer is not a time series")
    total = 0.0
    for item in series:
        for point in item.get("points", []):
            value = point.get("value", {})
            total += float(value.get("int64Value", value.get("doubleValue", 0)) or 0)
    return int(total)
