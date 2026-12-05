"""
Smart Flood Monitoring System — Streamlit Live & Digital Logic Dashboard
Course: Digital Electronics and IoT Systems (DEC0151), NIET Greater Noida
Group: Group B12 | Faculty Mentor: Mr. Vishal Sharma

Implements PRD Section 5 & Section 3.5 plus the Interactive Dam & Reservoir
Digital Twin Simulation:
  1. Interactive Viva Simulator (Default):
     - Manual Water Level Control (0.0 - 30.0 cm) or Live Hydraulic Physics Mode
     - Rainfall Intensity (0 - 100 mm/hr), Upstream River Inflow (0 - 100%),
       and Spillway Gate Opening (0 - 100%)
     - HC-SR04 Sensor Status Toggle (Valid V=1 vs Simulate Sensor Fault V=0)
     - HTML5 Canvas Cross-Section Dam & Hardware Digital Twin
  2. Live Serial Monitor (ESP32):
     - COM port selector and 115200 baud JSON telemetry parser
  3. Module 3 & 4 Digital Electronics Inspector + Color-Coded Status Banner
  4. Rolling Water-Level Chart with 12.0 cm (Warning) and 20.0 cm (Danger) thresholds
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

try:
    import altair as alt
except ImportError:  # pragma: no cover - Altair ships with Streamlit
    alt = None

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None

# ---------------------------------------------------------------------------
# System Constants (PRD Sections 2 & 3)
# ---------------------------------------------------------------------------
TANK_HEIGHT_CM = 30.0
WARNING_LEVEL_CM = 12.0
DANGER_LEVEL_CM = 20.0
SERIAL_BAUD_RATE = 115200
MAX_HISTORY_POINTS = 40

SIM_MODE_PHYSICS = "Real-Time Hydraulic + Slider (Default)"
SIM_MODE_MANUAL = "Manual Lock (Fixed Level)"
ASSETS_DIR = Path(__file__).resolve().parent / "assets"

NAV_LIVE_SIM = "🌊 Live Dam & Flood Simulation"
NAV_DIGITAL_LOGIC = "⚡ Digital Logic & FSM (Module 3)"
NAV_COUNTERS_MEM = "🔢 Counters, Registers & Memory (Module 4)"
NAV_HARDWARE_WOKWI = "🔌 Hardware & Wokwi Architecture"
NAV_PROJECT_TEAM = "📋 Project Overview & Team B12"
NAV_TABS = [
    NAV_LIVE_SIM,
    NAV_DIGITAL_LOGIC,
    NAV_COUNTERS_MEM,
    NAV_HARDWARE_WOKWI,
    NAV_PROJECT_TEAM,
]

STATE_STYLES: dict[str, dict[str, str]] = {
    "SAFE": {
        "bg": "#dcfce7",
        "border": "#16a34a",
        "text": "#14532d",
        "badge": "SAFE (00)",
        "led": "Green LED ON",
    },
    "WARNING": {
        "bg": "#fef3c7",
        "border": "#d97706",
        "text": "#78350f",
        "badge": "WARNING (01)",
        "led": "Yellow LED ON",
    },
    "DANGER": {
        "bg": "#fee2e2",
        "border": "#dc2626",
        "text": "#7f1d1d",
        "badge": "DANGER (10)",
        "led": "Red LED Solid ON",
    },
    "SENSOR FAULT": {
        "bg": "#fce7f3",
        "border": "#be123c",
        "text": "#881337",
        "badge": "SENSOR FAULT (11)",
        "led": "Red LED Blinking (500 ms)",
    },
}

LCD_STATE_LABELS = {
    "SAFE": "SAFE",
    "WARNING": "WARNING",
    "DANGER": "DANGER",
    "SENSOR FAULT": "FAULT",
}


# ---------------------------------------------------------------------------
# Pure Digital Logic, Hydraulic Physics & Telemetry Helpers
# ---------------------------------------------------------------------------
def compute_combinational_and_next_state(
    water_level_cm: float, sensor_disconnect: bool
) -> dict[str, int]:
    """Evaluate V, W, D and explicit D flip-flop equations D1, D0 per PRD Section 3."""
    v = 0 if sensor_disconnect else 1
    w = 1 if (v == 1 and water_level_cm >= WARNING_LEVEL_CM) else 0
    d = 1 if (v == 1 and water_level_cm >= DANGER_LEVEL_CM) else 0

    # Explicit PRD Section 3.2 Boolean Next-State Equations:
    # D1 = (!V) || D
    # D0 = (!V) || (V && W && (!D))
    d1 = 1 if ((not v) or bool(d)) else 0
    d0 = 1 if ((not v) or (bool(v) and bool(w) and (not bool(d)))) else 0

    return {"V": v, "W": w, "D": d, "D1": d1, "D0": d0}


def state_name_from_bits(q1: int, q0: int) -> str:
    """Map latched 2-bit state Q1 Q0 to its PRD Section 3.2 state name."""
    code = (int(q1) << 1) | int(q0)
    return {
        0b00: "SAFE",
        0b01: "WARNING",
        0b10: "DANGER",
        0b11: "SENSOR FAULT",
    }.get(code, "SENSOR FAULT")


def weather_preset_label(rainfall_mm_hr: float) -> str:
    """Map rainfall intensity (0-100 mm/hr) to human-readable weather preset."""
    if rainfall_mm_hr <= 0.0:
        return "Clear & Sunny"
    if rainfall_mm_hr <= 25.0:
        return "Light Drizzle"
    if rainfall_mm_hr <= 65.0:
        return "Moderate Rain"
    return "Heavy Cloudburst"


def hydraulic_flow_breakdown(
    current_level_cm: float,
    rainfall_mm_hr: float,
    inflow_pct: float,
    gate_pct: float,
) -> tuple[float, float, float]:
    """Return (inflow_cm_s, outflow_cm_s, net_cm_s) for real-time hydraulic display."""
    rain_gain = (max(0.0, min(100.0, rainfall_mm_hr)) / 100.0) * 0.85
    inflow_gain = (max(0.0, min(100.0, inflow_pct)) / 100.0) * 0.95
    head_ratio = max(0.0, min(1.0, current_level_cm / TANK_HEIGHT_CM))
    gate_drain = (max(0.0, min(100.0, gate_pct)) / 100.0) * (0.45 + 1.45 * head_ratio)
    total_in = rain_gain + inflow_gain
    return round(total_in, 2), round(gate_drain, 2), round(total_in - gate_drain, 2)


def compute_hydraulic_step_cm(
    current_level_cm: float,
    rainfall_mm_hr: float,
    inflow_pct: float,
    gate_pct: float,
) -> float:
    """Compute next reservoir water level (cm) over a 1-second hydraulic tick."""
    total_in, gate_drain, _ = hydraulic_flow_breakdown(
        current_level_cm, rainfall_mm_hr, inflow_pct, gate_pct
    )
    next_level = current_level_cm + total_in - gate_drain
    return round(max(0.0, min(TANK_HEIGHT_CM, next_level)), 1)


@st.cache_data
def load_wav_base64(filename: str) -> str:
    """Load a WAV audio asset from dashboard/assets/ as base64."""
    wav_path = ASSETS_DIR / filename
    if not wav_path.exists():
        return ""
    return base64.b64encode(wav_path.read_bytes()).decode("ascii")


def evaluate_simulator_tick(
    water_level_cm: float, sensor_disconnect: bool, tick: int
) -> dict[str, Any]:
    """Execute one rising-edge FSM clock tick and return PRD Section 3.5 packet."""
    logic = compute_combinational_and_next_state(water_level_cm, sensor_disconnect)
    q1 = logic["D1"]
    q0 = logic["D0"]
    state = state_name_from_bits(q1, q0)

    if logic["V"] == 1:
        effective_level = round(float(water_level_cm), 1)
        distance_cm = round(max(0.0, TANK_HEIGHT_CM - effective_level), 1)
    else:
        effective_level = 0.0
        distance_cm = -1.0

    buzzer = 1 if state in ("DANGER", "SENSOR FAULT") else 0

    return {
        "tick": int(tick) % 16,
        "distance_cm": distance_cm,
        "water_level_cm": effective_level,
        "V": logic["V"],
        "W": logic["W"],
        "D": logic["D"],
        "D1": logic["D1"],
        "D0": logic["D0"],
        "Q1": q1,
        "Q0": q0,
        "state": state,
        "buzzer": buzzer,
    }


def parse_telemetry_line(raw_line: str) -> dict[str, Any] | None:
    """Parse one 115200 baud JSON line matching PRD Section 3.5 schema."""
    text = raw_line.strip()
    if not text.startswith("{") or not text.endswith("}"):
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None

    required = {
        "tick",
        "distance_cm",
        "water_level_cm",
        "V",
        "W",
        "D",
        "Q1",
        "Q0",
        "state",
        "buzzer",
    }
    if not required.issubset(payload.keys()):
        return None

    v = int(bool(payload["V"]))
    w = int(bool(payload["W"]))
    d = int(bool(payload["D"]))
    q1 = int(bool(payload["Q1"]))
    q0 = int(bool(payload["Q0"]))

    return {
        "tick": int(payload["tick"]) % 16,
        "distance_cm": float(payload["distance_cm"]),
        "water_level_cm": float(payload["water_level_cm"]),
        "V": v,
        "W": w,
        "D": d,
        "D1": 1 if ((not v) or bool(d)) else 0,
        "D0": 1 if ((not v) or (bool(v) and bool(w) and (not bool(d)))) else 0,
        "Q1": q1,
        "Q0": q0,
        "state": str(payload["state"]),
        "buzzer": int(bool(payload["buzzer"])),
    }


def format_lcd_rows(packet: dict[str, Any]) -> tuple[str, str]:
    """Format simulated 16x2 I2C LCD lines matching PRD Section 3.4."""
    tick = int(packet["tick"]) % 16
    if packet["V"] == 1:
        lvl_field = f"LVL:{packet['water_level_cm']:.1f}cm"
    else:
        lvl_field = "LVL:ERR"

    row0 = f"{lvl_field:<11s}C:{tick:02d}"
    lcd_state = LCD_STATE_LABELS.get(packet["state"], "FAULT")
    row1 = f"ST:{lcd_state:<7s} Q:{packet['Q1']}{packet['Q0']}"
    return row0, row1


# ---------------------------------------------------------------------------
# Session State & History Helpers
# ---------------------------------------------------------------------------
def init_session_state() -> None:
    """Initialize simulator, hydraulic physics, serial, and rolling history state."""
    if "sim_tick" not in st.session_state:
        initial = evaluate_simulator_tick(water_level_cm=8.0, sensor_disconnect=False, tick=0)
        st.session_state.sim_tick = 1  # Next MOD-16 tick after initial tick=0
        st.session_state.latest_packet = initial
        st.session_state.history = [{**initial, "sample_seq": 1}]
        st.session_state.sample_seq = 1
    if "physics_level_cm" not in st.session_state:
        st.session_state.physics_level_cm = 8.0
    if "active_nav_tab" not in st.session_state:
        st.session_state.active_nav_tab = NAV_LIVE_SIM
    if "sim_auto_tick" not in st.session_state:
        st.session_state.sim_auto_tick = False
    if "serial_conn" not in st.session_state:
        st.session_state.serial_conn = None
    if "serial_port_name" not in st.session_state:
        st.session_state.serial_port_name = ""
    if "serial_raw_line" not in st.session_state:
        st.session_state.serial_raw_line = ""
    if "serial_error" not in st.session_state:
        st.session_state.serial_error = ""


def append_packet_to_history(packet: dict[str, Any]) -> None:
    """Store latest telemetry packet and keep rolling history bounded."""
    st.session_state.sample_seq += 1
    entry = {**packet, "sample_seq": st.session_state.sample_seq}
    st.session_state.latest_packet = packet
    st.session_state.history.append(entry)
    if len(st.session_state.history) > MAX_HISTORY_POINTS:
        st.session_state.history = st.session_state.history[-MAX_HISTORY_POINTS:]


def close_serial_connection() -> None:
    """Safely close any open PySerial port stored in session_state."""
    conn = st.session_state.get("serial_conn")
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    st.session_state.serial_conn = None


def poll_serial_packets() -> int:
    """Read available complete JSON telemetry lines from the active COM port."""
    conn = st.session_state.get("serial_conn")
    if conn is None or not getattr(conn, "is_open", False):
        return 0

    packets_read = 0
    try:
        lines_to_process: list[str] = []
        while conn.in_waiting > 0:
            raw = conn.readline().decode("utf-8", errors="replace")
            if raw:
                lines_to_process.append(raw)
        if not lines_to_process:
            raw = conn.readline().decode("utf-8", errors="replace")
            if raw:
                lines_to_process.append(raw)

        for raw_line in lines_to_process:
            st.session_state.serial_raw_line = raw_line.strip()
            parsed = parse_telemetry_line(raw_line)
            if parsed is not None:
                append_packet_to_history(parsed)
                packets_read += 1
        st.session_state.serial_error = ""
    except Exception as exc:
        st.session_state.serial_error = f"Serial read error: {exc}"
        close_serial_connection()
    return packets_read


# ---------------------------------------------------------------------------
# Interactive Dam & Reservoir Digital Twin (HTML5 Canvas)
# ---------------------------------------------------------------------------
def build_dam_digital_twin_html(
    packet: dict[str, Any],
    true_water_level_cm: float,
    rainfall_mm_hr: float,
    inflow_pct: float,
    gate_pct: float,
    weather_label: str,
) -> str:
    """Build self-contained HTML5 Canvas Digital Twin synchronized to PRD logic."""
    lcd_row0, lcd_row1 = format_lcd_rows(packet)
    state_payload = {
        "waterLevelCm": round(float(true_water_level_cm), 1),
        "reportedLevelCm": round(float(packet["water_level_cm"]), 1),
        "distanceCm": round(float(packet["distance_cm"]), 1),
        "V": int(packet["V"]),
        "W": int(packet["W"]),
        "D": int(packet["D"]),
        "Q1": int(packet["Q1"]),
        "Q0": int(packet["Q0"]),
        "state": str(packet["state"]),
        "buzzer": int(packet["buzzer"]),
        "tick": int(packet["tick"]) % 16,
        "rainfall": float(rainfall_mm_hr),
        "inflowPct": float(inflow_pct),
        "gatePct": float(gate_pct),
        "weatherLabel": weather_label,
        "lcdRow0": lcd_row0,
        "lcdRow1": lcd_row1,
    }
    config_json = json.dumps(state_payload)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  html, body {{
    margin: 0;
    padding: 0;
    background: transparent;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    overflow: hidden;
  }}
  .twin-frame {{
    position: relative;
    width: 100%;
    border-radius: 12px;
    overflow: hidden;
    border: 1px solid #334155;
    box-shadow: 0 8px 24px rgba(15, 23, 42, 0.25);
    background: #0f172a;
  }}
  canvas {{
    display: block;
    width: 100%;
    height: 430px;
  }}
</style>
</head>
<body>
<div class="twin-frame">
  <canvas id="damCanvas"></canvas>
</div>
<script>
(() => {{
  const S = {config_json};
  const canvas = document.getElementById("damCanvas");
  const ctx = canvas.getContext("2d");

  const TANK_MAX = 30.0;
  const WARN_CM = 12.0;
  const DANGER_CM = 20.0;

  // Deterministic pseudo-random raindrop pool for smooth 60 FPS animation
  const drops = Array.from({{ length: 140 }}, (_, i) => ({{
    x: ((i * 73) % 1000) / 1000,
    y: ((i * 197) % 1000) / 1000,
    len: 10 + (i % 5) * 3,
    spd: 0.75 + (i % 7) * 0.12
  }}));

  const clouds = [
    {{ x0: 0.08, y: 46, scale: 1.05, speed: 0.008 }},
    {{ x0: 0.36, y: 34, scale: 0.90, speed: 0.006 }},
    {{ x0: 0.62, y: 54, scale: 1.15, speed: 0.010 }},
  ];

  function lerp(a, b, t) {{
    return a + (b - a) * t;
  }}

  function lerpColor(c1, c2, t) {{
    const r = Math.round(lerp(c1[0], c2[0], t));
    const g = Math.round(lerp(c1[1], c2[1], t));
    const b = Math.round(lerp(c1[2], c2[2], t));
    return `rgb(${{r}},${{g}},${{b}})`;
  }}

  function drawCloud(x, y, s, darkness) {{
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(s, s);
    ctx.fillStyle = lerpColor([255, 255, 255], [71, 85, 105], darkness);
    ctx.globalAlpha = lerp(0.88, 0.94, darkness);
    ctx.beginPath();
    ctx.arc(0, 0, 20, 0, Math.PI * 2);
    ctx.arc(22, -6, 24, 0, Math.PI * 2);
    ctx.arc(48, 0, 19, 0, Math.PI * 2);
    ctx.arc(24, 8, 22, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }}

  function drawLed(cx, cy, r, colorOn, colorOff, isOn) {{
    ctx.save();
    if (isOn) {{
      const glow = ctx.createRadialGradient(cx, cy, 1, cx, cy, r * 2.8);
      glow.addColorStop(0, colorOn);
      glow.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(cx, cy, r * 2.8, 0, Math.PI * 2);
      ctx.fill();
    }}
    ctx.fillStyle = isOn ? colorOn : colorOff;
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.restore();
  }}

  function render() {{
    const dpr = window.devicePixelRatio || 1;
    const W = canvas.clientWidth || 960;
    const H = canvas.clientHeight || 430;
    if (canvas.width !== Math.floor(W * dpr) || canvas.height !== Math.floor(H * dpr)) {{
      canvas.width = Math.floor(W * dpr);
      canvas.height = Math.floor(H * dpr);
    }}
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const t = Date.now() / 1000.0;
    const rainFrac = Math.max(0, Math.min(1, S.rainfall / 100.0));
    const inflowFrac = Math.max(0, Math.min(1, S.inflowPct / 100.0));
    const gateFrac = Math.max(0, Math.min(1, S.gatePct / 100.0));

    // Geometry landmarks
    const bedY = H - 38;         // 0.0 cm reservoir bed
    const crestY = 122;          // 30.0 cm dam crest / HC-SR04 datum
    const tankH = bedY - crestY; // Pixel height of 30.0 cm tank
    const levelToY = (cm) => bedY - (Math.max(0, Math.min(TANK_MAX, cm)) / TANK_MAX) * tankH;

    const damLeftX = W * 0.50;
    const damTopW = 74;
    const damBaseW = 148;
    const damRightTopX = damLeftX + damTopW;
    const damRightBotX = damLeftX + damBaseW;

    const waterLevelClamped = Math.max(0, Math.min(TANK_MAX, S.waterLevelCm));
    const waterSurfaceY = levelToY(waterLevelClamped);

    // -----------------------------------------------------------------
    // 1. Sky Gradient + Sun + Drifting Clouds
    // -----------------------------------------------------------------
    const skyGrad = ctx.createLinearGradient(0, 0, 0, bedY);
    skyGrad.addColorStop(0, lerpColor([37, 99, 235], [30, 41, 59], rainFrac));
    skyGrad.addColorStop(1, lerpColor([186, 230, 253], [100, 116, 139], rainFrac));
    ctx.fillStyle = skyGrad;
    ctx.fillRect(0, 0, W, H);

    // Sun when sky is relatively clear
    if (rainFrac < 0.45) {{
      ctx.save();
      ctx.globalAlpha = 1 - rainFrac / 0.45;
      const sunX = W * 0.14;
      const sunY = 58;
      const sunGlow = ctx.createRadialGradient(sunX, sunY, 8, sunX, sunY, 44);
      sunGlow.addColorStop(0, "#fef08a");
      sunGlow.addColorStop(0.5, "rgba(253, 224, 71, 0.45)");
      sunGlow.addColorStop(1, "rgba(253, 224, 71, 0)");
      ctx.fillStyle = sunGlow;
      ctx.beginPath();
      ctx.arc(sunX, sunY, 44, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#fde047";
      ctx.beginPath();
      ctx.arc(sunX, sunY, 17, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }}

    clouds.forEach((c) => {{
      const cx = ((c.x0 * W + t * c.speed * W) % (W + 140)) - 70;
      drawCloud(cx, c.y, c.scale, Math.min(1, rainFrac * 1.15));
    }});

    // -----------------------------------------------------------------
    // 2. Landscaped Background Hills & Downstream Valley
    // -----------------------------------------------------------------
    ctx.fillStyle = lerpColor([74, 222, 128], [51, 95, 76], rainFrac * 0.6);
    ctx.beginPath();
    ctx.moveTo(0, bedY);
    ctx.quadraticCurveTo(W * 0.18, bedY - 125, W * 0.42, bedY - 40);
    ctx.quadraticCurveTo(W * 0.65, bedY - 95, W, bedY - 35);
    ctx.lineTo(W, bedY);
    ctx.closePath();
    ctx.fill();

    // Downstream green embankment right of dam
    ctx.fillStyle = lerpColor([34, 197, 94], [30, 82, 58], rainFrac * 0.6);
    ctx.beginPath();
    ctx.moveTo(damRightBotX + 20, bedY + 4);
    ctx.quadraticCurveTo(W * 0.84, bedY - 52, W, bedY - 36);
    ctx.lineTo(W, H);
    ctx.lineTo(damRightBotX, H);
    ctx.closePath();
    ctx.fill();

    // Upstream left hillside bank
    ctx.fillStyle = "#15803d";
    ctx.beginPath();
    ctx.moveTo(0, crestY + 18);
    ctx.lineTo(42, crestY + 18);
    ctx.lineTo(58, bedY);
    ctx.lineTo(0, bedY);
    ctx.closePath();
    ctx.fill();

    // Animated Upstream Inflow Stream (left bank waterfall/current)
    if (inflowFrac > 0.02) {{
      ctx.save();
      const streamW = 6 + inflowFrac * 14;
      ctx.strokeStyle = "rgba(186, 230, 253, 0.85)";
      ctx.lineWidth = streamW;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(0, crestY + 10);
      ctx.quadraticCurveTo(36, crestY + 14, 54, Math.max(crestY + 26, waterSurfaceY + 6));
      ctx.stroke();

      // Foam bubbles at inflow entry
      ctx.fillStyle = "rgba(255,255,255,0.75)";
      for (let k = 0; k < 5; k++) {{
        const bx = 46 + ((t * 40 + k * 11) % 36);
        const by = Math.max(crestY + 20, waterSurfaceY) + Math.sin(t * 7 + k) * 3;
        ctx.beginPath();
        ctx.arc(bx, by, 2.5 + inflowFrac * 2, 0, Math.PI * 2);
        ctx.fill();
      }}
      ctx.restore();
    }}

    // -----------------------------------------------------------------
    // 3. Upstream Reservoir Water Body + Animated Waves & Ripples
    // -----------------------------------------------------------------
    const waterLeftX = 52;
    const waterRightX = damLeftX + 2;
    const waveAmp = 1.8 + rainFrac * 3.5 + inflowFrac * 2.0;

    let waterTopCol = "#0ea5e9";
    let waterBotCol = "#0369a1";
    if (S.state === "WARNING") {{
      waterTopCol = "#0284c7";
      waterBotCol = "#075985";
    }} else if (S.state === "DANGER") {{
      waterTopCol = "#2563eb";
      waterBotCol = "#1e3a8a";
    }}

    if (waterLevelClamped > 0.05) {{
      const wGrad = ctx.createLinearGradient(0, waterSurfaceY, 0, bedY);
      wGrad.addColorStop(0, waterTopCol);
      wGrad.addColorStop(1, waterBotCol);
      ctx.fillStyle = wGrad;
      ctx.beginPath();
      ctx.moveTo(waterLeftX, bedY);
      ctx.lineTo(waterLeftX, waterSurfaceY);
      for (let x = waterLeftX; x <= waterRightX; x += 10) {{
        const wy = waterSurfaceY + Math.sin(x * 0.035 + t * 4.2) * waveAmp
                                   + Math.cos(x * 0.07 - t * 2.5) * (waveAmp * 0.4);
        ctx.lineTo(x, wy);
      }}
      ctx.lineTo(waterRightX, bedY);
      ctx.closePath();
      ctx.fill();

      // Highlight crest wave line
      ctx.strokeStyle = "rgba(224, 242, 254, 0.85)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      for (let x = waterLeftX; x <= waterRightX; x += 10) {{
        const wy = waterSurfaceY + Math.sin(x * 0.035 + t * 4.2) * waveAmp
                                   + Math.cos(x * 0.07 - t * 2.5) * (waveAmp * 0.4);
        if (x === waterLeftX) ctx.moveTo(x, wy);
        else ctx.lineTo(x, wy);
      }}
      ctx.stroke();

      // Rain surface ripples
      if (rainFrac > 0.05) {{
        ctx.strokeStyle = `rgba(255,255,255,${{0.25 + rainFrac * 0.45}})`;
        ctx.lineWidth = 1.2;
        const rippleCount = Math.ceil(rainFrac * 8);
        for (let r = 0; r < rippleCount; r++) {{
          const rx = waterLeftX + 24 + (((r * 97) + t * 20) % Math.max(40, (waterRightX - waterLeftX - 40)));
          const rad = ((t * 18 + r * 7) % 14);
          ctx.beginPath();
          ctx.ellipse(rx, waterSurfaceY + 2, rad, rad * 0.28, 0, 0, Math.PI * 2);
          ctx.stroke();
        }}
      }}
    }}

    // -----------------------------------------------------------------
    // 4. Depth Scale Markings (0-30 cm) + Warning (12 cm) & Danger (20 cm) Lines
    // -----------------------------------------------------------------
    const warnY = levelToY(WARN_CM);
    const dangerY = levelToY(DANGER_CM);

    ctx.save();
    ctx.setLineDash([7, 5]);
    ctx.lineWidth = 1.8;

    // 12.0 cm Warning line
    ctx.strokeStyle = "#f59e0b";
    ctx.beginPath();
    ctx.moveTo(waterLeftX, warnY);
    ctx.lineTo(damLeftX, warnY);
    ctx.stroke();

    // 20.0 cm Danger line
    ctx.strokeStyle = "#ef4444";
    ctx.beginPath();
    ctx.moveTo(waterLeftX, dangerY);
    ctx.lineTo(damLeftX, dangerY);
    ctx.stroke();
    ctx.setLineDash([]);

    // Threshold badges
    ctx.font = "bold 11px system-ui, sans-serif";
    ctx.fillStyle = "rgba(15, 23, 42, 0.72)";
    ctx.fillRect(waterLeftX + 8, warnY - 17, 134, 15);
    ctx.fillStyle = "#fbbf24";
    ctx.fillText("WARNING: 12.0 cm (W)", waterLeftX + 12, warnY - 6);

    ctx.fillStyle = "rgba(15, 23, 42, 0.72)";
    ctx.fillRect(waterLeftX + 8, dangerY - 17, 128, 15);
    ctx.fillStyle = "#f87171";
    ctx.fillText("DANGER: 20.0 cm (D)", waterLeftX + 12, dangerY - 6);

    // Depth scale ticks along upstream dam face
    ctx.fillStyle = "#e2e8f0";
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 1;
    ctx.font = "10px monospace";
    for (let cm = 0; cm <= 30; cm += 5) {{
      const sy = levelToY(cm);
      ctx.beginPath();
      ctx.moveTo(damLeftX - 7, sy);
      ctx.lineTo(damLeftX, sy);
      ctx.stroke();
      ctx.fillText(`${{cm}}cm`, damLeftX - 36, sy + 3);
    }}
    ctx.restore();

    // -----------------------------------------------------------------
    // 5. Concrete Gravity Dam Cross-Section + Spillway Sluice Gate
    // -----------------------------------------------------------------
    const damGrad = ctx.createLinearGradient(damLeftX, crestY, damRightBotX, bedY);
    damGrad.addColorStop(0, "#cbd5e1");
    damGrad.addColorStop(0.5, "#94a3b8");
    damGrad.addColorStop(1, "#64748b");
    ctx.fillStyle = damGrad;
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(damLeftX, crestY);
    ctx.lineTo(damRightTopX, crestY);
    ctx.lineTo(damRightBotX, bedY);
    ctx.lineTo(damLeftX, bedY);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    // Concrete block seam lines
    ctx.strokeStyle = "rgba(51, 65, 85, 0.25)";
    ctx.lineWidth = 1;
    for (let sy = crestY + 45; sy < bedY; sy += 45) {{
      const frac = (sy - crestY) / tankH;
      const rx = lerp(damRightTopX, damRightBotX, frac);
      ctx.beginPath();
      ctx.moveTo(damLeftX + 2, sy);
      ctx.lineTo(rx - 2, sy);
      ctx.stroke();
    }}

    // Spillway culvert opening near base of dam
    const sluiceBotY = bedY - 6;
    const sluiceH = 38;
    const sluiceTopY = sluiceBotY - sluiceH;
    const sluiceExitX = lerp(damRightTopX, damRightBotX, (sluiceBotY - crestY) / tankH);

    // Dark culvert passage
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(damLeftX - 1, sluiceTopY, (sluiceExitX - damLeftX) + 4, sluiceH);

    // Movable steel sluice gate lifted by gateFrac (0..100%)
    const gateLiftPx = gateFrac * (sluiceH - 4);
    const gateBottomY = sluiceBotY - gateLiftPx;
    ctx.fillStyle = "#475569";
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 1.5;
    ctx.fillRect(damLeftX + 14, gateBottomY - sluiceH, 10, sluiceH);
    ctx.strokeRect(damLeftX + 14, gateBottomY - sluiceH, 10, sluiceH);

    // Hydraulic lift rod up to crest actuator
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(damLeftX + 19, crestY);
    ctx.lineTo(damLeftX + 19, gateBottomY - sluiceH);
    ctx.stroke();

    // -----------------------------------------------------------------
    // 6. Downstream River Channel & Animated Spillway Discharge Jets
    // -----------------------------------------------------------------
    const dischargeActive = gateFrac > 0.02 && waterLevelClamped > 1.5;
    const jetStrength = dischargeActive ? gateFrac * Math.min(1, waterLevelClamped / 20.0) : 0;

    // Downstream river base level
    const downRiverY = bedY - 10 - jetStrength * 14;
    const downGrad = ctx.createLinearGradient(damRightBotX - 25, downRiverY, W, H);
    downGrad.addColorStop(0, "#0284c7");
    downGrad.addColorStop(1, "#0369a1");
    ctx.fillStyle = downGrad;
    ctx.beginPath();
    ctx.moveTo(damRightBotX - 24, bedY);
    ctx.lineTo(damRightBotX - 24, downRiverY);
    for (let x = damRightBotX - 24; x <= W; x += 12) {{
      const rAmp = 1.2 + jetStrength * 3.5;
      const ry = downRiverY + Math.sin(x * 0.05 - t * (3.5 + jetStrength * 5)) * rAmp;
      ctx.lineTo(x, ry);
    }}
    ctx.lineTo(W, bedY + 12);
    ctx.lineTo(damRightBotX - 24, bedY + 12);
    ctx.closePath();
    ctx.fill();

    // Rushing white-water discharge jets from spillway
    if (dischargeActive) {{
      ctx.save();
      const jetH = Math.max(4, gateFrac * (sluiceH - 8));
      const jetGrad = ctx.createLinearGradient(damLeftX, sluiceBotY, sluiceExitX + 80, bedY);
      jetGrad.addColorStop(0, "rgba(186, 230, 253, 0.95)");
      jetGrad.addColorStop(0.5, "rgba(255, 255, 255, 0.92)");
      jetGrad.addColorStop(1, "rgba(56, 189, 248, 0.7)");
      ctx.fillStyle = jetGrad;
      ctx.beginPath();
      ctx.moveTo(damLeftX, sluiceBotY);
      ctx.lineTo(sluiceExitX, sluiceBotY);
      ctx.quadraticCurveTo(sluiceExitX + 45, sluiceBotY - jetH * 0.2, sluiceExitX + 85, downRiverY + 4);
      ctx.lineTo(sluiceExitX + 35, downRiverY + 6);
      ctx.quadraticCurveTo(sluiceExitX + 12, sluiceBotY - jetH, damLeftX, sluiceBotY - jetH);
      ctx.closePath();
      ctx.fill();

      // Turbulent white spray droplets
      ctx.fillStyle = "rgba(255, 255, 255, 0.85)";
      const particleCount = Math.ceil(6 + jetStrength * 16);
      for (let p = 0; p < particleCount; p++) {{
        const prog = ((t * (1.8 + jetStrength) + p / particleCount) % 1.0);
        const px = sluiceExitX - 4 + prog * (95 + jetStrength * 55);
        const py = sluiceBotY - jetH * 0.5 + prog * (downRiverY - sluiceBotY + 12) + Math.sin(p * 3 + t * 14) * 5;
        ctx.beginPath();
        ctx.arc(px, py, 1.8 + (1 - prog) * 2.8, 0, Math.PI * 2);
        ctx.fill();
      }}
      ctx.restore();
    }}

    // Concrete foundation / river bed strip
    ctx.fillStyle = "#334155";
    ctx.fillRect(0, bedY, W, H - bedY);
    ctx.fillStyle = "#94a3b8";
    ctx.font = "11px system-ui, sans-serif";
    ctx.fillText("Reservoir Bed (0.0 cm)", 14, bedY + 22);
    ctx.fillText(`Downstream River Channel (Gate: ${{Math.round(S.gatePct)}}%)`, damRightBotX + 18, bedY + 22);

    // -----------------------------------------------------------------
    // 7. Mounted IoT Sensor Tower + HC-SR04 Ultrasonic + LED/Buzzer Beacon
    // -----------------------------------------------------------------
    const towerX = damLeftX + 18;
    const armLeftX = damLeftX - 46;

    // Cantilever sensor mast over upstream reservoir
    ctx.strokeStyle = "#1e293b";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(towerX, crestY);
    ctx.lineTo(towerX, crestY - 30);
    ctx.lineTo(armLeftX, crestY - 30);
    ctx.lineTo(armLeftX, crestY - 18);
    ctx.stroke();

    // HC-SR04 Ultrasonic module body
    const sensorW = 36;
    const sensorH = 14;
    const sensorX = armLeftX - sensorW / 2;
    const sensorY = crestY - 18;
    ctx.fillStyle = "#1d4ed8";
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 1.5;
    ctx.fillRect(sensorX, sensorY, sensorW, sensorH);
    ctx.strokeRect(sensorX, sensorY, sensorW, sensorH);

    // Dual ultrasonic transducer circles
    ctx.fillStyle = "#e2e8f0";
    ctx.beginPath();
    ctx.arc(armLeftX - 9, sensorY + sensorH - 1, 5, 0, Math.PI);
    ctx.arc(armLeftX + 9, sensorY + sensorH - 1, 5, 0, Math.PI);
    ctx.fill();

    // Sonar pulses (V=1) OR broken red fault indicator (V=0)
    if (S.V === 1) {{
      const pulseStartY = sensorY + sensorH + 4;
      const targetY = Math.max(pulseStartY + 12, waterSurfaceY - 3);
      const span = targetY - pulseStartY;
      ctx.save();
      for (let w = 0; w < 3; w++) {{
        const phase = ((t * 1.4 + w / 3) % 1.0);
        const wy = pulseStartY + phase * span;
        ctx.strokeStyle = `rgba(34, 211, 238, ${{1 - phase * 0.85}})`;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(armLeftX, wy - 6, 8 + phase * 14, Math.PI * 0.25, Math.PI * 0.75);
        ctx.stroke();
      }}
      // Dimension badge for air gap d
      ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
      ctx.fillRect(armLeftX - 68, (pulseStartY + targetY) / 2 - 9, 54, 17);
      ctx.fillStyle = "#67e8f9";
      ctx.font = "bold 10px monospace";
      ctx.fillText(`d:${{S.distanceCm.toFixed(1)}}`, armLeftX - 64, (pulseStartY + targetY) / 2 + 3);
      ctx.restore();
    }} else {{
      // Broken red fault signal icon
      ctx.save();
      ctx.strokeStyle = "#ef4444";
      ctx.lineWidth = 2.5;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(armLeftX, sensorY + sensorH + 4);
      ctx.lineTo(armLeftX, sensorY + sensorH + 34);
      ctx.stroke();
      ctx.setLineDash([]);
      // Red X icon
      const fx = armLeftX;
      const fy = sensorY + sensorH + 42;
      ctx.beginPath();
      ctx.moveTo(fx - 7, fy - 7);
      ctx.lineTo(fx + 7, fy + 7);
      ctx.moveTo(fx + 7, fy - 7);
      ctx.lineTo(fx - 7, fy + 7);
      ctx.stroke();
      ctx.fillStyle = "rgba(127, 29, 29, 0.9)";
      ctx.fillRect(armLeftX - 42, fy + 12, 84, 16);
      ctx.fillStyle = "#fecaca";
      ctx.font = "bold 10px monospace";
      ctx.fillText("FAULT (V=0)", armLeftX - 35, fy + 23);
      ctx.restore();
    }}

    // Pole-Mounted ESP32 Alert Beacon on Dam Crest
    const beaconX = damLeftX + 52;
    ctx.strokeStyle = "#1e293b";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(beaconX, crestY);
    ctx.lineTo(beaconX, crestY - 62);
    ctx.stroke();

    // Beacon housing
    ctx.fillStyle = "#0f172a";
    ctx.strokeStyle = "#475569";
    ctx.lineWidth = 1.5;
    ctx.fillRect(beaconX - 11, crestY - 66, 22, 48);
    ctx.strokeRect(beaconX - 11, crestY - 66, 22, 48);

    const isSafe = S.Q1 === 0 && S.Q0 === 0;
    const isWarn = S.Q1 === 0 && S.Q0 === 1;
    const isDanger = S.Q1 === 1 && S.Q0 === 0;
    const isFault = S.Q1 === 1 && S.Q0 === 1;
    const faultBlinkOn = (Math.floor(Date.now() / 500) % 2) === 0;

    drawLed(beaconX, crestY - 56, 5, "#ef4444", "#450a0a", isDanger || (isFault && faultBlinkOn));
    drawLed(beaconX, crestY - 42, 5, "#facc15", "#422006", isWarn);
    drawLed(beaconX, crestY - 28, 5, "#22c55e", "#052e16", isSafe);

    // Buzzer dome & animated sound waves in DANGER (or short pulse in FAULT)
    const buzX = beaconX + 20;
    const buzY = crestY - 56;
    ctx.fillStyle = "#334155";
    ctx.beginPath();
    ctx.arc(buzX, buzY, 6, 0, Math.PI * 2);
    ctx.fill();

    const faultBeepOn = isFault && ((Date.now() % 1000) < 180);
    if (isDanger || faultBeepOn) {{
      ctx.save();
      for (let s = 0; s < 3; s++) {{
        const sp = ((t * 3.0 + s / 3) % 1.0);
        ctx.strokeStyle = `rgba(248, 113, 113, ${{1 - sp}})`;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(buzX + 4, buzY, 7 + sp * 18, -Math.PI * 0.35, Math.PI * 0.35);
        ctx.stroke();
      }}
      ctx.restore();
    }}

    // -----------------------------------------------------------------
    // 8. Rain Streaks Overlay (when rainfall > 0)
    // -----------------------------------------------------------------
    if (rainFrac > 0.01) {{
      ctx.save();
      const activeDrops = Math.ceil(rainFrac * drops.length);
      ctx.strokeStyle = `rgba(224, 242, 254, ${{0.30 + rainFrac * 0.45}})`;
      ctx.lineWidth = 1.2 + rainFrac * 0.7;
      for (let i = 0; i < activeDrops; i++) {{
        const d = drops[i];
        const rx = ((d.x * W - t * 90 * d.spd) % W + W) % W;
        const ry = ((d.y * H + t * 440 * d.spd) % bedY);
        ctx.beginPath();
        ctx.moveTo(rx, ry);
        ctx.lineTo(rx - 4 - rainFrac * 4, ry + d.len);
        ctx.stroke();
      }}
      ctx.restore();
    }}

    // -----------------------------------------------------------------
    // 9. On-Canvas Mini 16x2 LCD Twin & Weather/Telemetry HUD
    // -----------------------------------------------------------------
    function roundRectPath(x, y, w, h, r) {{
      ctx.beginPath();
      ctx.moveTo(x + r, y);
      ctx.lineTo(x + w - r, y);
      ctx.quadraticCurveTo(x + w, y, x + w, y + r);
      ctx.lineTo(x + w, y + h - r);
      ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
      ctx.lineTo(x + r, y + h);
      ctx.quadraticCurveTo(x, y + h, x, y + h - r);
      ctx.lineTo(x, y + r);
      ctx.quadraticCurveTo(x, y, x + r, y);
      ctx.closePath();
    }}

    // Weather Pill (Top-Left)
    ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
    ctx.strokeStyle = "#475569";
    ctx.lineWidth = 1;
    roundRectPath(12, 12, 244, 48, 8);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#94a3b8";
    ctx.font = "bold 10px system-ui, sans-serif";
    ctx.fillText("ENVIRONMENT & HYDRAULIC TWIN", 22, 27);
    ctx.fillStyle = "#f8fafc";
    ctx.font = "bold 12px system-ui, sans-serif";
    ctx.fillText(`${{S.weatherLabel}} (${{Math.round(S.rainfall)}} mm/hr)`, 22, 46);

    // Mini 16x2 I2C LCD (Top-Right)
    const lcdW = 224;
    const lcdH = 66;
    const lcdX = W - lcdW - 14;
    const lcdY = 12;
    ctx.fillStyle = "#1e293b";
    ctx.strokeStyle = "#475569";
    ctx.lineWidth = 2;
    roundRectPath(lcdX, lcdY, lcdW, lcdH, 8);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#064e3b";
    ctx.fillRect(lcdX + 8, lcdY + 18, lcdW - 16, lcdH - 26);

    ctx.fillStyle = "#6ee7b7";
    ctx.font = "bold 9px system-ui, sans-serif";
    ctx.fillText("16x2 I2C LCD (0x27) DIGITAL TWIN", lcdX + 10, lcdY + 13);

    ctx.fillStyle = "#a7f3d0";
    ctx.font = "bold 15px 'Courier New', monospace";
    ctx.fillText(S.lcdRow0, lcdX + 16, lcdY + 35);
    ctx.fillText(S.lcdRow1, lcdX + 16, lcdY + 53);

    requestAnimationFrame(render);
  }}

  requestAnimationFrame(render);
}})();
</script>
</body>
</html>
"""


def render_dam_digital_twin(
    packet: dict[str, Any],
    true_water_level_cm: float,
    rainfall_mm_hr: float,
    inflow_pct: float,
    gate_pct: float,
    weather_label: str,
) -> None:
    """Render the interactive Dam & Reservoir Digital Twin component."""
    st.subheader("Interactive Dam & Reservoir Digital Twin (DEC0151)")
    html = build_dam_digital_twin_html(
        packet=packet,
        true_water_level_cm=true_water_level_cm,
        rainfall_mm_hr=rainfall_mm_hr,
        inflow_pct=inflow_pct,
        gate_pct=gate_pct,
        weather_label=weather_label,
    )
    components.html(html, height=436, scrolling=False)


# ---------------------------------------------------------------------------
# UI Rendering Sections
# ---------------------------------------------------------------------------
def render_status_banner(packet: dict[str, Any]) -> None:
    """Render color-coded alert banner and simulated 16x2 LCD readout."""
    state = packet["state"]
    style = STATE_STYLES.get(state, STATE_STYLES["SENSOR FAULT"])
    level_text = f"{packet['water_level_cm']:.1f} cm" if packet["V"] == 1 else "ERR (V=0)"
    buzzer_text = "ON" if packet["buzzer"] == 1 else "OFF"
    lcd_row0, lcd_row1 = format_lcd_rows(packet)

    col_banner, col_lcd = st.columns([2.2, 1.0])
    with col_banner:
        st.markdown(
            f"""
            <div style="
                background-color: {style['bg']};
                border-left: 8px solid {style['border']};
                color: {style['text']};
                padding: 1rem 1.25rem;
                border-radius: 0.5rem;
                margin-bottom: 0.5rem;
            ">
                <div style="font-size: 0.85rem; font-weight: 700; letter-spacing: 0.05em;">
                    ACTIVE FSM STATE &mdash; {style['badge']}
                </div>
                <div style="font-size: 1.75rem; font-weight: 800; margin: 0.2rem 0;">
                    {state} &nbsp;|&nbsp; Water Level: {level_text}
                </div>
                <div style="font-size: 0.95rem;">
                    <strong>Outputs:</strong> {style['led']} &nbsp;|&nbsp;
                    <strong>Buzzer:</strong> {buzzer_text} &nbsp;|&nbsp;
                    <strong>Distance d:</strong> {packet['distance_cm']:.1f} cm
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_lcd:
        st.markdown(
            f"""
            <div style="
                background-color: #064e3b;
                border: 3px solid #1f2937;
                color: #a7f3d0;
                font-family: 'Courier New', monospace;
                padding: 0.85rem 1rem;
                border-radius: 0.5rem;
                line-height: 1.45;
            ">
                <div style="font-size: 0.72rem; color: #6ee7b7; margin-bottom: 0.25rem;">
                    16x2 I2C LCD (0x27) PREVIEW
                </div>
                <div style="font-size: 1.05rem; font-weight: 700; white-space: pre;">{lcd_row0}</div>
                <div style="font-size: 1.05rem; font-weight: 700; white-space: pre;">{lcd_row1}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_digital_logic_inspector(
    packet: dict[str, Any], preview_logic: dict[str, int] | None = None
) -> None:
    """Render Module 3 D Flip-Flop FSM, Truth Table, and Module 4 MOD-16 Counter."""
    st.subheader("Module 3 & 4: Digital Electronics Inspector")

    comb = preview_logic if preview_logic is not None else packet

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown("**Combinational Inputs**")
        st.code(
            f"V (Valid)   = {comb['V']}\n"
            f"W (Warning) = {comb['W']}\n"
            f"D (Danger)  = {comb['D']}",
            language="text",
        )
    with c2:
        st.markdown("**Next-State Equations**")
        st.code(
            f"D1 = V' + D        = {comb['D1']}\n"
            f"D0 = V' + V·W·D'   = {comb['D0']}",
            language="text",
        )
    with c3:
        st.markdown("**Latched State (D Flip-Flops)**")
        state_dec = (int(packet["Q1"]) << 1) | int(packet["Q0"])
        st.code(
            f"Q1 = {packet['Q1']}   Q0 = {packet['Q0']}\n"
            f"stateReg = {packet['Q1']}{packet['Q0']} (dec {state_dec})\n"
            f"State    = {packet['state']}",
            language="text",
        )
    with c4:
        st.markdown("**4-Bit MOD-16 Counter**")
        tick = int(packet["tick"]) % 16
        bin_str = f"{tick:04b}"
        st.code(
            f"Decimal : {tick:02d} / 15\n"
            f"Binary  : {bin_str}\n"
            f"Bits    : {bin_str[0]} {bin_str[1]} {bin_str[2]} {bin_str[3]}",
            language="text",
        )

    q_pair = f"{packet['Q1']}{packet['Q0']}"
    truth_rows = [
        {
            "State": "SAFE",
            "Q1 Q0": "00",
            "V": "1",
            "W": "0",
            "D": "0",
            "D1": "0",
            "D0": "0",
            "Hardware Output": "Green LED ON; Buzzer OFF",
            "Active": "ACTIVE" if q_pair == "00" else "",
        },
        {
            "State": "WARNING",
            "Q1 Q0": "01",
            "V": "1",
            "W": "1",
            "D": "0",
            "D1": "0",
            "D0": "1",
            "Hardware Output": "Yellow LED ON; Buzzer OFF",
            "Active": "ACTIVE" if q_pair == "01" else "",
        },
        {
            "State": "DANGER",
            "Q1 Q0": "10",
            "V": "1",
            "W": "X",
            "D": "1",
            "D1": "1",
            "D0": "0",
            "Hardware Output": "Red LED Solid ON; Buzzer Continuous ON",
            "Active": "ACTIVE" if q_pair == "10" else "",
        },
        {
            "State": "SENSOR FAULT",
            "Q1 Q0": "11",
            "V": "0",
            "W": "X",
            "D": "X",
            "D1": "1",
            "D0": "1",
            "Hardware Output": "Red LED Blinking (500 ms); Buzzer Short Pulse",
            "Active": "ACTIVE" if q_pair == "11" else "",
        },
    ]
    truth_df = pd.DataFrame(truth_rows)

    def highlight_active_row(row: pd.Series) -> list[str]:
        if row["Active"] == "ACTIVE":
            return ["background-color: #dbeafe; font-weight: bold; color: #1e3a8a"] * len(row)
        return [""] * len(row)

    st.dataframe(
        truth_df.style.apply(highlight_active_row, axis=1),
        hide_index=True,
        width="stretch",
    )


def render_telemetry_chart(history: list[dict[str, Any]]) -> None:
    """Render rolling water-level line chart with 12.0 cm and 20.0 cm thresholds."""
    st.subheader("Flood Level Telemetry (Rolling Window)")
    if not history:
        st.info("No telemetry samples recorded yet.")
        return

    df = pd.DataFrame(history)

    if alt is not None:
        base = alt.Chart(df).encode(
            x=alt.X("sample_seq:Q", title="Sample Sequence (MOD-16 Tick in Table)"),
        )
        level_line = base.mark_line(point=True, color="#2563eb", strokeWidth=2.5).encode(
            y=alt.Y(
                "water_level_cm:Q",
                title="Water Level (cm)",
                scale=alt.Scale(domain=[0, 32]),
            ),
            tooltip=[
                alt.Tooltip("sample_seq:Q", title="Sample #"),
                alt.Tooltip("tick:Q", title="MOD-16 Tick"),
                alt.Tooltip("water_level_cm:Q", title="Water Level (cm)", format=".1f"),
                alt.Tooltip("state:N", title="FSM State"),
            ],
        )

        rules_df = pd.DataFrame(
            [
                {"threshold": WARNING_LEVEL_CM, "label": "Warning Threshold (12.0 cm)"},
                {"threshold": DANGER_LEVEL_CM, "label": "Danger Threshold (20.0 cm)"},
            ]
        )
        warning_rule = (
            alt.Chart(rules_df.iloc[[0]])
            .mark_rule(color="#d97706", strokeDash=[6, 4], strokeWidth=2)
            .encode(y="threshold:Q")
        )
        danger_rule = (
            alt.Chart(rules_df.iloc[[1]])
            .mark_rule(color="#dc2626", strokeDash=[6, 4], strokeWidth=2)
            .encode(y="threshold:Q")
        )

        chart = (level_line + warning_rule + danger_rule).properties(height=300)
        st.altair_chart(chart, width="stretch")
        st.caption(
            "Blue line: measured/simulated water level (cm) | "
            "Amber dashed line: Warning (12.0 cm) | Red dashed line: Danger (20.0 cm)"
        )
    else:
        chart_df = df[["sample_seq", "water_level_cm"]].set_index("sample_seq")
        chart_df["Warning (12.0 cm)"] = WARNING_LEVEL_CM
        chart_df["Danger (20.0 cm)"] = DANGER_LEVEL_CM
        st.line_chart(chart_df)

    with st.expander("Recent JSON Telemetry Log", expanded=False):
        display_cols = [
            "tick",
            "distance_cm",
            "water_level_cm",
            "V",
            "W",
            "D",
            "Q1",
            "Q0",
            "state",
            "buzzer",
        ]
        recent_df = df[display_cols].iloc[::-1].head(15)
        st.dataframe(recent_df, hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
# Presentation & Prerequisite Section Renderers (5-Tab Viva Navigation)
# ---------------------------------------------------------------------------
def render_navigation_bar() -> str:
    """Render styled horizontal pill navigation bar preserving simulation state."""
    st.markdown(
        """
<style>
section[data-testid="stMain"] div[data-testid="stRadio"] > div[role="radiogroup"] {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    padding: 0.45rem 0.55rem;
    border-radius: 0.75rem;
    background: rgba(148, 163, 184, 0.10);
    border: 1px solid rgba(148, 163, 184, 0.28);
    margin-bottom: 0.75rem;
}
section[data-testid="stMain"] div[data-testid="stRadio"] label {
    padding: 0.38rem 0.8rem;
    border-radius: 999px;
    border: 1px solid rgba(148, 163, 184, 0.35);
    background: rgba(255, 255, 255, 0.04);
    transition: all 0.15s ease;
    cursor: pointer;
}
section[data-testid="stMain"] div[data-testid="stRadio"] label:has(input:checked) {
    background: #0284c7;
    border-color: #0284c7;
    color: #ffffff;
    font-weight: 600;
}
section[data-testid="stMain"] div[data-testid="stRadio"] label:has(input:checked) p {
    color: #ffffff;
}
</style>
        """,
        unsafe_allow_html=True,
    )
    selected = st.radio(
        "Dashboard Section",
        options=NAV_TABS,
        horizontal=True,
        label_visibility="collapsed",
        key="active_nav_tab",
    )
    return str(selected)


def render_module3_fsm_view(
    packet: dict[str, Any], preview_logic: dict[str, int] | None = None
) -> None:
    """Render Module 3: 8-row Truth Table, D-FF Equations, FSM Diagram & Waveform."""
    st.subheader("Module 3: Combinational Logic & 2-Bit D Flip-Flop FSM")
    comb = preview_logic if preview_logic is not None else packet

    # 1. Live Boolean Evaluator & D Flip-Flop Equations
    eq_col1, eq_col2, eq_col3 = st.columns([1.0, 1.0, 1.1])
    with eq_col1:
        st.markdown(
            f"""
<div style="padding:0.9rem 1rem; border-radius:0.6rem; border:1px solid #38bdf8; background:rgba(14,165,233,0.08);">
<div style="font-size:0.8rem; font-weight:700; color:#0284c7;">NEXT-STATE EQUATION D₁ (MSB)</div>
<div style="font-size:1.35rem; font-weight:800; font-family:monospace; margin:0.25rem 0;">D₁ = V' + D = {comb['D1']}</div>
<div style="font-size:0.85rem; opacity:0.9;">C++: <code>bool D1 = (!V) || D;</code><br/>Triggers on Danger (D=1) or Sensor Fault (V=0).</div>
</div>
            """,
            unsafe_allow_html=True,
        )
    with eq_col2:
        st.markdown(
            f"""
<div style="padding:0.9rem 1rem; border-radius:0.6rem; border:1px solid #f59e0b; background:rgba(245,158,11,0.08);">
<div style="font-size:0.8rem; font-weight:700; color:#d97706;">NEXT-STATE EQUATION D₀ (LSB)</div>
<div style="font-size:1.35rem; font-weight:800; font-family:monospace; margin:0.25rem 0;">D₀ = V' + (V·W·D') = {comb['D0']}</div>
<div style="font-size:0.85rem; opacity:0.9;">C++: <code>bool D0 = (!V) || (V &amp;&amp; W &amp;&amp; (!D));</code><br/>Triggers on Warning (W=1, D=0) or Sensor Fault (V=0).</div>
</div>
            """,
            unsafe_allow_html=True,
        )
    with eq_col3:
        st.markdown(
            f"""
<div style="padding:0.9rem 1rem; border-radius:0.6rem; border:1px solid #10b981; background:rgba(16,185,129,0.08);">
<div style="font-size:0.8rem; font-weight:700; color:#059669;">LIVE LATCHED STATE (Q₁ Q₀)</div>
<div style="font-size:1.35rem; font-weight:800; font-family:monospace; margin:0.25rem 0;">Q₁={packet['Q1']}  Q₀={packet['Q0']}  →  {packet['state']}</div>
<div style="font-size:0.85rem; opacity:0.9;">Inputs: <code>V={comb['V']}</code>, <code>W={comb['W']}</code>, <code>D={comb['D']}</code><br/>Latched cleanly on each 1 Hz rising clock edge.</div>
</div>
            """,
            unsafe_allow_html=True,
        )

    with st.expander("Why D Flip-Flops Were Chosen Over SR, JK, and T Flip-Flops", expanded=True):
        c_df1, c_df2, c_df3 = st.columns(3)
        c_df1.info("**No Forbidden State (vs. SR):** SR flip-flops enter an invalid/indeterminate state when `S=1, R=1`. D flip-flops have a single data input (`Q_next = D`), eliminating invalid input combinations.")
        c_df2.info("**No Race-Around / Toggle Risk (vs. JK & T):** JK (`J=K=1`) and T (`T=1`) toggle based on previous `Q`, whereas a D flip-flop deterministically stores the combinational next-state logic `(D₁, D₀)` every clock edge.")
        c_df3.info("**Direct Hardware-to-Firmware Mapping:** Each 1-second ESP32 sampling tick simulates the rising `CLK` edge (`Q1 = D1; Q0 = D0;`), matching the Report 2 circuit design 1:1.")

    # 2. Complete 8-Row Truth Table + 4-Case Reduced FSM Table
    st.markdown("#### Interactive 8-Row Binary Truth Table (`V, W, D` → `D₁, D₀` → `Q₁ Q₀`)")
    live_v, live_w, live_d = int(comb["V"]), int(comb["W"]), int(comb["D"])
    eight_rows = []
    for v_bit in (0, 1):
        for w_bit in (0, 1):
            for d_bit in (0, 1):
                d1_bit = 1 if ((not v_bit) or bool(d_bit)) else 0
                d0_bit = 1 if ((not v_bit) or (bool(v_bit) and bool(w_bit) and (not bool(d_bit)))) else 0
                st_name = state_name_from_bits(d1_bit, d0_bit)
                note = "Physical"
                if v_bit == 0 and (w_bit == 1 or d_bit == 1):
                    note = "V=0 overrides W,D (Don't-Care)"
                elif v_bit == 1 and w_bit == 0 and d_bit == 1:
                    note = "Impossible physically (20cm >= 12cm), safe via D₁=V'+D"
                is_match = (v_bit == live_v and w_bit == live_w and d_bit == live_d)
                eight_rows.append(
                    {
                        "V (Valid)": v_bit,
                        "W (≥12 cm)": w_bit,
                        "D (≥20 cm)": d_bit,
                        "D₁ = V'+D": d1_bit,
                        "D₀ = V'+V·W·D'": d0_bit,
                        "Next Q₁Q₀": f"{d1_bit}{d0_bit}",
                        "FSM State": st_name,
                        "Condition Note": note,
                        "Live": "ACTIVE" if is_match else "",
                    }
                )
    eight_df = pd.DataFrame(eight_rows)

    def highlight_eight_row(row: pd.Series) -> list[str]:
        if row["Live"] == "ACTIVE":
            return ["background-color: #dbeafe; font-weight: bold; color: #1e3a8a"] * len(row)
        return [""] * len(row)

    st.dataframe(
        eight_df.style.apply(highlight_eight_row, axis=1),
        hide_index=True,
        width="stretch",
    )

    # 3. Crisp SVG 4-State FSM Diagram & Clock Timing Waveform
    st.markdown("#### 4-State FSM Transition Diagram & Rising-Edge Timing Waveform")
    q_pair = f"{packet['Q1']}{packet['Q0']}"

    def ring(code: str) -> str:
        return 'stroke="#0ea5e9" stroke-width="4.5"' if q_pair == code else 'stroke="#334155" stroke-width="2"'

    fsm_svg = (
        '<div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:12px;">'
        '<svg viewBox="0 0 860 285" width="100%" xmlns="http://www.w3.org/2000/svg" style="font-family:system-ui,sans-serif;">'
        '<defs>'
        '<marker id="arrowCyan" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
        '<path d="M0,0 L8,4 L0,8 Z" fill="#94a3b8"/>'
        '</marker>'
        '<marker id="arrowRed" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
        '<path d="M0,0 L8,4 L0,8 Z" fill="#f87171"/>'
        '</marker>'
        '</defs>'
        '<text x="20" y="24" fill="#e2e8f0" font-size="14" font-weight="700">2-Bit D Flip-Flop State Transition Diagram (CLK = 1 Hz)</text>'
        # Transition arrows
        '<line x1="200" y1="92" x2="365" y2="92" stroke="#94a3b8" stroke-width="2" marker-end="url(#arrowCyan)"/>'
        '<text x="235" y="82" fill="#fbbf24" font-size="11" font-weight="600">V=1, W=1, D=0</text>'
        '<path d="M365,118 Q282,148 200,118" fill="none" stroke="#94a3b8" stroke-width="1.8" marker-end="url(#arrowCyan)"/>'
        '<text x="234" y="146" fill="#4ade80" font-size="11">V=1, W=0, D=0</text>'
        '<line x1="478" y1="92" x2="645" y2="92" stroke="#94a3b8" stroke-width="2" marker-end="url(#arrowCyan)"/>'
        '<text x="515" y="82" fill="#f87171" font-size="11" font-weight="600">V=1, D=1</text>'
        '<path d="M645,118 Q562,148 478,118" fill="none" stroke="#94a3b8" stroke-width="1.8" marker-end="url(#arrowCyan)"/>'
        '<text x="515" y="146" fill="#fbbf24" font-size="11">V=1, W=1, D=0</text>'
        # Fault arrows from all states to SENSOR FAULT (11)
        '<path d="M168,142 Q240,228 364,228" fill="none" stroke="#f87171" stroke-width="1.8" stroke-dasharray="5,4" marker-end="url(#arrowRed)"/>'
        '<line x1="422" y1="148" x2="422" y2="178" stroke="#f87171" stroke-width="1.8" stroke-dasharray="5,4" marker-end="url(#arrowRed)"/>'
        '<path d="M675,142 Q600,228 480,228" fill="none" stroke="#f87171" stroke-width="1.8" stroke-dasharray="5,4" marker-end="url(#arrowRed)"/>'
        '<text x="386" y="168" fill="#fca5a5" font-size="11" font-weight="600">Any State: V = 0 (Fault)</text>'
        # 4 State Circles
        f'<circle cx="145" cy="100" r="52" fill="#064e3b" {ring("00")}/>'
        '<text x="145" y="94" text-anchor="middle" fill="#dcfce7" font-size="14" font-weight="800">SAFE</text>'
        '<text x="145" y="112" text-anchor="middle" fill="#86efac" font-size="12" font-family="monospace">Q₁Q₀ = 00</text>'
        '<text x="145" y="128" text-anchor="middle" fill="#a7f3d0" font-size="10">Green LED</text>'
        f'<circle cx="422" cy="100" r="52" fill="#78350f" {ring("01")}/>'
        '<text x="422" y="94" text-anchor="middle" fill="#fef3c7" font-size="14" font-weight="800">WARNING</text>'
        '<text x="422" y="112" text-anchor="middle" fill="#fde68a" font-size="12" font-family="monospace">Q₁Q₀ = 01</text>'
        '<text x="422" y="128" text-anchor="middle" fill="#fcd34d" font-size="10">Yellow LED</text>'
        f'<circle cx="700" cy="100" r="52" fill="#7f1d1d" {ring("10")}/>'
        '<text x="700" y="94" text-anchor="middle" fill="#fee2e2" font-size="14" font-weight="800">DANGER</text>'
        '<text x="700" y="112" text-anchor="middle" fill="#fca5a5" font-size="12" font-family="monospace">Q₁Q₀ = 10</text>'
        '<text x="700" y="128" text-anchor="middle" fill="#fecaca" font-size="10">Red + Buzzer</text>'
        f'<circle cx="422" cy="230" r="48" fill="#881337" {ring("11")}/>'
        '<text x="422" y="224" text-anchor="middle" fill="#fce7f3" font-size="12" font-weight="800">SENSOR FAULT</text>'
        '<text x="422" y="241" text-anchor="middle" fill="#fbcfe8" font-size="12" font-family="monospace">Q₁Q₀ = 11</text>'
        '<text x="422" y="256" text-anchor="middle" fill="#f9a8d4" font-size="10">500ms Blink + Beep</text>'
        '</svg>'
        '</div>'
    )

    timing_svg = (
        '<div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:12px;margin-top:10px;">'
        '<svg viewBox="0 0 860 210" width="100%" xmlns="http://www.w3.org/2000/svg" style="font-family:monospace;">'
        '<text x="20" y="22" fill="#e2e8f0" font-size="13" font-weight="700" font-family="system-ui,sans-serif">Sample Rising-Edge Clock Timing Diagram (SAFE 00 → WARNING 01 → DANGER 10 → FAULT 11)</text>'
        # Vertical dashed rising clock guides
        '<line x1="170" y1="32" x2="170" y2="195" stroke="#334155" stroke-dasharray="3,3"/>'
        '<line x1="330" y1="32" x2="330" y2="195" stroke="#334155" stroke-dasharray="3,3"/>'
        '<line x1="490" y1="32" x2="490" y2="195" stroke="#334155" stroke-dasharray="3,3"/>'
        '<line x1="650" y1="32" x2="650" y2="195" stroke="#334155" stroke-dasharray="3,3"/>'
        # Labels
        '<text x="20" y="58" fill="#38bdf8" font-size="12" font-weight="700">CLK (1 Hz)</text>'
        '<text x="20" y="98" fill="#a78bfa" font-size="12" font-weight="700">SAMPLE</text>'
        '<text x="20" y="138" fill="#f87171" font-size="12" font-weight="700">Q₁ (MSB)</text>'
        '<text x="20" y="178" fill="#fbbf24" font-size="12" font-weight="700">Q₀ (LSB)</text>'
        # CLK waveform
        '<polyline points="110,64 170,64 170,40 250,40 250,64 330,64 330,40 410,40 410,64 490,64 490,40 570,40 570,64 650,64 650,40 730,40 730,64 820,64" fill="none" stroke="#38bdf8" stroke-width="2.2"/>'
        # SAMPLE pulse
        '<polyline points="110,104 170,104 170,82 195,82 195,104 330,104 330,82 355,82 355,104 490,104 490,82 515,82 515,104 650,104 650,82 675,82 675,104 820,104" fill="none" stroke="#a78bfa" stroke-width="2.2"/>'
        # Q1: 0 (SAFE), 0 (WARNING), 1 (DANGER), 1 (FAULT)
        '<polyline points="110,144 490,144 490,120 820,120" fill="none" stroke="#f87171" stroke-width="2.5"/>'
        # Q0: 0 (SAFE), 1 (WARNING), 0 (DANGER), 1 (FAULT)
        '<polyline points="110,184 330,184 330,160 490,160 490,184 650,184 650,160 820,160" fill="none" stroke="#fbbf24" stroke-width="2.5"/>'
        # Annotations
        '<text x="215" y="198" fill="#4ade80" font-size="11">SAFE (00)</text>'
        '<text x="368" y="198" fill="#fbbf24" font-size="11">WARNING (01)</text>'
        '<text x="530" y="198" fill="#f87171" font-size="11">DANGER (10)</text>'
        '<text x="695" y="198" fill="#f472b6" font-size="11">FAULT (11)</text>'
        '</svg>'
        '</div>'
    )
    st.markdown(fsm_svg, unsafe_allow_html=True)
    st.markdown(timing_svg, unsafe_allow_html=True)


def render_module4_counters_memory_view(packet: dict[str, Any]) -> None:
    """Render Module 4: 4-Bit MOD-16 Counter LEDs, Register Map & ESP32 Memory."""
    st.subheader("Module 4: 4-Bit MOD-16 Counter, Registers & ESP32 Memory")

    tick = int(packet["tick"]) % 16
    bin_str = f"{tick:04b}"

    # 1. Visual 4-Bit Binary LED Register (B3 B2 B1 B0)
    st.markdown("#### 4-Bit MOD-16 Sampling Counter (`0–15`, wraps via `(sampleCount + 1) % 16`)")
    led_cells = []
    weights = [8, 4, 2, 1]
    for idx, bit_char in enumerate(bin_str):
        bit_name = f"B{3 - idx}"
        is_one = bit_char == "1"
        bg = "#10b981" if is_one else "#1e293b"
        border = "#34d399" if is_one else "#475569"
        glow = "box-shadow:0 0 16px rgba(16,185,129,0.75);" if is_one else ""
        text_col = "#022c22" if is_one else "#94a3b8"
        led_cells.append(
            f'<div style="text-align:center;padding:0.75rem 1rem;border-radius:0.75rem;'
            f'border:1px solid #334155;background:#0f172a;min-width:95px;">'
            f'<div style="font-size:0.75rem;color:#94a3b8;font-weight:700;">{bit_name} (2^{3 - idx} = {weights[idx]})</div>'
            f'<div style="width:38px;height:38px;border-radius:50%;margin:0.5rem auto;'
            f'background:{bg};border:2px solid {border};{glow}display:flex;align-items:center;'
            f'justify-content:center;font-weight:800;font-family:monospace;color:{text_col};">{bit_char}</div>'
            f'<div style="font-size:0.78rem;color:#cbd5e1;">{"HIGH (1)" if is_one else "LOW (0)"}</div>'
            f'</div>'
        )

    counter_html = (
        '<div style="display:flex;flex-wrap:wrap;gap:0.85rem;align-items:center;'
        'padding:1rem;border-radius:0.75rem;background:rgba(15,23,42,0.75);border:1px solid #334155;">'
        + "".join(led_cells)
        + f'<div style="margin-left:auto;padding:0.6rem 1.1rem;border-radius:0.6rem;background:#1e293b;border:1px solid #475569;">'
        f'<div style="font-size:0.75rem;color:#94a3b8;font-weight:700;">DECIMAL / BINARY / HEX</div>'
        f'<div style="font-size:1.55rem;font-weight:800;font-family:monospace;color:#38bdf8;">'
        f'{tick:02d} / 15 &nbsp;|&nbsp; {bin_str} &nbsp;|&nbsp; 0x{tick:X}'
        f'</div></div></div>'
    )
    st.markdown(counter_html, unsafe_allow_html=True)

    # 2. Internal ESP32 Register Map (SystemRegisters Struct)
    st.markdown("#### Internal ESP32 Register Map (`struct SystemRegisters`)")
    q1, q0 = int(packet["Q1"]), int(packet["Q0"])
    state_reg = (q1 << 1) | q0
    green_on = 1 if state_reg == 0b00 else 0
    yellow_on = 1 if state_reg == 0b01 else 0
    red_on = 1 if state_reg in (0b10, 0b11) else 0
    buzzer_on = int(packet["buzzer"])
    out_mask = (buzzer_on << 3) | (red_on << 2) | (yellow_on << 1) | green_on

    r1, r2, r3 = st.columns(3)
    with r1:
        lvl_disp = f"{packet['water_level_cm']:.1f} cm" if packet["V"] == 1 else "0.0 cm (ERR)"
        st.markdown(
            f"""
<div style="padding:0.9rem 1rem;border-radius:0.6rem;border:1px solid #38bdf8;background:rgba(14,165,233,0.08);">
<div style="font-size:0.78rem;font-weight:700;color:#0284c7;">SENSOR DATA REGISTER</div>
<div style="font-size:1.25rem;font-weight:800;font-family:monospace;margin:0.2rem 0;">sensorDataReg = {lvl_disp}</div>
<div style="font-size:0.84rem;">Type: <code>float</code> (32-bit)<br/>Air gap <code>distance_cm = {packet['distance_cm']:.1f} cm</code></div>
</div>
            """,
            unsafe_allow_html=True,
        )
    with r2:
        st.markdown(
            f"""
<div style="padding:0.9rem 1rem;border-radius:0.6rem;border:1px solid #a855f7;background:rgba(168,85,247,0.08);">
<div style="font-size:0.78rem;font-weight:700;color:#9333ea;">2-BIT STATE REGISTER</div>
<div style="font-size:1.25rem;font-weight:800;font-family:monospace;margin:0.2rem 0;">stateReg = 0b{q1}{q0} (dec {state_reg})</div>
<div style="font-size:0.84rem;">Type: <code>uint8_t</code> <code>(Q1 &lt;&lt; 1) | Q0</code><br/>Active FSM State: <strong>{packet['state']}</strong></div>
</div>
            """,
            unsafe_allow_html=True,
        )
    with r3:
        st.markdown(
            f"""
<div style="padding:0.9rem 1rem;border-radius:0.6rem;border:1px solid #10b981;background:rgba(16,185,129,0.08);">
<div style="font-size:0.78rem;font-weight:700;color:#059669;">OUTPUT / STATUS REGISTER</div>
<div style="font-size:1.25rem;font-weight:800;font-family:monospace;margin:0.2rem 0;">outputStatusReg = 0b{out_mask:04b}</div>
<div style="font-size:0.84rem;">Bit 3 (Buz): <code>{buzzer_on}</code> | Bit 2 (Red): <code>{red_on}</code><br/>Bit 1 (Yel): <code>{yellow_on}</code> | Bit 0 (Grn): <code>{green_on}</code></div>
</div>
            """,
            unsafe_allow_html=True,
        )

    reg_table = pd.DataFrame(
        [
            {"Register Field": "sensorDataReg", "C++ Type": "float (32-bit)", "Current Value": lvl_disp, "Purpose": "Stores latest water level (30.0 - d) cm"},
            {"Register Field": "stateReg", "C++ Type": "uint8_t (2-bit)", "Current Value": f"0b{q1}{q0} ({packet['state']})", "Purpose": "Holds latched D flip-flop outputs (Q1 << 1) | Q0"},
            {"Register Field": "outputStatusReg", "C++ Type": "uint8_t (4-bit mask)", "Current Value": f"0b{out_mask:04b} (0x{out_mask:X})", "Purpose": "Bitmask for Green (b0), Yellow (b1), Red (b2), Buzzer (b3)"},
            {"Register Field": "sampleCount", "C++ Type": "uint8_t (4-bit MOD-16)", "Current Value": f"{tick:02d} (0b{bin_str})", "Purpose": "Modulo-16 sampling cycle counter (0 to 15)"},
        ]
    )
    st.dataframe(reg_table, hide_index=True, width="stretch")

    # 3. ESP32 Memory Organization
    st.markdown("#### ESP32 Memory Organization (Firmware & Runtime Mapping)")
    mem_df = pd.DataFrame(
        [
            {
                "Memory Type": "Boot ROM",
                "Volatility": "Non-Volatile",
                "Access": "Read-Only (Factory Mask)",
                "Role in Smart Flood System": "Executes first-stage ESP32 bootloader on power-up before handing control to Flash firmware.",
            },
            {
                "Memory Type": "Flash Memory",
                "Volatility": "Non-Volatile",
                "Access": "Read / Programmed via USB",
                "Role in Smart Flood System": "Stores compiled smart_flood_esp32.ino binary, pin constants, thresholds (12.0 cm, 20.0 cm, 30.0 cm), and JSON format strings.",
            },
            {
                "Memory Type": "SRAM (DRAM / IRAM)",
                "Volatility": "Volatile (Cleared on Reset)",
                "Access": "High-Speed Read / Write",
                "Role in Smart Flood System": "Holds runtime Q1/Q0 flip-flop bits, sampleCount, SystemRegisters struct, millis() timers, and prevLcdRow0/1 buffers.",
            },
        ]
    )
    st.dataframe(mem_df, hide_index=True, width="stretch")


def render_hardware_wokwi_view() -> None:
    """Render Hardware Block Diagram, Breadboard/Wokwi Pinout Table & Testing Guide."""
    st.subheader("Hardware & Wokwi Simulation Architecture")

    st.markdown("#### End-to-End System Block Diagram")
    block_svg = (
        '<div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:14px;">'
        '<svg viewBox="0 0 920 220" width="100%" xmlns="http://www.w3.org/2000/svg" style="font-family:system-ui,sans-serif;">'
        '<defs>'
        '<marker id="hwArrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
        '<path d="M0,0 L8,4 L0,8 Z" fill="#38bdf8"/>'
        '</marker>'
        '</defs>'
        # Input Sensor Box
        '<rect x="18" y="62" width="190" height="96" rx="10" fill="#1e3a8a" stroke="#60a5fa" stroke-width="2"/>'
        '<text x="113" y="92" text-anchor="middle" fill="#eff6ff" font-size="13" font-weight="800">HC-SR04 Ultrasonic</text>'
        '<text x="113" y="112" text-anchor="middle" fill="#bfdbfe" font-size="11">TRIG: GPIO 5 | ECHO: GPIO 18</text>'
        '<text x="113" y="132" text-anchor="middle" fill="#93c5fd" font-size="11">Measures air gap d (cm)</text>'
        '<text x="113" y="148" text-anchor="middle" fill="#93c5fd" font-size="10">Tank Height = 30.0 cm</text>'
        # Arrow Sensor -> ESP32
        '<line x1="208" y1="110" x2="265" y2="110" stroke="#38bdf8" stroke-width="2.5" marker-end="url(#hwArrow)"/>'
        # ESP32 Controller Box
        '<rect x="268" y="34" width="265" height="152" rx="12" fill="#0f766e" stroke="#2dd4bf" stroke-width="2.2"/>'
        '<text x="400" y="64" text-anchor="middle" fill="#f0fdfa" font-size="14" font-weight="800">ESP32 DevKit v1</text>'
        '<text x="400" y="84" text-anchor="middle" fill="#99f6e4" font-size="11">(board-esp32-devkit-c-v4)</text>'
        '<rect x="284" y="96" width="233" height="76" rx="8" fill="#134e4a" stroke="#5eead4" stroke-width="1"/>'
        '<text x="400" y="115" text-anchor="middle" fill="#ccfbf1" font-size="11" font-weight="700">1 Hz Clock Pipeline:</text>'
        '<text x="400" y="133" text-anchor="middle" fill="#99f6e4" font-size="11">1. Flags V, W, D → D₁, D₀</text>'
        '<text x="400" y="149" text-anchor="middle" fill="#99f6e4" font-size="11">2. Latch Q₁Q₀ + MOD-16 Count</text>'
        '<text x="400" y="165" text-anchor="middle" fill="#99f6e4" font-size="11">3. SystemRegisters + I2C/UART</text>'
        # Output Arrows from ESP32
        '<line x1="533" y1="64" x2="598" y2="42" stroke="#38bdf8" stroke-width="2.2" marker-end="url(#hwArrow)"/>'
        '<line x1="533" y1="110" x2="598" y2="110" stroke="#38bdf8" stroke-width="2.2" marker-end="url(#hwArrow)"/>'
        '<line x1="533" y1="156" x2="598" y2="178" stroke="#38bdf8" stroke-width="2.2" marker-end="url(#hwArrow)"/>'
        # Output 1: LCD
        '<rect x="602" y="16" width="295" height="52" rx="8" fill="#064e3b" stroke="#34d399" stroke-width="1.8"/>'
        '<text x="750" y="38" text-anchor="middle" fill="#d1fae5" font-size="12" font-weight="800">16x2 I2C LCD (0x27)</text>'
        '<text x="750" y="56" text-anchor="middle" fill="#6ee7b7" font-size="11">SDA: GPIO 21 | SCL: GPIO 22</text>'
        # Output 2: LEDs + Buzzer
        '<rect x="602" y="82" width="295" height="56" rx="8" fill="#78350f" stroke="#fbbf24" stroke-width="1.8"/>'
        '<text x="750" y="104" text-anchor="middle" fill="#fef3c7" font-size="12" font-weight="800">LEDs (220 Ω) &amp; Piezo Buzzer</text>'
        '<text x="750" y="123" text-anchor="middle" fill="#fde68a" font-size="11">G:25 | Y:26 | R:27 | Buzzer: GPIO 14</text>'
        # Output 3: Streamlit Dashboard
        '<rect x="602" y="150" width="295" height="54" rx="8" fill="#1e293b" stroke="#38bdf8" stroke-width="1.8"/>'
        '<text x="750" y="172" text-anchor="middle" fill="#f8fafc" font-size="12" font-weight="800">Streamlit IoT Dashboard</text>'
        '<text x="750" y="190" text-anchor="middle" fill="#7dd3fc" font-size="11">USB Serial JSON @ 115200 baud</text>'
        '</svg>'
        '</div>'
    )
    st.markdown(block_svg, unsafe_allow_html=True)

    st.markdown("#### Complete Breadboard & Wokwi Pinout Table")
    pinout_df = pd.DataFrame(
        [
            {"Component": "ESP32 DevKit v1", "Wokwi Part ID": "board-esp32-devkit-c-v4", "ESP32 Pin": "USB / 5V & GND", "Functional Role": "Executes FSM, Boolean logic, MOD-16 counter, LCD, and serial JSON"},
            {"Component": "HC-SR04 Ultrasonic Sensor", "Wokwi Part ID": "wokwi-hc-sr04", "ESP32 Pin": "TRIG: GPIO 5 | ECHO: GPIO 18", "Functional Role": "Measures air gap d (cm); waterLevel = 30.0 - d (valid 2.0 <= d <= 30.0)"},
            {"Component": "16x2 I2C LCD (0x27)", "Wokwi Part ID": "wokwi-lcd1602 (i2c)", "ESP32 Pin": "SDA: GPIO 21 | SCL: GPIO 22", "Functional Role": "Non-flickering display of water level, MOD-16 count, state, and Q1Q0"},
            {"Component": "Safe LED (Green + 220 Ω)", "Wokwi Part ID": "wokwi-led (green)", "ESP32 Pin": "GPIO 25", "Functional Role": "ON during SAFE (00) state"},
            {"Component": "Warning LED (Yellow + 220 Ω)", "Wokwi Part ID": "wokwi-led (yellow)", "ESP32 Pin": "GPIO 26", "Functional Role": "ON during WARNING (01) state"},
            {"Component": "Danger / Fault LED (Red + 220 Ω)", "Wokwi Part ID": "wokwi-led (red)", "ESP32 Pin": "GPIO 27", "Functional Role": "Solid ON in DANGER (10); blinking 500 ms in SENSOR FAULT (11)"},
            {"Component": "Alert Buzzer", "Wokwi Part ID": "wokwi-buzzer", "ESP32 Pin": "GPIO 14", "Functional Role": "Continuous 2 kHz tone in DANGER (10); short pulse in SENSOR FAULT (11)"},
        ]
    )
    st.dataframe(pinout_df, hide_index=True, width="stretch")

    st.markdown("#### Quick Wokwi Simulation Testing Steps")
    w1, w2 = st.columns(2)
    with w1:
        st.info(
            "**1. Launch Simulation (Wokwi Web or VS Code)**\n"
            "- **VS Code:** Run `pio run` (`platformio.ini`), open `wokwi/diagram.json`, then run **F1 → Wokwi: Start Simulator**.\n"
            "- **Web (`wokwi.com`):** Paste `firmware/smart_flood_esp32.ino`, `wokwi/diagram.json`, and add library `LiquidCrystal I2C`."
        )
    with w2:
        st.success(
            "**2. HC-SR04 Distance Test Points (`30.0 cm` Tank)**\n"
            "- `18.1–30.0 cm` air gap (`0.0–11.9 cm` water) → **SAFE (00)**\n"
            "- `10.1–18.0 cm` air gap (`12.0–19.9 cm` water) → **WARNING (01)**\n"
            "- `2.0–10.0 cm` air gap (`20.0–28.0 cm` water) → **DANGER (10)**\n"
            "- `< 2.0 cm` or `> 30.0 cm` air gap → **SENSOR FAULT (11)**"
        )


def render_project_team_view() -> None:
    """Render Capstone Overview, SDG Impact Cards & Team B12 Contribution Table."""
    st.subheader("Project Overview & Group B12")

    ov1, ov2, ov3 = st.columns(3)
    with ov1:
        st.markdown(
            """
<div style="padding:1rem;border-radius:0.65rem;border:1px solid #38bdf8;background:rgba(14,165,233,0.08);height:100%;">
<div style="font-size:0.78rem;font-weight:700;color:#0284c7;">ACADEMIC METADATA</div>
<div style="font-size:1.15rem;font-weight:800;margin:0.25rem 0;">Smart Flood Monitoring System</div>
<div style="font-size:0.88rem;line-height:1.5;">
<strong>Course:</strong> Digital Electronics &amp; IoT Systems (<code>DEC0151</code>)<br/>
<strong>Institution:</strong> NIET Greater Noida<br/>
<strong>Team:</strong> Group B12<br/>
<strong>Faculty Mentor:</strong> Mr. Vishal Sharma
</div>
</div>
            """,
            unsafe_allow_html=True,
        )
    with ov2:
        st.markdown(
            """
<div style="padding:1rem;border-radius:0.65rem;border:1px solid #f59e0b;background:rgba(245,158,11,0.08);height:100%;">
<div style="font-size:0.78rem;font-weight:700;color:#d97706;">SDG 11: SUSTAINABLE CITIES</div>
<div style="font-size:1.15rem;font-weight:800;margin:0.25rem 0;">Resilient Urban Drainage &amp; Early Alert</div>
<div style="font-size:0.88rem;line-height:1.5;">
Continuously monitors urban storm channels and culverts using an ESP32 + HC-SR04 sensor, delivering instant visual (LCD + LEDs) and audible warnings before road flooding occurs.
</div>
</div>
            """,
            unsafe_allow_html=True,
        )
    with ov3:
        st.markdown(
            """
<div style="padding:1rem;border-radius:0.65rem;border:1px solid #10b981;background:rgba(16,185,129,0.08);height:100%;">
<div style="font-size:0.78rem;font-weight:700;color:#059669;">SDG 13: CLIMATE ACTION</div>
<div style="font-size:1.15rem;font-weight:800;margin:0.25rem 0;">Climate Hazard Preparedness</div>
<div style="font-size:0.88rem;line-height:1.5;">
Applies deterministic Module 3 &amp; 4 digital logic—including automatic <code>SENSOR FAULT (11)</code> detection—to ensure reliable flood telemetry during extreme cloudburst events.
</div>
</div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("#### Problem Statement & Engineering Approach")
    st.write(
        "Flash flooding and overflowing drainage channels demand low-cost, deterministic early-warning hardware. "
        "Our Group B12 capstone bridges core first-year Digital Electronics (`DEC0151`) concepts—combinational threshold "
        "comparators (`V, W, D`), a 2-bit D flip-flop Finite State Machine (`D1, D0 -> Q1 Q0`), a 4-bit MOD-16 sampling "
        "counter, and memory-mapped registers—with an ESP32 prototype, Wokwi digital circuit simulation, and this real-time "
        "Streamlit Digital Twin dashboard."
    )

    st.markdown("#### Group B12 Team Contribution Table (Progress Report II)")
    team_df = pd.DataFrame(
        [
            {"Student Name": "Subham Kumar Choudhary", "Roll Number": "0261CSIOT211", "Primary Role": "Circuit Analysis & Verification Lead"},
            {"Student Name": "Subham Yadav", "Roll Number": "0261CSIOT007", "Primary Role": "Number System & Boolean Logic Analyst"},
            {"Student Name": "Siddhant Kumar", "Roll Number": "0261CSIOT084", "Primary Role": "Logic Gate & Digital Circuit Designer"},
            {"Student Name": "Siddhi Omar", "Roll Number": "0261CSIOT135", "Primary Role": "Sequential Logic, Counters & Memory Lead"},
            {"Student Name": "Sneha Vishnoi", "Roll Number": "0261CSIOT171", "Primary Role": "Documentation & Module Coordinator"},
        ]
    )
    st.dataframe(team_df, hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
# Sidebar Callbacks & Main Application Entrypoint
# ---------------------------------------------------------------------------
def active_sim_water_level() -> float:
    """Return active reservoir level based on Hydraulic Physics vs Manual Lock mode."""
    sim_mode = st.session_state.get("sim_control_mode", SIM_MODE_PHYSICS)
    if sim_mode == SIM_MODE_PHYSICS:
        return float(st.session_state.get("physics_level_cm", 8.0))
    return float(st.session_state.get("sim_water_level", 8.0))


def handle_sim_mode_change() -> None:
    """Sync physics reservoir height and auto-tick state when switching sim modes."""
    sim_mode = st.session_state.get("sim_control_mode", SIM_MODE_PHYSICS)
    if sim_mode == SIM_MODE_PHYSICS:
        rain = float(st.session_state.get("sim_rainfall", 0))
        inflow = float(st.session_state.get("sim_inflow", 0))
        gate = float(st.session_state.get("sim_gate", 0))
        st.session_state.sim_auto_tick = (rain > 0 or inflow > 0 or gate > 0)
    else:
        st.session_state.physics_level_cm = float(st.session_state.get("sim_water_level", 8.0))
        st.session_state.sim_auto_tick = False


def handle_base_level_change() -> None:
    """Jump immediately to the Water Level slider setting and latch FSM."""
    new_lvl = float(st.session_state.get("sim_water_level", 8.0))
    st.session_state.physics_level_cm = new_lvl
    disconnect = bool(st.session_state.get("sim_sensor_disconnect", False))
    pkt = evaluate_simulator_tick(
        water_level_cm=new_lvl,
        sensor_disconnect=disconnect,
        tick=st.session_state.sim_tick,
    )
    st.session_state.sim_tick = (st.session_state.sim_tick + 1) % 16
    append_packet_to_history(pkt)
    st.session_state._last_tick_ts = time.monotonic()
    st.session_state._input_just_synced = True


def handle_flow_control_change() -> None:
    """Apply instant hydraulic reaction when Rainfall, Inflow, or Spillway Gate changes."""
    sim_mode = st.session_state.get("sim_control_mode", SIM_MODE_PHYSICS)
    rain = float(st.session_state.get("sim_rainfall", 0))
    inflow = float(st.session_state.get("sim_inflow", 0))
    gate = float(st.session_state.get("sim_gate", 0))

    if sim_mode == SIM_MODE_PHYSICS:
        if rain > 0 or inflow > 0 or gate > 0:
            st.session_state.sim_auto_tick = True
        water_level = compute_hydraulic_step_cm(
            current_level_cm=float(st.session_state.get("physics_level_cm", 8.0)),
            rainfall_mm_hr=rain,
            inflow_pct=inflow,
            gate_pct=gate,
        )
        st.session_state.physics_level_cm = water_level
    else:
        water_level = float(st.session_state.get("sim_water_level", 8.0))

    disconnect = bool(st.session_state.get("sim_sensor_disconnect", False))
    pkt = evaluate_simulator_tick(
        water_level_cm=water_level,
        sensor_disconnect=disconnect,
        tick=st.session_state.sim_tick,
    )
    st.session_state.sim_tick = (st.session_state.sim_tick + 1) % 16
    append_packet_to_history(pkt)
    st.session_state._last_tick_ts = time.monotonic()
    st.session_state._input_just_synced = True


def handle_input_change() -> None:
    """Automatically latch FSM state and append telemetry when sensor fault changes."""
    water_level = active_sim_water_level()
    disconnect = bool(st.session_state.get("sim_sensor_disconnect", False))
    pkt = evaluate_simulator_tick(
        water_level_cm=water_level,
        sensor_disconnect=disconnect,
        tick=st.session_state.sim_tick,
    )
    st.session_state.sim_tick = (st.session_state.sim_tick + 1) % 16
    append_packet_to_history(pkt)
    st.session_state._last_tick_ts = time.monotonic()
    st.session_state._input_just_synced = True


def handle_reset() -> None:
    """Reset MOD-16 counter, rolling history, and auto-tick before widget render."""
    st.session_state.sim_auto_tick = False
    st.session_state._input_just_synced = False
    base_lvl = float(st.session_state.get("sim_water_level", 8.0))
    st.session_state.physics_level_cm = base_lvl
    disconnect = bool(st.session_state.get("sim_sensor_disconnect", False))
    initial = evaluate_simulator_tick(base_lvl, disconnect, tick=0)
    st.session_state.sim_tick = 1
    st.session_state.sample_seq = 1
    st.session_state.latest_packet = initial
    st.session_state.history = [{**initial, "sample_seq": 1}]


def render_audio_alert_bar(state: str, sound_enabled: bool) -> None:
    """Render persistent WAV + Web Audio buzzer alert bar outside 1 Hz fragment."""
    st.session_state._audio_rendered_state = state
    danger_b64 = load_wav_base64("danger_beep.wav")
    fault_b64 = load_wav_base64("fault_beep.wav")

    active_b64 = ""
    if sound_enabled and state == "DANGER":
        active_b64 = danger_b64
        status_label = "DANGER ALARM ACTIVE — Playing beep-beep (danger_beep.wav)"
        bar_bg, bar_border, bar_text = "#7f1d1d", "#ef4444", "#fee2e2"
    elif sound_enabled and state == "SENSOR FAULT":
        active_b64 = fault_b64
        status_label = "SENSOR FAULT BEEP — Playing diagnostic pulse (fault_beep.wav)"
        bar_bg, bar_border, bar_text = "#881337", "#f43f5e", "#fce7f3"
    elif not sound_enabled:
        status_label = "Buzzer Audio Muted (Enable 'Buzzer Sound Alerts' in sidebar)"
        bar_bg, bar_border, bar_text = "#1e293b", "#475569", "#cbd5e1"
    else:
        status_label = "Buzzer Armed — Silent in SAFE / WARNING (Plays beep-beep in DANGER)"
        bar_bg, bar_border, bar_text = "#0f172a", "#334155", "#94a3b8"

    audio_src = f"data:audio/wav;base64,{active_b64}" if active_b64 else ""
    test_src = f"data:audio/wav;base64,{danger_b64}" if danger_b64 else ""

    html = f"""
<div style="display:flex;align-items:center;justify-content:space-between;gap:12px;
background:{bar_bg};border:1px solid {bar_border};color:{bar_text};
padding:8px 14px;border-radius:8px;font-family:system-ui,sans-serif;font-size:13px;">
  <div style="font-weight:700;">🔊 {status_label}</div>
  <div style="display:flex;align-items:center;gap:8px;">
    <button id="testBeepBtn" style="background:#0284c7;color:#fff;border:none;
    border-radius:6px;padding:5px 11px;font-size:12px;font-weight:700;cursor:pointer;">
      Enable / Test Beep
    </button>
    <span id="audioHint" style="font-size:11px;opacity:0.85;"></span>
  </div>
  <audio id="alarmAudio" {"autoplay loop" if active_b64 else ""} src="{audio_src}"></audio>
</div>
<script>
(() => {{
  const audioEl = document.getElementById("alarmAudio");
  const btn = document.getElementById("testBeepBtn");
  const hint = document.getElementById("audioHint");
  const hasAlert = {json.dumps(bool(active_b64))};
  const testUri = {json.dumps(test_src)};

  function playBeepFallback() {{
    try {{
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      const now = ctx.currentTime;
      [0, 0.22].forEach((offset) => {{
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "square";
        osc.frequency.value = 2000;
        gain.gain.setValueAtTime(0.12, now + offset);
        gain.gain.exponentialRampToValueAtTime(0.001, now + offset + 0.14);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + offset);
        osc.stop(now + offset + 0.14);
      }});
    }} catch (e) {{}}
  }}

  if (hasAlert && audioEl) {{
    audioEl.volume = 0.85;
    const p = audioEl.play();
    if (p !== undefined) {{
      p.then(() => {{
        hint.textContent = "Playing";
      }}).catch(() => {{
        hint.textContent = "Click 'Enable / Test Beep' to unlock browser audio";
      }});
    }}
  }}

  btn.addEventListener("click", () => {{
    if (hasAlert && audioEl) {{
      audioEl.play().then(() => {{ hint.textContent = "Playing"; }}).catch(() => {{ playBeepFallback(); }});
    }} else if (testUri) {{
      const testAudio = new Audio(testUri);
      testAudio.volume = 0.8;
      testAudio.play().then(() => {{ hint.textContent = "Unlocked"; }}).catch(() => {{ playBeepFallback(); }});
    }} else {{
      playBeepFallback();
    }}
  }});
}})();
</script>
"""
    components.html(html, height=52, scrolling=False)


def render_active_tab_content(
    active_tab: str,
    latest_packet: dict[str, Any],
    true_water_level_cm: float,
    rainfall_mm_hr: float,
    inflow_pct: float,
    gate_pct: float,
    preview_logic: dict[str, int] | None,
) -> None:
    """Render whichever of the 5 clickable sections is currently active."""
    if active_tab == NAV_LIVE_SIM:
        render_status_banner(latest_packet)
        in_rate, out_rate, net_rate = hydraulic_flow_breakdown(
            true_water_level_cm, rainfall_mm_hr, inflow_pct, gate_pct
        )
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Live Reservoir Level", f"{true_water_level_cm:.1f} cm", f"{net_rate:+.2f} cm/s")
        m2.metric("Rain + Upstream Inflow", f"+{in_rate:.2f} cm/s", weather_preset_label(rainfall_mm_hr))
        m3.metric("Spillway Gate Outflow", f"-{out_rate:.2f} cm/s", f"Gate {int(gate_pct)}% open")
        m4.metric("MOD-16 Sample Count", f"{int(latest_packet['tick']):02d} / 15", f"Bin {int(latest_packet['tick']):04b}")

        render_dam_digital_twin(
            packet=latest_packet,
            true_water_level_cm=true_water_level_cm,
            rainfall_mm_hr=rainfall_mm_hr,
            inflow_pct=inflow_pct,
            gate_pct=gate_pct,
            weather_label=weather_preset_label(rainfall_mm_hr),
        )
        st.divider()
        render_digital_logic_inspector(latest_packet, preview_logic=preview_logic)
        st.divider()
        render_telemetry_chart(st.session_state.history)
    elif active_tab == NAV_DIGITAL_LOGIC:
        render_status_banner(latest_packet)
        st.divider()
        render_module3_fsm_view(latest_packet, preview_logic=preview_logic)
    elif active_tab == NAV_COUNTERS_MEM:
        render_status_banner(latest_packet)
        st.divider()
        render_module4_counters_memory_view(latest_packet)
    elif active_tab == NAV_HARDWARE_WOKWI:
        render_hardware_wokwi_view()
    elif active_tab == NAV_PROJECT_TEAM:
        render_project_team_view()


@st.fragment(run_every=1.0)
def run_live_sim_fragment(
    active_tab: str,
    sim_control_mode: str,
    rainfall_mm_hr: float,
    inflow_pct: float,
    gate_pct: float,
    sensor_disconnect: bool,
    step_triggered: bool,
) -> None:
    """Non-blocking 1 Hz simulation fragment (no time.sleep UI lag)."""
    just_synced = st.session_state.pop("_input_just_synced", False)
    auto_tick = bool(st.session_state.get("sim_auto_tick", False))
    elapsed = time.monotonic() - float(st.session_state.get("_last_tick_ts", 0.0))

    if not just_synced and (step_triggered or (auto_tick and elapsed >= 0.90)):
        if sim_control_mode == SIM_MODE_PHYSICS:
            water_level_cm = compute_hydraulic_step_cm(
                current_level_cm=float(st.session_state.physics_level_cm),
                rainfall_mm_hr=rainfall_mm_hr,
                inflow_pct=inflow_pct,
                gate_pct=gate_pct,
            )
            st.session_state.physics_level_cm = water_level_cm
        else:
            water_level_cm = float(st.session_state.get("sim_water_level", 8.0))

        pkt = evaluate_simulator_tick(
            water_level_cm=water_level_cm,
            sensor_disconnect=sensor_disconnect,
            tick=st.session_state.sim_tick,
        )
        st.session_state.sim_tick = (st.session_state.sim_tick + 1) % 16
        append_packet_to_history(pkt)
        st.session_state._last_tick_ts = time.monotonic()

        # If FSM state crossed a boundary during background tick, refresh outer Audio Bar immediately
        if pkt["state"] != st.session_state.get("_audio_rendered_state"):
            st.rerun()

    true_level = active_sim_water_level()
    latest_packet = st.session_state.latest_packet
    preview_logic = compute_combinational_and_next_state(true_level, sensor_disconnect)
    render_active_tab_content(
        active_tab=active_tab,
        latest_packet=latest_packet,
        true_water_level_cm=true_level,
        rainfall_mm_hr=rainfall_mm_hr,
        inflow_pct=inflow_pct,
        gate_pct=gate_pct,
        preview_logic=preview_logic,
    )


@st.fragment(run_every=0.5)
def run_live_serial_fragment(active_tab: str) -> None:
    """Non-blocking 2 Hz ESP32 serial telemetry fragment."""
    poll_serial_packets()
    latest_packet = st.session_state.latest_packet
    if latest_packet["state"] != st.session_state.get("_audio_rendered_state"):
        st.rerun()
    render_active_tab_content(
        active_tab=active_tab,
        latest_packet=latest_packet,
        true_water_level_cm=float(latest_packet["water_level_cm"]),
        rainfall_mm_hr=0.0,
        inflow_pct=0.0,
        gate_pct=0.0,
        preview_logic=None,
    )


def main() -> None:
    st.set_page_config(
        page_title="Smart Flood Monitoring System | Group B12",
        page_icon="🌊",
        layout="wide",
    )
    init_session_state()

    st.title("Smart Flood Monitoring System — Live & Digital Logic Dashboard")
    st.caption(
        "Course: Digital Electronics and IoT Systems (DEC0151) | NIET Greater Noida | "
        "Group B12 | Faculty Mentor: Mr. Vishal Sharma"
    )
    active_tab = render_navigation_bar()

    rainfall_mm_hr = 0.0
    inflow_pct = 0.0
    gate_pct = 0.0
    sensor_disconnect = False
    step_clicked = False
    sim_control_mode = SIM_MODE_PHYSICS

    with st.sidebar:
        st.header("Operating Mode")
        mode = st.radio(
            "Select Mode",
            options=[
                "Interactive Viva Simulator (Default)",
                "Live Serial Monitor (ESP32)",
            ],
            index=0,
            key="operating_mode",
        )
        sound_enabled = st.toggle(
            "🔊 Buzzer Sound Alerts",
            value=True,
            key="sim_sound_enabled",
            help="Plays beep-beep WAV alarm in DANGER (10) and short beep in SENSOR FAULT (11).",
        )
        st.divider()

        if mode == "Interactive Viva Simulator (Default)":
            if st.session_state.serial_conn is not None:
                close_serial_connection()

            st.subheader("Simulation Mode")
            sim_control_mode = st.radio(
                "Control Method",
                options=[SIM_MODE_PHYSICS, SIM_MODE_MANUAL],
                index=0,
                key="sim_control_mode",
                on_change=handle_sim_mode_change,
                help="Hydraulic + Slider reacts live to Rain, Inflow & Gate; Manual Lock freezes at slider level.",
            )

            st.slider(
                "Set Water Level (cm)",
                min_value=0.0,
                max_value=TANK_HEIGHT_CM,
                value=8.0,
                step=0.5,
                key="sim_water_level",
                on_change=handle_base_level_change,
                help="Jump immediately to any tank height (0.0 to 30.0 cm).",
            )

            st.subheader("Environmental & Dam Controls")
            rainfall_mm_hr = float(
                st.slider(
                    "Rainfall Intensity (mm/hr)",
                    min_value=0,
                    max_value=100,
                    value=0,
                    step=5,
                    key="sim_rainfall",
                    on_change=handle_flow_control_change,
                )
            )
            st.caption(f"Weather: **{weather_preset_label(rainfall_mm_hr)}**")

            inflow_pct = float(
                st.slider(
                    "Upstream River Inflow (%)",
                    min_value=0,
                    max_value=100,
                    value=0,
                    step=5,
                    key="sim_inflow",
                    on_change=handle_flow_control_change,
                )
            )
            gate_pct = float(
                st.slider(
                    "Spillway Gate Opening (%)",
                    min_value=0,
                    max_value=100,
                    value=0,
                    step=5,
                    key="sim_gate",
                    on_change=handle_flow_control_change,
                )
            )

            sensor_disconnect = bool(
                st.toggle(
                    "Simulate Sensor Fault (V=0)",
                    value=False,
                    key="sim_sensor_disconnect",
                    on_change=handle_input_change,
                    help="Valid HC-SR04 (V=1) when OFF; Sensor Fault (V=0) when ON.",
                )
            )
            st.caption(
                f"HC-SR04 Status: **{'FAULT (V=0)' if sensor_disconnect else 'Valid (V=1)'}**"
            )

            col_step, col_reset = st.columns(2)
            with col_step:
                step_clicked = st.button("Step Clock (+1)", width="stretch")
            with col_reset:
                st.button("Reset", width="stretch", on_click=handle_reset)

            st.toggle(
                "Auto-Tick Hydraulic Flow (1 Hz)",
                key="sim_auto_tick",
                help="Continuously updates reservoir height & FSM every 1 second.",
            )

        else:
            st.session_state.sim_auto_tick = False
            st.subheader("ESP32 Serial Settings (115200 baud)")

            if serial is None or list_ports is None:
                st.error(
                    "`pyserial` is not installed in this Python environment. "
                    "Run `pip install -r dashboard/requirements.txt` to enable Live Serial mode."
                )
            else:
                if st.button("Refresh COM Ports"):
                    st.rerun()

                available_ports = [p.device for p in list_ports.comports()]
                if available_ports:
                    selected_port = st.selectbox("COM Port", options=available_ports)
                else:
                    selected_port = st.text_input(
                        "COM Port (manual)",
                        value=st.session_state.serial_port_name or "COM3",
                        help="No COM ports auto-detected; enter port name manually (e.g., COM3 or /dev/ttyUSB0).",
                    )

                is_connected = (
                    st.session_state.serial_conn is not None
                    and getattr(st.session_state.serial_conn, "is_open", False)
                )

                col_conn, col_disc = st.columns(2)
                with col_conn:
                    if st.button("Connect", disabled=is_connected, width="stretch"):
                        try:
                            conn = serial.Serial(
                                port=selected_port,
                                baudrate=SERIAL_BAUD_RATE,
                                timeout=0.25,
                            )
                            st.session_state.serial_conn = conn
                            st.session_state.serial_port_name = selected_port
                            st.session_state.serial_error = ""
                            st.rerun()
                        except Exception as exc:
                            st.session_state.serial_error = f"Connection failed: {exc}"
                with col_disc:
                    if st.button("Disconnect", disabled=not is_connected, width="stretch"):
                        close_serial_connection()
                        st.rerun()

                if is_connected:
                    st.success(f"Connected to {st.session_state.serial_port_name} @ {SERIAL_BAUD_RATE}")
                else:
                    st.warning("Disconnected. Select a COM port and click Connect.")

                if st.session_state.serial_error:
                    st.error(st.session_state.serial_error)
                if st.session_state.serial_raw_line:
                    st.caption("Latest Raw Serial Line:")
                    st.code(st.session_state.serial_raw_line, language="json")

    # Persistent audio bar outside fragment so WAV loop plays uninterrupted
    render_audio_alert_bar(st.session_state.latest_packet["state"], bool(sound_enabled))

    if mode == "Interactive Viva Simulator (Default)":
        if st.session_state.get("sim_auto_tick", False):
            run_live_sim_fragment(
                active_tab=active_tab,
                sim_control_mode=sim_control_mode,
                rainfall_mm_hr=rainfall_mm_hr,
                inflow_pct=inflow_pct,
                gate_pct=gate_pct,
                sensor_disconnect=sensor_disconnect,
                step_triggered=step_clicked,
            )
        else:
            # Handle single Step Clock (+1) or paused static render cleanly
            just_synced = st.session_state.pop("_input_just_synced", False)
            if step_clicked and not just_synced:
                if sim_control_mode == SIM_MODE_PHYSICS:
                    water_level_cm = compute_hydraulic_step_cm(
                        current_level_cm=float(st.session_state.physics_level_cm),
                        rainfall_mm_hr=rainfall_mm_hr,
                        inflow_pct=inflow_pct,
                        gate_pct=gate_pct,
                    )
                    st.session_state.physics_level_cm = water_level_cm
                else:
                    water_level_cm = float(st.session_state.get("sim_water_level", 8.0))
                pkt = evaluate_simulator_tick(
                    water_level_cm=water_level_cm,
                    sensor_disconnect=sensor_disconnect,
                    tick=st.session_state.sim_tick,
                )
                st.session_state.sim_tick = (st.session_state.sim_tick + 1) % 16
                append_packet_to_history(pkt)
                if pkt["state"] != st.session_state.get("_audio_rendered_state"):
                    st.rerun()

            true_level = active_sim_water_level()
            latest_packet = st.session_state.latest_packet
            preview_logic = compute_combinational_and_next_state(true_level, sensor_disconnect)
            render_active_tab_content(
                active_tab=active_tab,
                latest_packet=latest_packet,
                true_water_level_cm=true_level,
                rainfall_mm_hr=rainfall_mm_hr,
                inflow_pct=inflow_pct,
                gate_pct=gate_pct,
                preview_logic=preview_logic,
            )
    else:
        is_serial_open = (
            st.session_state.serial_conn is not None
            and getattr(st.session_state.serial_conn, "is_open", False)
        )
        if is_serial_open:
            run_live_serial_fragment(active_tab=active_tab)
        else:
            latest_packet = st.session_state.latest_packet
            render_active_tab_content(
                active_tab=active_tab,
                latest_packet=latest_packet,
                true_water_level_cm=float(latest_packet["water_level_cm"]),
                rainfall_mm_hr=0.0,
                inflow_pct=0.0,
                gate_pct=0.0,
                preview_logic=None,
            )


if __name__ == "__main__":
    main()
