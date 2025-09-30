"""
app.py - Streamlit application for E-Shop Brasil
Features:
 - CRUD for Products (MySQL), Customers (Mongo), Orders (MySQL/Mongo hybrid), Inventory
 - LGPD basics: masking, pseudonymization, encryption (Fernet)
 - Logs: local file, Mongo activity_logs, MySQL logs
 - Logistics: distance calculation and simple demand forecast (moving average)
"""

import os
import streamlit as st
from dotenv import load_dotenv
from pymongo import MongoClient
import mysql.connector
import logging
from cryptography.fernet import Fernet
from datetime import datetime
import hashlib
import pandas as pd
from geopy.distance import geodesic
import plotly.express as px
import uuid
import time

# --- Load environment ---
load_dotenv()
USE_RAILWAY = os.getenv("USE_RAILWAY", "true").lower() == "true"

# Mongo selection
MONGO_URL = os.getenv("RAILWAY_MONGO_URL") if USE_RAILWAY else os.getenv("LOCAL_MONGO_URL")
# MySQL selection (Railway)
MYSQL_HOST = os.getenv("RAILWAY_MYSQL_HOST")
MYSQL_PORT = int(os.getenv("RAILWAY_MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("RAILWAY_MYSQL_USER")
MYSQL_PASSWORD = os.getenv("RAILWAY_MYSQL_PASSWORD")
MYSQL_DB = os.getenv("RAILWAY_MYSQL_DB")

# logging
LOG_FILE = os.getenv("LOG_FILE", "logs/app.log")
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
logging.basicConfig(filename=LOG_FILE, level=logging.INFO,
                    format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger("eshop_app")

# Fernet key handling
SECRET_KEY_FILE = "secret.key"
FERNET_KEY_ENV = os.getenv("FERNET_KEY", "GENERATE_AT_RUNTIME")
if FERNET_KEY_ENV == "GENERATE_AT_RUNTIME" and not os.path.exists(SECRET_KEY_FILE):
    key = Fernet.generate_key()
    with open(SECRET_KEY_FILE, "wb") as f:
        f.write(key)
    FERNET_KEY = key
elif FERNET_KEY_ENV != "GENERATE_AT_RUNTIME":
    FERNET_KEY = FERNET_KEY_ENV.encode()
else:
    # load existing
    with open(SECRET_KEY_FILE, "rb") as f:
        FERNET_KEY = f.read()

fernet = Fernet(FERNET_KEY)

# --- DB connections ---
# MongoDB
try:
    mongo_client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=5000)
    mongo_db = mongo_client['eshop']
    m_customers = mongo_db['customers']
    m_products = mongo_db['products']
    m_orders = mongo_db['orders']
    m_inventory = mongo_db['inventory']
    m_activity = mongo_db['activity_logs']
except Exception as e:
    st.error(f"Erro ao conectar ao MongoDB: {e}")
    logger.exception("Mongo connection failed: %s", e)
    raise e

# MySQL
def get_mysql_conn():
    return mysql.connector.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DB
    )

# helper: write log to all sinks
def write_log(source, action, details=None):
    ts = datetime.utcnow()
    # local file via logging
    logger.info(f"{source} | {action} | {details}")
    # mongo
    try:
        m_activity.insert_one({"source": source, "action": action, "details": details, "created_at": ts})
    except Exception:
        logger.exception("Não foi possível inserir log no MongoDB.")
    # mysql
    try:
        conn = get_mysql_conn()
        cur = conn.cursor()
        cur.execute("INSERT INTO logs (source, action, details) VALUES (%s, %s, %s)",
                    (source, action, str(details)))
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        logger.exception("Não foi possível inserir log no MySQL (possível permissões/endpoint).")

# --- LGPD utilities ---
def mask_email(email):
    try:
        local, domain = email.split("@")
        if len(local) <= 2:
            masked = local[0] + "*"
        else:
            masked = local[0] + "***" + local[-1]
        return masked + "@" + domain
    except Exception:
        return email

def mask_cpf(cpf):
    # keep last two digits, mask the rest
    only = "".join(ch for ch in cpf if ch.isdigit())
    if len(only) <= 2:
        return "*" * len(only)
    masked = "*" * (len(only)-2) + only[-2:]
    return masked

def pseudonymize_id(text):
    return hashlib.sha256(text.encode()).hexdigest()

def encrypt_text(plain_text):
    if plain_text is None:
        return None
    return fernet.encrypt(plain_text.encode()).decode()

def decrypt_text(token):
    if token is None:
        return None
    return fernet.decrypt(token.encode()).decode()

# --- Streamlit UI ---
st.set_page_config(page_title="E-Shop Brasil - Gestão", layout="wide")
st.title("E-Shop Brasil — Gestão (CRUD, LGPD, Logs, Logística)")

menu = st.sidebar.selectbox("Área", [
    "Dashboard",
    "Clientes (MongoDB)",
    "Produtos (MySQL)",
    "Pedidos (MySQL/Mongo)",
    "Estoque (MySQL)",
    "Logística",
    "LGPD & Segurança",
    "Logs & Atividades",
    "Setup DB"
])

# ---------- DASHBOARD ----------
if menu == "Dashboard":
    st.header("Resumo")
    # counts
    cust_count = m_customers.count_documents({})
    prod_count = 0
    order_count = 0
    try:
        conn = get_mysql_conn()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM products")
        prod_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM orders")
        order_count = cur.fetchone()[0]
        cur.close()
        conn.close()
    except Exception as e:
        st.warning("Não foi possível ler as tabelas MySQL (verifique conexão).")
    st.metric("Clientes (MongoDB)", cust_count)
    st.metric("Produtos (MySQL)", prod_count)
    st.metric("Pedidos (MySQL)", order_count)

    # show recent activity logs (Mongo)
    st.subheader("Atividades recentes (Mongo)")
    for doc in m_activity.find().sort("created_at", -1).limit(10):
        st.write(f"{doc.get('created_at')} — {doc.get('source')} — {doc.get('action')}")

# ---------- CUSTOMERS (MongoDB) ----------
elif menu == "Clientes (MongoDB)":
    st.header("Clientes (MongoDB)")
    sub = st.selectbox("Ação", ["Listar", "Inserir", "Atualizar", "Deletar"])
    if sub == "Listar":
        query = {}
        rows = list(m_customers.find(query).limit(200))
        st.write(f"Total retornado: {len(rows)}")
        for r in rows:
            display = r.copy()
            # mask PII in display
            if display.get("email"):
                display["email_masked"] = mask_email(display["email"])
            if display.get("cpf"):
                display["cpf_masked"] = mask_cpf(display["cpf"])
            st.json(display)
    elif sub == "Inserir":
        st.subheader("Inserir novo cliente")
        first = st.text_input("Nome")
        last = st.text_input("Sobrenome")
        email = st.text_input("Email")
        cpf = st.text_input("CPF")
        phone = st.text_input("Telefone")
        consent = st.checkbox("Consentimento LGPD (o cliente concorda que os dados sejam armazenados?)", value=False)
        if st.button("Salvar Cliente"):
            if not consent:
                st.error("Consentimento é necessário para salvar dados pessoais (LGPD - exemplo).")
            else:
                doc = {
                    "first_name": first,
                    "last_name": last,
                    "email": email,
                    "cpf": encrypt_text(cpf),  # store encrypted
                    "phone": phone,
                    "created_at": datetime.utcnow(),
                    "consent": True
                }
                try:
                    m_customers.insert_one(doc)
                    write_log("cliente", "inserir", {"email": mask_email(email)})
                    st.success("Cliente inserido com sucesso.")
                except Exception as e:
                    st.error(f"Erro ao inserir: {e}")
    elif sub == "Atualizar":
        st.subheader("Atualizar cliente")
        cust_list = list(m_customers.find({}, {"_id": 1, "first_name": 1, "last_name": 1}))
        options = {f"{c['_id']}": f"{c.get('first_name','')} {c.get('last_name','')}" for c in cust_list}
        sel = st.selectbox("Escolha cliente", options.keys(), format_func=lambda k: options[k] if k else "")
        if sel:
            doc = m_customers.find_one({"_id": cust_list[int(list(options.keys()).index(sel))]["_id"]})
            st.write("Atual:", doc)
            new_email = st.text_input("Novo email", value=doc.get("email",""))
            new_phone = st.text_input("Novo telefone", value=doc.get("phone",""))
            if st.button("Salvar alteração"):
                m_customers.update_one({"_id": doc["_id"]}, {"$set": {"email": new_email, "phone": new_phone}})
                write_log("cliente", "atualizar", {"_id": str(doc["_id"])})
                st.success("Atualizado.")
    elif sub == "Deletar":
        st.subheader("Deletar cliente")
        q = st.text_input("Buscar por email")
        if st.button("Buscar"):
            doc = m_customers.find_one({"email": q})
            if not doc:
                st.warning("Não encontrado.")
            else:
                st.write(doc)
                if st.button("Confirmar exclusão"):
                    m_customers.delete_one({"_id": doc["_id"]})
                    write_log("cliente", "deletar", {"email": mask_email(q)})
                    st.success("Cliente excluído.")

# ---------- PRODUCTS (MySQL) ----------
elif menu == "Produtos (MySQL)":
    st.header("Produtos (MySQL)")
    sub = st.selectbox("Ação", ["Listar", "Inserir", "Atualizar", "Deletar"])
    if sub == "Listar":
        try:
            conn = get_mysql_conn()
            cur = conn.cursor(dictionary=True)
            cur.execute("SELECT * FROM products ORDER BY created_at DESC LIMIT 200;")
            rows = cur.fetchall()
            df = pd.DataFrame(rows)
            st.dataframe(df)
            cur.close()
            conn.close()
        except Exception as e:
            st.error("Erro ao listar produtos: " + str(e))
    elif sub == "Inserir":
        st.subheader("Novo produto")
        sku = st.text_input("SKU", value=str(uuid.uuid4())[:8])
        name = st.text_input("Nome")
        desc = st.text_area("Descrição")
        category = st.text_input("Categoria")
        price = st.number_input("Preço", value=0.0, format="%.2f")
        cost = st.number_input("Custo", value=0.0, format="%.2f")
        if st.button("Salvar produto"):
            try:
                conn = get_mysql_conn()
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO products (sku, name, description, category, price, cost)
                    VALUES (%s,%s,%s,%s,%s,%s)
                """, (sku, name, desc, category, price, cost))
                conn.commit()
                cur.close()
                conn.close()
                write_log("produto", "inserir", {"sku": sku, "name": name})
                st.success("Produto salvo.")
            except Exception as e:
                st.error("Erro ao salvar produto: " + str(e))
    elif sub == "Atualizar":
        st.subheader("Atualizar produto")
        sku = st.text_input("SKU do produto")
        if st.button("Buscar"):
            try:
                conn = get_mysql_conn()
                cur = conn.cursor(dictionary=True)
                cur.execute("SELECT * FROM products WHERE sku=%s", (sku,))
                prod = cur.fetchone()
                if not prod:
                    st.warning("Produto não encontrado")
                else:
                    new_name = st.text_input("Nome", value=prod['name'])
                    new_price = st.number_input("Preço", value=float(prod.get('price') or 0.0))
                    if st.button("Salvar alterações"):
                        cur.execute("UPDATE products SET name=%s, price=%s WHERE sku=%s",
                                    (new_name, new_price, sku))
                        conn.commit()
                        write_log("produto", "atualizar", {"sku": sku})
                        st.success("Atualizado")
                cur.close()
                conn.close()
            except Exception as e:
                st.error("Erro: " + str(e))
    elif sub == "Deletar":
        sku = st.text_input("SKU do produto para deletar")
        if st.button("Deletar"):
            try:
                conn = get_mysql_conn()
                cur = conn.cursor()
                cur.execute("DELETE FROM products WHERE sku=%s", (sku,))
                conn.commit()
                cur.close()
                conn.close()
                write_log("produto", "deletar", {"sku": sku})
                st.success("Deletado (se existia).")
            except Exception as e:
                st.error("Erro: " + str(e))

# ---------- ORDERS ----------
elif menu == "Pedidos (MySQL/Mongo)":
    st.header("Pedidos")
    sub = st.selectbox("Ação", ["Listar", "Inserir", "Detalhar", "Deletar"])
    if sub == "Listar":
        try:
            conn = get_mysql_conn()
            cur = conn.cursor(dictionary=True)
            cur.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT 200;")
            rows = cur.fetchall()
            st.dataframe(pd.DataFrame(rows))
            cur.close()
            conn.close()
        except Exception as e:
            st.error("Erro ao listar pedidos: " + str(e))
    elif sub == "Inserir":
        st.subheader("Inserir pedido (rápido)")
        order_number = st.text_input("Número do pedido", value=str(uuid.uuid4())[:8])
        customer_email = st.text_input("Email do cliente")
        total = st.number_input("Total", value=0.0, format="%.2f")
        status = st.selectbox("Status", ["created", "paid", "shipped", "delivered", "cancelled"])
        if st.button("Salvar pedido"):
            try:
                # find customer id in MySQL by email (if exists)
                conn = get_mysql_conn()
                cur = conn.cursor()
                # attempt to get customer id by email in MySQL customers table
                cur.execute("SELECT id FROM customers WHERE email=%s", (customer_email,))
                res = cur.fetchone()
                cust_id = res[0] if res else None
                cur.execute("INSERT INTO orders (order_number, customer_id, total, status) VALUES (%s,%s,%s,%s)",
                            (order_number, cust_id, total, status))
                conn.commit()
                cur.close()
                conn.close()
                # also save order summary in Mongo
                m_orders.insert_one({
                    "order_number": order_number,
                    "customer_email_masked": mask_email(customer_email),
                    "total": total,
                    "status": status,
                    "created_at": datetime.utcnow()
                })
                write_log("pedido", "inserir", {"order_number": order_number})
                st.success("Pedido inserido.")
            except Exception as e:
                st.error("Erro: " + str(e))
    elif sub == "Detalhar":
        num = st.text_input("Número do pedido")
        if st.button("Buscar"):
            # try mysql
            try:
                conn = get_mysql_conn()
                cur = conn.cursor(dictionary=True)
                cur.execute("SELECT * FROM orders WHERE order_number=%s", (num,))
                r = cur.fetchone()
                st.write(r)
                cur.close()
                conn.close()
            except Exception as e:
                st.warning("Erro ao buscar em MySQL: " + str(e))
            # try mongo
            mo = m_orders.find_one({"order_number": num})
            st.write(mo)
    elif sub == "Deletar":
        num = st.text_input("Número do pedido")
        if st.button("Excluir"):
            try:
                conn = get_mysql_conn()
                cur = conn.cursor()
                cur.execute("DELETE FROM orders WHERE order_number=%s", (num,))
                conn.commit()
                cur.close()
                conn.close()
                m_orders.delete_many({"order_number": num})
                write_log("pedido", "deletar", {"order_number": num})
                st.success("Pedido excluído.")
            except Exception as e:
                st.error("Erro: " + str(e))

# ---------- INVENTORY (MySQL) ----------
elif menu == "Estoque (MySQL)":
    st.header("Estoque")
    sub = st.selectbox("Ação", ["Listar", "Registrar entrada/ajuste", "Relatório por produto"])
    if sub == "Listar":
        try:
            conn = get_mysql_conn()
            cur = conn.cursor(dictionary=True)
            cur.execute("SELECT i.id, p.name as product_name, i.warehouse, i.quantity, i.last_updated FROM inventory i LEFT JOIN products p ON i.product_id = p.id")
            rows = cur.fetchall()
            st.dataframe(pd.DataFrame(rows))
            cur.close()
            conn.close()
        except Exception as e:
            st.error("Erro: " + str(e))
    elif sub == "Registrar entrada/ajuste":
        product_sku = st.text_input("SKU do produto")
        quantity = st.number_input("Quantidade (positiva/negativa)", value=0, step=1)
        warehouse = st.text_input("Armazém", value="principal")
        if st.button("Aplicar ajuste"):
            try:
                conn = get_mysql_conn()
                cur = conn.cursor()
                # get product id by sku
                cur.execute("SELECT id FROM products WHERE sku=%s", (product_sku,))
                res = cur.fetchone()
                if not res:
                    st.error("Produto não encontrado pelo SKU")
                else:
                    product_id = res[0]
                    # check if inventory row exists
                    cur.execute("SELECT id, quantity FROM inventory WHERE product_id=%s AND warehouse=%s", (product_id, warehouse))
                    row = cur.fetchone()
                    if row:
                        new_q = row[1] + quantity
                        cur.execute("UPDATE inventory SET quantity=%s, last_updated=NOW() WHERE id=%s", (new_q, row[0]))
                    else:
                        cur.execute("INSERT INTO inventory (product_id, warehouse, quantity) VALUES (%s,%s,%s)",
                                    (product_id, warehouse, quantity))
                    conn.commit()
                    write_log("estoque", "ajuste", {"sku": product_sku, "quantidade": quantity, "warehouse": warehouse})
                    st.success("Ajuste aplicado.")
                cur.close()
                conn.close()
            except Exception as e:
                st.error("Erro: " + str(e))
    elif sub == "Relatório por produto":
        sku = st.text_input("SKU do produto")
        if st.button("Gerar relatório"):
            try:
                conn = get_mysql_conn()
                cur = conn.cursor(dictionary=True)
                cur.execute("""
                    SELECT i.warehouse, i.quantity, p.name FROM inventory i
                    JOIN products p ON i.product_id = p.id
                    JOIN products p2 ON p.id = i.product_id
                    WHERE p.sku=%s
                """, (sku,))
                rows = cur.fetchall()
                st.write(rows)
                cur.close()
                conn.close()
            except Exception as e:
                st.error("Erro: " + str(e))

# ---------- LOGISTICS ----------
elif menu == "Logística":
    st.header("Módulo de Logística - rotas e previsão simples")
    st.subheader("Cálculo de distância entre coordenadas")
    lat1 = st.number_input("Origem lat", format="%.6f", value=-23.550520)
    lon1 = st.number_input("Origem lon", format="%.6f", value=-46.633308)
    lat2 = st.number_input("Destino lat", format="%.6f", value=-3.119028)
    lon2 = st.number_input("Destino lon", format="%.6f", value=-60.021731)
    if st.button("Calcular distância (km)"):
        try:
            d = geodesic((lat1, lon1), (lat2, lon2)).km
            write_log("logistica", "calc_dist", {"orig": (lat1, lon1), "dest": (lat2, lon2), "km": d})
            st.success(f"Distância aproximada: {d:.1f} km")
        except Exception as e:
            st.error("Erro no cálculo: " + str(e))

    st.subheader("Previsão simples de demanda (média móvel)")
    days = st.number_input("Dias de histórico (simulação):", value=30, min_value=7)
    window = st.number_input("Window média móvel", value=7, min_value=2)
    # build simulated sales series from orders table
    if st.button("Gerar previsão (média móvel)"):
        try:
            conn = get_mysql_conn()
            cur = conn.cursor()
            cur.execute("SELECT DATE(created_at) as d, COUNT(*) as qty FROM orders GROUP BY DATE(created_at) ORDER BY DATE(created_at) ASC")
            rows = cur.fetchall()
            cur.close()
            conn.close()
            if not rows:
                st.warning("Sem dados de pedidos no MySQL. Gerando série simulada.")
                today = pd.Timestamp.today().normalize()
                dates = [today - pd.Timedelta(days=i) for i in range(days)][::-1]
                sales = pd.Series([int(10 + (i % 7) * 2) for i in range(days)], index=dates)
            else:
                df = pd.DataFrame(rows, columns=["d", "qty"])
                df['d'] = pd.to_datetime(df['d'])
                df = df.set_index('d').asfreq('D', fill_value=0)
                sales = df['qty']
            ma = sales.rolling(window=min(window, len(sales))).mean()
            fig = px.line(x=sales.index, y=sales.values, labels={"x":"data","y":"vendas"}, title="Vendas reais / simuladas")
            fig.add_scatter(x=ma.index, y=ma.values, mode="lines", name=f"MA({window})")
            st.plotly_chart(fig, use_container_width=True)
            write_log("logistica", "previsao_ma", {"window": window})
        except Exception as e:
            st.error(str(e))

# ---------- LGPD & Segurança ----------
elif menu == "LGPD & Segurança":
    st.header("LGPD — ferramentas básicas")
    st.markdown("**Mascaramento / pseudonimização / encriptação**")
    sample_email = st.text_input("Email para mascarar", value="cliente@exemplo.com")
    st.write("Mascarado:", mask_email(sample_email))
    sample_cpf = st.text_input("CPF para mascarar", value="123.456.789-09")
    st.write("Mascarado CPF:", mask_cpf(sample_cpf))
    st.write("Pseudonimização (hash) do email:", pseudonymize_id(sample_email))
    txt = st.text_input("Texto para encriptar", value="texto sensível")
    if st.button("Encriptar"):
        enc = encrypt_text(txt)
        st.write("Encrypted:", enc)
        st.write("Decrypted:", decrypt_text(enc))

# ---------- LOGS & ATIVIDADES ----------
elif menu == "Logs & Atividades":
    st.header("Logs e auditoria")
    st.subheader("Últimas linhas do arquivo de log")
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()[-200:]
            st.text("".join(lines[-50:]))
    except Exception as e:
        st.warning("Arquivo de log não disponível: " + str(e))
    st.subheader("Logs no Mongo (atividade)")
    for doc in m_activity.find().sort("created_at", -1).limit(50):
        st.write(f"{doc.get('created_at')} — {doc.get('source')} — {doc.get('action')} — {doc.get('details')}")

# ---------- SETUP DB ----------
elif menu == "Setup DB":
    st.header("Setup / Inicialização dos bancos")
    st.write("Este processo criará as tabelas MySQL (na instância apontada em .env) e coleções no Mongo.")
    if st.button("Executar db_setup.py agora"):
        import subprocess, sys
        st.info("Rodando db_setup.py ... (pode demorar alguns segundos)")
        # run the db_setup script in-process to reuse env
        import db_setup
        st.success("db_setup.py executado (ver logs de saída).")
