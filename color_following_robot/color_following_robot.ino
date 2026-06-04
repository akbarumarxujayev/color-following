#include <WiFi.h>
#include <WebServer.h>

const char* ssid = "prince";
const char* password = "11111111";

// ESP32-S3 -> L298N
const int ENA = 4;
const int IN1 = 5;
const int IN2 = 6;
const int IN3 = 7;
const int IN4 = 15;
const int ENB = 16;

const int ENA_CHANNEL = 0;
const int ENB_CHANNEL = 1;
const int PWM_FREQ = 1000;
const int PWM_RESOLUTION = 8;

int motorSpeed = 150; // 0-255

WebServer server(80);

void setSpeed(int leftSpeed, int rightSpeed) {
  leftSpeed = constrain(leftSpeed, 0, 255);
  rightSpeed = constrain(rightSpeed, 0, 255);

  ledcWrite(ENA_CHANNEL, leftSpeed);
  ledcWrite(ENB_CHANNEL, rightSpeed);
}

void stopCar() {
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, LOW);
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, LOW);
  setSpeed(0, 0);
}

void forwardCar() {
  digitalWrite(IN1, HIGH);
  digitalWrite(IN2, LOW);
  digitalWrite(IN3, HIGH);
  digitalWrite(IN4, LOW);
  setSpeed(motorSpeed, motorSpeed);
}

void backwardCar() {
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, HIGH);
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, HIGH);
  setSpeed(motorSpeed, motorSpeed);
}

void leftCar() {
  digitalWrite(IN1, LOW);
  digitalWrite(IN2, HIGH);
  digitalWrite(IN3, HIGH);
  digitalWrite(IN4, LOW);
  setSpeed(motorSpeed, motorSpeed);
}

void rightCar() {
  digitalWrite(IN1, HIGH);
  digitalWrite(IN2, LOW);
  digitalWrite(IN3, LOW);
  digitalWrite(IN4, HIGH);
  setSpeed(motorSpeed, motorSpeed);
}

void handleRoot() {
  server.send(200, "text/plain", "ESP32-S3 motor server. Use /cmd?cmd=FORWARD");
}

void handleCommand() {
  String cmd = server.arg("cmd");
  cmd.toUpperCase();

  if (server.hasArg("speed")) {
    motorSpeed = constrain(server.arg("speed").toInt(), 0, 255);
  }

  if (cmd == "FORWARD") {
    forwardCar();
  } else if (cmd == "BACKWARD") {
    backwardCar();
  } else if (cmd == "LEFT") {
    leftCar();
  } else if (cmd == "RIGHT") {
    rightCar();
  } else {
    cmd = "STOP";
    stopCar();
  }

  server.send(200, "text/plain", "OK " + cmd);
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);

  Serial.print("WiFi ulanmoqda");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  Serial.println();
  Serial.print("ESP32-S3 IP: ");
  Serial.println(WiFi.localIP());
  Serial.print("Buyruq manzili: http://");
  Serial.print(WiFi.localIP());
  Serial.println("/cmd?cmd=FORWARD");
}

void setup() {
  Serial.begin(115200);
  delay(500);

  pinMode(IN1, OUTPUT);
  pinMode(IN2, OUTPUT);
  pinMode(IN3, OUTPUT);
  pinMode(IN4, OUTPUT);

  ledcSetup(ENA_CHANNEL, PWM_FREQ, PWM_RESOLUTION);
  ledcSetup(ENB_CHANNEL, PWM_FREQ, PWM_RESOLUTION);
  ledcAttachPin(ENA, ENA_CHANNEL);
  ledcAttachPin(ENB, ENB_CHANNEL);

  stopCar();
  connectWiFi();

  server.on("/", handleRoot);
  server.on("/cmd", handleCommand);
  server.begin();

  Serial.println("Motor server tayyor.");
}

void loop() {
  server.handleClient();

  if (WiFi.status() != WL_CONNECTED) {
    stopCar();
    connectWiFi();
  }
}
