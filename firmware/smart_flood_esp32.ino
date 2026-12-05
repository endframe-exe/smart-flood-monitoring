/**
 * @file smart_flood_esp32.ino
 * @brief Smart Flood Monitoring System — ESP32 Firmware
 * @course Digital Electronics and IoT Systems (DEC0151), NIET Greater Noida
 * @group Group B12 (Phase 1 Implementation)
 *
 * Implements strictly per PRD Sections 2 & 3:
 *  - HC-SR04 Ultrasonic water-level sensing (TANK_HEIGHT_CM = 30.0 cm)
 *  - Combinational threshold & validity flags: V, W, D
 *  - Module 3: 2-bit D Flip-Flop Finite State Machine (D1, D0 -> Q1, Q0)
 *  - Module 4: 4-bit MOD-16 sampling counter (0-15) & SystemRegisters struct
 *  - Non-flickering 16x2 I2C LCD display (address 0x27)
 *  - Single-line 115200 baud JSON serial telemetry
 */

#include <Arduino.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <stdio.h>
#include <string.h>

// ---------------------------------------------------------------------------
// Hardware Pin Mapping (PRD Section 2)
// ---------------------------------------------------------------------------
constexpr uint8_t TRIG_PIN       = 5;
constexpr uint8_t ECHO_PIN       = 18;
constexpr uint8_t I2C_SDA_PIN    = 21;
constexpr uint8_t I2C_SCL_PIN    = 22;
constexpr uint8_t GREEN_LED_PIN  = 25;
constexpr uint8_t YELLOW_LED_PIN = 26;
constexpr uint8_t RED_LED_PIN    = 27;
constexpr uint8_t BUZZER_PIN     = 14;

// ---------------------------------------------------------------------------
// Tank Geometry, Thresholds & Timing Constants (PRD Sections 2 & 3)
// ---------------------------------------------------------------------------
constexpr float TANK_HEIGHT_CM     = 30.0f;
constexpr float MIN_VALID_DIST_CM  = 2.0f;
constexpr float MAX_VALID_DIST_CM  = TANK_HEIGHT_CM;
constexpr float WARNING_LEVEL_CM   = 12.0f;
constexpr float DANGER_LEVEL_CM    = 20.0f;

constexpr uint8_t LCD_I2C_ADDR     = 0x27;
constexpr uint8_t LCD_COLS         = 16;
constexpr uint8_t LCD_ROWS         = 2;

constexpr unsigned long SAMPLE_INTERVAL_MS      = 1000UL;  // 1 Hz FSM clock
constexpr unsigned long FAULT_BLINK_HALF_MS     = 500UL;   // 500 ms fault blink
constexpr unsigned long FAULT_BUZZER_PULSE_MS   = 150UL;   // Short fault beep
constexpr unsigned long ULTRASONIC_TIMEOUT_US   = 25000UL; // 25 ms echo timeout
constexpr float SOUND_SPEED_CM_PER_US           = 0.0343f;
constexpr uint16_t BUZZER_TONE_HZ               = 2000U;

// ---------------------------------------------------------------------------
// Module 3: 2-Bit FSM State Encodings (Q1 Q0)
// ---------------------------------------------------------------------------
constexpr uint8_t STATE_SAFE    = 0b00; // V=1, W=0, D=0
constexpr uint8_t STATE_WARNING = 0b01; // V=1, W=1, D=0
constexpr uint8_t STATE_DANGER  = 0b10; // V=1, W=X, D=1
constexpr uint8_t STATE_FAULT   = 0b11; // V=0, W=X, D=X

// ---------------------------------------------------------------------------
// Module 4: Output Status Register Bitmasks & SystemRegisters Struct
// ---------------------------------------------------------------------------
constexpr uint8_t OUT_BIT_GREEN  = (1U << 0);
constexpr uint8_t OUT_BIT_YELLOW = (1U << 1);
constexpr uint8_t OUT_BIT_RED    = (1U << 2);
constexpr uint8_t OUT_BIT_BUZZER = (1U << 3);

struct SystemRegisters {
  float   sensorDataReg;    // Latest water level reading (cm)
  uint8_t stateReg;         // 2-bit state register: (Q1 << 1) | Q0
  uint8_t outputStatusReg;  // Bitmask storing active LED and buzzer states
};

// ---------------------------------------------------------------------------
// Global Sequential Elements, Registers & Peripherals
// ---------------------------------------------------------------------------
bool Q1 = false;
bool Q0 = false;
uint8_t sampleCount = 0; // 4-bit MOD-16 sampling counter (0..15)
SystemRegisters sysRegs = {0.0f, STATE_SAFE, 0U};

LiquidCrystal_I2C lcd(LCD_I2C_ADDR, LCD_COLS, LCD_ROWS);
char prevLcdRow0[LCD_COLS + 1] = "";
char prevLcdRow1[LCD_COLS + 1] = "";

unsigned long lastClockTickMs   = 0UL;
unsigned long faultCycleStartMs = 0UL;
bool firstTickPending           = true;

// ---------------------------------------------------------------------------
// Helper Functions
// ---------------------------------------------------------------------------

/**
 * @brief Reads air-gap distance from HC-SR04 in centimetres.
 * @param echoValid Set true if echo pulse returned before timeout.
 * @return Measured distance in cm, or -1.0f on timeout.
 */
float readUltrasonicDistanceCm(bool *echoValid) {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  unsigned long durationUs = pulseIn(ECHO_PIN, HIGH, ULTRASONIC_TIMEOUT_US);
  if (durationUs == 0UL) {
    *echoValid = false;
    return -1.0f;
  }

  *echoValid = true;
  return (static_cast<float>(durationUs) * SOUND_SPEED_CM_PER_US) / 2.0f;
}

/**
 * @brief Maps 2-bit state code to concise 16x2 LCD label (max 7 chars).
 */
const char *stateToLcdLabel(uint8_t stateCode) {
  switch (stateCode) {
    case STATE_SAFE:    return "SAFE";
    case STATE_WARNING: return "WARNING";
    case STATE_DANGER:  return "DANGER";
    case STATE_FAULT:
    default:            return "FAULT";
  }
}

/**
 * @brief Maps 2-bit state code to PRD Section 3.2/3.5 JSON state string.
 */
const char *stateToJsonLabel(uint8_t stateCode) {
  switch (stateCode) {
    case STATE_SAFE:    return "SAFE";
    case STATE_WARNING: return "WARNING";
    case STATE_DANGER:  return "DANGER";
    case STATE_FAULT:
    default:            return "SENSOR FAULT";
  }
}

/**
 * @brief Drives LEDs and buzzer pins and updates sysRegs.outputStatusReg.
 */
void driveOutputs(bool greenOn, bool yellowOn, bool redOn, bool buzzerOn) {
  digitalWrite(GREEN_LED_PIN,  greenOn  ? HIGH : LOW);
  digitalWrite(YELLOW_LED_PIN, yellowOn ? HIGH : LOW);
  digitalWrite(RED_LED_PIN,    redOn    ? HIGH : LOW);

  if (buzzerOn) {
    tone(BUZZER_PIN, BUZZER_TONE_HZ);
  } else {
    noTone(BUZZER_PIN);
    digitalWrite(BUZZER_PIN, LOW);
  }

  uint8_t statusMask = 0U;
  if (greenOn)  statusMask |= OUT_BIT_GREEN;
  if (yellowOn) statusMask |= OUT_BIT_YELLOW;
  if (redOn)    statusMask |= OUT_BIT_RED;
  if (buzzerOn) statusMask |= OUT_BIT_BUZZER;
  sysRegs.outputStatusReg = statusMask;
}

/**
 * @brief Applies steady-state hardware outputs for the active FSM state.
 */
void applyStateOutputs(uint8_t stateCode, unsigned long nowMs) {
  switch (stateCode) {
    case STATE_SAFE:
      driveOutputs(true, false, false, false);
      break;
    case STATE_WARNING:
      driveOutputs(false, true, false, false);
      break;
    case STATE_DANGER:
      driveOutputs(false, false, true, true);
      break;
    case STATE_FAULT:
    default: {
      unsigned long elapsed = nowMs - faultCycleStartMs;
      bool redOn    = (elapsed % (2UL * FAULT_BLINK_HALF_MS)) < FAULT_BLINK_HALF_MS;
      bool buzzerOn = elapsed < FAULT_BUZZER_PULSE_MS;
      driveOutputs(false, false, redOn, buzzerOn);
      break;
    }
  }
}

/**
 * @brief Updates the 16x2 I2C LCD without lcd.clear() to prevent flicker.
 *
 * Row 0: "LVL:14.5cm C:07 " or "LVL:ERR    C:07 "
 * Row 1: "ST:WARNING Q:01 " / "ST:SAFE    Q:00 " / "ST:DANGER  Q:10 " / "ST:FAULT   Q:11 "
 */
void updateLcdNonFlickering(bool valid, float waterLevelCm, uint8_t count, bool q1, bool q0, uint8_t stateCode) {
  char levelField[12];
  char row0[LCD_COLS + 1];
  char row1[LCD_COLS + 1];

  if (valid) {
    snprintf(levelField, sizeof(levelField), "LVL:%.1fcm", waterLevelCm);
  } else {
    snprintf(levelField, sizeof(levelField), "LVL:ERR");
  }

  snprintf(row0, sizeof(row0), "%-11sC:%02u ", levelField, static_cast<unsigned>(count));
  snprintf(row1, sizeof(row1), "ST:%-7s Q:%d%d ", stateToLcdLabel(stateCode), q1 ? 1 : 0, q0 ? 1 : 0);

  if (strcmp(row0, prevLcdRow0) != 0) {
    lcd.setCursor(0, 0);
    lcd.print(row0);
    strncpy(prevLcdRow0, row0, sizeof(prevLcdRow0));
  }

  if (strcmp(row1, prevLcdRow1) != 0) {
    lcd.setCursor(0, 1);
    lcd.print(row1);
    strncpy(prevLcdRow1, row1, sizeof(prevLcdRow1));
  }
}

/**
 * @brief Emits a single-line JSON telemetry packet at 115200 baud (PRD Section 3.5).
 */
void printJsonTelemetry(uint8_t tick, float distanceCm, float waterLevelCm,
                        bool V, bool W, bool D, bool q1, bool q0,
                        uint8_t stateCode, bool buzzerActive) {
  Serial.print("{\"tick\": ");
  Serial.print(tick);
  Serial.print(", \"distance_cm\": ");
  Serial.print(distanceCm, 1);
  Serial.print(", \"water_level_cm\": ");
  Serial.print(waterLevelCm, 1);
  Serial.print(", \"V\": ");
  Serial.print(V ? 1 : 0);
  Serial.print(", \"W\": ");
  Serial.print(W ? 1 : 0);
  Serial.print(", \"D\": ");
  Serial.print(D ? 1 : 0);
  Serial.print(", \"Q1\": ");
  Serial.print(q1 ? 1 : 0);
  Serial.print(", \"Q0\": ");
  Serial.print(q0 ? 1 : 0);
  Serial.print(", \"state\": \"");
  Serial.print(stateToJsonLabel(stateCode));
  Serial.print("\", \"buzzer\": ");
  Serial.print(buzzerActive ? 1 : 0);
  Serial.println("}");
}

// ---------------------------------------------------------------------------
// Arduino Lifecycle
// ---------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);

  pinMode(TRIG_PIN, OUTPUT);
  digitalWrite(TRIG_PIN, LOW);
  pinMode(ECHO_PIN, INPUT);

  pinMode(GREEN_LED_PIN, OUTPUT);
  pinMode(YELLOW_LED_PIN, OUTPUT);
  pinMode(RED_LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  driveOutputs(false, false, false, false);

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  lcd.init();
  lcd.backlight();
  lcd.clear();

  // Initialize timer; firstTickPending ensures an immediate initial reading.
  lastClockTickMs = millis();
  firstTickPending = true;
}

void loop() {
  unsigned long nowMs = millis();

  // Execute one synchronous FSM + MOD-16 sampling cycle every 1 second
  if (firstTickPending || (nowMs - lastClockTickMs >= SAMPLE_INTERVAL_MS)) {
    if (firstTickPending || (nowMs - lastClockTickMs >= (2UL * SAMPLE_INTERVAL_MS))) {
      lastClockTickMs = nowMs;
      firstTickPending = false;
    } else {
      lastClockTickMs += SAMPLE_INTERVAL_MS;
    }

    // 1. Acquire ultrasonic air-gap distance d (cm)
    bool echoValid = false;
    float distanceCm = readUltrasonicDistanceCm(&echoValid);

    // 2. Combinational Input Flags (PRD Section 3.1)
    bool V = echoValid && (distanceCm >= MIN_VALID_DIST_CM) && (distanceCm <= MAX_VALID_DIST_CM);
    float waterLevelCm = V ? (TANK_HEIGHT_CM - distanceCm) : 0.0f;
    bool W = V && (waterLevelCm >= WARNING_LEVEL_CM);
    bool D = V && (waterLevelCm >= DANGER_LEVEL_CM);

    // 3. Explicit D Flip-Flop Next-State Equations (PRD Section 3.2)
    bool D1 = (!V) || D;
    bool D0 = (!V) || (V && W && (!D));

    // 4. Rising Clock Edge: Latch D1, D0 into Q1, Q0 and update SystemRegisters
    Q1 = D1;
    Q0 = D0;

    sysRegs.sensorDataReg = waterLevelCm;
    sysRegs.stateReg = (static_cast<uint8_t>(Q1 ? 1U : 0U) << 1) | static_cast<uint8_t>(Q0 ? 1U : 0U);

    if (sysRegs.stateReg == STATE_FAULT) {
      faultCycleStartMs = nowMs;
    }

    // 5. Drive hardware actuators and update outputStatusReg
    applyStateOutputs(sysRegs.stateReg, nowMs);

    // 6. Refresh 16x2 I2C LCD without flicker (PRD Section 3.4)
    updateLcdNonFlickering(V, waterLevelCm, sampleCount, Q1, Q0, sysRegs.stateReg);

    // 7. Emit single-line 115200 baud JSON telemetry (PRD Section 3.5)
    bool buzzerActive = (sysRegs.outputStatusReg & OUT_BIT_BUZZER) != 0U;
    printJsonTelemetry(sampleCount, distanceCm, waterLevelCm, V, W, D, Q1, Q0, sysRegs.stateReg, buzzerActive);

    // 8. Module 4: Increment 4-bit MOD-16 sampling counter (0..15)
    sampleCount = (sampleCount + 1U) % 16U;
  }

  // Non-blocking 500 ms blink + short beep servicing during SENSOR FAULT (11)
  if (sysRegs.stateReg == STATE_FAULT) {
    applyStateOutputs(STATE_FAULT, nowMs);
  }
}
