# Sensor requirements

Required: an indoor temperature sensor and an outdoor temperature sensor or
weather entity. Temperature units must be °C, °F or K.

Optional: humidity indoors/outdoors, adjacent reference-room temperature, HVAC
action, near-window temperature, CO₂, occupancy and heating demand (%). Some
inputs are specific to the experimental predictive model. A contact sensor can
provide evaluation labels but is never required for inference.

Prefer 0.1°C resolution and reports at intervals of 1–5 minutes. The current
runtime treats indoor temperature as stale after 15 minutes and outdoor
temperature after 90 minutes. Slow reporting and sensor quantisation may obscure
short opening events.

Place the primary sensor away from radiators, direct sunlight and draughts.
A separate sensor near an opening can provide local contrast; an adjacent-room
reference helps identify shared disturbances. Neither guarantees detection.
When indoor and outdoor conditions are similar there may be insufficient
environmental evidence to infer a window state.
