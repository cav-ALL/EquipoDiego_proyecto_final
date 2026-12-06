# Proyecto Final: Maquina de reflejos

TC1004B — Equipo Diego.

Resumen de funcionamiento: un Arduino suelta tres tubos de cobre por medio de servos y un sensor MPR121 mide cuánto se tarda el usuario en atraparlos. Los tiempos se guardan en un servidor usando la cuenta del usuario, y se pueden observar en un tablero we.

## Requisitos

- Arduino UNO R4 WiFi, sensor MPR121, 3 servos y el cableao correspondiente (si no se tienen se puede usar el simulador)
- Arduino IDE con las librerías **Adafruit MPR121** y **Servo** (mismo caso que arriba)
- Python 3 instalado en una computadora
- Una cuenta de GitHub con acceso a Codespaces

## 1. Arduino

Conexiones:

| Componente | Conexión |
|---|---|
| MPR121 SDA / SCL | A4 / A5 del Arduino |
| MPR121 VCC / GND | 3.3V / GND |
| Electrodos 0, 1 y 2 del MPR121 | tubos 1, 2 y 3 |
| Señal de los servos | pines 11, 12 y 13 |
| Alimentación de los servos | fuente de 5V, con su GND unido al GND del Arduino |

Abrir `arduino/retoPINS/retoPINS.ino` en el Arduino IDE y cargarlo.

En caso de otra configuracion, cambiar las variables del programa.

## 2. Servidor (GitHub Codespaces)

Abrir el repositorio en un Codespace y ejecutar:

```bash
cd webservice
pip install -r requirements.txt
python app.py
```

Para hacer publico el puerto del servidor, naveagar a la pestaña **Ports**, hacer clic derecho en el puerto abierto **5000** → **Port Visibility** → **Public**. Con esto se puede copiar la URL

## 3. Computadora

1. Instalar librerias:

   ```bash
   cd laptop
   pip install --user -r requirements.txt
   ```

2. Pegar la URL dentro de `url.txt` (una sola línea).
3. En `laptop/puente.py`, cambiar el valor de la variable `serialPort` al puerto usado para el Arduino (por default `COM3`; aparece en el Arduino IDE al conectarse).
4. Asegurarse de cerra el Serial Monitor del Arduino IDE y correr:

   ```bash
   python puente.py
   ```

## 4. Jugar

- El puente pide nombre y contraseña. Si el nombre no existe, se crea una cuenta; si se deja vacío, se usa una cuenta `invitado` por default.
- Colocar los tubos en los servos y presionar **Enter** para empezar una partida. **c** cambia de usuario y **q** cierra sesion.
- Abrir la URL en el navegador para ver el tablero.

## EX. Simulador

En caso de no tener un Arduino o algun sensor a la mano se puede usar el simulador.

Para activarlo, descomentar la línea `serialPort = "socket://127.0.0.1:7778"` en `laptop/puente.py` y, en otra terminal, correr el simulador antes que el puente:

```bash
cd laptop
python simulador_arduino.py
```
