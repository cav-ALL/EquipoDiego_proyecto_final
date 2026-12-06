import argparse
import errno
import queue
import random
import socket
import sys
import threading
import time
import traceback

# Valores del juego, deben coincidir con los del .ino si se cambian alla
maxReactionTime = 800
firstDropMinMs = 1500
firstDropMaxMs = 4000
dropMinMs = 500
dropMaxMs = 2000


def readArgs():
    p = argparse.ArgumentParser(
        description="Simula el Arduino del juego de los palos. Escucha en un puerto TCP local; "
                    "en puente.py usa PUERTO_SERIAL=socket://127.0.0.1:7778"
    )
    p.add_argument("--puerto", dest="port", type=int, default=7778, help="puerto TCP donde escucha (default 7778)")
    p.add_argument("--manual", action="store_true",
                   help="tu atrapas los palos presionando Enter en esta consola")
    p.add_argument("--promedio", dest="average", type=int, default=320, help="tiempo de reaccion promedio en ms (modo automatico)")
    p.add_argument("--desviacion", dest="deviation", type=int, default=90, help="variacion del tiempo de reaccion en ms (modo automatico)")
    p.add_argument("--prob-caida", dest="fallChance", type=float, default=0.15, help="probabilidad de que un palo se caiga (0 a 1, modo automatico)")
    p.add_argument("--semilla", dest="seed", type=int, help="semilla para que los resultados se repitan")
    p.add_argument("--sin-sensor", dest="noSensor", action="store_true",
                   help="simula que el MPR121 no esta conectado (para probar el manejo de errores)")
    p.add_argument("--sin-ready", dest="noReady", action="store_true",
                   help="no manda READY al conectarse, como la UNO R4 cuando ya estaba encendida")
    return p.parse_args()


def millis():
    return int(time.monotonic() * 1000)


class Game:
    def __init__(self, args, send, keyPresses):
        self.args = args
        self.send = send
        self.keyPresses = keyPresses
        self.gameRunning = False

    def startGame(self):
        self.gameRunning = True
        self.active = [False] * 3
        self.finished = [False] * 3
        self.results = [-1] * 3
        self.startTime = [0] * 3
        self.target = [None] * 3
        self.releaseOrder = []
        self.completed = 0
        self.nextDropTime = millis() + random.randint(firstDropMinMs, firstDropMaxMs)
        while not self.keyPresses.empty():
            self.keyPresses.get_nowait()
        self.send("STARTED")
        if self.args.manual:
            print(">> Partida iniciada. Presiona Enter cuando veas que se solto un palo.")

    def command(self, cmd):
        cmd = cmd.strip().upper()
        if cmd == "START":
            if self.gameRunning:
                self.send("#Ya hay una partida en curso")
            elif self.args.noSensor:
                self.send("ERROR,no se encuentra el MPR121 (revisar SDA, SCL, 3.3V y GND)")
            else:
                self.startGame()
        elif cmd == "PING":
            self.send("PONG")
            if self.args.noSensor:
                self.send("#ERROR: no encuentro el MPR121, revisar SDA, SCL, 3.3V y GND")
        elif cmd:
            self.send(f"#No conozco el comando: {cmd}")

    def autoReactionTime(self):
        if random.random() < self.args.fallChance:
            return None
        t = int(random.gauss(self.args.average, self.args.deviation))
        return max(120, t)

    def step(self):
        if not self.gameRunning:
            return
        now = millis()

        if now >= self.nextDropTime and len(self.releaseOrder) < 3:
            available = [i for i in range(3) if not self.active[i] and not self.finished[i]]
            if available:
                i = random.choice(available)
                self.active[i] = True
                self.startTime[i] = now
                self.releaseOrder.append(i)
                if not self.args.manual:
                    self.target[i] = self.autoReactionTime()
                self.send(f"#Se solto el palo {i + 1}")
                if self.args.manual:
                    print(f">> PALO {i + 1}  (Enter!)")
                self.nextDropTime = now + random.randint(dropMinMs, dropMaxMs)

        if self.args.manual:
            while not self.keyPresses.empty():
                pressTime = self.keyPresses.get_nowait()
                activeSticks = [i for i in range(3) if self.active[i]]
                if activeSticks:
                    i = min(activeSticks, key=lambda k: self.startTime[k])
                    self.catchStick(i, pressTime - self.startTime[i])

        for i in range(3):
            if not self.active[i]:
                continue
            elapsed = now - self.startTime[i]
            target = self.target[i]
            if target is not None and target <= maxReactionTime and elapsed >= target:
                self.catchStick(i, elapsed)
            elif elapsed >= maxReactionTime:
                self.results[i] = -1
                self.finishStick(i)
                self.send(f"#Palo {i + 1} se cayo")

        if self.completed == 3:
            self.gameRunning = False
            self.send("RESULT," + ",".join(str(self.results[i]) for i in self.releaseOrder))
            if self.args.manual:
                print(">> Partida terminada.\n")

    def catchStick(self, i, reactionTime):
        if reactionTime > maxReactionTime:
            return
        self.results[i] = reactionTime
        self.finishStick(i)
        self.send(f"#Palo {i + 1} atrapado en {reactionTime} ms")

    def finishStick(self, i):
        self.active[i] = False
        self.finished[i] = True
        self.completed += 1


def readKeyboard(keyPresses):
    for _ in sys.stdin:
        keyPresses.put(millis())


def serveClient(conn, args, keyPresses):
    conn.setblocking(False)
    buffer = b""

    def send(line):
        print(f"   -> {line}")
        conn.sendall((line + "\r\n").encode())

    game = Game(args, send, keyPresses)
    if args.noSensor:
        send("#ERROR: no encuentro el MPR121, revisar SDA, SCL, 3.3V y GND")
    if not args.noReady:
        send("READY")

    while True:
        try:
            data = conn.recv(1024)
            if not data:
                return
            buffer += data
        except BlockingIOError:
            pass

        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            text = line.decode(errors="ignore").strip()
            if text:
                print(f"<-    {text}")
                game.command(text)

        game.step()
        time.sleep(0.002)


def errorReason(e):
    code = getattr(e, "winerror", None) or e.errno
    if code in (10048, errno.EADDRINUSE):
        return "ya lo esta usando otro programa (otro simulador abierto en otra terminal?)"
    if code in (10013, errno.EACCES):
        return "Windows lo tiene reservado (pasa con Hyper-V, WSL o Docker)"
    return str(e)


def main():
    args = readArgs()
    if args.seed is not None:
        random.seed(args.seed)

    keyPresses = queue.Queue()
    if args.manual:
        threading.Thread(target=readKeyboard, args=(keyPresses,), daemon=True).start()

    port = args.port
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        server.bind(("127.0.0.1", port))
    except OSError as e:
        print(f"No se pudo usar el puerto {port}: {errorReason(e)}")
        print("Prueba con otro, por ejemplo: python simulador_arduino.py --puerto 7779")
        print("(y pon el mismo en PUERTO de puente.py)")
        sys.exit(1)
    server.listen(1)
    server.settimeout(0.5)

    mode = "manual (Enter para atrapar)" if args.manual else (
        f"automatico (~{args.average} ms, {int(args.fallChance * 100)}% de caidas)")
    print(f"Arduino simulado en socket://127.0.0.1:{port}  modo {mode}")
    print("Esperando a puente.py... (Ctrl+C para salir)\n")

    try:
        while True:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            print("puente.py se conecto")
            try:
                serveClient(conn, args, keyPresses)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                pass
            except Exception:
                print("El simulador tuvo un error con esta conexion:")
                traceback.print_exc()
            finally:
                conn.close()
            print("puente.py se desconecto, esperando otra conexion...\n")
    except KeyboardInterrupt:
        print("\nCerrando simulador")
    finally:
        server.close()


if __name__ == "__main__":
    main()
