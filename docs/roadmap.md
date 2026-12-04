# Remaining validation gates

The predictive model is intentionally experimental. Before changing the default:

- Run real labelled shadow trials in multiple rooms and seasons, including
  intermittent heating, solar gains, mild weather and sensor outages.
- Compare the rate comparator, legacy detector and predictive detector on held-out
  periods and rooms. Review missed events, false events, latency and unknown
  coverage. Candidate targets, not demonstrated performance: 95% event precision,
  90% recall in observable conditions, median opening/closure latency under
  5/10 minutes respectively and at most one false opening per room per week.
- Evaluate and calibrate model scores; improve the physical model only where
  evidence supports it. Confirm the Recorder bootstrap against a real database.
- Audit storage, lifecycle, sensor failure recovery, privacy, multi-room load
  and applicable Home Assistant quality-scale rules.
- Validate installation from the distribution package and prepare a release only
  after the above gates have been addressed.

Contact sensors are optional evaluation references, not required model inputs.
No direct heating control or cloud inference is planned.
