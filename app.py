from flask import Flask, request, jsonify, send_from_directory, session, redirect
import sqlite3
import os
import hashlib
import re
from datetime import datetime

app = Flask(__name__, static_folder='.')
import os
app.secret_key = os.environ.get('SECRET_KEY', 'safemap_secret_2026')

DB = 'safemap.db'

# ─── BASE DE DATOS ────────────────────────────────────────────
# ─── ZONA DELIMITADA ─────────────────────────────────────────
ZONA = [
    (4.5955, -74.1682),
    (4.5955, -74.1666),
    (4.5915, -74.1666),
    (4.5915, -74.1682),
]

def dentro_de_zona(lat, lng):
    """Ray casting algorithm - verifica si el punto está dentro del polígono."""
    dentro = False
    n = len(ZONA)
    for i in range(n):
        j = (i - 1) % n
        xi, yi = ZONA[i]
        xj, yj = ZONA[j]
        intersecta = ((yi > lng) != (yj > lng)) and                      (lat < (xj - xi) * (lng - yi) / (yj - yi) + xi)
        if intersecta:
            dentro = not dentro
    return dentro

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS usuarios (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            username  TEXT    UNIQUE NOT NULL,
            correo    TEXT    UNIQUE NOT NULL,
            celular   TEXT    NOT NULL,
            password  TEXT    NOT NULL,
            creado_en TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS reportes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id  INTEGER NOT NULL,
            username    TEXT    NOT NULL,
            lat         REAL    NOT NULL,
            lng         REAL    NOT NULL,
            tipo        TEXT    NOT NULL,
            descripcion TEXT,
            fecha       TEXT,
            hora        TEXT,
            creado_en   TEXT    DEFAULT (datetime('now')),
            FOREIGN KEY (usuario_id) REFERENCES usuarios(id)
        );
    ''')
    conn.commit()
    conn.close()

def hash_password(pw):
    return hashlib.sha256(pw.encode()).hexdigest()

# ─── PÁGINAS ──────────────────────────────────────────────────
@app.route('/')
def index():
    return send_from_directory('.', 'login.html')

@app.route('/registro')
def registro_page():
    return send_from_directory('.', 'registro.html')

@app.route('/mapa')
def mapa_page():
    if 'usuario_id' not in session:
        return redirect('/')
    return send_from_directory('.', 'mapa.html')

# ─── API USUARIOS ─────────────────────────────────────────────
@app.route('/api/registro', methods=['POST'])
def registrar():
    d = request.get_json()
    username  = (d.get('username') or '').strip()
    correo    = (d.get('correo')   or '').strip().lower()
    celular   = (d.get('celular')  or '').strip()
    password  = (d.get('password') or '').strip()

    if not all([username, correo, celular, password]):
        return jsonify({'error': 'Todos los campos son obligatorios'}), 400
    if len(username) < 3:
        return jsonify({'error': 'El nombre de usuario debe tener al menos 3 caracteres'}), 400
    if not re.match(r'^[^@]+@[^@]+\.[^@]+$', correo):
        return jsonify({'error': 'Correo electrónico inválido'}), 400
    if not re.match(r'^\d{7,15}$', celular):
        return jsonify({'error': 'Número de celular inválido (solo dígitos, 7-15)'}), 400
    if len(password) < 6:
        return jsonify({'error': 'La contraseña debe tener al menos 6 caracteres'}), 400

    try:
        conn = get_db()
        conn.execute(
            'INSERT INTO usuarios (username, correo, celular, password) VALUES (?,?,?,?)',
            (username, correo, celular, hash_password(password))
        )
        conn.commit()
        conn.close()
        return jsonify({'ok': True})
    except sqlite3.IntegrityError as e:
        if 'username' in str(e):
            return jsonify({'error': 'Ese nombre de usuario ya está en uso'}), 409
        if 'correo' in str(e):
            return jsonify({'error': 'Ese correo ya está registrado'}), 409
        return jsonify({'error': 'Error al registrar'}), 500

@app.route('/api/login', methods=['POST'])
def login():
    d = request.get_json()
    correo   = (d.get('correo')   or '').strip().lower()
    password = (d.get('password') or '').strip()

    if not correo or not password:
        return jsonify({'error': 'Ingresa correo y contraseña'}), 400

    conn = get_db()
    user = conn.execute(
        'SELECT * FROM usuarios WHERE correo=? AND password=?',
        (correo, hash_password(password))
    ).fetchone()
    conn.close()

    if not user:
        return jsonify({'error': 'Correo o contraseña incorrectos'}), 401

    session['usuario_id'] = user['id']
    session['username']   = user['username']
    return jsonify({'ok': True, 'username': user['username']})

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'ok': True})

@app.route('/api/sesion')
def sesion():
    if 'usuario_id' in session:
        return jsonify({'logueado': True, 'username': session['username']})
    return jsonify({'logueado': False})

# ─── API REPORTES ─────────────────────────────────────────────
@app.route('/api/reportes', methods=['GET'])
def get_reportes():
    conn = get_db()
    rows = conn.execute('SELECT * FROM reportes ORDER BY creado_en DESC').fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/reportes', methods=['POST'])
def crear_reporte():
    if 'usuario_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    d = request.get_json()
    if not d or not d.get('lat') or not d.get('lng'):
        return jsonify({'error': 'Ubicación requerida'}), 400

    lat = float(d['lat'])
    lng = float(d['lng'])

    if not dentro_de_zona(lat, lng):
        # Verificar también con bounding box ampliado para el botón de pánico
        LAT_MIN, LAT_MAX = 4.5910, 4.5960
        LNG_MIN, LNG_MAX = -74.1690, -74.1655
        if not (LAT_MIN <= lat <= LAT_MAX and LNG_MIN <= lng <= LNG_MAX):
            return jsonify({'error': 'La ubicación está fuera de la zona monitoreada'}), 403

    conn = get_db()
    cur = conn.execute(
        '''INSERT INTO reportes (usuario_id, username, lat, lng, tipo, descripcion, fecha, hora)
           VALUES (?,?,?,?,?,?,?,?)''',
        (
            session['usuario_id'], session['username'],
            lat, lng,
            d.get('tipo', 'Robo de celular'),
            d.get('descripcion', ''),
            d.get('fecha', datetime.now().strftime('%Y-%m-%d')),
            d.get('hora', ''),
        )
    )
    conn.commit()
    reporte_id = cur.lastrowid
    reporte = dict(conn.execute('SELECT * FROM reportes WHERE id=?', (reporte_id,)).fetchone())
    conn.close()
    return jsonify({'ok': True, 'reporte': reporte}), 201

@app.route('/api/reportes/<int:reporte_id>', methods=['DELETE'])
def eliminar_reporte(reporte_id):
    if 'usuario_id' not in session:
        return jsonify({'error': 'No autorizado'}), 401

    conn = get_db()
    reporte = conn.execute('SELECT * FROM reportes WHERE id=?', (reporte_id,)).fetchone()
    if not reporte:
        conn.close()
        return jsonify({'error': 'No encontrado'}), 404
    if reporte['usuario_id'] != session['usuario_id']:
        conn.close()
        return jsonify({'error': 'Sin permiso'}), 403

    conn.execute('DELETE FROM reportes WHERE id=?', (reporte_id,))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})

# ─── MAIN ─────────────────────────────────────────────────────
if __name__ == '__main__':
    init_db()
    print("\n🛡  SafeMap iniciado")
    print("   → http://localhost:5000\n")
    app.run(debug=True, port=5000)
