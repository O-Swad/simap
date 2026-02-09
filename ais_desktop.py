#!/usr/bin/env python3
"""Desktop AIS tracker using Tkinter + MQTT (no web/JS)."""
from __future__ import annotations

import json
import colorsys
import queue
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import tkinter as tk
from tkinter import ttk, messagebox

import paho.mqtt.client as mqtt

try:
    import tkintermapview
except Exception as exc:  # pragma: no cover - runtime import check
    tkintermapview = None
    _MAPVIEW_IMPORT_ERROR = exc
else:
    _MAPVIEW_IMPORT_ERROR = None

try:
    from global_land_mask import globe
except Exception:  # pragma: no cover - optional dependency
    globe = None


APP_TITLE = "AIS Desktop Tracker"
DEFAULT_BROKER_HOST = "localhost"
DEFAULT_BROKER_PORT = 1883
DEFAULT_TOPIC = "ais/ships"
DEFAULT_CENTER = (37.7749, -122.4194)
DEFAULT_ZOOM = 11
DEFAULT_MAX_POINTS = 250

THEME_BG = "#0b0f14"
THEME_PANEL = "#121826"
THEME_PANEL_ALT = "#0f172a"
THEME_BORDER = "#1f2937"
THEME_TEXT = "#e5e7eb"
THEME_MUTED = "#93a4b7"
THEME_ACCENT = "#22d3ee"
THEME_ACCENT_2 = "#38bdf8"
THEME_ERROR = "#f87171"
THEME_OK = "#4ade80"


def is_land(lat: float, lon: float) -> bool:
    if globe is None:
        return False
    if hasattr(globe, "is_land"):
        return bool(globe.is_land(lat, lon))
    if hasattr(globe, "is_ocean"):
        return not bool(globe.is_ocean(lat, lon))
    return False


@dataclass
class ShipState:
    mmsi: str
    name: str
    marker: object
    path: Optional[object]
    points: list[tuple[float, float]] = field(default_factory=list)
    color: str = THEME_ACCENT
    last_seen: str = ""
    speed: float = 0.0
    heading: float = 0.0


class AISDesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.configure(bg=THEME_BG)
        self.root.geometry("1280x760")

        self.message_queue: queue.Queue[dict] = queue.Queue()
        self.ships: dict[str, ShipState] = {}
        self.client: Optional[mqtt.Client] = None
        self.connected = False
        self.max_points = DEFAULT_MAX_POINTS

        self.ship_icon = self._load_ship_icon()

        self._setup_style()
        self._build_ui()
        self._schedule_queue_poll()

    def _setup_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")

        style.configure("TFrame", background=THEME_BG)
        style.configure("Panel.TFrame", background=THEME_PANEL, bordercolor=THEME_BORDER)
        style.configure("PanelAlt.TFrame", background=THEME_PANEL_ALT)

        style.configure(
            "TLabel",
            background=THEME_PANEL,
            foreground=THEME_TEXT,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Title.TLabel",
            background=THEME_PANEL,
            foreground=THEME_TEXT,
            font=("Segoe UI", 14, "bold"),
        )
        style.configure(
            "Muted.TLabel",
            background=THEME_PANEL,
            foreground=THEME_MUTED,
            font=("Segoe UI", 9),
        )

        style.configure(
            "TEntry",
            fieldbackground=THEME_PANEL_ALT,
            background=THEME_PANEL_ALT,
            foreground=THEME_TEXT,
            insertcolor=THEME_TEXT,
            bordercolor=THEME_BORDER,
        )

        style.configure(
            "TButton",
            background=THEME_ACCENT_2,
            foreground="#081018",
            bordercolor=THEME_ACCENT_2,
            font=("Segoe UI", 10, "bold"),
            padding=(10, 6),
        )
        style.map(
            "TButton",
            background=[("active", THEME_ACCENT)],
            foreground=[("active", "#041019")],
        )

        style.configure(
            "Treeview",
            background=THEME_PANEL_ALT,
            fieldbackground=THEME_PANEL_ALT,
            foreground=THEME_TEXT,
            rowheight=24,
            bordercolor=THEME_BORDER,
            font=("Segoe UI", 9),
        )
        style.map(
            "Treeview",
            background=[("selected", THEME_ACCENT_2)],
            foreground=[("selected", "#081018")],
        )
        style.configure(
            "Treeview.Heading",
            background=THEME_PANEL,
            foreground=THEME_TEXT,
            font=("Segoe UI", 9, "bold"),
        )

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, style="TFrame")
        container.pack(fill="both", expand=True)

        left_panel = ttk.Frame(container, style="Panel.TFrame")
        left_panel.pack(side="left", fill="y", padx=16, pady=16)

        ttk.Label(left_panel, text="AIS Control", style="Title.TLabel").pack(
            anchor="w", padx=14, pady=(14, 10)
        )

        form = ttk.Frame(left_panel, style="Panel.TFrame")
        form.pack(fill="x", padx=14, pady=(0, 10))

        self.broker_var = tk.StringVar(value=DEFAULT_BROKER_HOST)
        self.port_var = tk.StringVar(value=str(DEFAULT_BROKER_PORT))
        self.topic_var = tk.StringVar(value=DEFAULT_TOPIC)

        self._form_row(form, "Broker", self.broker_var)
        self._form_row(form, "Puerto", self.port_var)
        self._form_row(form, "Topic", self.topic_var)

        btn_row = ttk.Frame(left_panel, style="Panel.TFrame")
        btn_row.pack(fill="x", padx=14, pady=(0, 10))

        self.connect_btn = ttk.Button(btn_row, text="Conectar", command=self.connect)
        self.connect_btn.pack(side="left", expand=True, fill="x")

        self.disconnect_btn = ttk.Button(btn_row, text="Desconectar", command=self.disconnect)
        self.disconnect_btn.pack(side="left", expand=True, fill="x", padx=(8, 0))
        self.disconnect_btn.state(["disabled"])

        status_panel = ttk.Frame(left_panel, style="PanelAlt.TFrame")
        status_panel.pack(fill="x", padx=14, pady=(0, 10))

        ttk.Label(status_panel, text="Estado", style="Muted.TLabel").pack(
            anchor="w", padx=12, pady=(10, 0)
        )
        self.status_var = tk.StringVar(value="Desconectado")
        self.status_label = ttk.Label(status_panel, textvariable=self.status_var, style="TLabel")
        self.status_label.pack(anchor="w", padx=12, pady=(2, 8))

        stats = ttk.Frame(status_panel, style="PanelAlt.TFrame")
        stats.pack(fill="x", padx=12, pady=(0, 12))

        self.ship_count_var = tk.StringVar(value="0")
        self.msg_count_var = tk.StringVar(value="0")
        self.last_msg_var = tk.StringVar(value="--")

        self._stat_row(stats, "Barcos", self.ship_count_var)
        self._stat_row(stats, "Mensajes", self.msg_count_var)
        self._stat_row(stats, "Último", self.last_msg_var)

        ttk.Label(left_panel, text="Barcos", style="Muted.TLabel").pack(
            anchor="w", padx=14, pady=(6, 0)
        )

        self.tree = ttk.Treeview(
            left_panel,
            columns=("mmsi", "speed", "heading", "last"),
            show="headings",
            height=12,
        )
        self.tree.heading("mmsi", text="MMSI")
        self.tree.heading("speed", text="Vel (kn)")
        self.tree.heading("heading", text="Rumbo")
        self.tree.heading("last", text="Último")
        self.tree.column("mmsi", width=90, anchor="w")
        self.tree.column("speed", width=70, anchor="center")
        self.tree.column("heading", width=70, anchor="center")
        self.tree.column("last", width=120, anchor="w")
        self.tree.pack(fill="both", padx=14, pady=(4, 14), expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        map_frame = ttk.Frame(container, style="Panel.TFrame")
        map_frame.pack(side="left", fill="both", expand=True, padx=(0, 16), pady=16)

        if tkintermapview is None:
            self._build_map_error(map_frame)
        else:
            self.map_widget = tkintermapview.TkinterMapView(map_frame, corner_radius=8)
            self.map_widget.pack(fill="both", expand=True, padx=12, pady=12)
            self.map_widget.set_position(*DEFAULT_CENTER)
            self.map_widget.set_zoom(DEFAULT_ZOOM)

    def _build_map_error(self, map_frame: ttk.Frame) -> None:
        msg = "No se pudo cargar tkintermapview.\nInstala las dependencias y reinicia."
        label = ttk.Label(map_frame, text=msg, style="TLabel", anchor="center", justify="center")
        label.pack(fill="both", expand=True, padx=24, pady=24)
        detail = ttk.Label(
            map_frame,
            text=f"Error: {_MAPVIEW_IMPORT_ERROR}",
            style="Muted.TLabel",
            anchor="center",
            justify="center",
        )
        detail.pack(fill="x", padx=24, pady=(0, 24))

    def _form_row(self, parent: ttk.Frame, label: str, variable: tk.StringVar) -> None:
        row = ttk.Frame(parent, style="Panel.TFrame")
        row.pack(fill="x", pady=6)
        ttk.Label(row, text=label, style="Muted.TLabel").pack(anchor="w")
        entry = ttk.Entry(row, textvariable=variable)
        entry.pack(fill="x", pady=(2, 0))

    def _stat_row(self, parent: ttk.Frame, label: str, variable: tk.StringVar) -> None:
        row = ttk.Frame(parent, style="PanelAlt.TFrame")
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=label, style="Muted.TLabel").pack(side="left")
        ttk.Label(row, textvariable=variable, style="TLabel").pack(side="right")

    def _load_ship_icon(self) -> Optional[tk.PhotoImage]:
        icon_path = Path(__file__).parent / "assets" / "ship.png"
        if not icon_path.exists():
            return None
        try:
            return tk.PhotoImage(file=str(icon_path))
        except tk.TclError:
            return None

    def _set_status(self, text: str, ok: Optional[bool] = None) -> None:
        self.status_var.set(text)
        if ok is None:
            self.status_label.configure(foreground=THEME_TEXT)
        else:
            self.status_label.configure(foreground=THEME_OK if ok else THEME_ERROR)

    def _schedule_queue_poll(self) -> None:
        self.root.after(120, self._process_queue)

    def _process_queue(self) -> None:
        processed = 0
        while True:
            try:
                data = self.message_queue.get_nowait()
            except queue.Empty:
                break
            processed += 1
            self._handle_ship_update(data)

        if processed:
            self.msg_count_var.set(str(int(self.msg_count_var.get()) + processed))
            self.ship_count_var.set(str(len(self.ships)))
        self._schedule_queue_poll()

    def _handle_ship_update(self, data: dict) -> None:
        if tkintermapview is None:
            return
        if is_land(data["lat"], data["lon"]):
            return
        mmsi = data["mmsi"]
        if mmsi not in self.ships:
            self._create_ship(data)
        ship = self.ships[mmsi]

        ship.points.append((data["lat"], data["lon"]))
        if len(ship.points) > self.max_points:
            ship.points = ship.points[-self.max_points :]

        ship.speed = data.get("speed", ship.speed)
        ship.heading = data.get("heading", ship.heading)
        ship.last_seen = data.get("timestamp", ship.last_seen)

        self._update_marker(ship, data)
        self._update_path(ship)
        self._update_tree(ship)

        if ship.last_seen:
            self.last_msg_var.set(ship.last_seen.replace("T", " ").replace("Z", " UTC"))

    def _create_ship(self, data: dict) -> None:
        color = self._hash_color(data["mmsi"])
        name = data.get("name") or data["mmsi"]
        marker_kwargs = {"text": name, "text_color": THEME_TEXT}
        if self.ship_icon is not None:
            marker_kwargs["icon"] = self.ship_icon
        marker = self.map_widget.set_marker(data["lat"], data["lon"], **marker_kwargs)
        ship = ShipState(
            mmsi=data["mmsi"],
            name=name,
            marker=marker,
            path=None,
            color=color,
            last_seen=data.get("timestamp", ""),
            speed=data.get("speed", 0.0),
            heading=data.get("heading", 0.0),
        )
        ship.points.append((data["lat"], data["lon"]))
        ship.path = None
        self.ships[data["mmsi"]] = ship

        self.tree.insert("", "end", iid=data["mmsi"], values=(data["mmsi"], "--", "--", "--"))

    def _update_marker(self, ship: ShipState, data: dict) -> None:
        lat = data["lat"]
        lon = data["lon"]
        marker = ship.marker
        if hasattr(marker, "set_position"):
            marker.set_position(lat, lon)
        else:
            try:
                marker.delete()
            except Exception:
                pass
            ship.marker = self.map_widget.set_marker(lat, lon, text=ship.name, text_color=THEME_TEXT)

    def _update_path(self, ship: ShipState) -> None:
        if len(ship.points) < 2:
            if ship.path is not None:
                try:
                    ship.path.delete()
                except Exception:
                    pass
                ship.path = None
            return

        if ship.path is None:
            ship.path = self.map_widget.set_path(ship.points, color=ship.color, width=2)
            return
        if hasattr(ship.path, "set_position_list"):
            ship.path.set_position_list(ship.points)
            return
        if hasattr(ship.path, "set_path"):
            ship.path.set_path(ship.points)
            return
        try:
            ship.path.delete()
        except Exception:
            pass
        ship.path = self.map_widget.set_path(ship.points, color=ship.color, width=2)

    def _update_tree(self, ship: ShipState) -> None:
        if not self.tree.exists(ship.mmsi):
            return
        speed = f"{ship.speed:.1f}"
        heading = f"{ship.heading:.0f}°"
        last_seen = ship.last_seen.replace("T", " ").replace("Z", " UTC") if ship.last_seen else "--"
        self.tree.item(ship.mmsi, values=(ship.mmsi, speed, heading, last_seen))

    def _on_tree_select(self, _event: tk.Event) -> None:
        if tkintermapview is None:
            return
        selection = self.tree.selection()
        if not selection:
            return
        mmsi = selection[0]
        ship = self.ships.get(mmsi)
        if not ship:
            return
        lat, lon = ship.points[-1]
        self.map_widget.set_position(lat, lon)

    def _hash_color(self, key: str) -> str:
        h = 0
        for char in key:
            h = (h << 5) - h + ord(char)
            h &= 0xFFFFFFFF
        hue = (abs(h) % 360) / 360.0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.72, 0.55)
        return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"

    def connect(self) -> None:
        if self.connected:
            return
        broker = self.broker_var.get().strip()
        port_str = self.port_var.get().strip()
        topic = self.topic_var.get().strip()

        if not broker or not port_str or not topic:
            messagebox.showerror("Faltan datos", "Completa broker, puerto y topic.")
            return
        try:
            port = int(port_str)
        except ValueError:
            messagebox.showerror("Puerto inválido", "El puerto debe ser numérico.")
            return

        self.client = mqtt.Client()
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

        try:
            self.client.connect(broker, port, keepalive=30)
        except Exception as exc:
            messagebox.showerror("Conexión fallida", f"No se pudo conectar: {exc}")
            return

        self.client.loop_start()
        self.connected = True
        self.connect_btn.state(["disabled"])
        self.disconnect_btn.state(["!disabled"])
        self._set_status("Conectando...", ok=None)

    def disconnect(self) -> None:
        if not self.connected or self.client is None:
            return
        self.client.loop_stop()
        self.client.disconnect()
        self.connected = False
        self.connect_btn.state(["!disabled"])
        self.disconnect_btn.state(["disabled"])
        self._set_status("Desconectado", ok=False)

    def _on_connect(self, _client: mqtt.Client, _userdata: object, _flags: dict, rc: int) -> None:
        if rc == 0:
            self._set_status("Conectado", ok=True)
            topic = self.topic_var.get().strip()
            _client.subscribe(topic)
        else:
            self._set_status(f"Error (rc={rc})", ok=False)

    def _on_disconnect(self, _client: mqtt.Client, _userdata: object, _rc: int) -> None:
        self._set_status("Desconectado", ok=False)

    def _on_message(self, _client: mqtt.Client, _userdata: object, msg: mqtt.MQTTMessage) -> None:
        payload = msg.payload.decode("utf-8", errors="ignore")
        data = self._parse_payload(payload)
        if data is None:
            return
        self.message_queue.put(data)

    def _parse_payload(self, payload: str) -> Optional[dict]:
        try:
            raw = json.loads(payload)
        except json.JSONDecodeError:
            return None

        if "lat" not in raw or "lon" not in raw or "mmsi" not in raw:
            return None

        timestamp = raw.get("timestamp")
        if not timestamp:
            timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        return {
            "mmsi": str(raw.get("mmsi")),
            "name": raw.get("name", ""),
            "lat": float(raw.get("lat")),
            "lon": float(raw.get("lon")),
            "speed": float(raw.get("speed", 0.0)),
            "heading": float(raw.get("heading", 0.0)),
            "timestamp": timestamp,
        }


def main() -> None:
    root = tk.Tk()
    app = AISDesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
