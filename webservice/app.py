# pip install flask
import os
import sqlite3
import statistics
from datetime import datetime, timezone

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# rutas
baseDir = os.path.dirname(os.path.abspath(__file__))
dbPath = os.path.join(baseDir, "palos.db")
diagPath = os.path.join(baseDir, "diag.sql")

# cuenta default
guestName = "invitado"


def getDbConnection():
    try:
        conn = sqlite3.connect(dbPath)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn
    except Exception as e:
        print(f"Error al conectar a la DB: {e}")
        return None


def initDb():
    with sqlite3.connect(dbPath) as conn, open(diagPath, encoding="utf-8") as f:
        conn.executescript(f.read())


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def readTime(data, field):
    value = data.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} debe ser un entero")
    if value < 0:
        return None
    return value


def gameDict(row):
    d = dict(row)
    caught = [d[t] for t in ("t1", "t2", "t3") if d[t] is not None]
    d["caught"] = len(caught)
    d["avg"] = round(sum(caught) / len(caught)) if caught else None
    return d


# api sesiones

@app.route('/sessions', methods=['POST'])
def createSession():
    data = request.get_json(silent=True) or {}
    userName = (data.get('uName') or '').strip() or guestName
    userPass = data.get('uPass') or ''

    if userName != guestName and not userPass:
        return jsonify({"mensaje": "Falta la contraseña"}), 400

    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute("SELECT uID, uPass FROM user WHERE uName = ?", (userName,))
        user = cursor.fetchone()

        if user is None:
            cursor.execute(
                "INSERT INTO user (uName, uPass, cDate) VALUES (?, ?, ?)",
                (userName, userPass, now()),
            )
            uid = cursor.lastrowid
            isNew = True
        elif userName != guestName and user["uPass"] != userPass:
            return jsonify({"mensaje": "Contraseña incorrecta"}), 401
        else:
            uid = user["uID"]
            isNew = False

        cursor.execute(
            "UPDATE session SET state = 'cerrada', eDate = ? WHERE uID = ? AND state != 'cerrada'",
            (now(), uid),
        )
        cursor.execute("INSERT INTO session (uID, sDate) VALUES (?, ?)", (uid, now()))
        sid = cursor.lastrowid
        conn.commit()

        message = "Cuenta creada e inicio de sesión exitoso" if isNew else "Inicio de sesión exitoso"
        return jsonify({"mensaje": message, "sID": sid, "uID": uid, "uName": userName}), 201
    except Exception as e:
        conn.rollback()
        return jsonify({"mensaje": f"Error al iniciar sesión: {e}"}), 500
    finally:
        conn.close()


@app.route('/sessions', methods=['GET'])
def getSessions():
    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute(
            """SELECT s.sID, s.uID, u.uName, s.sDate, s.eDate, s.state
               FROM session s JOIN user u ON u.uID = s.uID
               ORDER BY s.sID DESC"""
        )
        return jsonify([dict(r) for r in cursor.fetchall()]), 200
    except Exception as e:
        return jsonify({"mensaje": f"Error al leer: {e}"}), 500
    finally:
        conn.close()


@app.route('/sessions/<int:sid>', methods=['GET'])
def getSession(sid):
    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute(
            """SELECT s.sID, s.uID, u.uName, s.sDate, s.eDate, s.state
               FROM session s JOIN user u ON u.uID = s.uID
               WHERE s.sID = ?""",
            (sid,),
        )
        latestSession = cursor.fetchone()
        if latestSession:
            return jsonify(dict(latestSession)), 200
        return jsonify({"mensaje": "Sesión no encontrada"}), 404
    except Exception as e:
        return jsonify({"mensaje": f"Error al leer: {e}"}), 500
    finally:
        conn.close()


@app.route('/sessions/<int:sid>', methods=['PUT'])
def updateSession(sid):
    data = request.get_json(silent=True) or {}
    state = data.get('state')

    if state not in ('esperando', 'jugando', 'cerrada'):
        return jsonify({"mensaje": "state debe ser esperando, jugando o cerrada"}), 400

    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        if state == 'cerrada':
            cursor.execute(
                "UPDATE session SET state = 'cerrada', eDate = ? WHERE sID = ? AND state != 'cerrada'",
                (now(), sid),
            )
        else:
            cursor.execute(
                "UPDATE session SET state = ? WHERE sID = ? AND state != 'cerrada'",
                (state, sid),
            )
        conn.commit()

        if cursor.rowcount == 0:
            return jsonify({"mensaje": "Sesión no encontrada o ya cerrada"}), 404

        return jsonify({"mensaje": "Sesión actualizada con éxito"}), 200
    except Exception as e:
        conn.rollback()
        return jsonify({"mensaje": f"Error al actualizar: {e}"}), 500
    finally:
        conn.close()


# api partidas

@app.route('/games', methods=['POST'])
def createGame():
    data = request.get_json(silent=True) or {}
    sid = data.get('sID')

    if isinstance(sid, bool) or not isinstance(sid, int):
        return jsonify({"mensaje": "Falta sID"}), 400
    try:
        times = [readTime(data, t) for t in ("t1", "t2", "t3")]
    except ValueError as e:
        return jsonify({"mensaje": str(e)}), 400

    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute("SELECT 1 FROM session WHERE sID = ?", (sid,))
        if cursor.fetchone() is None:
            return jsonify({"mensaje": "Sesión no encontrada"}), 404

        cursor.execute("INSERT INTO game (sID, t1, t2, t3) VALUES (?, ?, ?, ?)", (sid, *times))
        gid = cursor.lastrowid
        cursor.execute(
            "UPDATE session SET state = 'esperando' WHERE sID = ? AND state = 'jugando'", (sid,)
        )
        conn.commit()
        return jsonify({"mensaje": "Partida guardada con éxito", "gID": gid}), 201
    except Exception as e:
        conn.rollback()
        return jsonify({"mensaje": f"Error al crear: {e}"}), 500
    finally:
        conn.close()


@app.route('/games', methods=['GET'])
def getGames():
    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute("SELECT gID, sID, t1, t2, t3 FROM game ORDER BY gID DESC")
        return jsonify([gameDict(r) for r in cursor.fetchall()]), 200
    except Exception as e:
        return jsonify({"mensaje": f"Error al leer: {e}"}), 500
    finally:
        conn.close()


@app.route('/games/<int:gid>', methods=['GET'])
def getGame(gid):
    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute("SELECT gID, sID, t1, t2, t3 FROM game WHERE gID = ?", (gid,))
        game = cursor.fetchone()
        if game:
            return jsonify(gameDict(game)), 200
        return jsonify({"mensaje": "Partida no encontrada"}), 404
    except Exception as e:
        return jsonify({"mensaje": f"Error al leer: {e}"}), 500
    finally:
        conn.close()


@app.route('/games/<int:gid>', methods=['PUT'])
def updateGame(gid):
    data = request.get_json(silent=True) or {}

    try:
        changes = {t: readTime(data, t) for t in ("t1", "t2", "t3") if t in data}
    except ValueError as e:
        return jsonify({"mensaje": str(e)}), 400

    if not changes:
        return jsonify({"mensaje": "No hay datos para actualizar (t1, t2, t3)"}), 400

    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        updates = [f"{field} = ?" for field in changes]
        params = list(changes.values()) + [gid]
        sql = f"UPDATE game SET {', '.join(updates)} WHERE gID = ?"
        cursor.execute(sql, tuple(params))
        conn.commit()

        if cursor.rowcount == 0:
            return jsonify({"mensaje": "Partida no encontrada"}), 404

        return jsonify({"mensaje": "Partida actualizada con éxito"}), 200
    except Exception as e:
        conn.rollback()
        return jsonify({"mensaje": f"Error al actualizar: {e}"}), 500
    finally:
        conn.close()


@app.route('/games/<int:gid>', methods=['DELETE'])
def deleteGame(gid):
    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM game WHERE gID = ?", (gid,))
        conn.commit()

        if cursor.rowcount == 0:
            return jsonify({"mensaje": "Partida no encontrada"}), 404

        return jsonify({"mensaje": "Partida eliminada con éxito"}), 200
    except Exception as e:
        conn.rollback()
        return jsonify({"mensaje": f"Error al eliminar: {e}"}), 500
    finally:
        conn.close()


# api user

@app.route('/users', methods=['GET'])
def getUsers():
    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute("SELECT uID, uName, cDate FROM user ORDER BY uID")
        return jsonify([dict(r) for r in cursor.fetchall()]), 200
    except Exception as e:
        return jsonify({"mensaje": f"Error al leer: {e}"}), 500
    finally:
        conn.close()


# --- Rutas de la API: indicadores para el tablero ---

def summarizeTimes(times):
    caught = [t for t in times if t is not None]
    return {
        "tiros": len(times),
        "atrapados": len(caught),
        "porcentaje": round(100 * len(caught) / len(times)) if times else None,
        "promedio": round(statistics.mean(caught)) if caught else None,
        "mejor": min(caught) if caught else None,
        "desviacion": round(statistics.stdev(caught)) if len(caught) >= 2 else None,
    }


@app.route('/stats', methods=['GET'])
def getStats():
    conn = getDbConnection()
    if conn is None:
        return jsonify({"mensaje": "Error de conexión a la base de datos"}), 500

    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM game")
        totalGames = cursor.fetchone()[0]
        cursor.execute("SELECT t FROM stick_time")
        globalStats = summarizeTimes([r["t"] for r in cursor.fetchall()])
        globalStats["juegos"] = totalGames

        cursor.execute(
            """SELECT s.sID, s.uID, u.uName, s.sDate, s.eDate, s.state
               FROM session s JOIN user u ON u.uID = s.uID
               ORDER BY s.sID DESC LIMIT 1"""
        )
        sessionRow = cursor.fetchone()
        latestSession = None
        if sessionRow:
            latestSession = dict(sessionRow)

            cursor.execute("SELECT t FROM stick_time WHERE sID = ?", (latestSession["sID"],))
            latestSession["resumen"] = summarizeTimes([r["t"] for r in cursor.fetchall()])
            cursor.execute("SELECT COUNT(*) FROM game WHERE sID = ?", (latestSession["sID"],))
            latestSession["resumen"]["juegos"] = cursor.fetchone()[0]

            cursor.execute(
                """SELECT st.t FROM stick_time st JOIN session s ON s.sID = st.sID
                   WHERE s.uID = ?""",
                (latestSession["uID"],),
            )
            latestSession["cuenta"] = summarizeTimes([r["t"] for r in cursor.fetchall()])
            cursor.execute(
                "SELECT COUNT(*) FROM game g JOIN session s ON s.sID = g.sID WHERE s.uID = ?",
                (latestSession["uID"],),
            )
            latestSession["cuenta"]["juegos"] = cursor.fetchone()[0]

            cursor.execute(
                "SELECT gID, sID, t1, t2, t3 FROM game WHERE sID = ? ORDER BY gID DESC LIMIT 20",
                (latestSession["sID"],),
            )
            latestSession["partidas"] = [gameDict(r) for r in cursor.fetchall()]

        # minimo de palos atrapados para salir en el ranking (el 3 del HAVING) y cuantos se muestran (LIMIT 10)
        cursor.execute(
            """SELECT u.uName,
                      ROUND(AVG(st.t)) AS promedio,
                      MIN(st.t) AS mejor,
                      ROUND(100.0 * COUNT(st.t) / COUNT(*)) AS porcentaje
               FROM stick_time st
               JOIN session s ON s.sID = st.sID
               JOIN user u ON u.uID = s.uID
               GROUP BY u.uID
               HAVING COUNT(st.t) >= 3
               ORDER BY promedio ASC
               LIMIT 10"""
        )
        ranking = [dict(r) for r in cursor.fetchall()]

        return jsonify({"globales": globalStats, "sesion": latestSession, "ranking": ranking}), 200
    except Exception as e:
        return jsonify({"mensaje": f"Error al leer: {e}"}), 500
    finally:
        conn.close()


# --- Páginas del tablero ---

@app.route('/')
def dashboard():
    return render_template("dashboard.html")


@app.route('/db')
def viewDb():
    conn = getDbConnection()
    if conn is None:
        return "Error de conexión a la base de datos", 500

    cursor = conn.cursor()
    try:
        tables = {}
        queries = {
            "user": "SELECT uID, uName, uPass, cDate FROM user ORDER BY uID DESC LIMIT 50",
            "session": "SELECT sID, uID, sDate, eDate, state FROM session ORDER BY sID DESC LIMIT 50",
            "game": "SELECT gID, sID, t1, t2, t3 FROM game ORDER BY gID DESC LIMIT 50",
        }
        for tableName, sql in queries.items():
            cursor.execute(sql)
            rows = cursor.fetchall()
            columns = [c[0] for c in cursor.description]
            cursor.execute(f"SELECT COUNT(*) FROM {tableName}")
            tables[tableName] = {"columnas": columns, "filas": rows, "total": cursor.fetchone()[0]}
        return render_template("db.html", tables=tables, maxRows=50)
    finally:
        conn.close()


initDb()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 5000)))
