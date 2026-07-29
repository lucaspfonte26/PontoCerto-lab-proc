#include <OneWire.h>
#include <DallasTemperature.h>

const int oneWireBus = 4;

OneWire oneWire(oneWireBus);
DallasTemperature sensors(&oneWire);

void setup() {
  Serial.begin(115200);
  
  sensors.begin();
  
  Serial.println("Barramento 1-Wire iniciado.");
}

void loop() {
  sensors.requestTemperatures(); 
  
  float temperatureC = sensors.getTempCByIndex(0);
  
  if (temperatureC == -127.00) {
    Serial.println("Falha na leitura! Verifique os cabos e o resistor de 4.7kΩ.");
  } else {
    Serial.print("Temperatura atual: ");
    Serial.print(temperatureC);
    Serial.println(" ºC");
  }
  
  delay(2000);
}