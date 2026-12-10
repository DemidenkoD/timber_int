"""Read API for forecast-derived internal rule alerts (P1-06, T1-09b).

Internal alerts live in ``weather_alerts`` with ``alert_kind = 'INTERNAL'`` and
rule provenance (T1-09). They are a different fact type from an official
meteorological warning and are never rendered as one (BR-01), so they get a
separate endpoint and a separate response shape:

* :mod:`app.alerts.schemas` — ``RegionAlertsResponse`` / ``InternalAlertOut``
  (additive contract delta ALERTS-01);
* :mod:`app.alerts.service` — mode-scoped, region-scoped read query joining the
  monitoring point; no writes, no provider calls, no inference;
* :mod:`app.alerts.routes` — ``GET /api/v1/regions/{region_id}/alerts``,
  auto-included by :mod:`app.api.router`.

The official-warning read path is :mod:`app.integrations.warnings.routes`; the
two endpoints never join each other's rows.

v0.2 (D-61/D-66) adds :mod:`app.alerts.workspace_routes` for the region
workspace and the single alert-detail route. The derivation itself lives in
:mod:`app.alerts.classification` (threshold row / event-type map, never stored)
and :mod:`app.alerts.workspace` (candidates, matching orders, weather evidence).
"""

from __future__ import annotations

__all__: list[str] = []
