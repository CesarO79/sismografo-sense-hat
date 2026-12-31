"""Sismógrafo casero con Sense HAT.

Vigila el acelerómetro, guarda cada sacudida en SQLite, muestra su intensidad
en la matriz de luces y publica una página web en http://localhost:8081

Proyecto educativo: NO es un sistema de alerta sísmica.
"""
import fcntl
import json
import math
import os
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

CARPETA = Path(__file__).resolve().parent
BASE_DATOS = CARPETA / "eventos.db"

DIRECCION = "127.0.0.1"  # Solo esta Raspberry Pi; "0.0.0.0" abre la web a toda la red
PUERTO = 8081

# Las intensidades están en gal (1 gal = 1 cm/s²; la gravedad son unos 981 gal)
G = 980.665
DISPARO = 8.0        # Vibración sostenida que inicia un evento; más bajo = más sensible
CALMA = 10.0         # Por debajo de este valor se considera que ya no se mueve
NIVELES = [(200, "fuerte"), (50, "media"), (0, "leve")]
ESPERA_FIN = 3.0     # Segundos de calma para cerrar un evento
GOLPE = 2.0          # Un evento más corto se clasifica como golpe
MAXIMO = 180.0       # Duración máxima de un evento
PREVIO = 5.0         # Segundos que se guardan antes del evento

COLORES = {"leve": (0, 180, 0), "media": (255, 170, 0), "fuerte": (255, 0, 0)}
LUZ_FIN = 10.0       # Segundos que la matriz sigue encendida tras el evento


def nivel_de(pico):
    return next(nombre for minimo, nombre in NIVELES if pico >= minimo)


class Detector:
    """Compara la vibración reciente con el nivel normal del lugar."""

    def __init__(self):
        self.base = None        # Gravedad: valor lento de cada eje
        self.corto = 0.0        # Energía media de 0.5 s
        self.largo = 1.0        # Energía media de 60 s, sin contar los eventos
        self.inicio_t = self.t = None
        self.evento = None
        self.historia = deque(maxlen=15000)  # Unos 3 minutos y medio de (t, gal)

    def procesar(self, t, ejes):
        """Recibe una medida en g. Devuelve el evento cuando termina."""
        if self.base is None:
            self.base, self.inicio_t, self.t = list(ejes), t, t
            return None
        dt, self.t = max(0.0, t - self.t), t
        k = 1 - math.exp(-dt / 2.0)
        self.base = [b + k * (e - b) for b, e in zip(self.base, ejes)]
        v = G * math.dist(ejes, self.base)
        self.historia.append((t, v))
        self.corto += (1 - math.exp(-dt / 0.5)) * (v * v - self.corto)

        if self.evento is None:
            normal = math.sqrt(self.largo)
            listo = t - self.inicio_t > 5
            if listo and math.sqrt(self.corto) > max(DISPARO, 4 * normal):
                self.evento = {"t": t, "ultimo": t, "pico": v, "base": list(self.base),
                               "calma": max(CALMA, 3 * normal)}
            else:
                self.largo += (1 - math.exp(-dt / 60)) * (v * v - self.largo)
            return None

        e = self.evento
        e["pico"] = max(e["pico"], v)
        if v > e["calma"]:
            e["ultimo"] = t
        agotado = t - e["t"] > MAXIMO
        if t - e["ultimo"] < ESPERA_FIN and not agotado:
            return None
        self.evento = None
        if agotado:  # La vibración continua pasa a ser lo normal
            self.largo = self.corto
        duracion = e["ultimo"] - e["t"]
        if math.dist(self.base, e["base"]) > 0.05:
            tipo = "placa movida"
        else:
            tipo = "golpe" if duracion < GOLPE else "vibración"
        return {"t": e["t"], "duracion": round(duracion, 1), "pico": round(e["pico"], 1),
                "nivel": nivel_de(e["pico"]), "tipo": tipo,
                "senal": resumir(self.historia, e["t"] - PREVIO, t, e["t"], 0.05)}


def resumir(historia, desde, hasta, origen, paso):
    """Reduce la señal al valor máximo de cada tramo: [segundos, gal]."""
    tramos = {}
    for t, v in list(historia):
        if desde <= t <= hasta:
            n = math.floor((t - origen) / paso)
            tramos[n] = max(v, tramos.get(n, 0.0))
    return [[round(n * paso, 2), round(v, 1)] for n, v in tramos.items()]


# ---------- Base de datos ----------

def conectar():
    con = sqlite3.connect(BASE_DATOS, timeout=10)
    con.execute("""CREATE TABLE IF NOT EXISTS eventos (
        id INTEGER PRIMARY KEY, ts REAL, hora_ok INTEGER, duracion REAL,
        pico REAL, nivel TEXT, tipo TEXT, senal TEXT)""")
    return con


def guardar(evento, ahora):
    ts = time.time() - (ahora - evento["t"])
    hora_ok = Path("/run/systemd/timesync/synchronized").exists()
    with closing(conectar()) as con, con:
        con.execute("""INSERT INTO eventos (ts, hora_ok, duracion, pico, nivel, tipo, senal)
                       VALUES (?,?,?,?,?,?,?)""",
                    (ts, hora_ok, evento["duracion"], evento["pico"], evento["nivel"],
                     evento["tipo"], json.dumps(evento["senal"])))


def leer_eventos():
    with closing(conectar()) as con:
        con.row_factory = sqlite3.Row
        return [dict(f) for f in con.execute(
            """SELECT id, ts, hora_ok, duracion, pico, nivel, tipo
               FROM eventos ORDER BY id DESC LIMIT 100""")]


def leer_senal(numero):
    with closing(conectar()) as con:
        fila = con.execute("SELECT senal FROM eventos WHERE id = ?", (numero,)).fetchone()
    return json.loads(fila[0]) if fila else None


# ---------- Matriz de luces ----------

class Luces:
    """Muestra la intensidad y después devuelve la matriz a como estaba."""

    def __init__(self, sense):
        self.sense = sense
        self.nivel = self.previo = self.propio = None
        self.apagar = 0.0

    def actualizar(self, t, evento):
        if evento:
            self.apagar = t + LUZ_FIN
            nivel = nivel_de(evento["pico"])
            if nivel != self.nivel:
                if self.nivel is None:
                    self.previo = self.sense.get_pixels()
                self.sense.clear(COLORES[nivel])
                self.nivel, self.propio = nivel, self.sense.get_pixels()
        elif self.nivel and t > self.apagar:
            if self.sense.get_pixels() == self.propio:
                self.sense.set_pixels(self.previo)
            self.nivel = None


# ---------- Página web ----------

class Web(BaseHTTPRequestHandler):
    detector = None

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            self.responder(200, "text/html", (CARPETA / "index.html").read_bytes())
        elif url.path == "/vivo":
            d = self.detector
            t = d.t or 0.0
            self.json({"activo": bool(d.t) and time.monotonic() - t < 3,
                       "evento": d.evento is not None,
                       "senal": resumir(d.historia, t - 30, t, t, 0.1)})
        elif url.path == "/eventos":
            self.json(leer_eventos())
        elif url.path == "/senal":
            numero = parse_qs(url.query).get("id", [""])[0]
            senal = leer_senal(int(numero)) if numero.isdecimal() and len(numero) < 16 else None
            self.json(senal, 404 if senal is None else 200)
        else:
            self.responder(404, "text/plain", b"No encontrado")

    def json(self, datos, codigo=200):
        self.responder(codigo, "application/json", json.dumps(datos).encode())

    def responder(self, codigo, tipo, cuerpo):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo + "; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *args):
        pass


# ---------- Programa principal ----------

def activar_lectura_completa():
    """Evita que el sensor mezcle medio dato viejo con medio nuevo al leerlo.

    Sin esto aparecen saltos falsos de 0.0625 g (unos 61 gal). Activa el bit
    BDU del registro CTRL_REG8 del LSM9DS1, que la librería no configura.
    """
    bus = os.open("/dev/i2c-1", os.O_RDWR)
    try:
        fcntl.ioctl(bus, 0x0706, 0x6A)  # I2C_SLAVE_FORCE, dirección del acelerómetro
        os.write(bus, bytes([0x22]))
        valor = os.read(bus, 1)[0]
        os.write(bus, bytes([0x22, valor | 0x40]))
        os.write(bus, bytes([0x22]))
        if not os.read(bus, 1)[0] & 0x40:
            raise SystemExit("No se pudo configurar el acelerómetro")
    finally:
        os.close(bus)


def quitar_saltos(entrada):
    """Corrige los pocos saltos falsos de 0.0625 g que aún deja pasar el sensor.

    Solo actúa si el salto dura una medida y la anterior y la siguiente coinciden.
    """
    previa = actual = None
    for siguiente in entrada:
        if previa:
            t, ejes = actual
            ejes = list(ejes)
            for i, (a, b) in enumerate(zip(previa[1], siguiente[1])):
                salto = abs(ejes[i] - (a + b) / 2)
                if abs(a - b) < 0.015 and abs(salto - 0.0625) < 0.008:
                    ejes[i] = (a + b) / 2
            actual = (t, ejes)
            yield actual
        previa, actual = actual, siguiente


def medidas(sense):
    """Entrega (tiempo, ejes) a la velocidad del sensor, unas 60 veces por segundo."""
    sense.set_imu_config(False, False, True)
    sense.get_accelerometer_raw()  # Enciende el sensor
    activar_lectura_completa()
    imu = sense._imu  # Acceso directo: la función pública es demasiado lenta
    ultima = time.monotonic()
    while True:
        ahora = time.monotonic()
        if imu.IMURead():
            datos = imu.getIMUData()
            if datos["accelValid"]:
                ultima = ahora
                yield ahora, datos["accel"]
        elif ahora - ultima > 10:
            raise SystemExit("El acelerómetro no responde")  # systemd lo reinicia
        time.sleep(0.004)


def main():
    from sense_hat import SenseHat
    sense = SenseHat()
    detector, luces = Detector(), Luces(sense)
    Web.detector = detector
    servidor = ThreadingHTTPServer((DIRECCION, PUERTO), Web)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    print(f"Sismógrafo en marcha: http://localhost:{PUERTO}")
    for t, ejes in quitar_saltos(medidas(sense)):
        evento = detector.procesar(t, ejes)
        luces.actualizar(t, detector.evento)
        if evento:
            print(f"{evento['tipo']} {evento['nivel']}: {evento['pico']} gal, {evento['duracion']} s")
            try:
                guardar(evento, t)
            except sqlite3.Error as error:
                print(f"No se pudo guardar el evento: {error}")


if __name__ == "__main__":
    main()
