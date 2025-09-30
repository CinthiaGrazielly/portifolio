"""
db_setup.py
Cria as tabelas MySQL necessárias e coleções básicas no MongoDB (sem índices para economizar espaço).
"""

import os
from dotenv import load_dotenv
import mysql.connector
from pymongo import MongoClient
import logging

# Carregar variáveis do .env
load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("db_setup")

# -------------------------
# MySQL connection info
# -------------------------
MYSQL_HOST = os.getenv("MYSQLHOST", "mysql")
MYSQL_PORT = int(os.getenv("MYSQLPORT", "3306"))
MYSQL_USER = os.getenv("MYSQLUSER", "root")
MYSQL_PASSWORD = os.getenv("MYSQLPASSWORD", "root")
MYSQL_DB = os.getenv("MYSQL_DATABASE", "railway")

# -------------------------
# MongoDB info (Railway apenas)
# -------------------------
MONGO_URL = os.getenv("MONGO_URL")  # URI Railway com usuário/senha corretos

# -------------------------
# Funções
# -------------------------
def init_mysql():
    try:
        logger.info("Conectando ao MySQL em %s:%s...", MYSQL_HOST, MYSQL_PORT)
        conn = mysql.connector.connect(
            host=MYSQL_HOST,
            port=MYSQL_PORT,
            user=MYSQL_USER,
            password=MYSQL_PASSWORD,
            database=MYSQL_DB
        )
        cursor = conn.cursor()
        logger.info("Criando tabelas MySQL (if not exists)...")

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INT AUTO_INCREMENT PRIMARY KEY,
            sku VARCHAR(64) UNIQUE,
            name VARCHAR(255) NOT NULL,
            description TEXT,
            category VARCHAR(100),
            price DECIMAL(10,2),
            cost DECIMAL(10,2),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INT AUTO_INCREMENT PRIMARY KEY,
            first_name VARCHAR(100),
            last_name VARCHAR(100),
            email VARCHAR(255) UNIQUE,
            cpf VARCHAR(20) UNIQUE,
            phone VARCHAR(30),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INT AUTO_INCREMENT PRIMARY KEY,
            order_number VARCHAR(100) UNIQUE,
            customer_id INT,
            total DECIMAL(10,2),
            status VARCHAR(50),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE SET NULL
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS inventory (
            id INT AUTO_INCREMENT PRIMARY KEY,
            product_id INT,
            warehouse VARCHAR(255),
            quantity INT,
            last_updated DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            source VARCHAR(100),
            action TEXT,
            details TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """)

        conn.commit()
        logger.info("Tabelas MySQL criadas/confirmadas com sucesso.")
    except Exception as e:
        logger.exception("Erro ao inicializar MySQL: %s", e)
    finally:
        if 'cursor' in locals():
            cursor.close()
        if 'conn' in locals() and conn.is_connected():
            conn.close()


def init_mongo():
    try:
        logger.info("Conectando ao MongoDB em %s", MONGO_URL)
        client = MongoClient(MONGO_URL)
        db = client['eshop']

        # criar apenas coleções básicas, sem índices
        collections = ['customers', 'products', 'orders', 'inventory', 'activity_logs']
        for col in collections:
            if col not in db.list_collection_names():
                db.create_collection(col)
            logger.info("Garantido collection básica para %s (sem índices)", col)

        logger.info("MongoDB inicializado com sucesso (sem índices para economizar espaço).")
    except Exception as e:
        logger.exception("Erro ao inicializar MongoDB: %s", e)


# -------------------------
# Execução
# -------------------------
if __name__ == "__main__":
    logger.info("Iniciando setup dos bancos...")
    init_mysql()
    init_mongo()
    logger.info("Setup concluído.")
