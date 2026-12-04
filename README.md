# Window Sense

Experimental Home Assistant helper for inferring likely window or external-door openings from room environmental measurements. It runs locally, without a contact sensor or cloud service. It cannot identify a particular opening or guarantee detection; do not use it for security or safety-critical control.

## Installation

The repository is under development and has not been validated for production use. For manual testing, copy `custom_components/window_sense` into the corresponding directory under your Home Assistant configuration. Restart Home Assistant and add Window Sense under Settings > Devices & services. The repository uses the standard Marketplace (and legacy HACS) integration layout; no release or catalogue listing is implied.

## Compatibility

The current development target is Home Assistant 2026.12. Older versions have not been validated.

## Inputs

Required: indoor and outdoor temperature sensors. Optional: indoor and outdoor humidity, reference-room temperature and HVAC state. Experimental options include CO₂, occupancy, near-window temperature and heating demand.

The inferred binary sensor and confidence sensor are experimental. The confidence is a heuristic score, not a calibrated probability. Sensor placement, update intervals, weather, heating and other ventilation sources affect detection. Similar indoor/outdoor conditions may make inference impossible.

## Development

Install Python 3.11 or later, then run:

```sh
python -m pip install -e '.[test]'
python -m pytest
python -m ruff check custom_components tests testbed
python testbed/replay.py
```

The single pure-Python inference engine lives in `custom_components/window_sense/engine/` and ships with the integration. Tests and replay use the same source. Existing tests are synthetic; real labelled observations are required before accuracy or latency claims can be made.

See [algorithm notes](docs/algorithm.md) and [sensor guidance](docs/sensor-requirements.md). The algorithm notes describe the legacy and experimental approaches.

See [evaluation, history export and replay instructions](docs/evaluation.md) for comparing models on labelled histories.


### Experimental comparison

Enable the experimental predictive model in setup or Reconfigure. Its disabled-by-default diagnostic entity **Experimental estimate** can be enabled to record open/closed/unknown predictions and the model score. Optional CO₂, occupancy, near-window temperature and heating demand (%) are used by this model. An optional contact sensor supplies a reference label for evaluation only; it is never fed into either inference model. The main binary sensor remains the legacy detector. Do not connect either model to heating control until you have evaluated it in shadow mode.

Outdoor temperature can be a weather entity; its humidity is used if no separate outdoor humidity entity is selected. Reconfiguration preserves entity identities but changed model inputs cause stored learning to be discarded. Model readiness and inadequate thermal contrast are surfaced as unknown rather than a definitive closed state.

Optional **Learn from recent Recorder history** bootstraps the experimental model from up to seven days of bounded recorded state changes. Recorder may omit unchanged reports or configured exclusions; incomplete history is skipped conservatively and live learning continues. This feature is off by default, never exports data, and does not use contact labels as training data. A **Reset learning** button discards learned parameters if sensors move or room conditions change.
