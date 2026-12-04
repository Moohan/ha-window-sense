# Window Sense

Experimental Home Assistant helper for inferring likely window or external-door openings from room environmental measurements. It runs locally, without a contact sensor or cloud service. It cannot identify a particular opening or guarantee detection; do not use it for security or safety-critical control.

## Installation

The repository is under development and has not been validated for production use. For manual testing, copy `custom_components/window_sense` into the corresponding directory under your Home Assistant configuration. Restart Home Assistant and add Window Sense under Settings > Devices & services. The repository uses the standard Marketplace (and legacy HACS) integration layout; no release or catalogue listing is implied.

## Inputs

Required: indoor and outdoor temperature sensors. Optional: indoor and outdoor humidity, reference-room temperature and HVAC state. More inputs are planned.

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

See [algorithm notes](docs/algorithm.md) and [sensor guidance](docs/sensor-requirements.md). The algorithm notes describe the legacy approach and will be revised as the model evolves.

See [evaluation and replay instructions](docs/evaluation.md) for comparing models on labelled histories.
