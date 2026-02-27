# websocket_server.py

import asyncio, json, threading, logging, websockets
from db import Database

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class WebSocketHub:
    def __init__(self):
        self.clients = set()
        self.rooms = {}  # room -> set(ws)
        self.loop = None

    async def register(self, ws):
        self.clients.add(ws)

    async def unregister(self, ws):
        self.clients.discard(ws)
        for members in self.rooms.values():
            members.discard(ws)

    async def join(self, ws, room):
        self.rooms.setdefault(room, set()).add(ws)

    async def emit_async(self, event, data, room=None):
        payload = json.dumps({"type": "event", "event": event, "data": data})
        targets = list(self.rooms.get(room, [])) if room else list(self.clients)
        for s in list(targets):
            try:
                await s.send(payload)
            except Exception:
                await self.unregister(s)

    def emit(self, event, data, room=None):
        if self.loop is not None:
            asyncio.run_coroutine_threadsafe(self.emit_async(event, data, room), self.loop)


websocket_hub = WebSocketHub()

# Mapeos de obstáculos (para incluir nombre en el evento)
OBSTACULOS = {
    1: 'Adelante',
    2: 'Adelante-Izquierda',
    3: 'Adelante-Derecha',
    4: 'Adelante-Izquierda-Derecha',
    5: 'Retrocede'
}

# ACK bus: dispositivo -> asyncio.Event
_ack_events = {}


def get_ack_event(dispositivo: int) -> asyncio.Event:
    ev = _ack_events.get(dispositivo)
    if ev is None:
        ev = asyncio.Event()
        _ack_events[dispositivo] = ev
    return ev


async def handler(connection):
    # En versiones recientes de websockets, el handler recibe solo connection
    ws = connection
    path = getattr(connection, 'path', '/')

    peer = getattr(ws, "remote_address", None)
    logging.info("WS conectado %s %s", peer, path)
    await websocket_hub.register(ws)
    try:
        # ACK de conexión
        try:
            await ws.send(json.dumps({"type": "ready", "msg": "connected"}))
            logging.info("WS ack sent to %s", peer)
        except Exception as e:
            logging.info("WS ack failed: %s", e)
            return

        while True:
            raw = await ws.recv()
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            # identify para unirse a room
            if msg.get("type") == "identify":
                dispositivo = msg.get("dispositivo")
                if dispositivo is not None:
                    await websocket_hub.join(ws, f"carrito_{dispositivo}")
                    logging.info("WS joined room carrito_%s", dispositivo)
                continue

            # eventos que envía el carrito
            if msg.get("type") == "event":
                ev = msg.get("event")
                data = msg.get("data") or {}

                if ev == "movimiento_completado":
                    disp = data.get("dispositivo")
                    if disp is not None:
                        get_ack_event(disp).set()  # liberar orquestación
                    continue

                # NUEVO: Manejar obstaculo_detectado del carrito
                if ev == "obstaculo_detectado":
                    id_dispositivo = data.get("dispositivo")
                    id_obstaculo = data.get("obstaculo")

                    if id_dispositivo is not None and id_obstaculo is not None:
                        # Determinar modo: si viene id_ejecucion es AUTO, sino MANUAL
                        id_ejecucion = data.get("id_ejecucion")
                        modo = "AUTO" if id_ejecucion is not None else "MANUAL"

                        # Registrar en BD
                        try:
                            with Database() as db:
                                db.ejecutar_sp("sp_registrar_obstaculo", [id_dispositivo, id_obstaculo, modo])
                            logging.info(
                                f"Obstáculo registrado desde carrito: dispositivo={id_dispositivo}, obstaculo={id_obstaculo}, modo={modo}")
                        except Exception as e:
                            logging.error(f"Error al registrar obstáculo desde carrito: {e}", exc_info=True)

                        # Emitir evento a todos los clientes (frontend, extensión, etc.)
                        websocket_hub.emit(
                            "obstaculo_detectado",
                            {
                                "dispositivo": id_dispositivo,
                                "obstaculo": id_obstaculo,
                                "obstaculo_nombre": OBSTACULOS.get(id_obstaculo, f"Obstáculo {id_obstaculo}"),
                                "modo": modo
                            },
                            room=f"carrito_{id_dispositivo}"
                        )

    except (websockets.ConnectionClosedOK, websockets.ConnectionClosedError):
        logging.info("WS cerrado %s", peer)
    finally:
        await websocket_hub.unregister(ws)


def start_websocket_server(host="0.0.0.0", port=5501):
    def run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        websocket_hub.loop = loop

        # Crear el servidor usando create_server directamente
        async def start_server():
            server = await websockets.serve(
                handler, host, port,
                ping_interval=30, ping_timeout=30,
                compression=None, max_queue=None, max_size=2 ** 20
            )
            logging.info("WS listening on %s:%s", host, port)
            return server

        # Ejecutar la función async
        server = loop.run_until_complete(start_server())
        loop.run_forever()

    threading.Thread(target=run, daemon=True).start()