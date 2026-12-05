# Project Update Log — Smart Flood Monitoring System (Group B12)

**Course:** Digital Electronics and IoT Systems (`DEC0151`)  
**Faculty Mentor:** Mr. Vishal Sharma

---

## Phase 1: Repository Setup & ESP32 Core Firmware — Completed (2026-12-05)

* **Repository Structure Created:**
  * Initialized `firmware/`, `wokwi/`, and `dashboard/` directories.
  * Added `README.md` documenting Group B12 roles, hardware pinout, Boolean FSM equations, MOD-16 counter/register definitions, LCD/JSON formats, and Arduino IDE setup steps.
  * Created `UPDATE_LOG.md` to track project milestones.
* **ESP32 Firmware (`firmware/smart_flood_esp32.ino`) Implemented:**
  * Exact pin mapping: `TRIG=5`, `ECHO=18`, `SDA=21`, `SCL=22`, `GREEN=25`, `YELLOW=26`, `RED=27`, `BUZZER=14`, and `TANK_HEIGHT_CM=30.0`.
  * Combinational input flags `V` (`2.0 <= d <= 30.0` cm within echo timeout), `W` (`waterLevel >= 12.0` cm), and `D` (`waterLevel >= 20.0` cm).
  * Explicit Module 3 D flip-flop next-state equations (`D1 = (!V) || D;`, `D0 = (!V) || (V && W && (!D));`) latched into `Q1, Q0` on every 1-second synchronous clock tick, driving `SAFE (00)`, `WARNING (01)`, `DANGER (10)`, and non-blocking `500 ms` blinking + short-beep `SENSOR FAULT (11)` outputs.
  * Module 4 4-bit MOD-16 sampling counter (`0–15`) and `SystemRegisters` struct (`sensorDataReg`, `stateReg`, `outputStatusReg`).
  * Non-flickering 16x2 I2C LCD (`0x27`) row-diff updates (`LVL:14.5cm C:07` / `LVL:ERR    C:07` and `ST:<STATE> Q:<Q1><Q0>`).
  * Single-line `115200` baud JSON serial telemetry matching PRD Section 3.5.
---

## Phase 2: Wokwi Simulation Schematic & Build Configuration — Completed (2026-12-05)

* Created [`wokwi/diagram.json`](wokwi/diagram.json) with `board-esp32-devkit-c-v4`, `wokwi-hc-sr04`, `wokwi-lcd1602` (`"pins": "i2c"`, `"address": "0x27"`), three `wokwi-led` parts (green, yellow, red) with `220` ohm `wokwi-resistor` parts, and `wokwi-buzzer`.
* Arranged coordinates neatly without overlapping wires, using red for `5V`, black for `GND`, and distinct colors for each GPIO signal matching `firmware/smart_flood_esp32.ino` 1:1 (`TRIG=5`, `ECHO=18`, `SDA=21`, `SCL=22`, `GREEN=25`, `YELLOW=26`, `RED=27`, `BUZZER=14`).
* Created [`wokwi/wokwi.toml`](wokwi/wokwi.toml) pointing to `../.pio/build/esp32dev/firmware.bin` and `../.pio/build/esp32dev/firmware.elf`, and root [`platformio.ini`](platformio.ini) (`src_dir = firmware`, `marcoschwartz/LiquidCrystal_I2C @ ^1.1.4`).
* Validated `wokwi/diagram.json`, `wokwi/wokwi.toml`, `platformio.ini`, and pin mappings via Python parser checks.

---

## Phase 3: Streamlit Live & Interactive Viva Dashboard — Completed (2026-12-05)

* Created [`dashboard/requirements.txt`](dashboard/requirements.txt) with `streamlit`, `pyserial`, and `pandas`.
* Implemented [`dashboard/app.py`](dashboard/app.py) featuring both operating modes from PRD Section 5:
  * **Interactive Viva Simulator (Default):** Water-level slider (`0.0` to `30.0 cm`), `"Simulate Sensor Disconnect (V=0)"` toggle, `"Step Clock (+1)"` and `"Auto-Tick (1 Hz Clock)"` controls evaluating `V`, `W`, `D`, `D1 = (!V) || D`, `D0 = (!V) || (V && W && (!D))`, `Q1, Q0`, and the 4-bit MOD-16 counter (`0–15`).
  * **Live Serial Monitor (ESP32):** COM port selector, `115200` baud PySerial reader, and JSON telemetry parser matching PRD Section 3.5.
* Included the color-coded FSM status banner with simulated 16x2 I2C LCD preview, Module 3 & 4 Digital Electronics Inspector (with live truth-table row highlighting and MOD-16 decimal + 4-bit binary readout), and rolling water-level chart with `12.0 cm` (Warning) and `20.0 cm` (Danger) horizontal threshold lines.
* Verified `dashboard/app.py` via `python -m py_compile` and unit assertions covering all four FSM states, JSON parsing, and LCD formatting.


---

## Phase 4: End-to-End Audit, Documentation & Finalization — Completed (2026-12-05)

* **End-to-End Cross-File Audit Passed:**
  * Verified 100% consistency across [`smart_flood_monitoring_system_prd.md`](smart_flood_monitoring_system_prd.md), [`firmware/smart_flood_esp32.ino`](firmware/smart_flood_esp32.ino), [`wokwi/diagram.json`](wokwi/diagram.json), and [`dashboard/app.py`](dashboard/app.py) for all GPIO pins (`TRIG=5`, `ECHO=18`, `SDA=21`, `SCL=22`, `GREEN=25`, `YELLOW=26`, `RED=27`, `BUZZER=14`), tank/threshold constants (`TANK_HEIGHT_CM=30.0`, `WARNING_LEVEL_CM=12.0`, `DANGER_LEVEL_CM=20.0`), Boolean next-state equations (`D1 = (!V) || D`, `D0 = (!V) || (V && W && (!D))`), MOD-16 counter (`0–15`), and JSON telemetry keys (`tick`, `distance_cm`, `water_level_cm`, `V`, `W`, `D`, `Q1`, `Q0`, `state`, `buzzer`).
  * Confirmed all 9 boundary and fault test cases pass against the dashboard logic evaluator.
* **Comprehensive Documentation Completed:**
  * Expanded [`README.md`](README.md) with Group B12 team details, Modules 3 & 4 digital electronics mapping, breadboard pinout table, Wokwi Web & VS Code simulation workflows, Arduino IDE upload instructions, and Streamlit dashboard run commands.
* **Project Status:** All four capstone build phases complete and ready for classroom demonstration & viva.


---

## Dashboard Upgrade: Interactive Dam & Reservoir Digital Twin — Completed (2026-12-05)

* **HTML5 Canvas Digital Twin (`dashboard/app.py`):**
  * Added `build_dam_digital_twin_html` and `render_dam_digital_twin` using `streamlit.components.v1.html` (zero extra Python dependencies) rendering a 60 FPS cross-section of a concrete gravity dam, landscaped hills, upstream reservoir waves, downstream river channel, calibrated `0–30 cm` depth gauge, and dashed threshold lines at `12.0 cm` (`WARNING`) and `20.0 cm` (`DANGER`).
  * Rendered a mounted dam-crest IoT tower with animated HC-SR04 sonar pulses (or broken red `FAULT (V=0)` icon), a pole-mounted Green/Yellow/Red LED beacon driven by `Q1 Q0` (including `500 ms` blink and animated buzzer sound waves in `DANGER` / `SENSOR FAULT`), and an on-canvas mini `16x2` I2C LCD twin (`LVL:xx.xcm C:xx` / `ST:XXXXXXX Q:xx`).
* **Environmental & Hydraulic Controls:**
  * Added **Simulation Mode** toggle between **Manual Water Level Control** (`0.0–30.0 cm`) and **Live Hydraulic Physics Mode** (`compute_hydraulic_step_cm`).
  * Added **Rainfall Intensity (`0–100 mm/hr`)** with weather presets (`Clear & Sunny`, `Light Drizzle`, `Moderate Rain`, `Heavy Cloudburst`), dynamic sky gradient, clouds, diagonal rain streaks, and surface ripples; **Upstream River Inflow (`0–100%`)**; **Spillway Gate Opening (`0–100%`)** lifting the sluice gate and animating white-water discharge jets; and **HC-SR04 Sensor Status** toggle (`V=1` vs `V=0`).
* **Verification:**
  * Verified `dashboard/app.py` with `python -m py_compile` and Streamlit `AppTest` across manual auto-sync, environmental sliders, sensor fault toggle, hydraulic physics mode, and reset controls.


---

## Dashboard Upgrade: 5-Section Presentation & Prerequisite Navigation — Completed (2026-12-05)

* **Clickable Top Pill Navigation (`render_navigation_bar` in `dashboard/app.py`):**
  * Added styled horizontal navigation bar (`st.radio(..., horizontal=True, key="active_nav_tab")`) routing cleanly across all 5 viva sections while keeping sidebar controls mounted so `sim_water_level`, `sim_rainfall`, `sim_inflow`, `sim_gate`, `sim_sensor_disconnect`, and `sim_tick` preserve state across tab switches:
    1. **🌊 Live Dam & Flood Simulation** (Default): Status banner, 2D HTML5 Canvas Dam Digital Twin, LCD twin, logic inspector, and rolling water-level trend chart.
    2. **⚡ Digital Logic & FSM (Module 3)** (`render_module3_fsm_view`): Complete 8-row binary truth table with live active row highlighting, formatted $D_1 = V' + D$ and $D_0 = V' + (V \cdot W \cdot D')$ equation cards, D vs. SR/JK/T justification, live-highlighted 4-state SVG FSM diagram, and rising-edge clock timing waveform.
    3. **🔢 Counters, Registers & Memory (Module 4)** (`render_module4_counters_memory_view`): Visual 4-bit binary LED register (`B3 B2 B1 B0`) for the MOD-16 counter (`0–15`), `SystemRegisters` map (`sensorDataReg`, `stateReg`, `outputStatusReg`), and Boot ROM / Flash / SRAM comparison table.
    4. **🔌 Hardware & Wokwi Architecture** (`render_hardware_wokwi_view`): SVG end-to-end system block diagram, complete GPIO pinout table (`TRIG=5`, `ECHO=18`, `SDA=21`, `SCL=22 @ 0x27`, `G=25`, `Y=26`, `R=27`, `Buzzer=14`), and quick Wokwi testing guide.
    5. **📋 Project Overview & Team B12** (`render_project_team_view`): `DEC0151` academic summary, SDG 11 & SDG 13 impact cards, and Group B12 5-member contribution table.
* **Verification:**
  * Verified `dashboard/app.py` via `python -m py_compile` and Streamlit `AppTest` switching across all 5 tabs and confirming `sim_water_level`, `sim_rainfall`, `sim_tick`, and `latest_packet` persist with zero exceptions.


---

## Dashboard Upgrade: Real-Time Hydraulic Sync, Non-Blocking Loop & Piezo Buzzer Audio — Completed (2026-12-05)

* **Audio Assets Created (`dashboard/assets/`):**
  * [`dashboard/assets/danger_beep.wav`](dashboard/assets/danger_beep.wav) — `2000 Hz` rhythmic `beep-beep` piezo alarm loop for `DANGER (10)`.
  * [`dashboard/assets/fault_beep.wav`](dashboard/assets/fault_beep.wav) — `1450 Hz` `150 ms` short diagnostic beep for `SENSOR FAULT (11)`.
* **Performance & Real-Time Reactivity (`dashboard/app.py`):**
  * Made **Real-Time Hydraulic + Slider** (`SIM_MODE_PHYSICS`) the default control method (`handle_flow_control_change`, `handle_base_level_change`, `hydraulic_flow_breakdown`), so moving **Rainfall Intensity**, **Upstream River Inflow**, or **Spillway Gate Opening** immediately reacts and engages the live 1 Hz hydraulic loop (`0.90s` monotonic rate-guard).
  * Replaced blocking `time.sleep(1.0); st.rerun()` loops with non-blocking `@st.fragment(run_every=1.0)` (`run_live_sim_fragment`) and `@st.fragment(run_every=0.5)` (`run_live_serial_fragment`), eliminating slider lag.
  * Added persistent **Buzzer Audio Alert Bar** (`render_audio_alert_bar`) outside the 1 Hz fragment so `danger_beep.wav` loops smoothly during `DANGER (10)` without resetting on ticks, backed by Web Audio API fallback and an **Enable / Test Beep** button.
* **Verification:**
  * Verified `dashboard/app.py` with `python -m py_compile` and Streamlit `AppTest` testing WAV asset loading, Rainfall/Inflow rise, `DANGER` audio activation, Spillway Gate drainage, 5-tab state preservation, and **Reset**.
