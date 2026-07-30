/*
  ESP32-C3 AI Status LED Indicator

  Protocol:
    TCP port 8080
    Send one line per command, for example:
      thinking
      ai
      busy
      success
      error
      alarm
      off

    "STATE thinking" and "{\"state\":\"thinking\"}" are also accepted.
*/

#include <Arduino.h>
#include <WiFi.h>

// ===== Wi-Fi settings =====
const char *WIFI_SSID = "YOUR_WIFI_SSID";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// ===== LED pins =====
// Change these to match your ESP32-C3 board wiring.
const uint8_t PIN_RED = 5;
const uint8_t PIN_YELLOW = 6;
const uint8_t PIN_GREEN = 7;

// Set true if your LED module turns on when the GPIO is LOW.
const bool ACTIVE_LOW = false;

const uint16_t TCP_PORT = 8080;
WiFiServer server(TCP_PORT);

enum AiState {
  STATE_OFF,
  STATE_THINKING,
  STATE_AI,
  STATE_BUSY,
  STATE_SUCCESS,
  STATE_ERROR,
  STATE_ALARM
};

AiState currentState = STATE_OFF;
String currentStateName = "off";
unsigned long lastFrameMs = 0;
uint8_t frame = 0;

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

void setState(AiState nextState, const String &name) {
  if (currentState == nextState) {
    return;
  }

  currentState = nextState;
  currentStateName = name;
  lastFrameMs = 0;
  frame = 0;

  Serial.print("State changed: ");
  Serial.println(currentStateName);
}

String normalizeCommand(String command) {
  command.trim();
  command.toLowerCase();

  if (command.startsWith("state ")) {
    command = command.substring(6);
    command.trim();
  }

  int jsonKey = command.indexOf("\"state\"");
  if (jsonKey >= 0) {
    int colon = command.indexOf(':', jsonKey);
    int firstQuote = command.indexOf('"', colon + 1);
    int secondQuote = command.indexOf('"', firstQuote + 1);
    if (colon >= 0 && firstQuote >= 0 && secondQuote > firstQuote) {
      command = command.substring(firstQuote + 1, secondQuote);
      command.trim();
    }
  }

  return command;
}

bool applyCommand(String command) {
  command = normalizeCommand(command);

  if (command == "thinking" || command == "think" || command == "analysis") {
    setState(STATE_THINKING, "thinking");
    return true;
  }
  if (command == "ai" || command == "generating" || command == "generate") {
    setState(STATE_AI, "ai");
    return true;
  }
  if (command == "busy" || command == "command" || command == "executing") {
    setState(STATE_BUSY, "busy");
    return true;
  }
  if (command == "success" || command == "ok" || command == "done") {
    setState(STATE_SUCCESS, "success");
    return true;
  }
  if (command == "error" || command == "failed" || command == "fail") {
    setState(STATE_ERROR, "error");
    return true;
  }
  if (command == "alarm" || command == "blocked" || command == "critical") {
    setState(STATE_ALARM, "alarm");
    return true;
  }
  if (command == "off" || command == "close" || command == "idle") {
    setState(STATE_OFF, "off");
    return true;
  }

  return false;
}

uint8_t pulseValue(unsigned long nowMs, uint16_t periodMs) {
  uint16_t phase = nowMs % periodMs;
  if (phase < periodMs / 2) {
    return map(phase, 0, periodMs / 2, 20, 255);
  }
  return map(phase, periodMs / 2, periodMs, 255, 20);
}

void animateThinking(unsigned long nowMs) {
  // Coherent marquee: red -> yellow -> green, with a dim trailing light.
  if (nowMs - lastFrameMs < 130) {
    return;
  }

  lastFrameMs = nowMs;
  frame = (frame + 1) % 3;

  if (frame == 0) setRgb(255, 60, 0);
  if (frame == 1) setRgb(0, 255, 60);
  if (frame == 2) setRgb(60, 0, 255);
}

void animateAi(unsigned long nowMs) {
  // Soft slow marquee, each LED fades in and out with an offset.
  const uint16_t period = 2400;
  uint8_t r = pulseValue(nowMs + 0, period);
  uint8_t y = pulseValue(nowMs + period / 3, period);
  uint8_t g = pulseValue(nowMs + (period * 2) / 3, period);

  setRgb(r / 3, y / 3, g / 3);
}

void animateBusy(unsigned long nowMs) {
  // Yellow slow blink.
  bool on = (nowMs / 600) % 2 == 0;
  setRgb(0, on ? 255 : 0, 0);
}

void animateSuccess() {
  setRgb(0, 0, 255);
}

void animateError(unsigned long nowMs) {
  // Red fast blink.
  bool on = (nowMs / 140) % 2 == 0;
  setRgb(on ? 255 : 0, 0, 0);
}

void animateAlarm(unsigned long nowMs) {
  // Red/yellow alternating warning light.
  bool redOn = (nowMs / 180) % 2 == 0;
  setRgb(redOn ? 255 : 0, redOn ? 0 : 255, 0);
}

void updateLedAnimation() {
  unsigned long nowMs = millis();

  switch (currentState) {
    case STATE_THINKING:
      animateThinking(nowMs);
      break;
    case STATE_AI:
      animateAi(nowMs);
      break;
    case STATE_BUSY:
      animateBusy(nowMs);
      break;
    case STATE_SUCCESS:
      animateSuccess();
      break;
    case STATE_ERROR:
      animateError(nowMs);
      break;
    case STATE_ALARM:
      animateAlarm(nowMs);
      break;
    case STATE_OFF:
    default:
      setRgb(0, 0, 0);
      break;
  }
}

void handleClient(WiFiClient &client) {
  client.println("ESP32-C3 AI status LED ready");
  client.print("Current state: ");
  client.println(currentStateName);

  String line;
  unsigned long lastClientActivity = millis();

  while (client.connected()) {
    updateLedAnimation();

    while (client.available()) {
      char c = client.read();
      lastClientActivity = millis();

      if (c == '\n' || c == '\r') {
        line.trim();
        if (line.length() > 0) {
          if (line.equalsIgnoreCase("ping")) {
            client.println("pong");
          } else if (applyCommand(line)) {
            client.print("ok ");
            client.println(currentStateName);
          } else {
            client.print("error unknown_state ");
            client.println(line);
          }
        }
        line = "";
      } else if (line.length() < 128) {
        line += c;
      }
    }

    if (millis() - lastClientActivity > 300000) {
      client.stop();
    }

    delay(5);
  }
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

  connectWifi();
  server.begin();

  Serial.print("TCP server listening on port ");
  Serial.println(TCP_PORT);
  Serial.println("Send: thinking / ai / busy / success / error / alarm / off");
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
