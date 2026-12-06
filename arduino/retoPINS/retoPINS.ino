#include <Wire.h>
#include <Servo.h>
#include <Adafruit_MPR121.h>
#include "Arduino_LED_Matrix.h"
#include "gato.h"
#include "gatoAnim.h"

// pines de los servos (palo 1, 2 y 3)
const int servoPins[3] = {11, 12, 13};

// electrodos
const uint8_t stickElectrodes[3] = {0, 1, 2};

const int holdAngle = 90;      
const int releaseAngle = 180;  

const uint8_t mpr121Addr = 0x5A;

// Sensibilidad del MPR121: mas bajo = mas sensible
const uint8_t touchThreshold = 12;
const uint8_t releaseThreshold = 6;

// cuenta como que se cayo si se pasa
const unsigned long maxReactionTime = 800;

Servo sticks[3];
Adafruit_MPR121 cap = Adafruit_MPR121();
ArduinoLEDMatrix matrix;

bool active[3] = {false, false, false};
bool finished[3] = {false, false, false};
long results[3] = {-1, -1, -1};

unsigned long startTime[3];
unsigned long nextDropTime;

int releaseOrder[3];
int releasedCount = 0;
int completed = 0;
bool gameRunning = false;
bool sensorOk = false;

String inputLine = "";

bool isTouched(uint16_t touched, uint8_t electrode) {
  return touched & (1 << electrode);
}

void holdAll() {
  for (int i = 0; i < 3; i++) {
    sticks[i].write(holdAngle);
  }
}

void setup() {
  Serial.begin(9600);

  matrix.begin();
  matrix.loadSequence(gato);
  matrix.play(true);

  for (int i = 0; i < 3; i++) {
    sticks[i].attach(servoPins[i]);
  }
  holdAll();

  sensorOk = cap.begin(mpr121Addr);
  if (sensorOk) {
    cap.setThresholds(touchThreshold, releaseThreshold);
  } else {
    Serial.println("#ERROR: no encuentro el MPR121, revisar SDA, SCL, 3.3V y GND");
  }

  randomSeed(analogRead(A0));

  Serial.println("READY");
}

void startGame() {
  completed = 0;
  releasedCount = 0;
  gameRunning = true;

  for (int i = 0; i < 3; i++) {
    active[i] = false;
    finished[i] = false;
    results[i] = -1;
  }
  holdAll();

  // tiempo antes de soltar cada palo (1.5 a 4)
  nextDropTime = millis() + random(1500, 4001);

  matrix.loadSequence(gatoAnim);
  matrix.play(true);

  Serial.println("STARTED");
}

void endGame() {
  gameRunning = false;
  holdAll();

  matrix.loadSequence(gato);
  matrix.play(true);

  Serial.print("RESULT");
  for (int i = 0; i < 3; i++) {
    Serial.print(",");
    Serial.print(results[releaseOrder[i]]);
  }
  Serial.println();
}

void processCommand(String cmd) {
  cmd.trim();
  cmd.toUpperCase();

  if (cmd == "START") {
    if (gameRunning) {
      Serial.println("#Ya hay una partida en curso");
      return;
    }
    if (!sensorOk) {
      sensorOk = cap.begin(mpr121Addr);
      if (sensorOk) cap.setThresholds(touchThreshold, releaseThreshold);
    }
    if (sensorOk) {
      startGame();
    } else {
      Serial.println("ERROR,no se encuentra el MPR121 (revisar SDA, SCL, 3.3V y GND)");
    }
  } else if (cmd == "PING") {
    Serial.println("PONG");
    if (!sensorOk) {
      Serial.println("#ERROR: no encuentro el MPR121, revisar SDA, SCL, 3.3V y GND");
    }
  } else if (cmd.length() > 0) {
    Serial.print("#No conozco el comando: ");
    Serial.println(cmd);
  }
}

void readSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (inputLine.length() > 0) {
        processCommand(inputLine);
        inputLine = "";
      }
    } else if (inputLine.length() < 32) {
      inputLine += c;
    }
  }
}

void loop() {
  readSerial();

  if (!gameRunning) return;

  uint16_t touched = cap.touched();
  unsigned long now = millis();

  if (now >= nextDropTime && releasedCount < 3) {
    int available[3];
    int count = 0;

    for (int i = 0; i < 3; i++) {
      if (!finished[i] && !active[i]) {
        available[count++] = i;
      }
    }

    if (count > 0) {
      int selected = available[random(count)];

      active[selected] = true;
      startTime[selected] = now;
      releaseOrder[releasedCount++] = selected;

      sticks[selected].write(releaseAngle);

      Serial.print("#Se solto el palo ");
      Serial.println(selected + 1);

      nextDropTime = now + random(500, 2001);
    }
  }

  for (int i = 0; i < 3; i++) {
    if (active[i] && isTouched(touched, stickElectrodes[i])) {
      results[i] = now - startTime[i];
      active[i] = false;
      finished[i] = true;
      completed++;

      Serial.print("#Palo ");
      Serial.print(i + 1);
      Serial.print(" atrapado en ");
      Serial.print(results[i]);
      Serial.println(" ms");
    }

    if (active[i] && now - startTime[i] >= maxReactionTime) {
      results[i] = -1;
      active[i] = false;
      finished[i] = true;
      completed++;

      Serial.print("#Palo ");
      Serial.print(i + 1);
      Serial.println(" se cayo");
    }
  }

  if (completed == 3) {
    endGame();
  }
}
