#include <SPI.h>
#include <MFRC522.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

#define SS_PIN 10
#define RST_PIN 9
#define BUZZER_PIN 8
#define SERIAL_BAUD 9600
#define RESPONSE_TIMEOUT_MS 15000UL
#define RESULT_DISPLAY_MS 2500UL

MFRC522 mfrc522(SS_PIN, RST_PIN);
LiquidCrystal_I2C lcd(0x27, 16, 2);

void showIdleScreen() {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Scan ID Card...");
  lcd.setCursor(0, 1);
  lcd.print("Ready");
}

void beepOk() {
  tone(BUZZER_PIN, 2200, 120);
  delay(140);
  noTone(BUZZER_PIN);
}

void beepDup() {
  tone(BUZZER_PIN, 1600, 90);
  delay(120);
  tone(BUZZER_PIN, 1600, 90);
  delay(120);
  noTone(BUZZER_PIN);
}

void beepErr() {
  tone(BUZZER_PIN, 550, 350);
  delay(380);
  noTone(BUZZER_PIN);
}

void printLcdLine(uint8_t row, const String &text) {
  String clean = text;
  clean.trim();
  if (clean.length() > 16) {
    clean = clean.substring(0, 16);
  }
  lcd.setCursor(0, row);
  lcd.print("                ");
  lcd.setCursor(0, row);
  lcd.print(clean);
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  SPI.begin();
  mfrc522.PCD_Init();
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);

  lcd.init();
  lcd.backlight();
  showIdleScreen();
}

void loop() {
  if (!mfrc522.PICC_IsNewCardPresent() || !mfrc522.PICC_ReadCardSerial()) {
    return;
  }

  String uidHex = "";
  for (byte i = 0; i < mfrc522.uid.size; i++) {
    if (mfrc522.uid.uidByte[i] < 0x10) {
      uidHex += "0";
    }
    uidHex += String(mfrc522.uid.uidByte[i], HEX);
  }
  uidHex.toUpperCase();

  // Clear any stale serial input before waiting for a fresh reply
  while (Serial.available() > 0) {
    Serial.read();
  }

  lcd.clear();
  printLcdLine(0, "Checking...");
  printLcdLine(1, uidHex);

  Serial.print("UID:");
  Serial.println(uidHex);

  unsigned long startMs = millis();
  String reply = "";
  bool gotReply = false;

  while (millis() - startMs < RESPONSE_TIMEOUT_MS) {
    if (Serial.available() > 0) {
      char c = (char)Serial.read();
      if (c == '\n') {
        reply.trim();
        if (reply.length() > 0) {
          gotReply = true;
          break;
        }
      } else if (c != '\r') {
        reply += c;
      }
    }
  }

  lcd.clear();
  if (!gotReply) {
    beepErr();
    printLcdLine(0, "Server Timeout");
    printLcdLine(1, "Try Again");
  } else {
    int sep = reply.indexOf('|');
    String code = sep >= 0 ? reply.substring(0, sep) : reply;
    String detail = sep >= 0 ? reply.substring(sep + 1) : "";
    code.trim();
    detail.trim();

    if (code == "OK") {
      beepOk();
      printLcdLine(0, detail.length() > 0 ? detail : "Student");
      printLcdLine(1, "Present");
    } else if (code == "DUP") {
      beepDup();
      printLcdLine(0, detail.length() > 0 ? detail : "Student");
      printLcdLine(1, "Already Scanned");
    } else {
      beepErr();
      printLcdLine(0, "Scan Blocked");
      printLcdLine(1, detail.length() > 0 ? detail : "Session Inactive");
    }
  }

  delay(RESULT_DISPLAY_MS);
  mfrc522.PICC_HaltA();
  mfrc522.PCD_StopCrypto1();
  showIdleScreen();
}
