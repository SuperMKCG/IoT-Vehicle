import logging
from flask import Flask
from flask_cors import CORS
from routes import routes
from websocket_server import start_websocket_server

# Configurar logging ANTES de iniciar la app
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

app = Flask(__name__)
app.config["DEBUG"] = True

CORS(app, resources={
    r"/api/*": {
        "origins": "https://supermkcg.github.io",
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"]
    }
})

app.register_blueprint(routes)

if __name__ == "__main__":
    # WS en 5501 (wss detrás del proxy)
    start_websocket_server(host="0.0.0.0", port=5501)
    # API HTTP en 5500 (https detrás del proxy)
    app.run(host="0.0.0.0", port=5500, debug=True, use_reloader=False)