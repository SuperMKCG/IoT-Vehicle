import mysql.connector
import os

class Database:
    def __init__(self):
        self.conn = mysql.connector.connect(
            host=os.getenv("DB_HOST", "instancia-iot.cvy8c4yoevxq.us-east-1.rds.amazonaws.com"),
            user=os.getenv("DB_USER", "admin"),
            password=os.getenv("DB_PASS", "Admin12345#!"),
            database=os.getenv("DB_NAME", "carrito_iot"),
            autocommit=False
        )
        self.cursor = self.conn.cursor(dictionary=True)

    def ejecutar_sp(self, sp_name, params=None):
        if params is None:
            params = []
        self.cursor.callproc(sp_name, params)
        resultados = []
        for result in self.cursor.stored_results():
            resultados.extend(result.fetchall())
        self.conn.commit()
        return resultados

    def cerrar(self):
        try:
            self.cursor.close()
        finally:
            self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc:
            self.conn.rollback()
        self.cerrar()