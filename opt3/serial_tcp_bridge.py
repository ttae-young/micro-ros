import argparse
import socket
import threading
import serial

PORT = "COM7"
BAUD = 460800
TCP_PORT = 8888
SERIAL_WRITE_TIMEOUT = 1


def forward_to_serial(ser, data):
    # A timed-out write may have transmitted a prefix; do not replay it.
    if ser.write(data) != len(data):
        raise serial.SerialException("Incomplete COM7 write")


def bridge(bind_host):
    with serial.Serial(PORT, BAUD, timeout=0.01, write_timeout=SERIAL_WRITE_TIMEOUT) as ser:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind((bind_host, TCP_PORT))
            server.listen(1)
            print(f"COM7 bridge listening on TCP {TCP_PORT}", flush=True)
            conn, addr = server.accept()
            with conn:
                print(f"WSL connected from {addr}", flush=True)
                stopped = threading.Event()
                errors = []

                def stop_connection():
                    stopped.set()
                    try:
                        conn.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

                def serial_to_tcp():
                    try:
                        while not stopped.is_set():
                            data = ser.read(4096)
                            if data:
                                conn.sendall(data)
                    except (OSError, serial.SerialException) as exc:
                        if not stopped.is_set():
                            errors.append(exc)
                        stop_connection()

                reader = threading.Thread(target=serial_to_tcp, daemon=True)
                reader.start()
                try:
                    while not stopped.is_set():
                        data = conn.recv(4096)
                        if not data:
                            break
                        forward_to_serial(ser, data)
                finally:
                    stop_connection()
                    reader.join(timeout=1)
                if errors:
                    raise errors[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind-host", default="127.0.0.1")
    bridge(parser.parse_args().bind_host)
