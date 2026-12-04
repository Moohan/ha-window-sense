"""Experimental physics-informed sequential inference.

This candidate is evaluated by the replay harness, not enabled in the Home
Assistant runtime. Its model-conditioned score is not empirically calibrated.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from .features import SensorReading, calc_actual_vapor_pressure

MAX_GAP = 900.0
EXCHANGE_RATES = (0.15, 0.40, 1.0, 2.0)  # additional effective exchange, per hour


def humidity_ratio(temp: float, rh: float, pressure: float = 1013.25) -> float:
    """Return grams water vapour per kilogram dry air."""
    if not all(math.isfinite(x) for x in (temp, rh, pressure)):
        raise ValueError("Non-finite humidity observation")
    if not -80 <= temp <= 80 or not 0 <= rh <= 100 or not 300 <= pressure <= 1100:
        raise ValueError("Invalid psychrometric input")
    vapour = calc_actual_vapor_pressure(temp, rh)
    if vapour >= pressure:
        raise ValueError("Vapour pressure exceeds atmospheric pressure")
    return 621.98 * vapour / (pressure - vapour)


def log_mean_exp(values: list[float]) -> float:
    largest = max(values)
    return largest + math.log(sum(math.exp(v - largest) for v in values) / len(values))


@dataclass
class ThermalModel:
    """Robust normalised online regression of the closed-room thermal rate.

    Regressors are outdoor/reference temperature gradients, signed HVAC input
    (when measured or inferred), and background gains. Units of the predicted
    rate are degrees C per hour. Coefficients are physically bounded, not
    direct estimates of building U-values or ventilation rate.
    """

    coefficients: list[float] = field(default_factory=lambda: [0.8, 0.2, 1.0, 0.0])
    trusted_seconds: float = 0.0
    trusted_samples: int = 0
    rate_error: float = 0.75

    @staticmethod
    def regressors(reading: SensorReading) -> list[float]:
        ref = reading.reference_temp
        power = reading.heating_power
        if power is None or not math.isfinite(power):
            power = 1.0 if reading.hvac_state == "heating" else -1.0 if reading.hvac_state == "cooling" else 0.0
        return [
            (reading.outdoor_temp - reading.indoor_temp) / 10,
            (ref - reading.indoor_temp) / 10 if ref is not None and math.isfinite(ref) else 0.0,
            max(-1.0, min(1.0, power)),
            1.0,
        ]

    def predict(self, reading: SensorReading) -> float:
        return sum(a * b for a, b in zip(self.coefficients, self.regressors(reading)))

    def learn(self, reading: SensorReading, observed_rate: float, seconds: float) -> None:
        """Bounded Huber-like update with duration-scaled adaptation."""
        x = self.regressors(reading)
        residual = observed_rate - self.predict(reading)
        limit = max(1.0, 2.5 * self.rate_error)
        residual_clipped = max(-limit, min(limit, residual))
        alpha = min(0.12, 1 - math.exp(-seconds / 7200))
        norm = 1 + sum(v * v for v in x)
        bounds = ((0.0, 5.0), (0.0, 5.0), (0.0, 10.0), (-5.0, 5.0))
        self.coefficients = [
            max(lo, min(hi, beta + alpha * residual_clipped * v / norm))
            for beta, v, (lo, hi) in zip(self.coefficients, x, bounds)
        ]
        self.rate_error = max(0.25, min(3.0, (1-alpha)*self.rate_error + alpha*min(abs(residual), 3.0)))
        self.trusted_seconds += seconds
        self.trusted_samples += 1

    @property
    def ready(self) -> bool:
        return self.trusted_seconds >= 7200 and self.trusted_samples >= 12


@dataclass(frozen=True)
class PredictiveResult:
    is_open: bool | None
    score: float | None
    reason: str
    readiness: str
    contributions: dict[str, float]
    expected_rate: float | None = None


@dataclass(frozen=True)
class Channel:
    name: str
    observed_delta: float
    closed_delta: float
    gradient: float
    sigma: float

    def improvement(self, rate: float, hours: float) -> float:
        """Gaussian log likelihood ratio against the closed prediction."""
        closed = (self.observed_delta - self.closed_delta) / self.sigma
        opened = (self.observed_delta - self.closed_delta - rate * self.gradient * hours) / self.sigma
        return max(-12.0, min(12.0, 0.5 * (closed * closed - opened * opened)))


class PredictiveEngine:
    """Compare normal heat/moisture exchange with additional ventilation.

    The open hypothesis marginalises a small grid of plausible extra exchange
    rates shared across channels. A two-state continuous-time prior makes
    transitions depend on elapsed time; ambiguous observations are abstentions.
    """

    def __init__(self) -> None:
        self.thermal = ThermalModel()
        self.previous: SensorReading | None = None
        self.probability = 0.05
        self.moisture_drift = 0.0
        self.co2_drift = 0.0

    @staticmethod
    def _valid(reading: SensorReading) -> bool:
        return (math.isfinite(reading.timestamp)
                and all(math.isfinite(v) and -80 <= v <= 80 for v in (reading.indoor_temp, reading.outdoor_temp)))

    @staticmethod
    def _moisture(reading: SensorReading, *, outdoor: bool = False) -> float | None:
        rh = reading.outdoor_humidity if outdoor else reading.indoor_humidity
        if rh is None:
            return None
        try:
            return humidity_ratio(reading.outdoor_temp if outdoor else reading.indoor_temp,
                                  rh, reading.pressure_hpa if reading.pressure_hpa is not None else 1013.25)
        except ValueError:
            return None

    def _channels(self, previous: SensorReading, reading: SensorReading, hours: float) -> list[Channel]:
        channels = []
        gradient = previous.outdoor_temp - previous.indoor_temp
        if abs(gradient) >= 2:
            channels.append(Channel("temperature", reading.indoor_temp - previous.indoor_temp,
                                    self.thermal.predict(previous) * hours, gradient,
                                    math.hypot(0.14, self.thermal.rate_error * hours)))
        near, next_near = previous.near_window_temp, reading.near_window_temp
        if (near is not None and next_near is not None
                and all(math.isfinite(v) and -80 <= v <= 80 for v in (near, next_near))
                and abs(previous.outdoor_temp - near) >= 2):
            # A near-window sensor is a separate, correlated, spatial signal.
            # Its local relaxation towards bulk room temperature is provisional.
            near_rate = self.thermal.predict(previous) + 0.3 * (previous.indoor_temp - near)
            channels.append(Channel("near_window_temperature", next_near - near,
                                    near_rate * hours, previous.outdoor_temp-near, 0.25))
        indoor = self._moisture(previous)
        current = self._moisture(reading)
        outside = self._moisture(previous, outdoor=True)
        if indoor is not None and current is not None and outside is not None and abs(outside-indoor) >= 0.8:
            channels.append(Channel("humidity_ratio", current - indoor, self.moisture_drift * hours,
                                    outside - indoor, math.hypot(0.25, 0.5 * hours)))
        co2, next_co2 = previous.co2, reading.co2
        background = previous.outdoor_co2 if previous.outdoor_co2 is not None else 420.0
        if (co2 is not None and next_co2 is not None
                and all(math.isfinite(v) and 250 <= v <= 10000 for v in (co2, next_co2, background))
                and co2 - background >= 150
                and previous.occupancy == reading.occupancy):
            channels.append(Channel("co2", next_co2 - co2, self.co2_drift * hours,
                                    background - co2, math.hypot(50, 80 * hours)))
        return channels

    def process_reading(self, reading: SensorReading) -> PredictiveResult:
        if not self._valid(reading):
            self.previous = None
            return PredictiveResult(None, None, "Invalid required data", "degraded", {})
        previous = self.previous
        if previous is not None and reading.timestamp <= previous.timestamp:
            return PredictiveResult(None, None, "Duplicate or out-of-order observation", "degraded", {})
        self.previous = reading
        if previous is None or reading.timestamp - previous.timestamp > MAX_GAP:
            self.probability = 0.05
            return PredictiveResult(None, None, "Waiting for continuous recent observations", "learning", {})

        seconds = reading.timestamp - previous.timestamp
        hours = seconds / 3600
        expected_rate = self.thermal.predict(previous)
        observed_rate = (reading.indoor_temp - previous.indoor_temp) / hours
        channels = self._channels(previous, reading, hours)
        # Continuous-time transition matrix. These priors are provisional, not learned.
        opening, closing = 1/12, 1/0.75
        total = opening + closing
        equilibrium = opening / total
        prior = equilibrium + (self.probability - equilibrium) * math.exp(-total * hours)
        prior = max(1e-6, min(1-1e-6, prior))
        contributions = {}
        if channels:
            # Temper correlated evidence and closely spaced observations.
            weight = min(1.0, seconds / 180) / math.sqrt(len(channels))
            combined = [weight * sum(c.improvement(rate, hours) for c in channels) for rate in EXCHANGE_RATES]
            log_ratio = log_mean_exp(combined)
            contributions = {c.name: round(log_mean_exp([c.improvement(rate, hours) for rate in EXCHANGE_RATES]), 4) for c in channels}
        else:
            log_ratio = 0.0
        log_odds = math.log(prior / (1-prior)) + log_ratio
        self.probability = 1 / (1 + math.exp(-max(-40, min(40, log_odds))))

        # Learn only from low-ventilation, bounded-residual observations.
        # A large discrepancy in either direction is not trusted training data.
        residual = observed_rate - expected_rate
        if (self.probability < 0.15 and abs(residual) < max(3.0, 3*self.thermal.rate_error)
                and seconds >= 60 and (not channels or log_ratio <= 0.5)):
            self.thermal.learn(previous, observed_rate, seconds)
            alpha = min(0.1, seconds / 7200)
            for channel in channels:
                rate = channel.observed_delta / hours
                if channel.name == "humidity_ratio":
                    self.moisture_drift += alpha * max(-1, min(1, rate-self.moisture_drift))
                elif channel.name == "co2":
                    self.co2_drift += alpha * max(-100, min(100, rate-self.co2_drift))
        if not self.thermal.ready:
            return PredictiveResult(None, self.probability, "Learning trusted room behaviour", "learning", contributions, expected_rate)
        if not channels:
            return PredictiveResult(None, None, "No measurable indoor/outdoor contrast", "degraded", {}, expected_rate)
        decision = True if self.probability >= 0.85 else False if self.probability <= 0.15 else None
        reason = ("Additional exchange better explains measurements" if decision is True
                  else "Normal thermal behaviour better explains measurements" if decision is False
                  else "Competing explanations remain plausible")
        return PredictiveResult(decision, self.probability, reason, "ready", contributions, expected_rate)

    def export_model(self) -> dict:
        """Persist only learned parameters, not live probability or history."""
        return {
            "timestamp": self.previous.timestamp if self.previous else None,
            "coefficients": self.thermal.coefficients,
            "trusted_seconds": self.thermal.trusted_seconds,
            "trusted_samples": self.thermal.trusted_samples,
            "rate_error": self.thermal.rate_error,
            "moisture_drift": self.moisture_drift,
            "co2_drift": self.co2_drift,
        }

    def restore_model(self, data: object, *, now: float) -> bool:
        """Restore a validated model but start with a new state estimate."""
        if not isinstance(data, dict):
            return False
        try:
            stamp = float(data["timestamp"])
            coefficients = [float(v) for v in data["coefficients"]]
            seconds = float(data["trusted_seconds"])
            samples = int(data["trusted_samples"])
            rate_error = float(data["rate_error"])
            moisture = float(data["moisture_drift"])
            co2 = float(data["co2_drift"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return False
        values = [stamp, seconds, rate_error, moisture, co2, *coefficients]
        bounds = ((0,5), (0,5), (0,10), (-5,5))
        if (len(coefficients) != 4 or not all(math.isfinite(v) for v in values)
                or not 0 <= now-stamp <= 30*86400
                or not 0 <= seconds <= 1e10 or not 0 <= samples <= 1e8
                or not 0.25 <= rate_error <= 3
                or abs(moisture) > 100 or abs(co2) > 10000
                or any(not lo <= v <= hi for v, (lo, hi) in zip(coefficients, bounds))):
            return False
        self.thermal = ThermalModel(coefficients, seconds, samples, rate_error)
        self.moisture_drift, self.co2_drift = moisture, co2
        self.previous = None
        self.probability = 0.05
        return True
