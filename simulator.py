#!/usr/bin/env python3
"""Publish simulated AIS tracks to an MQTT topic."""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

try:
    from global_land_mask import globe
except Exception:  # pragma: no cover - optional dependency
    globe = None


DEFAULT_BROKER_HOST = "localhost"
DEFAULT_BROKER_PORT = 1883
DEFAULT_TOPIC = "ais/ships"
DEFAULT_SHIPS = 6
DEFAULT_INTERVAL = 1.0
DEFAULT_CENTER = (37.7749, -122.4194)
DEFAULT_RADIUS_KM = 10.0

METERS_PER_NM = 1852.0


def is_land(lat: float, lon: float) -> bool:
    if globe is None:
        return False
    if hasattr(globe, "is_land"):
        return bool(globe.is_land(lat, lon))
    if hasattr(globe, "is_ocean"):
        return not bool(globe.is_ocean(lat, lon))
    return False


def move_point(lat: float, lon: float, heading_deg: float, speed_knots: float, dt: float) -> tuple[float, float]:
    heading_rad = math.radians(heading_deg)
    distance_m = speed_knots * METERS_PER_NM * dt / 3600.0

    meters_per_deg_lat = 111_320.0
    meters_per_deg_lon = 111_320.0 * math.cos(math.radians(lat))

    delta_lat = (distance_m * math.cos(heading_rad)) / meters_per_deg_lat
    delta_lon = (distance_m * math.sin(heading_rad)) / meters_per_deg_lon

    return lat + delta_lat, lon + delta_lon


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Simulate AIS data over MQTT.")
    parser.add_argument("--broker-host", default=DEFAULT_BROKER_HOST, help="MQTT broker host")
    parser.add_argument("--broker-port", type=int, default=DEFAULT_BROKER_PORT, help="MQTT broker port")
    parser.add_argument("--topic", default=DEFAULT_TOPIC, help="MQTT topic")
    parser.add_argument("--ships", type=int, default=DEFAULT_SHIPS, help="Number of ships")
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, help="Seconds between updates")
    parser.add_argument("--center-lat", type=float, default=DEFAULT_CENTER[0], help="Center latitude")
    parser.add_argument("--center-lon", type=float, default=DEFAULT_CENTER[1], help="Center longitude")
    parser.add_argument("--radius-km", type=float, default=DEFAULT_RADIUS_KM, help="Spawn radius in km")
    parser.add_argument("--seed", type=int, default=None, help="Random seed")
    return parser


@dataclass
class Ship:
    mmsi: str
    name: str
    lat: float
    lon: float
    speed_knots: float
    heading_deg: float
    turn_rate: float

    def step(self, dt: float, center_lat: float, center_lon: float) -> None:
        self.heading_deg = (self.heading_deg + random.uniform(-self.turn_rate, self.turn_rate)) % 360.0
        self.speed_knots = max(2.0, self.speed_knots + random.uniform(-0.3, 0.3))

        prev_lat, prev_lon = self.lat, self.lon
        next_lat, next_lon = move_point(self.lat, self.lon, self.heading_deg, self.speed_knots, dt)

        if is_land(next_lat, next_lon):
            # Bounce off land: rotate heading and attempt a few micro-steps over sea.
            self.heading_deg = (self.heading_deg + random.uniform(120.0, 240.0)) % 360.0
            found = False
            for _ in range(4):
                trial_heading = (self.heading_deg + random.uniform(-35.0, 35.0)) % 360.0
                trial_lat, trial_lon = move_point(prev_lat, prev_lon, trial_heading, self.speed_knots, dt * 0.6)
                if not is_land(trial_lat, trial_lon):
                    self.lat, self.lon = trial_lat, trial_lon
                    self.heading_deg = trial_heading
                    found = True
                    break
            if not found:
                self.lat, self.lon = prev_lat, prev_lon
        else:
            self.lat, self.lon = next_lat, next_lon

        self._steer_toward_center(center_lat, center_lon)

    def _steer_toward_center(self, center_lat: float, center_lon: float) -> None:
        bearing = math.degrees(math.atan2(center_lon - self.lon, center_lat - self.lat)) % 360.0
        distance_deg = math.hypot(center_lat - self.lat, center_lon - self.lon)
        if distance_deg > 0.25:
            self.heading_deg = (self.heading_deg * 0.8 + bearing * 0.2) % 360.0


def random_point(center_lat: float, center_lon: float, radius_km: float) -> tuple[float, float]:
    radius_deg = radius_km / 111.0
    u = random.random()
    v = random.random()
    w = radius_deg * math.sqrt(u)
    t = 2 * math.pi * v
    lat = center_lat + w * math.cos(t)
    lon = center_lon + w * math.sin(t) / math.cos(math.radians(center_lat))
    return lat, lon


def random_sea_point(center_lat: float, center_lon: float, radius_km: float) -> tuple[float, float]:
    candidate = (center_lat, center_lon)
    for _ in range(200):
        candidate = random_point(center_lat, center_lon, radius_km)
        if not is_land(candidate[0], candidate[1]):
            return candidate
    return candidate


def build_ships(count: int, center_lat: float, center_lon: float, radius_km: float) -> list[Ship]:
    ships: list[Ship] = []
    for idx in range(count):
        lat, lon = random_sea_point(center_lat, center_lon, radius_km)
        ship = Ship(
            mmsi=str(200000000 + idx),
            name=f"SIM-{idx + 1:02d}",
            lat=lat,
            lon=lon,
            speed_knots=random.uniform(6.0, 18.0),
            heading_deg=random.uniform(0.0, 360.0),
            turn_rate=random.uniform(2.0, 6.0),
        )
        ships.append(ship)
    return ships


def main() -> None:
    args = build_parser().parse_args()
    if args.seed is not None:
        random.seed(args.seed)

    ships = build_ships(args.ships, args.center_lat, args.center_lon, args.radius_km)

    client = mqtt.Client()
    client.connect(args.broker_host, args.broker_port, keepalive=30)

    last_time = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            dt = max(0.1, now - last_time)
            last_time = now

            timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            for ship in ships:
                ship.step(dt, args.center_lat, args.center_lon)
                payload = {
                    "mmsi": ship.mmsi,
                    "name": ship.name,
                    "lat": round(ship.lat, 6),
                    "lon": round(ship.lon, 6),
                    "speed": round(ship.speed_knots, 2),
                    "heading": round(ship.heading_deg, 1),
                    "timestamp": timestamp,
                }
                client.publish(args.topic, json.dumps(payload), qos=0, retain=False)

            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
