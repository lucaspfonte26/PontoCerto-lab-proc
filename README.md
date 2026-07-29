# PontoCerto 🍺🌡️
> **Sistema Heterogêneo de Monitoramento e Previsão Térmica de Bebidas via ESP32-C3 e Raspberry Pi 3**

[![Disciplina - PCS3732](https://img.shields.io/badge/EPUSP-PCS3732_Lab_Processadores-blue)](https://www.poly.usp.br/)
[![Hardware - ESP32--C3](https://img.shields.io/badge/Hardware-ESP32--C3_SuperMini-red)](#-hardware-necess%C3%A1rio)
[![Hardware - Raspberry Pi 3](https://img.shields.io/badge/Hardware-Raspberry_Pi_3-c14438)](#-hardware-necess%C3%A1rio)

O **PontoCerto** é um projeto desenvolvido para a disciplina **PCS3732 — Laboratório de Processadores** da Escola Politécnica da USP. O sistema monitora a temperatura de bebidas à distância e **prevê o tempo restante ($t_{ETA}$)** até atingir o ponto ideal de consumo via Lei do Resfriamento de Newton. 

A arquitetura é dividida em um **Nó Móvel (ESP32-C3)** acoplado à lata e uma **Central (Raspberry Pi 3)** que atua como ponto de acesso Wi-Fi, processador central e servidor da interface Web.

---

## 👥 Integrantes

* **André Dias Terra**
* **Daniel Fialho Caetano da Silva**
* **Lucas Pereira Fontenele**

---

## 🛠️ Hardware Necessário

### **Nó Móvel (Lata)**
* 1x **ESP32-C3 SuperMini** (RISC-V)
* 1x **Sensor Térmico DS18B20** (Estanque / Inox)
* 1x Resistor de $4.7\text{ k}\Omega$ (Pull-up do barramento 1-Wire)
* 1x Powerbank USB 5V
* Braçadeira com isolamento térmico

### **Central de Processamento**
* 1x **Raspberry Pi 3 Model B** (ARM Cortex-A53, Linux)
* 1x **Shield / Board de Testes** (Freenove) contendo:
  * Display LCD1602 (I²C)
  * Buzzer Passivo (GPIO 4)
  * LED de Status (GPIO 17)
* 1x Cartão MicroSD (mínimo 16 GB com Raspberry Pi OS Lite)

---

## 🚀 Instalação e Execução

### 1. Configuração da Central (Raspberry Pi 3)

#### **Pré-requisitos na Raspberry Pi:**
Certifique-se de ter o Python 3.9+ e os utilitários de rede instalados no Linux:

```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv git hostapd dnsmasq

```

#### **Clonar o Repositório:**

```bash
git clone [https://github.com/seu-usuario/pontocerto.git](https://github.com/seu-usuario/pontocerto.git)
cd pontocerto

```

#### **Configurar o Ambiente Virtual Python:**

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

```

> *Nota: O `requirements.txt` inclui `flask`, `gpiozero`, `RPS.GPIO`, `smbus2` e `pytest`.*

#### **Configuração do Access Point (Ponto de Acesso Wi-Fi):**

A Raspberry Pi opera como Access Point local para que o nó (ESP32) e os celulares se conectem sem precisar de internet externa:

* **SSID:** `PontoCerto`
* **IP do Gateway:** `10.42.0.1`

Para subir o servidor central:

```bash
# Certifique-se de estar com o venv ativo
python3 -m src.raspberry.main

```

---

### 2. Compilação e Gravação do Firmware (ESP32-C3)

O firmware do Nó Móvel está localizado em `src/esp32/pontocerto_node/`.

#### **Opção A: Utilizando PlatformIO (Recomendado)**

1. Abra a pasta `src/esp32/pontocerto_node/` no VS Code com a extensão **PlatformIO** instalada.
2. Certifique-se de que o arquivo `platformio.ini` está configurado para a placa `esp32-c3-devkitm-1` (ou equivalente).
3. Conecte o ESP32-C3 via USB.
4. Execute o comando de compilação e upload:
```bash
pio run --target upload

```



#### **Opção B: Utilizando Arduino IDE**

1. Adicione o suporte às placas ESP32 em **Preferences > Additional Boards Manager URLs**:
`https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json`
2. Instale as bibliotecas necessárias pelo Gerenciador de Bibliotecas:
* **OneWire** (por Jim Studt et al.)
* **DallasTemperature** (por Miles Burton)


3. Selecione a placa **ESP32C3 Dev Module**.
4. Abra o arquivo `src/esp32/pontocerto_node/pontocerto_node.ino`, selecione a porta COM/TTY e clique em **Upload**.

---

### 3. Conexão do Cliente (Aplicação Web)

1. No seu celular ou computador, conecte-se à rede Wi-Fi criada pela Central:
* **SSID:** `PontoCerto`


2. Abra o navegador web de sua preferência e acesse o endereço da central:
```text
[http://10.42.0.1:5000](http://10.42.0.1:5000)

```


3. A interface Web permitirá acompanhar em tempo real o histórico térmico, a estimativa do tempo restante ($t_{ETA}$) e definir os alvos de temperatura por perfil de bebida.

---

## 🧪 Execução dos Testes Automatizados

A regra de arquitetura do projeto isola o módulo de decisão (`nucleo/`) de chamadas diretas de hardware. Isso permite validar a lógica, a máquina de estados e o estimador de resfriamento sem precisar conectar os sensores físicos.

Para rodar a suíte de testes unitários com o `pytest`:

```bash
# Na raiz do repositório (com o ambiente virtual ativo)
pytest -v

```

---

## 📁 Estrutura do Repositório

```text
.
├── src/
│   ├── esp32/               # Firmware C++ para o ESP32-C3 (Nó móvel)
│   │   └── pontocerto_node/ # Código de aquisição, filtro e enlace HTTP
│   └── raspberry/           # Software Python para a Raspberry Pi 3 (Central)
│       ├── nucleo/          # Estimador linear de Newton e máquina de estados (Código Puro)
│       ├── infra/           # Receptor de telemetria, API Flask e banco SQLite
│       ├── drivers/         # Drivers I/O local (LCD1602, Buzzer e LEDs)
│       └── main.py          # Ponto de entrada do servidor da Central
├── app/                     # Interface Web / PWA da aplicação
├── tests/                   # Suíte de testes automatizados com pytest
├── docs/                    # Esquemáticos, diagramas D2 e relatórios
├── requirements.txt         # Dependências Python da Central
└── README.md                # Documentação do projeto

```

---

## 📄 Licença

Este projeto é desenvolvido para fins acadêmicos como parte da disciplina PCS3732 da Escola Politécnica da USP.

```

```