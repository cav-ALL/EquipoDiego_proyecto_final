import os
import sys
import threading
import time
from getpass import getpass

import requests
import serial


# poner url en "url.txt"
urlPath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "url.txt")


def readUrl():
    try:
        with open(urlPath, encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


serverUrl = readUrl()

#serialPort = "COM3" #arduino fisico
serialPort = "socket://127.0.0.1:7778" #simulador
baudRate = 9600

gameTimeout = 20.0    # segundos sin RESULT antes de dar la partida por perdida
sendRetries = 3

serverUrl = serverUrl.rstrip("/")
http = requests.Session()
http.headers["Content-Type"] = "application/json"


# --- Servidor ----------------------------------------------------------------

class ServerError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def callServer(method, route, data=None):
    try:
        r = http.request(method, serverUrl + route, json=data, timeout=5, allow_redirects=False)
    except requests.RequestException as e:
        raise ServerError(f"no hay conexion con el servidor ({e.__class__.__name__})") from e

    if r.status_code in (301, 302, 303, 307, 308):
        raise ServerError("el servidor nos mando a un login, revisa que el puerto del Codespace este en Public")
    try:
        response = r.json()
    except ValueError as e:
        raise ServerError(f"el servidor no contesto JSON (HTTP {r.status_code}), revisa la URL") from e
    if r.status_code >= 400:
        raise ServerError(response.get("mensaje", f"HTTP {r.status_code}"), r.status_code)
    return response


def login():
    print("\n--- Iniciar sesion ---")
    print("Deja el nombre vacio para jugar como invitado.")
    while True:
        name = input("Nombre: ").strip()
        data = {"uName": name}
        if name:
            data["uPass"] = getpass("Contraseña: ")
        try:
            session = callServer("POST", "/sessions", data)
        except ServerError as e:
            print(f"  ! {e}\n")
            continue
        print(f"  {session['mensaje']}. Jugando como {session['uName']} (sesion {session['sID']}).")
        return session


def setSessionState(session, state):
    try:
        callServer("PUT", f"/sessions/{session['sID']}", {"state": state})
    except ServerError as e:
        print(f"  ! No se pudo marcar la sesion como '{state}': {e}")


def sendGame(session, times):
    data = {"sID": session["sID"], "t1": times[0], "t2": times[1], "t3": times[2]}
    for attempt in range(1, sendRetries + 1):
        try:
            return callServer("POST", "/games", data)
        except ServerError as e:
            print(f"  ! No se pudo guardar (intento {attempt}): {e}")
            time.sleep(1)
    print(f"  ! Se perdio la partida: {data}")
    return None


# --- Arduino -----------------------------------------------------------------

def readLine(arduino):
    return arduino.readline().decode(errors="ignore").strip()


def waitReady(arduino, seconds=4):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        line = readLine(arduino)
        if line == "READY":
            return True
        if line:
            print(f"  Arduino: {line.lstrip('#').strip()}")
    return False


def sendPing(arduino, seconds=3):
    arduino.reset_input_buffer()
    arduino.write(b"PING\n")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        line = readLine(arduino)
        if line == "PONG":
            return True
        if line:
            print(f"  Arduino: {line.lstrip('#').strip()}")
    return False


def connectArduino(arduino, port):
    if waitReady(arduino):
        print("Arduino listo.")
    elif sendPing(arduino):
        print("Arduino listo (ya estaba encendido, por eso no mando READY).")
    else:
        print(f"\nEl Arduino no contesta en {port}. Puede ser que:")
        if port.startswith("socket://"):
            print("  - el simulador no este corriendo o este en otro puerto")
        else:
            print("  - ese no sea el puerto del Arduino (revisalo en el Arduino IDE, menu Herramientas > Puerto)")
            print("  - no se haya subido retoPINS.ino a la placa")
            print("  - el Monitor Serie del Arduino IDE este abierto")
        sys.exit(1)


def parseResult(line):
    parts = line.split(",")
    if len(parts) < 4:
        raise ValueError(line)
    return [int(x) for x in parts[1:4]]


def playGame(arduino, session):
    arduino.reset_input_buffer()
    arduino.write(b"START\n")
    print("START! Atrapa los palos...")

    notifier = threading.Thread(target=setSessionState, args=(session, "jugando"), daemon=True)
    notifier.start()

    deadline = time.monotonic() + gameTimeout
    while time.monotonic() < deadline:
        line = readLine(arduino)
        if not line or line == "STARTED":
            continue

        if line.startswith("RESULT"):
            try:
                times = parseResult(line)
            except ValueError:
                print(f"  ! Llego un resultado raro: {line}")
                break
            text = ", ".join("cayo" if t < 0 else f"{t} ms" for t in times)
            print(f"Resultado: {text}")
            notifier.join(timeout=5)
            if sendGame(session, times):
                print("  Guardado.")
            return

        if line.startswith("ERROR"):
            print(f"! El Arduino reporto un error: {line.partition(',')[2]}")
            break

        print(f"  {line.lstrip('#').strip()}")
    else:
        print("! El Arduino no mando resultados a tiempo.")

    notifier.join(timeout=5)
    setSessionState(session, "esperando")


# --- Programa principal ------------------------------------------------------

def main():
    if not serverUrl:
        print(f"Falta la URL del Codespace: ponla en {os.path.normpath(urlPath)}")
        print("(una sola linea, por ejemplo https://<nombre>-5000.app.github.dev)")
        sys.exit(1)

    port = serialPort
    print(f"Conectando con el Arduino en {port}...")
    try:
        arduino = serial.serial_for_url(port, baudRate, timeout=0.1)
    except serial.SerialException as e:
        print(f"No se pudo abrir {port}: {e}")
        if port.startswith("socket://"):
            print("Revisa que simulador_arduino.py este corriendo y con el mismo puerto.")
        else:
            print("Si tienes abierto el Monitor Serie del Arduino IDE, cierralo (solo uno puede usar el puerto).")
        sys.exit(1)

    session = None
    try:
        connectArduino(arduino, port)
        print(f"Servidor: {serverUrl}")
        session = login()

        while True:
            option = input("\n[Enter] jugar   [c] cambiar de usuario   [q] salir > ").strip().lower()
            if option == "q":
                break
            if option == "c":
                setSessionState(session, "cerrada")
                session = None
                session = login()
                continue
            if option:
                continue
            playGame(arduino, session)

    except (KeyboardInterrupt, EOFError):
        print()
    except serial.SerialException as e:
        if port.startswith("socket://"):
            print(f"\nSe perdio la conexion con el simulador: {e}")
        else:
            print(f"\nSe desconecto el Arduino: {e}")
    finally:
        if session:
            setSessionState(session, "cerrada")
            print("Sesion cerrada.")
        arduino.close()


if __name__ == "__main__":
    main()
