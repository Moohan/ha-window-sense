# Inference architecture

The integration ships two local inference models. Neither is validated for security,
safety-critical use, or unattended heating control.

## Legacy detector (main binary sensor)

1. Build timestamped rolling temperature and moisture features from recent reports.
2. Compare observations with an adaptive expected-temperature baseline.
3. Detect residual changes and directional convergence towards outside conditions.
4. Combine evidence into a heuristic score, with optional humidity, reference-room
   and HVAC context.
5. Apply elapsed-time persistence and hysteresis. Recovery away from outside
   conditions is candidate closure evidence. Freeze or limit baseline learning
   during anomalies and recovery.

Scores are not calibrated probabilities. A persistent deviation may be caused by
HVAC, sunlight, occupancy, sensor placement or ventilation rather than a window.
Inadequate thermal contrast, startup and missing data can result in unknown or
unavailable output.

## Experimental predictive model

See [predictive model](predictive-model.md). This estimates normal room temperature
dynamics and compares competing normal and enhanced-exchange predictions. It
supports optional humidity ratio, CO₂, occupancy, heating demand, near-window
temperature and reference temperature. It remains in shadow mode until validated.

## Evaluation

See [evaluation](evaluation.md). Replay uses the shipped Python engine with labels
reserved for evaluation. Synthetic fixtures are regression tests, not evidence
of field accuracy. Compare models on held-out rooms and time periods, measure
event-level precision/recall, false alarms, closure and opening latency and coverage.
