/*
  StreamGlow v2 - ESP32-C3 TCP Firmware

  Protocol:
    TCP port 47800
    One UTF-8 JSON line per message:
      {"state":"thinking","source":"claude","message":"Analyzing code"}

  No legacy plaintext command compatibility is implemented in v2.
*/

#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>

// ===== Wi-Fi settings =====
// Change these to match your Wi-Fi network.
const char *WIFI_SSID = "YOUR_WIFI_SSID";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// ===== LED pins =====
const uint8_t PIN_RED = 5;
const uint8_t PIN_YELLOW = 6;
const uint8_t PIN_GREEN = 7;

// Set true if your LED module turns on when GPIO is LOW.
const bool ACTIVE_LOW = false;

const uint16_t TCP_PORT = 47800;
const size_t MAX_JSON_BYTES = 512;
const unsigned long CLIENT_TIMEOUT_MS = 2000;
WiFiServer server(TCP_PORT);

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
  // PromLight default: processing = yellow solid.
  setRgb(0, 255, 0);
}

void animateSuccess() {
  // PromLight default: completed/idle = green solid.
  setRgb(0, 0, 255);
}

void animateError(unsigned long elapsedMs) {
  // PromLight default: error = red blink.
  bool on = (elapsedMs / 500) % 2 == 0;
  setRgb(on ? 255 : 0, 0, 0);
}

void animateAlarm(unsigned long elapsedMs) {
  // PromLight default: waiting for confirmation/reply = yellow blink.
  bool on = (elapsedMs / 500) % 2 == 0;
  setRgb(0, on ? 255 : 0, 0);
}

void animateConversationEnd(unsigned long elapsedMs) {
  // PromLight default: conversation ended = green long-period breathe.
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

void writeJsonResponse(WiFiClient &client, bool ok, const String &detail) {
  client.print("{\"ok\":");
  client.print(ok ? "true" : "false");
  client.print(",\"state\":\"");
  client.print(currentStateName);
  client.print("\",\"detail\":\"");
  client.print(detail);
  client.println("\"}");
}

void handleClient(WiFiClient &client) {
  String line;
  unsigned long lastClientActivity = millis();
  bool done = false;

  while (client.connected() && !done) {
    updateLedAnimation();

    while (client.available()) {
      char c = client.read();
      lastClientActivity = millis();

      if (c == '\n' || c == '\r') {
        line.trim();
        if (line.length() > 0) {
          String state;
          String source;
          if (!parseStateMessage(line, state, source)) {
            writeJsonResponse(client, false, "bad-json-state-message");
          } else if (applyState(state, source)) {
            writeJsonResponse(client, true, "ok");
          } else {
            writeJsonResponse(client, false, "unknown-state");
          }
          done = true;
        }
        line = "";
      } else if (line.length() < MAX_JSON_BYTES) {
        line += c;
      } else {
        writeJsonResponse(client, false, "payload-too-large");
        done = true;
      }
    }

    if (millis() - lastClientActivity > CLIENT_TIMEOUT_MS) {
      client.stop();
    }

    delay(5);
  }

  client.stop();
}

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  Serial.print("Connecting to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    Serial.print(".");
    setRgb(0, 30, 0);
    delay(250);
    setRgb(0, 0, 0);
    delay(250);
  }

  Serial.println();
  Serial.print("Wi-Fi connected, IP: ");
  Serial.println(WiFi.localIP());
}

void setup() {
  Serial.begin(115200);
  delay(300);

  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_YELLOW, OUTPUT);
  pinMode(PIN_GREEN, OUTPUT);
  setRgb(0, 0, 0);
  stateStartedMs = millis();

  connectWifi();
  server.begin();

  Serial.print("StreamGlow v2 TCP server listening on port ");
  Serial.println(TCP_PORT);
  Serial.println("Send JSON line: {\"state\":\"thinking\",\"source\":\"claude\"}");
}

void loop() {
  WiFiClient client = server.available();
  if (client) {
    Serial.print("Client connected: ");
    Serial.println(client.remoteIP());
    handleClient(client);
    Serial.println("Client disconnected");
  }

  updateLedAnimation();
  delay(5);
}
