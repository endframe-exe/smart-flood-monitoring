# Smart Flood Monitoring System

**Course:** Digital Electronics and IoT Systems (`DEC0151`) — NIET Greater Noida  
**Team:** Group B12  
**Faculty Mentor:** Mr. Vishal Sharma  
**UN SDGs Targeted:** SDG 11 (Sustainable Cities & Communities) & SDG 13 (Climate Action)

---

## 1. Group B12 Team Details

| Student Name | Roll Number | Project Role |
| :--- | :--- | :--- |
| **Subham Kumar Choudhary** | `0261CSIOT211` | Circuit Analysis & Verification Lead |
| **Subham Yadav** | `0261CSIOT007` | Number System & Boolean Logic Analyst |
| **Siddhant Kumar** | `0261CSIOT084` | Logic Gate & Digital Circuit Designer |
| **Siddhi Omar** | `0261CSIOT135` | Sequential Logic, Counters & Memory Lead |
| **Sneha Vishnoi** | `0261CSIOT171` | Documentation & Module Coordinator |

---

## 2. Digital Electronics Mapping (`DEC0151` Modules 3 & 4)

The ESP32 mounts an **HC-SR04 Ultrasonic Sensor** at the top of a reference water channel/tank of height **`TANK_HEIGHT_CM = 30.0 cm`**. Every **1-second clock tick**, it measures the air gap $d$ (cm) and computes:

$$\text{waterLevel} = 30.0 - d$$

### Combinational Logic Flags
* **$V$ (Sensor Valid):** `1` if the ultrasonic echo returns within `25 ms` and $2.0\text{ cm} \le d \le 30.0\text{ cm}$ (corresponding to $0.0\text{ cm} \le \text{waterLevel} \le 28.0\text{ cm}$); otherwise `0`.
* **$W$ (Warning Threshold):** `1` if $V = 1$ and $\text{waterLevel} \ge 12.0\text{ cm}$; otherwise `0`.
* **$D$ (Danger Threshold):** `1` if $V = 1$ and $\text{waterLevel} \ge 20.0\text{ cm}$; otherwise `0`.

### Module 3: 2-Bit D Flip-Flop Finite State Machine (FSM)
Two D flip-flops ($Q_1, Q_0$) store the current flood state. On each 1-second rising clock edge (`Q1 = D1; Q0 = D0;`), the firmware evaluates the explicit Boolean next-state equations:

$$D_1 = V' + D$$
$$D_0 = V' + (V \cdot W \cdot D')$$

In C++ (`firmware/smart_flood_esp32.ino`):
```cpp
bool D1 = (!V) || D;
bool D0 = (!V) || (V && W && (!D));
```

| State Name | $Q_1 Q_0$ | Binary | $V$ | $W$ | $D$ | $D_1 D_0$ | Hardware Output Behaviour |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **SAFE** | `00` | `0` | `1` | `0` | `0` | `00` | Green LED ON; Yellow/Red OFF; Buzzer OFF |
| **WARNING** | `01` | `1` | `1` | `1` | `0` | `01` | Yellow LED ON; Green/Red OFF; Buzzer OFF |
| **DANGER** | `10` | `2` | `1` | `X` | `1` | `10` | Red LED Solid ON; Buzzer Continuous ON (`2 kHz`) |
| **SENSOR FAULT** | `11` | `3` | `0` | `X` | `X` | `11` | Red LED Blinking (`500 ms`); Buzzer Short Pulse (`150 ms`) |

### Module 4: 4-Bit MOD-16 Counter & Internal Registers
* **4-Bit MOD-16 Sampling Counter (`sampleCount`):** Cycles `0 → 15` (`0000` to `1111` in binary) using `(sampleCount + 1U) % 16U` once per 1-second sampling tick.
* **`SystemRegisters` Struct:** Models CPU/peripheral memory-mapped registers:
  * `float sensorDataReg` — Latest water level reading (cm).
  * `uint8_t stateReg` — Latched 2-bit FSM state `(Q1 << 1) | Q0`.
  * `uint8_t outputStatusReg` — 4-bit active output bitmask: Green (`bit 0`), Yellow (`bit 1`), Red (`bit 2`), Buzzer (`bit 3`).

---

## 3. Breadboard & Hardware Pinout Table

All connections match [`firmware/smart_flood_esp32.ino`](firmware/smart_flood_esp32.ino) and [`wokwi/diagram.json`](wokwi/diagram.json) 1:1.

| Component | Wokwi Part ID | Component Pin | ESP32 GPIO / Rail | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **ESP32 DevKit v1** | `board-esp32-devkit-c-v4` | — | USB / `5V` & `GND` | Main controller (`115200` baud UART) |
| **HC-SR04 Sensor** | `wokwi-hc-sr04` | `VCC` | `5V` (Red) | 5V sensor supply |
| | | `TRIG` | **GPIO 5** (Orange) | 10 µs ultrasonic trigger pulse |
| | | `ECHO` | **GPIO 18** (Cyan) | Echo pulse width input (`25 ms` timeout) |
| | | `GND` | `GND` (Black) | Common ground |
| **16x2 I2C LCD (`0x27`)** | `wokwi-lcd1602` | `VCC` | `5V` (Red) | I2C backpack power |
| | | `GND` | `GND` (Black) | Common ground |
| | | `SDA` | **GPIO 21** (Blue) | Hardware I2C Data |
| | | `SCL` | **GPIO 22** (Purple) | Hardware I2C Clock |
| **Safe LED (Green)** | `wokwi-led` (green) | `A` (+) via **220 Ω** | **GPIO 25** (Green) | Cathode `C` (-) to `GND` |
| **Warning LED (Yellow)** | `wokwi-led` (yellow) | `A` (+) via **220 Ω** | **GPIO 26** (Gold) | Cathode `C` (-) to `GND` |
| **Danger LED (Red)** | `wokwi-led` (red) | `A` (+) via **220 Ω** | **GPIO 27** (Magenta) | Cathode `C` (-) to `GND` |
| **Alert Buzzer** | `wokwi-buzzer` | Pin `1` (+) | **GPIO 14** (Violet) | Pin `2` (-) to `GND` |

> **Breadboard Tip:** Always connect a single common `GND` rail across the ESP32, LED cathodes, buzzer negative pin, HC-SR04, and I2C LCD. Place a `220 Ω` current-limiting resistor in series with each LED anode.

---

## 4. Display & Serial Telemetry Formats

### 16x2 I2C LCD (`0x27`)
Updated cleanly via row comparison (never calling `lcd.clear()` inside `loop()`) to prevent flicker:
* **Row 0:** `LVL:14.5cm C:07` (or `LVL:ERR    C:07` when `V=0`)
* **Row 1:** `ST:WARNING Q:01` (`ST:SAFE    Q:00`, `ST:DANGER  Q:10`, or `ST:FAULT   Q:11`)

### Single-Line JSON Serial Output (`115200` baud)
```json
{"tick": 7, "distance_cm": 15.5, "water_level_cm": 14.5, "V": 1, "W": 1, "D": 0, "Q1": 0, "Q0": 1, "state": "WARNING", "buzzer": 0}
```

---

## 5. How to Run Wokwi Simulation

### Option A: VS Code + PlatformIO + Wokwi Extension (Recommended)
1. Install the **PlatformIO IDE** and **Wokwi Simulator** extensions in VS Code.
2. Open the project root folder (containing [`platformio.ini`](platformio.ini)).
3. Build the ESP32 firmware with PlatformIO (`pio run` or the **Build** checkmark icon). This fetches `marcoschwartz/LiquidCrystal_I2C @ ^1.1.4` and generates `.pio/build/esp32dev/firmware.bin` and `firmware.elf`.
4. Open [`wokwi/diagram.json`](wokwi/diagram.json) (which pairs with [`wokwi/wokwi.toml`](wokwi/wokwi.toml)) and press **F1 → Wokwi: Start Simulator**.
5. Click the **HC-SR04** sensor during simulation and adjust the distance slider:
   * `18.1–30.0 cm` air gap (`0.0–11.9 cm` water) → **SAFE (`00`)**
   * `10.1–18.0 cm` air gap (`12.0–19.9 cm` water) → **WARNING (`01`)**
   * `2.0–10.0 cm` air gap (`20.0–28.0 cm` water) → **DANGER (`10`)**
   * `< 2.0 cm` or `> 30.0 cm` air gap → **SENSOR FAULT (`11`)**

### Option B: Wokwi Web Editor (`wokwi.com`)
1. Go to [https://wokwi.com](https://wokwi.com) and start a new **ESP32** project.
2. Replace the code tab with the contents of [`firmware/smart_flood_esp32.ino`](firmware/smart_flood_esp32.ino).
3. Switch to the `diagram.json` tab and paste the contents of [`wokwi/diagram.json`](wokwi/diagram.json).
4. In the **Library Manager** tab, add `LiquidCrystal I2C` (by Frank de Brabander / Marco Schwartz).
5. Click **Start Simulation** and observe the 16x2 LCD, LEDs, buzzer, and Serial Monitor (`115200` baud).

---

## 6. Uploading to Physical ESP32 via Arduino IDE

1. Install **Arduino IDE 2.x** and add the **esp32** board package by Espressif Systems via **Boards Manager**.
2. Install the **LiquidCrystal_I2C** library via **Library Manager**.
3. Open [`firmware/smart_flood_esp32.ino`](firmware/smart_flood_esp32.ino).
4. Select **Tools → Board → esp32 → DOIT ESP32 DEVKIT V1** (or **ESP32 Dev Module**) and pick your **COM Port**.
5. Click **Upload**, then open **Tools → Serial Monitor** at **`115200` baud** to view live JSON telemetry.

---

## 7. Running the Streamlit Live & Viva Dashboard

1. Install Python dependencies from [`dashboard/requirements.txt`](dashboard/requirements.txt):
   ```bash
   pip install -r dashboard/requirements.txt
   ```
2. Launch the dashboard from the project root:
   ```bash
   streamlit run dashboard/app.py
   ```
3. Choose an operating mode in the sidebar:
   * **Interactive Viva Simulator (Default):** Zero-hardware classroom demonstration mode with a Water Level slider (`0.0–30.0 cm`), `"Simulate Sensor Disconnect (V=0)"` toggle, `Step Clock (+1)` button, and `Auto-Tick (1 Hz Clock)` toggle.
   * **Live Serial Monitor (ESP32):** Close Arduino Serial Monitor first, select your ESP32's COM port (`115200` baud), and click **Connect** to stream live packets and plot rolling flood levels against the `12.0 cm` Warning and `20.0 cm` Danger threshold lines.

---

## 8. Repository Structure

```text
.
├── smart_flood_monitoring_system_prd.md   # Product Requirements Document (PRD)
├── platformio.ini                         # PlatformIO build config for Wokwi & ESP32
├── firmware/
│   └── smart_flood_esp32.ino              # ESP32 Arduino C++ firmware (Modules 3 & 4)
├── wokwi/
│   ├── diagram.json                       # Wokwi circuit schematic (10 parts, 21 wires)
│   └── wokwi.toml                         # Wokwi simulation binary/ELF configuration
├── dashboard/
│   ├── app.py                             # Streamlit Interactive Viva & Live Serial UI
│   └── requirements.txt                   # streamlit, pyserial, pandas
├── README.md                              # Wiring guide, logic reference, & run steps
└── UPDATE_LOG.md                          # Phase 1-4 milestone completion log
```
