# Evaluating Window Sense

The replay tool runs the shipped Python engine on chronological observations. It
also includes a deliberately simple directional temperature-rate comparator.

```sh
python -m testbed.replay --file tests/fixtures/sample_readings.json --model all --output results.json
```

CSV or JSON records use `timestamp` (Unix seconds or timezone-aware ISO 8601) or
`time_min` (relative minutes), `indoor_temp` and `outdoor_temp` in °C. Optional
columns: `indoor_rh`, `outdoor_rh` (percent), `ref_temp` (°C), `hvac`
(heating/cooling/idle/off), and `actual_open` (true, false, unknown). Leave labels
empty if the state is genuinely unknown. The model never receives evaluation
labels. Use one file per room and avoid publishing identifying data.

Predicted opening episodes are matched one-to-one to labelled episodes.
Unlabelled predictions are unscored; unknown predictions reduce coverage.
Opening latency is only reported for observable closed-to-open transitions.
Also report closure latency, missed closures, false-open minutes, and time
coverage. Gaps over 15 minutes break episodes rather than implying continuity.

The included fixture is synthetic, not evidence of field accuracy. Export raw
sensor histories and independently record actual opening/closing events to
evaluate real conditions. Split data by time and hold out rooms/homes; never
optimise on the same events used for final reporting. Report performance by
sensor complement, thermal contrast, season and reporting interval.


## Experimental physics candidate

`--model predictive` evaluates an adaptive closed-room thermal regression
against a mixture of additional outside-exchange models. It uses a
continuous-time two-state prior and abstains when its model is immature or
the available channels have little environmental contrast. Optional replay
columns include `co2`, `outdoor_co2` (ppm), `occupancy` (boolean),
`pressure_hpa` and signed normalised `heating_power` (-1 cooling to +1 heating).
The candidate is **not** the Home Assistant runtime default. Its score is
model-conditioned and uncalibrated; it is an experimental comparator, not
validated performance. The short example fixture will intentionally remain
in learning state for this candidate.
