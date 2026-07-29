# PontoCerto 🍺🌡️
> **Sistema de Monitoramento Remoto de Temperatura de Bebidas via ESP32**

O **PontoCerto** é um projeto desenvolvido para a disciplina **PCS3732 - Laboratório de Processadores** da Escola Politécnica da Universidade de São Paulo (EPUSP). 

O sistema utiliza um microcontrolador **ESP32** conectado a um sensor de temperatura para realizar a leitura contínua de bebidas e transmitir os dados via rede Wi-Fi local para um aplicativo móvel/web. O objetivo principal é permitir que o usuário acompanhe a temperatura em tempo real à distância e receba alertas automáticos no exato momento em que a bebida atingir o ponto ideal de consumo.


## Integrantes
* **Lucas Pereira Fontenele**
* **Daniel Fialho Caetano da Silva**
* **André Dias Terra**



## Funcionalidades
- [x] **Leitura Contínua de Temperatura:** Aquisição de dados em tempo real utilizando sensor térmico.
- [x] **Conectividade Wi-Fi Local:** Comunicação sem fio via ESP32 integrada à rede local.
- [x] **Monitoramento Remoto:** Transmissão contínua de métricas de temperatura para a interface gráfica.
- [x] **Sistema de Alertas/Notificações:** Alerta instantâneo ao usuário no aplicativo quando a bebida atinge a temperatura desejada (*"Ponto Certo"*).


## Arquitetura do Sistema & Tecnologias

### **Hardware**
* **Microcontrolador:** ESP32 (Wi-Fi / Bluetooth Dual-Core)
* **Sensor de Temperatura:** DS18B20 
* **Alimentação e Circuitos Auxiliares:** Resistores de pull-up e fonte/bateria local

### **Software & Firmware**
* **Firmware ESP32:** C/C++ (Arduino IDE / ESP-IDF)
* **Protocolo de Comunicação:** HTTP REST / WebSockets / MQTT (Rede Local)
* **Aplicação/Interface:** Frontend Web ou Mobile (React Native / Flutter / HTML-CSS-JS)


## Fluxo de Funcionamento

```
+------------------+         +------------------+         +-------------------+
|  Sensor Térmico  | ------> |      ESP32       | ------> | App / Interface   |
| (Mede Bebida)    |  Leitura| (Processa e Envia|  Wi-Fi  | (Exibe dados e    |
+------------------+   GPIO  +------------------+  Local  |  dispara alertas) |
                                                          +-------------------+
```

1. **Coleta de Dados:** O sensor de temperatura imerso/acoplado ao recipiente realiza a leitura analógica ou digital.
2. **Processamento:** O ESP32 realiza a conversão, filtragem e formatação da temperatura lida.
3. **Transmissão:** Os dados são enviados via Soquete/HTTP/WebSockets para a rede Wi-Fi local.
4. **Notificação:** O aplicativo monitora a faixa de temperatura configurada pelo usuário e aciona um alerta sonoro/visual assim que atinge o limiar desejado.


## Estrutura do Repositório (Mudar depois)

```text
.
├── firmware/             # Código-fonte para o ESP32 (C/C++)
│   ├── include/          # Arquivos de cabeçalho (.h)
│   └── src/              # Arquivo principal (main.cpp / sketch.ino)
├── app/                  # Código do aplicativo mobile / interface web
├── docs/                 # Esquemáticos, relatórios e diagramas de circuito
└── README.md             # Documentação do projeto
```


## Como Executar o Projeto (Ajustar depois)

1. **Configuração do Hardware:**
   - Conecte o sensor de temperatura ao pino de dados do ESP32 (ex: GPIO 4).
   - Adicione o resistor de pull-up (4.7kΩ) se estiver utilizando o sensor DS18B20.

2. **Compilação do Firmware:**
   - Abra a pasta `firmware/` na **Arduino IDE** ou **VS Code (PlatformIO)**.
   - Configure as credenciais de Wi-Fi (`SSID` e `PASSWORD`) no arquivo de configuração do firmware.
   - Faça o upload do código para o ESP32.

3. **Iniciando a Aplicação:**
   - Execute o aplicativo e conecte-o ao mesmo endereço IP local atribuído ao ESP32.
   - Defina a temperatura limite e inicie o monitoramento!
