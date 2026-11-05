"""Pico 2 W MicroPython firmware - Maket Control.

Bu tek dosyayı Pico 2 W'ye main.py adıyla kopyala. Pico aşağıdaki kurulum
ayarlarıyla Wi-Fi ağına bağlanır, UDP discovery ile Raspberry Pi'yi bulur ve
GP2-GP9 üzerindeki WS2811/WS2812 hatlarını kontrol eder.
"""

import gc
import os
import socket
import time
import ubinascii

try:
    import hashlib
except ImportError:
    import uhashlib as hashlib

import machine
import network
import neopixel

try:
    import rp2

    rp2.country("TR")
except (ImportError, AttributeError):
    pass


# KURULUM AYARLARI: Pico'ya yüklemeden önce gerekirse bu dört değeri değiştir.
WIFI_SSID = "gokdemir"
WIFI_PASSWORD = "gokdemir"
DISCOVERY_PORT = 4210
HTTP_PORT = 8080

FIRMWARE_VERSION = "pico-mpy-1.4.2"
LED_PINS = tuple(range(2, 10))
MAX_PIXELS_PER_PIN = 256
MAX_BRIGHTNESS = 100  # Panel parlaklığı yüzde olarak 0-100 aralığındadır.
# Her profil (renk_sirasi, veri_hizi) bicimindedir. NeoPixel timing degeri
# 1 = 800 kHz, 0 = 400 kHz. Belirtilmeyen pinler GP2 ile ayni profili kullanir.
DEFAULT_PIN_PROFILE = ("RBG", 1)
PIN_PROFILES = {
    3: ("RBG", 0),
    4: ("RBG", 0),
}
MAX_FIRMWARE_BYTES = 128 * 1024
FIRMWARE_TEMP_FILE = "main.py.new"
FIRMWARE_BACKUP_FILE = "main.py.bak"
FIRMWARE_STATE_FILE = ".maket_ota_state"
OTA_BOOTLOADER_MARKER = "# Maket Control OTA boot guard v1"
OTA_BOOTLOADER_SOURCE = OTA_BOOTLOADER_MARKER + """
import machine
import os


def _ota_exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _ota_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


try:
    _ota_state = ""
    if _ota_exists(".maket_ota_state"):
        with open(".maket_ota_state", "r") as _ota_file:
            _ota_state = _ota_file.read().strip()

    if _ota_state == "prepare":
        if _ota_exists("main.py.bak"):
            _ota_remove("main.py")
            os.rename("main.py.bak", "main.py")
        _ota_remove("main.py.new")
        _ota_remove(".maket_ota_state")
        if hasattr(os, "sync"):
            os.sync()
        machine.reset()
    elif _ota_state == "trial":
        with open(".maket_ota_state", "w") as _ota_file:
            _ota_file.write("rollback")
        if hasattr(os, "sync"):
            os.sync()
    elif _ota_state == "rollback":
        if _ota_exists("main.py.bak"):
            _ota_remove("main.py")
            os.rename("main.py.bak", "main.py")
        _ota_remove("main.py.new")
        _ota_remove(".maket_ota_state")
        if hasattr(os, "sync"):
            os.sync()
        machine.reset()
except Exception as _ota_error:
    print("OTA boot guard hatasi:", _ota_error)
"""
HELLO_INTERVAL_MS = 5000
POLL_INTERVAL_MS = 50
REQUEST_TIMEOUT_SECONDS = 5
MAX_HTTP_HEADER_BYTES = 4096
MAX_HTTP_BODY_BYTES = 12 * 1024
GC_INTERVAL_MS = 2000


DEVICE_ID = "PICO-" + ubinascii.hexlify(machine.unique_id()).decode().upper()
DEVICE_JITTER = sum(machine.unique_id()) % 997
wlan = network.WLAN(network.STA_IF)
builtin_led = machine.Pin("LED", machine.Pin.OUT)
temperature_sensor = machine.ADC(4)
strips = {
    pin: neopixel.NeoPixel(
        machine.Pin(pin, machine.Pin.OUT),
        MAX_PIXELS_PER_PIN,
        timing=PIN_PROFILES.get(pin, DEFAULT_PIN_PROFILE)[1],
    )
    for pin in LED_PINS
}

server_ip = None
server_port = HTTP_PORT
last_hello = 0
last_poll = 0
last_gc = 0
failed_requests = 0
ota_bootloader_ready = False

WIFI_STATUS = {
    0: "beklemede",
    1: "baglaniyor",
    2: "IP bekleniyor",
    3: "IP alindi",
    -1: "baglanti hatasi",
    -2: "ag bulunamadi",
    -3: "yanlis parola",
}


def ticks_due(last_run, interval):
    return time.ticks_diff(time.ticks_ms(), last_run) >= interval


def reconnect_wait(base_ms, spread_ms):
    """Cok sayida Pico'nun ayni anda yeniden baglanmasini kademelendir."""
    jitter = (DEVICE_JITTER + time.ticks_ms()) % max(1, spread_ms)
    time.sleep_ms(base_ms + jitter)


def url_encode(value):
    safe = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.~"
    encoded = []
    for byte in str(value).encode("utf-8"):
        if byte in safe:
            encoded.append(chr(byte))
        elif byte == 32:
            encoded.append("+")
        else:
            encoded.append("%%%02X" % byte)
    return "".join(encoded)


def form_body(values):
    return "&".join(
        "%s=%s" % (url_encode(key), url_encode(value))
        for key, value in values.items()
    )


def wifi_status_text(status):
    return WIFI_STATUS.get(status, "bilinmeyen durum")


def scan_wifi():
    """Hedef SSID'nin Pico tarafindan gorulup gorulmedigini bildirir."""
    try:
        for item in wlan.scan():
            ssid = item[0].decode("utf-8", "ignore")
            if ssid == WIFI_SSID:
                print(
                    "Wi-Fi bulundu: %s, kanal=%d, RSSI=%d dBm, guvenlik=%d"
                    % (ssid, item[2], item[3], item[4])
                )
                return True
    except Exception as exc:
        print("Wi-Fi tarama hatasi:", exc)
        return None

    print("Wi-Fi taramasinda '%s' bulunamadi." % WIFI_SSID)
    print("Pico 2 W yalnizca 2.4 GHz Wi-Fi aglarini kullanabilir.")
    return False


def wifi_connect():
    if wlan.isconnected():
        return True

    if not WIFI_SSID or not WIFI_PASSWORD:
        print("Wi-Fi bilgisi yok; main.py içindeki KURULUM AYARLARI'nı doldur.")
        return False

    # Onceki yarim kalmis baglanti durumunu temizle.
    try:
        wlan.disconnect()
    except OSError:
        pass
    wlan.active(False)
    time.sleep_ms(300)
    wlan.active(True)
    try:
        # Pico W/2 W'de guc tasarrufunun baglantiyi geciktirmesini engeller.
        wlan.config(pm=0xA11140)
    except Exception:
        pass

    print("Wi-Fi baglantisi: %s" % WIFI_SSID)
    scan_wifi()
    try:
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
    except OSError as exc:
        print("wlan.connect hatasi:", exc)
        return False

    deadline = time.ticks_add(time.ticks_ms(), 30000)
    previous_status = None
    while not wlan.isconnected() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
        status = wlan.status()
        if status != previous_status:
            print("Wi-Fi durumu: %d (%s)" % (status, wifi_status_text(status)))
            previous_status = status
        if status in (-1, -2, -3):
            break
        builtin_led.toggle()
        time.sleep_ms(250)

    builtin_led.value(0)
    if wlan.isconnected():
        print("Wi-Fi baglandi:", wlan.ifconfig())
        return True

    status = wlan.status()
    print("Wi-Fi baglanamadi: %d (%s)" % (status, wifi_status_text(status)))
    if status == -3:
        print("SSID/parolayı main.py içindeki KURULUM AYARLARI'nda kontrol et:", WIFI_SSID)
    elif status == -2:
        print("Modemde 2.4 GHz ve WPA2 etkin olmalidir; WPA3-only kullanma.")
    return False


def discover_server():
    global server_ip, server_port
    if not wlan.isconnected():
        return False

    message = ("MAKET_DISCOVER|" + DEVICE_ID).encode()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(2)
        for _ in range(3):
            try:
                sock.sendto(message, ("255.255.255.255", DISCOVERY_PORT))
                response, address = sock.recvfrom(128)
                text = response.decode().strip()
                if text.startswith("MAKET_SERVER|"):
                    fields = text.split("|", 1)
                    discovered_port = HTTP_PORT
                    if len(fields) == 2:
                        try:
                            candidate = int(fields[1])
                            if 1 <= candidate <= 65535:
                                discovered_port = candidate
                        except (TypeError, ValueError):
                            pass
                    server_ip = address[0]
                    server_port = discovered_port
                    print("Gateway bulundu: %s:%d" % (server_ip, server_port))
                    return True
            except OSError:
                time.sleep_ms(400)
    finally:
        sock.close()
    server_ip = None
    print("Gateway bulunamadi")
    return False


def http_request(method, path, values=None):
    if not server_ip:
        raise OSError("Gateway adresi yok")

    body = form_body(values or {}).encode()
    address = socket.getaddrinfo(server_ip, server_port, socket.AF_INET, socket.SOCK_STREAM)[0][-1]
    sock = socket.socket()
    sock.settimeout(REQUEST_TIMEOUT_SECONDS)
    try:
        sock.connect(address)
        headers = (
            "%s %s HTTP/1.1\r\n"
            "Host: %s:%d\r\n"
            "Connection: close\r\n"
            "X-Pico-Key: %s\r\n"
            "Content-Type: application/x-www-form-urlencoded\r\n"
            "Content-Length: %d\r\n\r\n"
            % (method, path, server_ip, server_port, WIFI_PASSWORD, len(body))
        ).encode()
        sock.sendall(headers)
        if body:
            sock.sendall(body)

        response = bytearray()
        header_end = -1
        while len(response) <= MAX_HTTP_HEADER_BYTES:
            chunk = sock.recv(512)
            if not chunk:
                break
            response.extend(chunk)
            header_end = response.find(b"\r\n\r\n")
            if header_end >= 0:
                break
        if header_end < 0:
            raise OSError("Gecersiz HTTP cevabi")
        header = bytes(response[:header_end]).decode()
        status_line = header.split("\r\n", 1)[0]
        if " 200 " not in status_line:
            raise OSError(status_line)
        content_length = -1
        for line in header.split("\r\n")[1:]:
            if line.lower().startswith("content-length:"):
                content_length = int(line.split(":", 1)[1].strip())
                break
        if content_length < 0 or content_length > MAX_HTTP_BODY_BYTES:
            raise OSError("HTTP govde boyutu gecersiz")
        response_body = bytearray(response[header_end + 4 :])
        if len(response_body) > content_length:
            del response_body[content_length:]
        while len(response_body) < content_length:
            chunk = sock.recv(min(1024, content_length - len(response_body)))
            if not chunk:
                raise OSError("Eksik HTTP govdesi")
            response_body.extend(chunk)
        return bytes(response_body).decode().strip()
    finally:
        sock.close()


def remove_if_exists(path):
    try:
        os.remove(path)
    except OSError:
        pass


def ensure_ota_bootloader():
    """Yarım/bozuk güncellemede önceki main.py'yi geri getiren boot.py'yi kur."""
    existing = ""
    try:
        with open("boot.py", "r") as handle:
            existing = handle.read()
    except OSError:
        pass

    if existing and not existing.startswith(OTA_BOOTLOADER_MARKER):
        print("UYARI: Özel boot.py var; güvenli OTA devre dışı.")
        return False
    if existing == OTA_BOOTLOADER_SOURCE:
        return True

    temporary = "boot.py.new"
    remove_if_exists(temporary)
    try:
        with open(temporary, "w") as handle:
            handle.write(OTA_BOOTLOADER_SOURCE)
        if existing:
            remove_if_exists("boot.py")
        os.rename(temporary, "boot.py")
        if hasattr(os, "sync"):
            os.sync()
        print("OTA geri alma korumasi boot.py olarak kuruldu.")
        return True
    except Exception as exc:
        remove_if_exists(temporary)
        print("OTA boot.py kurulamadi:", exc)
        return False


def confirm_firmware_install():
    """Yeni sürüm gateway'e ulaştıysa deneme durumunu kalıcı olarak onayla."""
    try:
        with open(FIRMWARE_STATE_FILE, "r") as handle:
            ota_state = handle.read().strip()
    except OSError:
        return
    if ota_state != "rollback":
        return
    remove_if_exists(FIRMWARE_STATE_FILE)
    remove_if_exists(FIRMWARE_BACKUP_FILE)
    if hasattr(os, "sync"):
        os.sync()
    print("Yeni firmware onaylandi:", FIRMWARE_VERSION)


def install_firmware(expected_version, expected_size, expected_sha256, command_id):
    """Gateway'den yeni main.py'yi indir, doğrula, yedekle ve yeniden başlat."""
    if not ota_bootloader_ready:
        raise OSError("ota_boot_korumasi_hazir_degil")
    expected_size = int(expected_size)
    expected_sha256 = str(expected_sha256).lower()
    if (
        not server_ip
        or expected_size < 1
        or expected_size > MAX_FIRMWARE_BYTES
        or len(expected_sha256) != 64
        or any(character not in "0123456789abcdef" for character in expected_sha256)
    ):
        raise ValueError("firmware_bilgisi_gecersiz")

    remove_if_exists(FIRMWARE_TEMP_FILE)
    address = socket.getaddrinfo(
        server_ip, server_port, socket.AF_INET, socket.SOCK_STREAM
    )[0][-1]
    sock = socket.socket()
    sock.settimeout(REQUEST_TIMEOUT_SECONDS)
    handle = None
    try:
        sock.connect(address)
        path = (
            "/api/pico/firmware?device_id="
            + url_encode(DEVICE_ID)
            + "&sha256="
            + url_encode(expected_sha256)
        )
        request = (
            "GET %s HTTP/1.1\r\n"
            "Host: %s:%d\r\n"
            "X-Pico-Key: %s\r\n"
            "Connection: close\r\n\r\n"
            % (path, server_ip, server_port, WIFI_PASSWORD)
        ).encode()
        sock.sendall(request)

        response = bytearray()
        header_end = -1
        while len(response) < 4096:
            chunk = sock.recv(512)
            if not chunk:
                break
            response.extend(chunk)
            header_end = response.find(b"\r\n\r\n")
            if header_end >= 0:
                break
        if header_end < 0:
            raise OSError("firmware_http_basligi_gecersiz")

        header = bytes(response[:header_end]).decode()
        status_line = header.split("\r\n", 1)[0]
        if " 200 " not in status_line:
            raise OSError(status_line)
        content_length = -1
        for line in header.split("\r\n")[1:]:
            if line.lower().startswith("content-length:"):
                content_length = int(line.split(":", 1)[1].strip())
                break
        if content_length != expected_size:
            raise ValueError("firmware_boyutu_uyusmuyor")

        digest = hashlib.sha256()
        received = 0
        handle = open(FIRMWARE_TEMP_FILE, "wb")
        initial = bytes(response[header_end + 4 :])
        if initial:
            if len(initial) > expected_size:
                raise ValueError("firmware_fazla_veri")
            handle.write(initial)
            digest.update(initial)
            received = len(initial)
        while received < expected_size:
            chunk = sock.recv(min(1024, expected_size - received))
            if not chunk:
                raise OSError("firmware_eksik_indirildi")
            handle.write(chunk)
            digest.update(chunk)
            received += len(chunk)
        handle.close()
        handle = None
    except Exception:
        if handle:
            handle.close()
        remove_if_exists(FIRMWARE_TEMP_FILE)
        raise
    finally:
        sock.close()

    actual_sha256 = ubinascii.hexlify(digest.digest()).decode().lower()
    if received != expected_size or actual_sha256 != expected_sha256:
        remove_if_exists(FIRMWARE_TEMP_FILE)
        raise ValueError("firmware_sha256_uyusmuyor")

    # Bozuk/yarım bir Python dosyasını main.py yapmadan önce sözdizimini denetle.
    try:
        with open(FIRMWARE_TEMP_FILE, "r") as source_file:
            source = source_file.read()
        compile(source, FIRMWARE_TEMP_FILE, "exec")
        del source
        gc.collect()
    except Exception:
        remove_if_exists(FIRMWARE_TEMP_FILE)
        raise ValueError("firmware_python_gecersiz")

    remove_if_exists(FIRMWARE_BACKUP_FILE)
    with open(FIRMWARE_STATE_FILE, "w") as state_file:
        state_file.write("prepare")
    if hasattr(os, "sync"):
        os.sync()
    backup_created = False
    try:
        os.rename("main.py", FIRMWARE_BACKUP_FILE)
        backup_created = True
        os.rename(FIRMWARE_TEMP_FILE, "main.py")
        with open(FIRMWARE_STATE_FILE, "w") as state_file:
            state_file.write("trial")
        if hasattr(os, "sync"):
            os.sync()
    except Exception:
        if backup_created:
            remove_if_exists("main.py")
            os.rename(FIRMWARE_BACKUP_FILE, "main.py")
        remove_if_exists(FIRMWARE_TEMP_FILE)
        remove_if_exists(FIRMWARE_STATE_FILE)
        if hasattr(os, "sync"):
            os.sync()
        raise

    try:
        http_request(
            "POST",
            "/api/pico/ack",
            {
                "device_id": DEVICE_ID,
                "command_id": command_id,
                "status": "installed:" + str(expected_version),
            },
        )
    except OSError:
        pass
    print("Firmware kuruldu, yeniden baslatiliyor:", expected_version)
    time.sleep_ms(250)
    machine.reset()


def rssi():
    try:
        return wlan.status("rssi")
    except Exception:
        return 0


def temperature_celsius():
    reading = temperature_sensor.read_u16() * 3.3 / 65535
    return 27 - (reading - 0.706) / 0.001721


def send_hello():
    return http_request(
        "POST",
        "/api/pico/hello",
        {
            "device_id": DEVICE_ID,
            "ip": wlan.ifconfig()[0],
            "firmware": FIRMWARE_VERSION,
            "rssi": rssi(),
            "uptime": time.ticks_ms() // 1000,
            "free_memory": gc.mem_free(),
            "temperature": "%.1f" % temperature_celsius(),
            "channels": len(LED_PINS),
            "max_pixels": MAX_PIXELS_PER_PIN,
        },
    )


def physical_led_color(pin, red, green, blue):
    # Panel/protokol RGB kalir; yalniz fiziksel cikista pin profili uygulanir.
    order = PIN_PROFILES.get(pin, DEFAULT_PIN_PROFILE)[0]
    if order == "RGB":
        return (red, green, blue)
    if order == "RBG":
        return (red, blue, green)
    if order == "GRB":
        return (green, red, blue)
    if order == "GBR":
        return (green, blue, red)
    if order == "BRG":
        return (blue, red, green)
    if order == "BGR":
        return (blue, green, red)
    raise ValueError("pin_renk_sirasi_gecersiz")


def scaled_color(pin, red, green, blue, brightness):
    brightness = max(0, min(int(brightness), MAX_BRIGHTNESS))
    return physical_led_color(
        pin,
        max(0, min(255, int(red))) * brightness // 100,
        max(0, min(255, int(green))) * brightness // 100,
        max(0, min(255, int(blue))) * brightness // 100,
    )


def valid_target(pin, pixel):
    return pin in strips and 0 <= pixel < MAX_PIXELS_PER_PIN


def clear_all(write=True):
    for strip in strips.values():
        strip.fill((0, 0, 0))
        if write:
            strip.write()


def flush_dirty_pins(dirty_pins):
    # Pinleri sabit sirayla ve ayri latch araligiyla yaz. Farkli hizdaki
    # WS281x hatlarinda arka arkaya bitstream basmak renk bloklarini bozmasin.
    for pin in sorted(dirty_pins):
        strips[pin].write()
        time.sleep_ms(1)
    dirty_pins.clear()


def apply_command(line, dirty_pins):
    parts = line.strip().split("|")
    if len(parts) < 3 or parts[0] != "CMD":
        return None
    command_id = parts[1]
    command_type = parts[2]
    status = "ok"

    try:
        if command_type == "BUILTIN" and len(parts) >= 4:
            builtin_led.value(1 if parts[3] == "1" else 0)
        elif command_type == "PIXEL" and len(parts) >= 9:
            pin = int(parts[3])
            pixel = int(parts[4])
            if not valid_target(pin, pixel):
                raise ValueError("pixel_hedefi_gecersiz")
            strips[pin][pixel] = scaled_color(
                pin, parts[5], parts[6], parts[7], parts[8]
            )
            dirty_pins.add(pin)
        elif command_type == "FRAME" and len(parts) >= 5:
            pin = int(parts[3])
            if pin not in strips:
                raise ValueError("pin_gecersiz")
            frame = ubinascii.a2b_base64(parts[4])
            if len(frame) != MAX_PIXELS_PER_PIN * 3:
                raise ValueError("frame_boyutu_gecersiz")
            strip = strips[pin]
            for pixel in range(MAX_PIXELS_PER_PIN):
                offset = pixel * 3
                strip[pixel] = physical_led_color(
                    pin, frame[offset], frame[offset + 1], frame[offset + 2]
                )
            dirty_pins.add(pin)
        elif command_type == "OTA" and len(parts) >= 6:
            if dirty_pins:
                flush_dirty_pins(dirty_pins)
            install_firmware(parts[3], parts[4], parts[5], command_id)
        elif command_type == "IDENTIFY" and len(parts) >= 5:
            pin = int(parts[3])
            pixel = int(parts[4])
            if not valid_target(pin, pixel):
                raise ValueError("pixel_hedefi_gecersiz")
            if pin in dirty_pins:
                strips[pin].write()
                dirty_pins.remove(pin)
            previous = strips[pin][pixel]
            for _ in range(3):
                strips[pin][pixel] = (120, 120, 120)
                strips[pin].write()
                time.sleep_ms(180)
                strips[pin][pixel] = (0, 0, 0)
                strips[pin].write()
                time.sleep_ms(180)
            strips[pin][pixel] = previous
            strips[pin].write()
        elif command_type == "CLEAR_PIN" and len(parts) >= 4:
            pin = int(parts[3])
            if pin not in strips:
                raise ValueError("pin_gecersiz")
            strips[pin].fill((0, 0, 0))
            dirty_pins.add(pin)
        elif command_type == "CLEAR_ALL":
            clear_all(False)
            for pin in strips:
                dirty_pins.add(pin)
        else:
            raise ValueError("komut_gecersiz")
    except Exception as exc:
        status = "error:" + str(exc)
        print("Komut hatasi:", line, exc)

    return command_id, status


def poll_commands():
    response = http_request(
        "GET", "/api/pico/poll?device_id=" + url_encode(DEVICE_ID)
    )
    if not response:
        return
    dirty_pins = set()
    results = []
    for line in response.splitlines():
        if line.strip():
            result = apply_command(line, dirty_pins)
            if result:
                results.append(result)
    if not results:
        return

    write_error = None
    try:
        flush_dirty_pins(dirty_pins)
    except Exception as exc:
        write_error = "write_error:" + str(exc)
        print("LED toplu yazma hatasi:", exc)

    errors = [status for _, status in results if status != "ok"]
    if write_error:
        errors.append(write_error)
    last_id = results[-1][0]
    status = "ok" if not errors else "%d_error:%s" % (len(errors), errors[-1])
    try:
        http_request(
            "POST",
            "/api/pico/ack",
            {"device_id": DEVICE_ID, "command_id": last_id, "status": status},
        )
    except OSError:
        pass


def main():
    global last_hello, last_poll, last_gc, failed_requests, server_ip, server_port
    global ota_bootloader_ready
    ota_bootloader_ready = ensure_ota_bootloader()
    clear_all()
    reconnect_wait(100, 1200)
    while True:
        if not wlan.isconnected():
            server_ip = None
            server_port = HTTP_PORT
            if not wifi_connect():
                reconnect_wait(2200, 1800)
                continue

        if not server_ip and not discover_server():
            reconnect_wait(900, 1300)
            continue

        try:
            if ticks_due(last_hello, HELLO_INTERVAL_MS):
                send_hello()
                confirm_firmware_install()
                last_hello = time.ticks_ms()
            if ticks_due(last_poll, POLL_INTERVAL_MS):
                poll_commands()
                last_poll = time.ticks_ms()
            failed_requests = 0
        except OSError as exc:
            failed_requests += 1
            print("Gateway iletisim hatasi:", exc)
            if failed_requests >= 3:
                server_ip = None
                failed_requests = 0
            reconnect_wait(450, 850)
        if ticks_due(last_gc, GC_INTERVAL_MS):
            gc.collect()
            last_gc = time.ticks_ms()
        time.sleep_ms(50)


main()
