/*
  StreamGlow v2 - ESP32-C3 BLE Firmware

  BLE GATT:
    Device Name: STREAMGLOW
    Service UUID:        0000FFE0-0000-1000-8000-00805F9B34FB
    Characteristic UUID: 0000FFE1-0000-1000-8000-00805F9B34FB

  Write one UTF-8 JSON line per packet:
    {"state":"thinking","source":"claude","message":"Analyzing code"}

  No legacy plaintext command compatibility is implemented in v2.
*/

#include <Arduino.h>
#include <ArduinoJson.h>
#include <NimBLEDevice.h>
#include <freertos/queue.h>

// ===== LED pins =====
const uint8_t PIN_RED = 5;
const uint8_t PIN_YELLOW = 6;
const uint8_t PIN_GREEN = 7;

// Set true if your LED module turns on when GPIO is LOW.
const bool ACTIVE_LOW = false;

const char *BLE_DEVICE_NAME = "STREAMGLOW";
const char *BLE_SERVICE_UUID = "0000FFE0-0000-1000-8000-00805F9B34FB";
const char *BLE_CHAR_UUID = "0000FFE1-0000-1000-8000-00805F9B34FB";
const size_t MAX_JSON_BYTES = 512;
// StreamGlow is a status light, so it advertises continuously by default.
// Set to a positive value only if you explicitly want advertising to stop after a timeout.
const unsigned long BLE_ADV_TIMEOUT_MS = 0;

enum AiState {
  STATE_SESSION_START,
  STATE_THINKING,
  STATE_GENERATING,
  STATE_BUSY,
  STATE_SUCCESS,
  STATE_ERROR,
  STATE_ALARM,
  STATE_OFF
};

AiState currentState = STATE_SUCCESS;
String currentStateName = "success";
String currentSource = "unknown";
unsigned long stateStartedMs = 0;
unsigned long advertisingStartedMs = 0;
bool deviceConnected = false;
bool advertisingActive = false;
NimBLECharacteristic *statusCharacteristic = nullptr;
QueueHandle_t statusQueue = nullptr;

struct StatusCommand {
  char state[20];
  char source[32];
};

void writeLed(uint8_t pin, uint8_t brightness) {
  if (ACTIVE_LOW) {
    brightness = 255 - brightness;
  }
  analogWrite(pin, brightness);
}

void setRgb(uint8_t red, uint8_t yellow, uint8_t green) {
  writeLed(PIN_RED, red);
  writeLed(PIN_YELLOW, yellow);
  writeLed(PIN_GREEN, green);
}

void notifyState() {
  if (statusCharacteristic && deviceConnected) {
    String payload = "{\"state\":\"" + currentStateName + "\"}";
    statusCharacteristic->setValue(payload.c_str());
    statusCharacteristic->notify();
  }
}

void setState(AiState nextState, const String &name, const String &source = "unknown") {
  if (currentState == nextState && currentSource == source) {
    return;
  }

  currentState = nextState;
  currentStateName = name;
  currentSource = source;
  stateStartedMs = millis();

  Serial.print("State changed: ");
  Serial.print(currentStateName);
  Serial.print(" source=");
  Serial.println(currentSource);
  notifyState();
}

bool parseStateMessage(const String &line, String &state, String &source) {
  String message = line;
  message.trim();

  if (message.length() == 0 || message.length() > MAX_JSON_BYTES) {
    return false;
  }

  StaticJsonDocument<MAX_JSON_BYTES> doc;
  DeserializationError error = deserializeJson(doc, message);
  if (error || !doc.is<JsonObject>()) {
    return false;
  }

  const char *stateValue = doc["state"];
  if (stateValue == nullptr) {
    return false;
  }

  state = stateValue;
  const char *sourceValue = doc["source"];
  source = sourceValue == nullptr ? "" : sourceValue;
  if (source.length() == 0) {
    source = "unknown";
  }

  state.trim();
  state.toLowerCase();
  return state.length() > 0;
}

bool applyState(const String &state, const String &source) {
  if (state == "session_start") {
    setState(STATE_SESSION_START, "session_start", source);
    return true;
  }
  if (state == "thinking") {
    setState(STATE_THINKING, "thinking", source);
    return true;
  }
  if (state == "generating") {
    setState(STATE_GENERATING, "generating", source);
    return true;
  }
  if (state == "busy") {
    setState(STATE_BUSY, "busy", source);
    return true;
  }
  if (state == "success") {
    setState(STATE_SUCCESS, "success", source);
    return true;
  }
  if (state == "error") {
    setState(STATE_ERROR, "error", source);
    return true;
  }
  if (state == "alarm") {
    setState(STATE_ALARM, "alarm", source);
    return true;
  }
  if (state == "off") {
    setState(STATE_OFF, "off", source);
    return true;
  }

  return false;
}

uint8_t pulseValue(unsigned long elapsedMs, uint16_t periodMs, uint8_t low, uint8_t high) {
  uint16_t phase = elapsedMs % periodMs;
  if (phase < periodMs / 2) {
    return map(phase, 0, periodMs / 2, low, high);
  }
  return map(phase, periodMs / 2, periodMs, high, low);
}

void animateSessionStart(unsigned long elapsedMs) {
  if (elapsedMs < 250) {
    setRgb(255, 255, 255);
    return;
  }

  setState(STATE_SUCCESS, "success", currentSource);
}

void animateProcessing() {
  setRgb(0, 255, 0);
}

void animateSuccess() {
  setRgb(0, 0, 255);
}

void animateError(unsigned long elapsedMs) {
  bool on = (elapsedMs / 500) % 2 == 0;
  setRgb(on ? 255 : 0, 0, 0);
}

void animateAlarm(unsigned long elapsedMs) {
  bool on = (elapsedMs / 500) % 2 == 0;
  setRgb(0, on ? 255 : 0, 0);
}

void animateConversationEnd(unsigned long elapsedMs) {
  uint8_t green = pulseValue(elapsedMs, 4000, 20, 255);
  setRgb(0, 0, green);
}

void updateLedAnimation() {
  unsigned long elapsedMs = millis() - stateStartedMs;

  switch (currentState) {
    case STATE_SESSION_START:
      animateSessionStart(elapsedMs);
      break;
    case STATE_THINKING:
    case STATE_GENERATING:
    case STATE_BUSY:
      animateProcessing();
      break;
    case STATE_SUCCESS:
      animateSuccess();
      break;
    case STATE_ERROR:
      animateError(elapsedMs);
      break;
    case STATE_ALARM:
      animateAlarm(elapsedMs);
      break;
    case STATE_OFF:
    default:
      animateConversationEnd(elapsedMs);
      break;
  }
}

void startAdvertising() {
  NimBLEAdvertising *advertising = NimBLEDevice::getAdvertising();
  advertising->start();
  advertisingStartedMs = millis();
  advertisingActive = true;
  Serial.println("BLE advertising started");
}

class StatusServerCallbacks : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer *server, NimBLEConnInfo &connInfo) override {
    deviceConnected = true;
    advertisingActive = false;
    Serial.println("BLE client connected");
  }

  void onDisconnect(NimBLEServer *server, NimBLEConnInfo &connInfo, int reason) override {
    deviceConnected = false;
    Serial.println("BLE client disconnected");
    startAdvertising();
  }
};

class StatusCharacteristicCallbacks : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic *characteristic, NimBLEConnInfo &connInfo) override {
    std::string value = characteristic->getValue();
    if (value.empty()) {
      return;
    }

    String line = String(value.c_str());
    Serial.print("BLE write: ");
    Serial.println(line);

    String state;
    String source;
    if (!parseStateMessage(line, state, source)) {
      Serial.println("Bad JSON state message");
      return;
    }

    StatusCommand command;
    state.toCharArray(command.state, sizeof(command.state));
    source.toCharArray(command.source, sizeof(command.source));
    if (statusQueue == nullptr || xQueueSend(statusQueue, &command, 0) != pdTRUE) {
      Serial.println("Status queue full");
    }
  }

  void onRead(NimBLECharacteristic *characteristic, NimBLEConnInfo &connInfo) override {
    String payload = "{\"state\":\"" + currentStateName + "\"}";
    characteristic->setValue(payload.c_str());
  }
};

void setupBle() {
  NimBLEDevice::init(BLE_DEVICE_NAME);
  NimBLEDevice::setPower(ESP_PWR_LVL_P9);

  NimBLEServer *server = NimBLEDevice::createServer();
  server->setCallbacks(new StatusServerCallbacks());

  NimBLEService *service = server->createService(BLE_SERVICE_UUID);
  statusCharacteristic = service->createCharacteristic(
      BLE_CHAR_UUID,
      NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::NOTIFY);
  statusCharacteristic->setCallbacks(new StatusCharacteristicCallbacks());
  statusCharacteristic->setValue("{\"state\":\"success\"}");

  service->start();

  NimBLEAdvertising *advertising = NimBLEDevice::getAdvertising();
  advertising->addServiceUUID(BLE_SERVICE_UUID);
  advertising->setScanResponse(true);
  advertising->setMinPreferred(0x06);
  advertising->setMaxPreferred(0x12);
  startAdvertising();
}

void setup() {
  Serial.begin(115200);
  delay(300);

  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_YELLOW, OUTPUT);
  pinMode(PIN_GREEN, OUTPUT);
  setRgb(0, 0, 0);
  stateStartedMs = millis();
  statusQueue = xQueueCreate(8, sizeof(StatusCommand));

  setupBle();

  Serial.println("StreamGlow v2 BLE ready");
  Serial.print("Device name: ");
  Serial.println(BLE_DEVICE_NAME);
  Serial.println("Write JSON line: {\"state\":\"thinking\",\"source\":\"claude\"}");
}

void loop() {
  StatusCommand command;
  while (statusQueue != nullptr && xQueueReceive(statusQueue, &command, 0) == pdTRUE) {
    String state = String(command.state);
    String source = String(command.source);
    if (!applyState(state, source)) {
      Serial.print("Unknown state: ");
      Serial.println(state);
    }
  }

  updateLedAnimation();

  if (BLE_ADV_TIMEOUT_MS > 0 && advertisingActive && !deviceConnected && millis() - advertisingStartedMs > BLE_ADV_TIMEOUT_MS) {
    NimBLEDevice::getAdvertising()->stop();
    advertisingActive = false;
    Serial.println("BLE advertising stopped after timeout");
  }

  delay(5);
}
