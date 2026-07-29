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
  
  // O índice 0 captura o valor do primeiro (e único) sensor conectado a este pino
  float temperatureC = sensors.getTempCByIndex(0);
  
  // Validação: -127 significa falha elétrica, ausência de sensor ou falta do resistor
  if (temperatureC == -127.00) {
    Serial.println("Falha na leitura! Verifique os cabos e o resistor de 4.7kΩ.");
  } else {
    Serial.print("Temperatura atual: ");
    Serial.print(temperatureC);
    Serial.println(" ºC");
  }
  
  delay(2000);
}