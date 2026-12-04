"""Export selected Home Assistant Recorder states for local, labelled replay."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

FIELDS = {
    "indoor_temp", "outdoor_temp", "indoor_rh", "outdoor_rh", "ref_temp",
    "near_window_temp", "co2", "outdoor_co2", "hvac", "heating_power",
    "occupancy", "actual_open",
}
REQUIRED = {"indoor_temp", "outdoor_temp"}
TEMPERATURES = {"indoor_temp", "outdoor_temp", "ref_temp", "near_window_temp"}


def timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Use timezone-aware ISO 8601 timestamps")
    return result


def mapping_checked(mapping: dict) -> dict:
    if not isinstance(mapping, dict) or not REQUIRED <= mapping.keys() or mapping.keys() - FIELDS:
        raise ValueError("Mapping must contain indoor_temp and outdoor_temp and only documented fields")
    if any(not isinstance(v, str) or "." not in v or "," in v for v in mapping.values()):
        raise ValueError("Mapping values must be individual entity IDs")
    return mapping


def value(field: str, state: dict):
    raw = state.get("state")
    attrs = state.get("attributes") or {}
    if raw in (None, "unknown", "unavailable"):
        return None
    if field in {"actual_open", "occupancy"}:
        return {"on": True, "off": False}.get(raw)
    if field == "hvac":
        action = attrs.get("hvac_action")
        return action if action in {"heating", "cooling", "idle", "off"} else None
    if state.get("entity_id", "").startswith("weather."):
        raw = attrs.get("temperature" if field in TEMPERATURES else "humidity")
        unit = attrs.get("temperature_unit") if field in TEMPERATURES else "%"
    else:
        unit = attrs.get("unit_of_measurement")
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if field in TEMPERATURES:
        if unit == "°F":
            number = (number - 32) * 5 / 9
        elif unit == "K":
            number -= 273.15
        elif unit != "°C":
            return None
        return number if -80 <= number <= 80 else None
    if field.endswith("_rh"):
        return number if unit == "%" and 0 <= number <= 100 else None
    if field.endswith("co2"):
        return number if unit == "ppm" and 0 < number <= 100000 else None
    if field == "heating_power":
        return number / 100 if unit == "%" and 0 <= number <= 100 else None
    return None


def align(groups: list[list[dict]], mapping: dict, start: datetime, end: datetime) -> list[dict]:
    """Align observations causally at indoor reports, without inventing samples."""
    mapping = mapping_checked(mapping)
    events = {}
    for group in groups:
        for state in group:
            entity = state.get("entity_id")
            if entity not in mapping.values():
                continue
            stamp = timestamp(state["last_updated"])
            events[(stamp, entity)] = state
    by_time = {}
    for (stamp, entity), state in events.items():
        by_time.setdefault(stamp, {})[entity] = state
    latest = {}
    rows = []
    for stamp, changes in sorted(by_time.items()):
        latest.update({entity: (stamp, state) for entity, state in changes.items()})
        if not start <= stamp < end or mapping["indoor_temp"] not in changes:
            continue
        row = {"timestamp": stamp.isoformat()}
        for field, entity in mapping.items():
            if entity not in latest:
                continue
            observed, state = latest[entity]
            max_age = 5400 if field.startswith("outdoor_") else 900
            if field not in {"actual_open", "occupancy", "hvac"} and (stamp - observed).total_seconds() > max_age:
                continue
            measurement = value(field, state)
            if measurement is not None:
                row[field] = measurement
        if REQUIRED <= row.keys():
            if row.get("hvac") == "cooling" and "heating_power" in row:
                row["heating_power"] *= -1
            rows.append(row)
    return rows


class NoRedirect(HTTPRedirectHandler):
    """Do not forward the bearer token to redirected URLs."""

    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url: str, token: str, mapping: dict, start: datetime, end: datetime) -> list[list[dict]]:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("Provide a trusted Home Assistant base URL without credentials")
    opener = build_opener(NoRedirect())
    groups = []
    cursor = start
    while cursor < end:
        stop = min(cursor + timedelta(days=1), end)
        query = urlencode({
            "filter_entity_id": ",".join(sorted(set(mapping.values()))),
            "end_time": stop.isoformat(),
            "skip_initial_state": "1",
            "significant_changes_only": "0",
        })
        # Encode the timestamp as a path component, including any UTC offset.
        from urllib.parse import quote
        path = url.rstrip("/") + "/api/history/period/" + quote(cursor.isoformat(), safe="") + "?" + query
        request = Request(path, headers={"Authorization": "Bearer " + token})
        with opener.open(request, timeout=60) as response:
            raw = response.read(30_000_001)
        if len(raw) > 30_000_000:
            raise ValueError("History response exceeds 30 MB; request a shorter interval")
        chunk = json.loads(raw)
        if not isinstance(chunk, list) or any(not isinstance(group, list) for group in chunk):
            raise ValueError("Unexpected history response")
        groups.extend(chunk)
        cursor = stop
    return groups


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("HA_URL"))
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    token = os.getenv("HA_TOKEN")
    if not args.url or not token:
        parser.error("Set HA_URL (or --url) and HA_TOKEN")
    start, end = timestamp(args.start), timestamp(args.end)
    if not timedelta(0) < end - start <= timedelta(days=31):
        parser.error("Select a positive interval of no more than 31 days")
    mapping = mapping_checked(json.loads(args.mapping.read_text(encoding="utf-8")))
    # The warm-up interval establishes recent outdoor and optional state context.
    groups = fetch(args.url, token, mapping, start - timedelta(days=1), end)
    rows = align(groups, mapping, start, end)
    if not rows:
        parser.error("No usable aligned observations; check Recorder and entity units")
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(rows, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(f"Exported {len(rows)} observations to {args.output}")


if __name__ == "__main__":
    main()
