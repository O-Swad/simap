#!/usr/bin/env python3
"""Generate a Folium map that subscribes to AIS tracks over MQTT (WebSockets)."""
from __future__ import annotations

import argparse
from pathlib import Path

import folium


DEFAULT_BROKER_WS = "ws://localhost:9001/mqtt"
DEFAULT_TOPIC = "ais/ships"
DEFAULT_CENTER = (37.7749, -122.4194)
DEFAULT_ZOOM = 11
DEFAULT_OUTPUT = "index.html"
DEFAULT_ICON = "assets/ship.svg"
DEFAULT_MAX_POINTS = 250


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate Folium map for AIS MQTT tracks.")
    parser.add_argument("--broker-ws", default=DEFAULT_BROKER_WS, help="MQTT WebSocket URL")
    parser.add_argument("--topic", default=DEFAULT_TOPIC, help="MQTT topic for AIS data")
    parser.add_argument("--center-lat", type=float, default=DEFAULT_CENTER[0], help="Map center latitude")
    parser.add_argument("--center-lon", type=float, default=DEFAULT_CENTER[1], help="Map center longitude")
    parser.add_argument("--zoom", type=int, default=DEFAULT_ZOOM, help="Initial zoom")
    parser.add_argument("--tiles", default="OpenStreetMap", help="Tile provider name")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="Output HTML path")
    parser.add_argument("--icon", default=DEFAULT_ICON, help="Ship icon URL/path")
    parser.add_argument("--max-points", type=int, default=DEFAULT_MAX_POINTS, help="Trail points per ship")
    return parser


def main() -> None:
    args = build_parser().parse_args()

    m = folium.Map(
        location=[args.center_lat, args.center_lon],
        zoom_start=args.zoom,
        tiles=args.tiles,
        control_scale=True,
        width="100%",
        height="100%",
    )

    map_name = m.get_name()

    style = f"""
    <style>
      html, body {{ height: 100%; margin: 0; }}
      #{map_name} {{ height: 100vh; width: 100vw; }}
      #status-panel {{
        position: absolute;
        top: 16px;
        right: 16px;
        z-index: 9999;
        background: rgba(8, 12, 18, 0.9);
        color: #f5f7ff;
        padding: 12px 14px;
        border-radius: 10px;
        font-family: "Trebuchet MS", "Verdana", sans-serif;
        font-size: 12px;
        min-width: 220px;
        box-shadow: 0 10px 25px rgba(0, 0, 0, 0.35);
      }}
      #status-panel .title {{
        font-size: 14px;
        font-weight: 700;
        letter-spacing: 0.4px;
        margin-bottom: 6px;
      }}
      #status-panel .row {{
        display: flex;
        justify-content: space-between;
        gap: 12px;
        margin: 4px 0;
      }}
      #status-panel .value {{
        color: #8ad8ff;
        font-weight: 600;
      }}
      #status-panel .dot {{
        display: inline-block;
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: #f55656;
        margin-right: 6px;
      }}
    </style>
    """

    overlay = """
    <div id="status-panel">
      <div class="title">AIS Live Tracker</div>
      <div class="row"><span>Broker</span><span id="broker" class="value">--</span></div>
      <div class="row"><span>Topic</span><span id="topic" class="value">--</span></div>
      <div class="row"><span>Estado</span><span class="value"><span id="status-dot" class="dot"></span><span id="status">Desconectado</span></span></div>
      <div class="row"><span>Barcos</span><span id="ship-count" class="value">0</span></div>
      <div class="row"><span>Última trama</span><span id="last-msg" class="value">--</span></div>
    </div>
    """

    m.get_root().header.add_child(folium.Element(style))
    m.get_root().html.add_child(folium.Element(overlay))
    m.get_root().header.add_child(
        folium.Element('<script src="https://unpkg.com/mqtt/dist/mqtt.min.js"></script>')
    )

    js = f"""
    <script>
    (function() {{
      const map = {map_name};
      const BROKER_URL = "{args.broker_ws}";
      const TOPIC = "{args.topic}";
      const SHIP_ICON_URL = "{args.icon}";
      const MAX_POINTS = {args.max_points};

      const ships = new Map();
      const trailLayer = L.layerGroup().addTo(map);

      const statusEl = document.getElementById("status");
      const statusDot = document.getElementById("status-dot");
      const brokerEl = document.getElementById("broker");
      const topicEl = document.getElementById("topic");
      const shipCountEl = document.getElementById("ship-count");
      const lastMsgEl = document.getElementById("last-msg");

      brokerEl.textContent = BROKER_URL;
      topicEl.textContent = TOPIC;

      function setStatus(label, color) {{
        statusEl.textContent = label;
        statusDot.style.background = color;
      }}

      function hashColor(key) {{
        let hash = 0;
        for (let i = 0; i < key.length; i += 1) {{
          hash = (hash << 5) - hash + key.charCodeAt(i);
          hash |= 0;
        }}
        const hue = Math.abs(hash) % 360;
        return `hsl(${{hue}}, 78%, 56%)`;
      }}

      function createShipEntry(data) {{
        const color = hashColor(data.mmsi);
        const icon = L.icon({{
          iconUrl: SHIP_ICON_URL,
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        }});
        const marker = L.marker([data.lat, data.lon], {{ icon }}).addTo(map);
        const trail = L.polyline([[data.lat, data.lon]], {{ color, weight: 2, opacity: 0.85 }}).addTo(trailLayer);
        marker.bindTooltip("", {{ permanent: false, direction: "top", offset: [0, -12] }});
        ships.set(data.mmsi, {{ marker, trail, color, lastSeen: data.timestamp || "" }});
      }}

      function updateShip(data) {{
        if (!ships.has(data.mmsi)) {{
          createShipEntry(data);
        }}
        const entry = ships.get(data.mmsi);
        entry.marker.setLatLng([data.lat, data.lon]);
        const latlngs = entry.trail.getLatLngs();
        latlngs.push(L.latLng(data.lat, data.lon));
        if (latlngs.length > MAX_POINTS) {{
          latlngs.splice(0, latlngs.length - MAX_POINTS);
        }}
        entry.trail.setLatLngs(latlngs);
        entry.lastSeen = data.timestamp || entry.lastSeen;
        const label = `${{data.name || data.mmsi}}\\n${{data.speed.toFixed(1)}} kn · ${{data.heading.toFixed(0)}}°`;
        entry.marker.setTooltipContent(label);
      }}

      function parseMessage(payload) {{
        try {{
          const data = JSON.parse(payload);
          if (!data || data.lat == null || data.lon == null || !data.mmsi) return null;
          return {{
            mmsi: String(data.mmsi),
            name: data.name || "",
            lat: Number(data.lat),
            lon: Number(data.lon),
            speed: Number(data.speed || 0),
            heading: Number(data.heading || 0),
            timestamp: data.timestamp || "",
          }};
        }} catch (err) {{
          return null;
        }}
      }}

      function updateStats(data) {{
        shipCountEl.textContent = String(ships.size);
        lastMsgEl.textContent = data.timestamp ? data.timestamp.replace("T", " ").replace("Z", " UTC") : new Date().toISOString();
      }}

      const client = mqtt.connect(BROKER_URL, {{
        clean: true,
        reconnectPeriod: 2500,
        connectTimeout: 4000,
      }});

      client.on("connect", () => {{
        setStatus("Conectado", "#5ad66d");
        client.subscribe(TOPIC);
      }});

      client.on("reconnect", () => setStatus("Reconectando", "#f4c842"));
      client.on("offline", () => setStatus("Sin conexión", "#f55656"));
      client.on("error", () => setStatus("Error", "#f55656"));

      client.on("message", (_topic, message) => {{
        const data = parseMessage(message.toString());
        if (!data) return;
        updateShip(data);
        updateStats(data);
      }});

      setStatus("Conectando", "#f4c842");
    }})();
    </script>
    """

    m.get_root().script.add_child(folium.Element(js))

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    m.save(str(output_path))


if __name__ == "__main__":
    main()
