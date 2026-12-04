# Experimental predictive inference

For a closed room, model the thermal rate as

`dT/dt = k_out*(T_out-T_in) + k_ref*(T_ref-T_in) + beta*HVAC + b`.

The model learns bounded coefficients through robust, duration-scaled online
regression on low-anomaly, low-open-score intervals. Missing reference or
heating inputs are neutral regressors, not fabricated measurements. This
simplified first-order model is not a full building simulation.

For the open hypothesis, add `k_extra*(T_out-T_in)` for a grid of positive
exchange rates. Compare short-horizon predicted changes with observations,
allowing a measurement/noise floor. Optional humidity uses dry-air humidity
ratio, and optional CO₂ uses outdoor concentration (420 ppm when unmeasured).
For those channels, the closed model includes an adaptive drift term. The
shared exchange-rate grid and tempered likelihoods avoid independently
claiming certainty from correlated environmental changes. Occupancy changes
exclude CO₂ evidence for that interval.

The continuous-time two-state prior accounts for opening and closing
transitions. Observations update model-conditioned log odds. The model
abstains during learning, missing contrast or ambiguous evidence; it does
not equate lack of evidence with closure. The closed model is evaluated from
the previous actual temperature, so closure need not wait for the room to
return to its original temperature.

Limitations: priors, noise floors and readiness criteria are provisional.
Thermal gains, ventilation and sensor lag can be confounded. The reference
temperature and HVAC input are imperfect covariates; moisture/CO₂ generation
may change independently of ventilation. More testing, including long
openings at equilibrium and heating transitions, is required before this
candidate replaces the legacy engine. No calibration or field accuracy is
claimed. Evaluate on held-out labelled room histories.
