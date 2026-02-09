# AIS Desktop Tracker (Tkinter + MQTT)

Aplicación de escritorio (100% Python) para visualizar trayectorias de barcos en un mapa, consumiendo datos AIS simulados desde un topic MQTT. No usa JavaScript ni tecnologías web.

Generado con IA. 

## Requisitos

- Python 3.10+
- Broker MQTT (por ejemplo Mosquitto)

## Instalación

```bash
python3 -m pip install -r requirements.txt
```

## Broker MQTT (Mosquitto)

Ejemplo rápido con el archivo incluido:

```bash
mosquitto -c mosquitto.conf
```

Esto habilita:

- MQTT TCP en `localhost:1883`
- MQTT WebSockets en `ws://localhost:9001/mqtt` (no se usa en la app de escritorio, pero queda disponible)

## Lanzar el simulador AIS

```bash
python3 simulator.py \
  --broker-host localhost \
  --broker-port 1883 \
  --topic ais/ships \
  --ships 6 \
  --interval 1.0
```

## Lanzar la app de escritorio

```bash
python3 ais_desktop.py
```

En la UI:

- Indica `broker`, `puerto` y `topic`.
- Pulsa **Conectar**.
- Selecciona un barco en la lista para centrar el mapa en él.

## Icono del barco

Coloca el icono estándar de navegación marítima en defensa en:

```
assets/ship.png
```

Si el archivo no existe, la app usa el marcador por defecto del mapa.

## Formato del mensaje AIS simulado

```json
{
  "mmsi": "200000001",
  "name": "SIM-01",
  "lat": 37.78,
  "lon": -122.41,
  "speed": 12.4,
  "heading": 78.2,
  "timestamp": "2026-02-09T18:25:43Z"
}
```

## Notas

- `tkintermapview` descarga tiles de OpenStreetMap para mostrar el mapa.
- El simulador usa `global-land-mask` para evitar posiciones en tierra.
- Si quieres cambiar el estilo o la paleta del tema, edita `ais_desktop.py`.
