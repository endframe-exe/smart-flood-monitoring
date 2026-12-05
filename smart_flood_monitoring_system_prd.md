# Product Requirements Document (PRD): Smart Flood Monitoring System

## 1. Project Identity & Academic Context
* **Project Title:** Smart Flood Monitoring System
* **Course & Code:** Digital Electronics and IoT Systems (`DEC0151`), NIET Greater Noida
* **Team / Group:** Group B12
  * Subham Kumar Choudhary (`0261CSIOT211`) — Circuit Analysis & Verification Lead
  * Subham Yadav (`0261CSIOT007`) — Number System & Boolean Logic Analyst
  * Siddhant Kumar (`0261CSIOT084`) — Logic Gate & Digital Circuit Designer
  * Siddhi Omar (`0261CSIOT135`) — Sequential Logic, Counters & Memory Lead
  * Sneha Vishnoi (`0261CSIOT171`) — Documentation & Module Coordinator
* **Faculty Mentor:** Mr. Vishal Sharma
* **SDGs Targeted:** SDG 11 (Sustainable Cities & Communities) & SDG 13 (Climate Action)
* **Academic Scope Constraint:** Strictly calibrated to first-year B.Tech CSE-IoT (`DEC0151`) syllabus concepts—combinational logic, 2-bit D flip-flop sequential state machines, 4-bit MOD-16 counters, registers, ESP32 memory architecture, and local/serial IoT visualization without over-engineered cloud infrastructure.

---

## 2. System Architecture & Hardware Pinout
The physical prototype and Wokwi simulation use an **ESP32 DevKit v1** (`board-esp32-devkit-c-v4`) paired with an **HC-SR04 Ultrasonic Sensor** mounted at the top of a reference water channel/tank (`TANK_HEIGHT_CM = 30.0 cm`) and a **16x2 I2C LCD**.

| Component | Wokwi Part ID | ESP32 Pin | Electrical & Functional Role |
| :--- | :--- | :--- | :--- |
| **Microcontroller** | `board-esp32-devkit-c-v4` | — | Executes FSM, Boolean logic, MOD-16 counter, LCD, and telemetry |
| **Water-Level Sensor** | `wokwi-hc-sr04` | `TRIG`: GPIO 5<br>`ECHO`: GPIO 18 | Measures air gap $d$ (cm); $\text{Water Level} = 30.0 - d$ |
| **16x2 I2C LCD** | `wokwi-lcd1602` (`0x27`) | `SDA`: GPIO 21<br>`SCL`: GPIO 22 | Displays water level, FSM state, $Q_1 Q_0$ bits, and MOD-16 count |
| **Safe LED (Green)** | `wokwi-led` (green) | GPIO 25 ($220\Omega$) | ON during `SAFE (00)` state |
| **Warning LED (Yellow)** | `wokwi-led` (yellow) | GPIO 26 ($220\Omega$) | ON during `WARNING (01)` state |
| **Danger/Fault LED (Red)** | `wokwi-led` (red) | GPIO 27 ($220\Omega$) | Solid ON in `DANGER (10)`; blinking in `SENSOR FAULT (11)` |
| **Alert Buzzer** | `wokwi-buzzer` | GPIO 14 | Continuous alarm in `DANGER (10)`; intermittent beep in `SENSOR FAULT (11)` |

---

## 3. Digital Logic & Firmware Specification (`firmware/smart_flood_esp32.ino`)

### 3.1 Combinational Input Flags
At every 1-second sampling interval, the ESP32 reads distance $d$ (cm) and calculates $\text{waterLevel} = 30.0 - d$:
* **$V$ (Sensor Valid):** `true` (`1`) if ultrasonic echo returns within timeout and $2.0\text{ cm} \le d \le 30.0\text{ cm}$; otherwise `false` (`0`).
* **$W$ (Warning Threshold):** `true` (`1`) if $V = 1$ and $\text{waterLevel} \ge 12.0\text{ cm}$; otherwise `false` (`0`).
* **$D$ (Danger Threshold):** `true` (`1`) if $V = 1$ and $\text{waterLevel} \ge 20.0\text{ cm}$; otherwise `false` (`0`).

### 3.2 Module 3: 2-Bit D Flip-Flop Finite State Machine (FSM)
The firmware evaluates the exact Boolean next-state equations defined in Progress Report II:
$$D_1 = V' + D$$
$$D_0 = V' + (V \cdot W \cdot D')$$

At the simulated rising clock edge (`Q1 = D1; Q0 = D0;`), the 2-bit state register (`(Q1 << 1) | Q0`) stores one of four states:

| State Name | $Q_1 Q_0$ | Condition ($V, W, D$) | Hardware Output Behaviour |
| :--- | :--- | :--- | :--- |
| **SAFE** | `00` | $V=1, W=0, D=0$ | Green LED ON; Yellow/Red OFF; Buzzer OFF |
| **WARNING** | `01` | $V=1, W=1, D=0$ | Yellow LED ON; Green/Red OFF; Buzzer OFF |
| **DANGER** | `10` | $V=1, W=X, D=1$ | Red LED Solid ON; Buzzer Continuous ON |
| **SENSOR FAULT** | `11` | $V=0, W=X, D=X$ | Red LED Blinking (500 ms); Buzzer Short Pulse |

### 3.3 Module 4: 4-Bit MOD-16 Counter & Internal Registers
* **Sampling Counter (`sampleCount`):** 4-bit modulo-16 counter (`0` to `15`, wrapping via `(sampleCount + 1) % 16`) incremented once per sampling cycle.
* **Register Struct (`SystemRegisters`):**
  * `float sensorDataReg` — Holds latest water level reading (cm).
  * `uint8_t stateReg` — Holds 2-bit state `(Q1 << 1) | Q0`.
  * `uint8_t outputStatusReg` — Bitmask storing LED and buzzer active states.

### 3.4 16x2 I2C LCD Format
* **Row 0:** `LVL:14.5cm C:07` (or `LVL:ERR    C:07` when $V=0$)
* **Row 1:** `ST:WARNING Q:01` (`ST:SAFE    Q:00`, `ST:DANGER  Q:10`, or `ST:FAULT   Q:11`)

### 3.5 Serial JSON Telemetry (`115200` baud)
Printed once per sampling tick:
```json
{"tick": 7, "distance_cm": 15.5, "water_level_cm": 14.5, "V": 1, "W": 1, "D": 0, "Q1": 0, "Q0": 1, "state": "WARNING", "buzzer": 0}
```

---

## 4. Wokwi Simulation Specification (`wokwi/`)
* **`wokwi/diagram.json`:** Complete Wokwi wiring schematic connecting `board-esp32-devkit-c-v4`, `wokwi-hc-sr04`, `wokwi-lcd1602` (`"pins": "i2c"`, `"address": "0x27"`), three `wokwi-led` components with `220` ohm `wokwi-resistor` parts, and `wokwi-buzzer`.
* **`wokwi/wokwi.toml`:** Configuration pointing to compiled firmware ELF/BIN and `diagram.json` for seamless VS Code Wokwi extension or Wokwi CLI execution.

---

## 5. Streamlit Live & Digital Logic Dashboard (`dashboard/app.py`)
A lightweight single-file Python dashboard using `streamlit`, `pyserial`, and `pandas` featuring:
1. **Dual Operating Modes:**
   * **Interactive Viva Simulator (Default):** Pure Python simulation with a Water Level slider (`0.0–30.0 cm`), a `"Simulate Sensor Disconnect (V=0)"` toggle, and step/auto clock controls—requiring zero hardware during classroom viva demonstrations.
   * **Live Serial Monitor (ESP32):** Reads JSON lines from the selected COM port at `115200` baud.
2. **Digital Logic & FSM Visualizer:** Live truth-table indicator showing $V, W, D \rightarrow D_1, D_0 \rightarrow Q_1 Q_0$ and a 4-bit MOD-16 counter display (`0–15` decimal + binary `0000–1111`).
3. **Flood Level Telemetry:** Color-coded status alert banner and a rolling line chart with horizontal threshold lines at `12.0 cm` (Warning) and `20.0 cm` (Danger).

---

## 6. Repository Directory Structure
```text
smart-flood-monitoring/
├── PRD.md                         # This Product Requirements Document
├── firmware/
│   └── smart_flood_esp32.ino      # ESP32 Arduino C++ firmware
├── wokwi/
│   ├── diagram.json               # Wokwi circuit schematic
│   └── wokwi.toml                 # Wokwi simulation config
├── dashboard/
│   ├── app.py                     # Streamlit dashboard
│   └── requirements.txt           # Python dependencies
├── README.md                      # Wiring guide, setup steps, & viva reference
└── UPDATE_LOG.md                  # Milestone tracking log
```