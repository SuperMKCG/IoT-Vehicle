# routes.py
from flask import Blueprint, request, jsonify
from flask_cors import CORS, cross_origin
from db import Database
from websocket_server import websocket_hub, get_ack_event
import asyncio
import json
import logging

# Configurar logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Mapeos de operaciones y obstáculos
OPERACIONES = {
    1: 'Adelante', 2: 'Atrás', 3: 'Detener',
    4: 'Vuelta adelante derecha', 5: 'Vuelta adelante izquierda',
    6: 'Vuelta atrás derecha', 7: 'Vuelta atrás izquierda',
    8: 'Giro 90° derecha', 9: 'Giro 90° izquierda',
    10: 'Giro 360° derecha', 11: 'Giro 360° izquierda'
}

OBSTACULOS = {
    1: 'Adelante',
    2: 'Adelante-Izquierda',
    3: 'Adelante-Derecha',
    4: 'Adelante-Izquierda-Derecha',
    5: 'Retrocede'
}

routes = Blueprint("routes", __name__)

CORS(routes, resources={
    r"/api/*": {
        "origins": "https://supermkcg.github.io",
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"]
    }
})

# --------- Movimientos ---------
@routes.route("/api/movimiento/registrar", methods=["POST"])
def movimiento_registrar():
    data = request.get_json() or {}
    id_dispositivo = data.get("id_dispositivo")
    id_ejecucion = data.get("id_ejecucion")  # None cuando es manual
    id_operacion = data.get("id_operacion")
    velocidad = data.get("velocidad")

    if id_dispositivo is None or id_operacion is None or velocidad is None:
        return jsonify({"error": "Campos requeridos: id_dispositivo, id_operacion, velocidad"}), 400

    modo_req = data.get("modo")
    if modo_req:
        modo = modo_req.upper()
        if modo not in ("MANUAL", "AUTO"):
            return jsonify({"error": "modo inválido (MANUAL|AUTO)"}), 400
    else:
        modo = "AUTO" if id_ejecucion is not None else "MANUAL"

    with Database() as db:
        resultado = db.ejecutar_sp(
            "sp_registrar_movimiento",
            [id_dispositivo, id_ejecucion, id_operacion, modo, velocidad]
        )

    websocket_hub.emit(
        "comando_carrito",
        {
            "dispositivo": id_dispositivo,
            "id_ejecucion": id_ejecucion,
            "operacion": id_operacion,
            "operacion_nombre": OPERACIONES.get(id_operacion, f"Operación {id_operacion}"),
            "velocidad": velocidad
        },
        room=f"carrito_{id_dispositivo}"
    )

    return jsonify(resultado)

@routes.route("/api/movimiento/ultimo/<int:id_dispositivo>", methods=["GET"])
def ultimo_movimiento(id_dispositivo):
    with Database() as db:
        resultado = db.ejecutar_sp("sp_ultimo_movimiento", [id_dispositivo])
    return jsonify(resultado)

@routes.route("/api/movimiento/ultimos10/<int:id_dispositivo>", methods=["GET"])
def ultimos10_movimientos(id_dispositivo):
    with Database() as db:
        resultado = db.ejecutar_sp("sp_ultimos10_movimientos", [id_dispositivo])
    return jsonify(resultado)

# --------- Secuencias (AUTO) ---------
@routes.route("/api/secuencia/demo/agregar", methods=["POST", "OPTIONS"])
@cross_origin(origins="https://supermkcg.github.io", methods=["POST", "OPTIONS"])
def agregar_demo():
    data = request.get_json() or {}
    id_dispositivo = data.get("id_dispositivo")
    nombre = data.get("nombre")
    velocidad = data.get("velocidad")
    pasos = data.get("pasos") or []

    if id_dispositivo is None or not nombre or velocidad is None:
        return jsonify({"error": "Campos requeridos: id_dispositivo, nombre, velocidad"}), 400

    if not isinstance(pasos, list) or len(pasos) == 0:
        return jsonify({"error": "Se requiere al menos un paso en el array 'pasos'"}), 400

    pasos_json = json.dumps(pasos)
    logger.info(f"Creando secuencia: {nombre}, pasos: {len(pasos)}")

    with Database() as db:
        resultado = db.ejecutar_sp("sp_agregar_secuencia_demo", [id_dispositivo, nombre, velocidad, pasos_json])

    return jsonify(resultado)

@routes.route("/api/secuencia/<int:id_secuencia>/pasos", methods=["GET"])
def obtener_pasos_secuencia(id_secuencia):
    with Database() as db:
        resultado = db.ejecutar_sp("sp_obtener_pasos_secuencia", [id_secuencia])
    return jsonify(resultado)

@routes.route("/api/secuencia/demo/ultimas20/<int:id_dispositivo>", methods=["GET"])
def ultimas20_demo(id_dispositivo):
    with Database() as db:
        resultado = db.ejecutar_sp("sp_ultimas20_demo", [id_dispositivo])
    return jsonify(resultado)

@routes.route("/api/secuencia/demo/repetir", methods=["POST", "OPTIONS"])
@cross_origin(origins="https://supermkcg.github.io", methods=["POST", "OPTIONS"])
def repetir_demo():
    data = request.get_json() or {}
    id_dispositivo = data.get("id_dispositivo")
    id_secuencia = data.get("id_secuencia")

    if id_dispositivo is None or id_secuencia is None:
        return jsonify({"error": "Campos requeridos: id_dispositivo, id_secuencia"}), 400

    logger.info(f"Repetir secuencia: dispositivo={id_dispositivo}, secuencia={id_secuencia}")

    with Database() as db:
        info = db.ejecutar_sp("sp_repetir_demo", [id_dispositivo, id_secuencia])

        if not info:
            logger.error("No se pudo crear la ejecución")
            return jsonify({"error": "No se pudo crear la ejecución"}), 500

        id_ejecucion = info[0].get("id_ejecucion")
        logger.info(f"Ejecución creada: id_ejecucion={id_ejecucion}")

        pasos_bd = db.ejecutar_sp("sp_obtener_pasos_secuencia", [id_secuencia])
        logger.info(f"Pasos obtenidos desde BD: {len(pasos_bd)} pasos")

        if not pasos_bd:
            logger.warning(f"No se encontraron pasos para la secuencia {id_secuencia}")
            return jsonify({"error": f"No se encontraron pasos para la secuencia {id_secuencia}"}), 400

        pasos = []
        for p in pasos_bd:
            operacion = p.get("id_operacion")
            velocidad = p.get("velocidad")
            if operacion and velocidad:
                pasos.append({"operacion": operacion, "velocidad": velocidad})
            else:
                logger.warning(f"Paso inválido: {p}")

        logger.info(f"Pasos procesados: {len(pasos)} pasos válidos")

    websocket_hub.emit(
        "secuencia_iniciada",
        {"dispositivo": id_dispositivo, "id_ejecucion": id_ejecucion, "id_secuencia": id_secuencia},
        room=f"carrito_{id_dispositivo}"
    )

    asyncio.run_coroutine_threadsafe(
        _run_orquestacion_ack(id_dispositivo, id_ejecucion, pasos),
        websocket_hub.loop
    )

    return jsonify({"response": "ok", "id_ejecucion": id_ejecucion, "info": info})

@routes.route("/api/secuencia/ejecutar", methods=["POST", "OPTIONS"])
@cross_origin(origins="https://supermkcg.github.io", methods=["POST", "OPTIONS"])
def ejecutar_secuencia():
    data = request.get_json() or {}
    id_dispositivo = data.get("id_dispositivo")
    id_secuencia = data.get("id_secuencia")

    if id_dispositivo is None or id_secuencia is None:
        return jsonify({"error": "Campos requeridos: id_dispositivo, id_secuencia"}), 400

    logger.info(f"Ejecutar secuencia: dispositivo={id_dispositivo}, secuencia={id_secuencia}")

    with Database() as db:
        info = db.ejecutar_sp("sp_ejecutar_secuencia", [id_dispositivo, id_secuencia])

        if not info:
            logger.error("No se pudo crear la ejecución")
            return jsonify({"error": "No se pudo crear la ejecución"}), 500

        id_ejecucion = info[0].get("id_ejecucion")
        logger.info(f"Ejecución creada: id_ejecucion={id_ejecucion}")

        pasos_bd = db.ejecutar_sp("sp_obtener_pasos_secuencia", [id_secuencia])
        logger.info(f"Pasos obtenidos desde BD: {len(pasos_bd)} pasos")

        if not pasos_bd:
            logger.warning(f"No se encontraron pasos para la secuencia {id_secuencia}")
            return jsonify({"error": f"No se encontraron pasos para la secuencia {id_secuencia}"}), 400

        pasos = []
        for p in pasos_bd:
            operacion = p.get("id_operacion")
            velocidad = p.get("velocidad")
            if operacion and velocidad:
                pasos.append({"operacion": operacion, "velocidad": velocidad})
            else:
                logger.warning(f"Paso inválido: {p}")

        logger.info(f"Pasos procesados: {len(pasos)} pasos válidos")

    websocket_hub.emit(
        "secuencia_iniciada",
        {"dispositivo": id_dispositivo, "id_ejecucion": id_ejecucion, "id_secuencia": id_secuencia},
        room=f"carrito_{id_dispositivo}"
    )

    asyncio.run_coroutine_threadsafe(
        _run_orquestacion_ack(id_dispositivo, id_ejecucion, pasos),
        websocket_hub.loop
    )

    return jsonify({"response": "ok", "id_ejecucion": id_ejecucion, "info": info})

# Función helper para orquestación (se usa en repetir y ejecutar)
async def _run_orquestacion_ack(id_dispositivo, id_ejecucion, pasos):
    logger.info(f"Iniciando orquestación: dispositivo={id_dispositivo}, ejecucion={id_ejecucion}, pasos={len(pasos)}")

    if not pasos:
        logger.warning("No hay pasos para orquestar")
        return

    for idx, p in enumerate(pasos, 1):
        operacion = p.get("operacion")
        velocidad = p.get("velocidad")

        if operacion is None or velocidad is None:
            logger.warning(f"Paso {idx} inválido: operacion={operacion}, velocidad={velocidad}")
            continue

        logger.info(f"Ejecutando paso {idx}/{len(pasos)}: operacion={operacion}, velocidad={velocidad}")

        try:
            with Database() as db:
                resultado = db.ejecutar_sp(
                    "sp_registrar_movimiento",
                    [id_dispositivo, id_ejecucion, operacion, "AUTO", velocidad]
                )
            logger.info(f"Movimiento registrado en BD: paso {idx}, resultado={resultado}")
        except Exception as e:
            logger.error(f"Error al registrar movimiento en BD (paso {idx}): {e}", exc_info=True)
            continue

        ev = get_ack_event(id_dispositivo)
        ev.clear()

        websocket_hub.emit(
            "comando_carrito",
            {
                "dispositivo": id_dispositivo,
                "id_ejecucion": id_ejecucion,
                "operacion": operacion,
                "operacion_nombre": OPERACIONES.get(operacion, f"Operación {operacion}"),
                "velocidad": velocidad
            },
            room=f"carrito_{id_dispositivo}"
        )

        logger.info(f"Comando enviado por WS: paso {idx}")

        try:
            await asyncio.wait_for(ev.wait(), timeout=1.5)
            logger.info(f"ACK recibido del carrito: paso {idx}")
        except asyncio.TimeoutError:
            logger.warning(f"Timeout esperando ACK del carrito: paso {idx}")

    logger.info(f"Orquestación finalizada: dispositivo={id_dispositivo}, ejecucion={id_ejecucion}")

    websocket_hub.emit(
        "secuencia_finalizada",
        {"dispositivo": id_dispositivo, "id_ejecucion": id_ejecucion},
        room=f"carrito_{id_dispositivo}"
    )

# --------- Obstáculos ---------
@routes.route("/api/obstaculo/registrar", methods=["POST"])
def registrar_obstaculo():
    data = request.get_json() or {}
    id_dispositivo = data.get("id_dispositivo")
    id_obstaculo = data.get("id_obstaculo")
    id_ejecucion = data.get("id_ejecucion")

    if id_dispositivo is None or id_obstaculo is None:
        return jsonify({"error": "Campos requeridos: id_dispositivo, id_obstaculo"}), 400

    modo_req = data.get("modo")
    if modo_req:
        modo = modo_req.upper()
        if modo not in ("MANUAL", "AUTO"):
            return jsonify({"error": "modo inválido (MANUAL|AUTO)"}), 400
    else:
        modo = "AUTO" if id_ejecucion is not None else "MANUAL"

    with Database() as db:
        resultado = db.ejecutar_sp("sp_registrar_obstaculo", [id_dispositivo, id_obstaculo, modo])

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

    return jsonify(resultado)

@routes.route("/api/obstaculo/ultimo/<int:id_dispositivo>", methods=["GET"])
def ultimo_obstaculo(id_dispositivo):
    with Database() as db:
        data = db.ejecutar_sp("sp_ultimo_obstaculo", [id_dispositivo])
    r = data[0] if isinstance(data, list) and data else {}
    return jsonify(r)

@routes.route("/api/obstaculo/ultimos10/<int:id_dispositivo>", methods=["GET"])
def ultimos10_obstaculos(id_dispositivo):
    with Database() as db:
        resultado = db.ejecutar_sp("sp_ultimos10_obstaculos", [id_dispositivo])
    return jsonify(resultado)