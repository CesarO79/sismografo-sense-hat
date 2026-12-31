# Sismógrafo casero con Raspberry Pi y Sense HAT

Vigila las vibraciones con el acelerómetro del Sense HAT, registra cada sacudida y la muestra en la matriz de luces y en una página web local.

> **Proyecto educativo. No es una alerta sísmica.** No avisa antes de un sismo, solo nota movimientos claros y puede confundir un portazo o un camión con un temblor. Sigue siempre las alertas oficiales.

![Página del sismógrafo con la señal en vivo, la forma de un evento y la lista de eventos](docs/pagina.png)

*Captura con medidas reales de la placa.*

<details>
<summary>Ver en pantalla estrecha</summary>

![La misma página en una ventana estrecha](docs/pantalla-estrecha.png)

</details>

## Características

- Unas 60 medidas por segundo.
- Registro de hora, duración, intensidad y forma de cada evento en SQLite.
- Clasificación en golpe, vibración o placa movida.
- Señal en vivo e historial en la página web.
- Arranque automático al encender la Raspberry Pi.

## Requisitos

- Raspberry Pi con Raspberry Pi OS y navegador web.
- Placa Sense HAT.
- Python 3.

Probado en una Raspberry Pi 4 Model B con Python 3.13.

## Instalación

1. Instala la librería del Sense HAT y reinicia:

   ```bash
   sudo apt update && sudo apt install sense-hat
   sudo reboot
   ```

2. Descarga este repositorio, entra en su carpeta y ejecuta:

   ```bash
   ./instalar.sh
   ```

3. Abre <http://localhost:8081> en la Raspberry Pi.

Coloca la placa sobre una superficie firme, lejos de ventiladores y altavoces. Si mueves la carpeta del proyecto, vuelve a ejecutar `./instalar.sh`.

## Intensidad

Se mide en gal (1 gal = 1 cm/s²). Es la sacudida que siente la placa, no la magnitud de un sismo.

| Color | Nivel | Máximo del evento |
|---|---|---|
| Verde | Leve | Menos de 50 gal |
| Amarillo | Media | De 50 a 200 gal |
| Rojo | Fuerte | 200 gal o más |

La matriz se apaga 10 segundos después del evento y recupera el dibujo anterior.

## Cómo detecta

1. Resta la gravedad de cada eje para quedarse solo con el movimiento.
2. Compara la vibración del último medio segundo con la normal del último minuto.
3. Abre un evento si supera 8 gal y es 4 veces mayor que lo normal.
4. Lo cierra tras 3 segundos de calma, o a los 3 minutos.

| Tipo | Criterio |
|---|---|
| Golpe | Dura menos de 2 segundos |
| Vibración | Dura 2 segundos o más |
| Placa movida | La placa queda con otra inclinación |

### Lecturas falsas del sensor

El acelerómetro LSM9DS1 puede entregar un dato a medio actualizar, lo que produce saltos falsos de 0.0625 g (unos 61 gal). El programa activa la opción *Block Data Update* del sensor y descarta los saltos sueltos que quedan. Si ves golpes repetidos de unos 61 gal y duración 0, inclina un poco la placa.

## Configuración

Edita las constantes al principio de `sismografo.py` y reinicia el servicio.

| Constante | Valor inicial | Uso |
|---|---|---|
| `DISPARO` | `8.0` | Sensibilidad en gal: súbelo si hay falsas detecciones |
| `NIVELES` | `200`, `50`, `0` | Límites de intensidad |
| `LUZ_FIN` | `10.0` | Segundos de luz tras el evento |
| `DIRECCION` | `"127.0.0.1"` | Quién puede abrir la página |
| `PUERTO` | `8081` | Puerto de la página |

Con `DIRECCION = "0.0.0.0"`, la página se abre desde otros dispositivos de la red. No tiene contraseña: úsalo solo en una red de confianza.

## Control del servicio

```bash
systemctl --user status sismografo         # Ver el estado
systemctl --user restart sismografo        # Reiniciar
systemctl --user stop sismografo           # Parar hasta el próximo encendido
systemctl --user disable --now sismografo  # Quitar el arranque automático
```

Detenlo antes de usar otro programa que lea el acelerómetro o el giroscopio, porque puede alterar las medidas.

## Archivos

| Archivo | Contenido |
|---|---|
| `sismografo.py` | Detector, base de datos, matriz y servidor web |
| `index.html` | Página web |
| `instalar.sh` | Instalación del servicio de arranque |
| `eventos.db` | Historial; se crea al usarlo y no se sube al repositorio |
