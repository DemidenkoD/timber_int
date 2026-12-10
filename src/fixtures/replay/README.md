# Replay scenario fixtures (T1-19)

Two deterministic descriptors over the checked-in seed dataset. They are
references, not copies: the 30-species catalogue, 30 points and 15 contractors
live only in `src/fixtures/seed/` and are loaded into the `REPLAY` namespace by
`app.seed.loader.load_seed(..., mode="REPLAY")`.

| File | Scenario | Demand toggle | Expected |
|---|---|---|---|
| `s1_active_demand.json` | S1 positive | matching SEA-ISL demands `ACTIVE` | storm ingestion + correlation create cases |
| `s2_paused_demand.json` | S2 negative (AC-06) | matching SEA-ISL demands `PAUSED` | alert stays visible, no case created |

`seeded_cases.json` is the D-67 coverage baseline: five clearly labelled
`SYNTHETIC` open REPLAY cases, one per region, with a natural species line where
an `ACTIVE` REPLAY order exists. `python -m app.seed load` seeds them after both
namespaces; a `POST /replay/reset` purges them with the rest of the REPLAY
scenario and does **not** recreate them, so the S1/S2 case counts above stay
unchanged.

`storm_sea_gust.json` is one synthetic Open-Meteo-shaped response at the Kuching
point. Its wind gusts exceed the seeded REPLAY `SEA-GUST-01` threshold (90 km/h)
for six contiguous hours, so the rule engine merges them into one alert.

Every scenario uses the same scenario clock (`2026-12-06T00:30:00Z`) and only
the `REPLAY` namespace. No fixture triggers an external call; `LIVE` rows are
never written or deleted by a replay reset (BR-04, BR-10, AC-06, AC-17).
