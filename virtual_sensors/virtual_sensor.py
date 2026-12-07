import argparse
import json
import random
import time
from datetime import datetime
import paho.mqtt.client as mqtt

BROKER = "127.0.0.1"
PORT = 1883
TOPIC_TELEMETRY = "casa/ambiente/interno/telemetria"
TOPIC_STATUS = "casa/ambiente/interno/status"

def main():
    parser = argparse.ArgumentParser(description="Simulador de Sensor Ambiental IoT via MQTT")
    parser.add_argument(
        "--modo",
        choices=["normal", "calor"],
        default="normal",
        help="Cenário de simulação: normal (24-27°C), calor (31-35°C) ou falha (offline)"
    )
    parser.add_argument("--intervalo", type=int, default=5, help="Intervalo de envio em segundos")
    args = parser.parse_args()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="sensor_virtual_python")
    # Last Will and Testament (LWT): marca automaticamente como offline se o script cair
    client.will_set(TOPIC_STATUS, payload="offline", qos=1, retain=True)
    client.connect(BROKER, PORT, keepalive=60)
    client.loop_start()

    print(f"[INICIADO] Modo: {args.modo.upper()} | Broker: {BROKER}:{PORT}")

    try:
        client.publish(TOPIC_STATUS, "online", qos=1, retain=True)

        while True:
            if args.modo == "normal":
                temp = round(random.uniform(24.5, 27.2), 1)
                umid = round(random.uniform(58.0, 68.0), 1)
            elif args.modo == "calor":
                temp = round(random.uniform(31.0, 35.5), 1)
                umid = round(random.uniform(35.0, 45.0), 1)

            payload = {
                "temperatura": temp,
                "umidade": umid,
                "modo": args.modo,
                "timestamp": datetime.now().isoformat()
            }

            client.publish(TOPIC_TELEMETRY, json.dumps(payload), qos=1)
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Publicado -> {payload}")
            time.sleep(args.intervalo)

    except KeyboardInterrupt:
        print("\nEncerrando simulador...")
        client.publish(TOPIC_STATUS, "offline", qos=1, retain=True)
        client.loop_stop()
        client.disconnect()

if __name__ == "__main__":
    main()
