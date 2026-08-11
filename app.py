import os
import re
import secrets
import time
import threading
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from flask_socketio import SocketIO, emit, join_room, leave_room
from werkzeug.security import generate_password_hash, check_password_hash
from mysql.connector import pooling, Error as MySQLError
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
secret_key = os.getenv('SECRET_KEY')
if not secret_key:
    raise RuntimeError("SECRET_KEY environment variable is required")
app.config['SECRET_KEY'] = secret_key
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=24)

# ALLOWED_ORIGINS=*  -> accept a socket connection from any origin (any IP/host).
#   Use this for local/LAN development where your machine's IP address changes.
# ALLOWED_ORIGINS=http://a.com,http://b.com -> only accept those exact origins.
#   Use this in production, once you know the real domain(s) the app is served from.
_allowed_origins_raw = os.getenv('ALLOWED_ORIGINS', '*').strip()
if _allowed_origins_raw == '*':
    _cors_allowed_origins = '*'
else:
    _cors_allowed_origins = [o.strip() for o in _allowed_origins_raw.split(',') if o.strip()]

socketio = SocketIO(
    app,
    cors_allowed_origins=_cors_allowed_origins,
    async_mode="threading",
    manage_session=False
)

# ============================================================
# DATABASE CONNECTION POOLING
# ============================================================
DB_POOL = None
try:
    DB_POOL = pooling.MySQLConnectionPool(
        pool_name="chatpool",
        pool_size=int(os.getenv('DB_POOL_SIZE', 5)),
        pool_reset_session=True,
        host=os.getenv('DB_HOST', 'localhost'),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD', ''),
        database=os.getenv('DB_NAME', 'chat_system'),
        charset='utf8mb4',
        collation='utf8mb4_unicode_ci'
    )
except MySQLError as e:
    raise RuntimeError(f"Failed to initialize database pool: {e}")

def get_db():
    try:
        return DB_POOL.get_connection()
    except MySQLError as e:
        app.logger.error(f"Database connection error: {e}")
        raise

# ============================================================
# THREAD-SAFE SHARED STATE
# ============================================================
state_lock = threading.Lock()
login_attempts = {}
online_users = {}
active_chats = {}

# ============================================================
# CONSTANTS
# ============================================================
RATE_LIMIT_MAX = 5
RATE_LIMIT_WINDOW = 300
MAX_MESSAGE_LENGTH = 2000
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100

# ============================================================
# SECURITY: RATE LIMITING (thread-safe)
# ============================================================
def check_rate_limit(key):
    now = time.time()
    with state_lock:
        if key not in login_attempts:
            login_attempts[key] = []
        attempts = [t for t in login_attempts[key] if now - t < RATE_LIMIT_WINDOW]
        login_attempts[key] = attempts
        return len(attempts) < RATE_LIMIT_MAX

def record_rate_limit(key, success=False):
    now = time.time()
    with state_lock:
        if key not in login_attempts:
            login_attempts[key] = []
        if success:
            login_attempts[key] = []
        else:
            login_attempts[key].append(now)

# ============================================================
# SECURITY: CSRF
# ============================================================
def generate_csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(32)
    return session['csrf_token']

def validate_csrf_token(token):
    return token and session.get('csrf_token') and secrets.compare_digest(token, session['csrf_token'])

app.jinja_env.globals['csrf_token'] = generate_csrf_token

def require_api_csrf(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        token = None
        if request.is_json:
            data = request.get_json(silent=True) or {}
            token = request.headers.get('X-CSRF-Token') or data.get('csrf_token')
        if not token:
            token = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token')
        if not validate_csrf_token(token):
            return jsonify({'error': 'Invalid or missing CSRF token'}), 403
        return f(*args, **kwargs)
    return decorated_function

# ============================================================
# SECURITY: INPUT VALIDATION
# ============================================================
def is_valid_email(email):
    return bool(re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email))

def is_valid_username(username):
    return bool(re.match(r'^[a-zA-Z0-9_]{3,30}$', username))

def is_strong_password(password):
    if len(password) < 8:
        return False, "Password must be at least 8 characters long"
    if not re.search(r'[A-Z]', password):
        return False, "Password must contain at least one uppercase letter"
    if not re.search(r'[a-z]', password):
        return False, "Password must contain at least one lowercase letter"
    if not re.search(r'[0-9]', password):
        return False, "Password must contain at least one number"
    return True, ""

def sanitize_input(value, max_length=None):
    if not isinstance(value, str):
        return ''
    value = value.strip()
    if max_length and len(value) > max_length:
        value = value[:max_length]
    return value

# ============================================================
# PRESENCE & ACTIVITY
# ============================================================
def broadcast_active_status(user_a, user_b):
    if not user_a or not user_b:
        return
    with state_lock:
        is_active = active_chats.get(user_a) == user_b and active_chats.get(user_b) == user_a
        rooms = []
        if user_a in online_users:
            rooms.append((user_a, user_b, is_active))
        if user_b in online_users:
            rooms.append((user_b, user_a, is_active))
    for room, other, active in rooms:
        try:
            emit('chat_active', {'with': other, 'active': active}, room=room)
        except Exception:
            pass

def update_user_status(username, status):
    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor()
        cur.execute(
            "UPDATE users SET status=%s, last_active_at=NOW() WHERE username=%s",
            (status, username)
        )
        db.commit()
    except Exception as e:
        app.logger.error(f"Error updating user status: {e}")
        if db:
            db.rollback()
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

def set_all_users_offline():
    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor()
        cur.execute("UPDATE users SET status='offline', last_active_at=NOW() WHERE status='online'")
        db.commit()
    except Exception as e:
        app.logger.error(f"Error setting users offline: {e}")
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

with app.app_context():
    set_all_users_offline()

# ============================================================
# AUTH ROUTES
# ============================================================
@app.route('/', methods=['GET'])
def index():
    if 'username' in session:
        return redirect(url_for('chat'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        csrf_token = request.form.get('csrf_token')
        if not validate_csrf_token(csrf_token):
            return render_template('register.html', error="Invalid request. Please try again.")

        name = sanitize_input(request.form.get('name', ''), max_length=100)
        email = sanitize_input(request.form.get('email', ''), max_length=150).lower()
        username = sanitize_input(request.form.get('username', ''), max_length=50)
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not name or not email or not username or not password:
            return render_template('register.html', error="All fields are required")

        if not is_valid_email(email):
            return render_template('register.html', error="Please enter a valid email address")

        if not is_valid_username(username):
            return render_template('register.html', error="Username must be 3-30 characters, letters, numbers, and underscores only")

        if password != confirm_password:
            return render_template('register.html', error="Passwords do not match")

        valid, msg = is_strong_password(password)
        if not valid:
            return render_template('register.html', error=msg)

        hashed_password = generate_password_hash(password, method='pbkdf2:sha256:260000')
        db = None
        cur = None
        try:
            db = get_db()
            cur = db.cursor()
            cur.execute(
                "INSERT INTO users (name, email, username, password_hash) VALUES (%s, %s, %s, %s)",
                (name, email, username, hashed_password)
            )
            db.commit()
            flash("Account created successfully! Please sign in.", "success")
            return redirect(url_for('login'))
        except MySQLError as e:
            if db:
                db.rollback()
            err_msg = str(e).lower()
            if 'username' in err_msg:
                return render_template('register.html', error="Username already taken")
            elif 'email' in err_msg:
                return render_template('register.html', error="Email already registered")
            return render_template('register.html', error="Registration failed. Please try again.")
        finally:
            if cur:
                cur.close()
            if db:
                db.close()
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        csrf_token = request.form.get('csrf_token')
        if not validate_csrf_token(csrf_token):
            return render_template('login.html', error="Invalid request. Please try again.")

        client_ip = request.remote_addr or 'unknown'
        if not check_rate_limit(client_ip):
            return render_template('login.html', error="Too many failed attempts. Please try again later.")

        username = sanitize_input(request.form.get('username', ''), max_length=50)
        password = request.form.get('password', '')

        if not username or not password:
            return render_template('login.html', error="Please enter both username and password")

        db = None
        cur = None
        try:
            db = get_db()
            cur = db.cursor(dictionary=True)
            cur.execute("SELECT id, username, password_hash, is_active FROM users WHERE username=%s", (username,))
            user = cur.fetchone()
        except Exception as e:
            app.logger.error(f"Login DB error: {e}")
            return render_template('login.html', error="System error. Please try again.")
        finally:
            if cur:
                cur.close()
            if db:
                db.close()

        if user and check_password_hash(user['password_hash'], password):
            if not user['is_active']:
                return render_template('login.html', error="Account is disabled")

            record_rate_limit(client_ip, success=True)
            # Session fixation protection: clear old session before setting new data
            session.clear()
            session['username'] = user['username']
            session['user_id'] = user['id']
            session.permanent = True
            session['csrf_token'] = secrets.token_hex(32)

            # Log successful login
            try:
                db = get_db()
                cur = db.cursor()
                ua = request.user_agent.string[:255] if request.user_agent else None
                cur.execute(
                    "INSERT INTO login_history (user_id, ip_address, user_agent, success) VALUES (%s, %s, %s, %s)",
                    (user['id'], client_ip, ua, True)
                )
                db.commit()
            except Exception:
                pass
            finally:
                if 'cur' in locals() and cur:
                    cur.close()
                if 'db' in locals() and db:
                    db.close()

            update_user_status(user['username'], 'online')
            return redirect(url_for('chat'))

        # Log failed login
        try:
            db = get_db()
            cur = db.cursor()
            ua = request.user_agent.string[:255] if request.user_agent else None
            cur.execute(
                "INSERT INTO login_history (user_id, ip_address, user_agent, success) VALUES (%s, %s, %s, %s)",
                (user['id'] if user else None, client_ip, ua, False)
            )
            db.commit()
        except Exception:
            pass
        finally:
            if 'cur' in locals() and cur:
                cur.close()
            if 'db' in locals() and db:
                db.close()

        record_rate_limit(client_ip)
        return render_template('login.html', error="Invalid credentials")
    return render_template('login.html')

@app.route('/logout')
def logout():
    username = session.get('username')
    if username:
        with state_lock:
            online_users.pop(username, None)
            prev_partner = active_chats.pop(username, None)
        if prev_partner:
            broadcast_active_status(username, prev_partner)
        update_user_status(username, 'offline')
    session.clear()
    return redirect(url_for('login'))

# ============================================================
# ACCOUNT SETTINGS
# ============================================================
@app.route('/api/account', methods=['GET'])
def get_account():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute(
            "SELECT name, email, username FROM users WHERE id=%s AND is_active=TRUE",
            (session['user_id'],)
        )
        user = cur.fetchone()
        if not user:
            return jsonify({'error': 'Not found'}), 404
        return jsonify(user)
    except Exception as e:
        app.logger.error(f"Get account error: {e}")
        return jsonify({'error': 'Failed to load account'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/account', methods=['PUT'])
@require_api_csrf
def update_account():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    data = request.get_json() or {}
    current_password = data.get('current_password', '')
    if not current_password:
        return jsonify({'error': 'Current password is required to save changes'}), 400

    name = sanitize_input(data.get('name', ''), max_length=100)
    email = sanitize_input(data.get('email', ''), max_length=150).lower()
    username = sanitize_input(data.get('username', ''), max_length=50)
    new_password = data.get('new_password', '')
    confirm_new_password = data.get('confirm_new_password', '')

    if not name or not email or not username:
        return jsonify({'error': 'Name, email, and username are required'}), 400
    if not is_valid_email(email):
        return jsonify({'error': 'Please enter a valid email address'}), 400
    if not is_valid_username(username):
        return jsonify({'error': 'Username must be 3-30 characters, letters, numbers, and underscores only'}), 400

    if new_password or confirm_new_password:
        if new_password != confirm_new_password:
            return jsonify({'error': 'New passwords do not match'}), 400
        valid, msg = is_strong_password(new_password)
        if not valid:
            return jsonify({'error': msg}), 400

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute(
            "SELECT password_hash FROM users WHERE id=%s AND is_active=TRUE",
            (session['user_id'],)
        )
        user = cur.fetchone()
        if not user or not check_password_hash(user['password_hash'], current_password):
            return jsonify({'error': 'Current password is incorrect'}), 403

        if new_password:
            new_hash = generate_password_hash(new_password, method='pbkdf2:sha256:260000')
            cur.execute(
                "UPDATE users SET name=%s, email=%s, username=%s, password_hash=%s, updated_at=NOW() WHERE id=%s",
                (name, email, username, new_hash, session['user_id'])
            )
        else:
            cur.execute(
                "UPDATE users SET name=%s, email=%s, username=%s, updated_at=NOW() WHERE id=%s",
                (name, email, username, session['user_id'])
            )
        db.commit()

        # Keep the session in sync so socket rooms / presence tracking
        # use the new username after the page reloads.
        session['username'] = username

        return jsonify({'success': True, 'name': name, 'email': email, 'username': username})
    except MySQLError as e:
        if db:
            db.rollback()
        err_msg = str(e).lower()
        if 'username' in err_msg:
            return jsonify({'error': 'Username already taken'}), 409
        elif 'email' in err_msg:
            return jsonify({'error': 'Email already registered'}), 409
        return jsonify({'error': 'Update failed. Please try again.'}), 500
    except Exception as e:
        app.logger.error(f"Update account error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'Update failed. Please try again.'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        csrf_token = request.form.get('csrf_token')
        if not validate_csrf_token(csrf_token):
            return render_template('forgot_password.html', error="Invalid request. Please try again.")

        username = sanitize_input(request.form.get('username', ''), max_length=50)
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not username or not password:
            return render_template('forgot_password.html', error="Please fill in all fields")

        if password != confirm_password:
            return render_template('forgot_password.html', error="Passwords do not match")

        valid, msg = is_strong_password(password)
        if not valid:
            return render_template('forgot_password.html', error=msg)

        hashed_password = generate_password_hash(password, method='pbkdf2:sha256:260000')
        db = None
        cur = None
        try:
            db = get_db()
            cur = db.cursor()
            cur.execute(
                "UPDATE users SET password_hash=%s, updated_at=NOW() WHERE username=%s AND is_active=TRUE",
                (hashed_password, username)
            )
            db.commit()
            not_found = cur.rowcount == 0
        except Exception as e:
            app.logger.error(f"Forgot password error: {e}")
            if db:
                db.rollback()
            return render_template('forgot_password.html', error="System error. Please try again.")
        finally:
            if cur:
                cur.close()
            if db:
                db.close()

        if not_found:
            return render_template('forgot_password.html', error="No account found with that username")

        flash("Password reset successfully! Please sign in.", "success")
        return redirect(url_for('login'))
    return render_template('forgot_password.html')

# ============================================================
# CHAT PAGE
# ============================================================
@app.route('/chat')
def chat():
    if 'username' not in session:
        return redirect(url_for('login'))

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)

        cur.execute(
            "SELECT id, username, status FROM users WHERE username != %s AND is_active=TRUE ORDER BY status='online' DESC, username ASC",
            (session['username'],)
        )
        users = cur.fetchall()
        for u in users:
            with state_lock:
                u['online'] = u['username'] in online_users or u.get('status') == 'online'

        cur.execute("""
            SELECT g.id, g.name, g.created_by, u.username as creator_name,
                   (SELECT COUNT(*) FROM group_members WHERE group_id=g.id) as member_count,
                   (SELECT COUNT(*) FROM group_messages gm 
                    WHERE gm.group_id=g.id 
                    AND gm.created_at > IFNULL(
                        (SELECT read_at FROM group_message_reads WHERE group_id=g.id AND user_id=%s),
                        '1970-01-01'
                    )
                   ) as unread_count
            FROM chat_groups g
            JOIN group_members gm ON g.id = gm.group_id
            JOIN users u ON g.created_by = u.id
            WHERE gm.user_id = %s AND g.is_deleted = FALSE
            ORDER BY g.updated_at DESC
        """, (session['user_id'], session['user_id']))
        groups = cur.fetchall()

        return render_template('chat.html', username=session['username'],
                                user_id=session['user_id'], users=users, groups=groups)
    except Exception as e:
        app.logger.error(f"Chat page error: {e}")
        flash("Error loading chat. Please try again.", "error")
        return redirect(url_for('logout'))
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

# ============================================================
# API: DIRECT MESSAGES (with pagination & read receipts)
# ============================================================
@app.route('/api/messages/<int:receiver_id>')
def get_messages(receiver_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    try:
        page = max(1, int(request.args.get('page', 1)))
        per_page = min(MAX_PAGE_SIZE, max(1, int(request.args.get('per_page', DEFAULT_PAGE_SIZE))))
    except ValueError:
        page = 1
        per_page = DEFAULT_PAGE_SIZE

    offset = (page - 1) * per_page
    sender_id = session['user_id']

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)

        cur.execute("SELECT 1 FROM users WHERE id=%s AND is_active=TRUE", (receiver_id,))
        if not cur.fetchone():
            return jsonify({'error': 'User not found'}), 404

        cur.execute("""
            SELECT m.*, u.username as sender_name,
                   EXISTS(SELECT 1 FROM message_reads mr WHERE mr.message_id=m.id AND mr.user_id != m.sender_id) as is_read
            FROM messages m
            JOIN users u ON u.id = m.sender_id
            WHERE ((m.sender_id=%s AND m.receiver_id=%s) OR (m.sender_id=%s AND m.receiver_id=%s))
            AND m.is_deleted = FALSE
            ORDER BY m.created_at DESC
            LIMIT %s OFFSET %s
        """, (sender_id, receiver_id, receiver_id, sender_id, per_page, offset))
        rows = cur.fetchall()

        # Mark messages as read
        cur.execute("""
            INSERT INTO message_reads (message_id, user_id)
            SELECT m.id, %s FROM messages m
            WHERE m.receiver_id=%s AND m.sender_id=%s AND m.is_deleted=FALSE
            ON DUPLICATE KEY UPDATE read_at=NOW()
        """, (sender_id, sender_id, receiver_id))
        db.commit()

        for r in rows:
            r['timestamp'] = r['created_at'].strftime('%Y-%m-%d %H:%M:%S') if r['created_at'] else ''
            r['is_read'] = bool(r['is_read'])
            r.pop('created_at', None)

        rows.reverse()
        return jsonify(rows)
    except Exception as e:
        app.logger.error(f"Get messages error: {e}")
        return jsonify({'error': 'Failed to load messages'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/messages/<int:message_id>', methods=['DELETE'])
@require_api_csrf
def delete_message(message_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT sender_id FROM messages WHERE id=%s AND is_deleted=FALSE", (message_id,))
        msg = cur.fetchone()
        if not msg or msg['sender_id'] != session['user_id']:
            return jsonify({'error': 'Forbidden'}), 403

        cur.execute("UPDATE messages SET is_deleted=TRUE, deleted_at=NOW() WHERE id=%s", (message_id,))
        db.commit()
        return jsonify({'success': True})
    except Exception as e:
        app.logger.error(f"Delete message error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'Failed to delete message'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/messages/<int:message_id>', methods=['PUT'])
@require_api_csrf
def edit_message(message_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    data = request.get_json() or {}
    content = sanitize_input(data.get('content', ''), max_length=MAX_MESSAGE_LENGTH)
    if not content:
        return jsonify({'error': 'Content required'}), 400

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT sender_id FROM messages WHERE id=%s AND is_deleted=FALSE", (message_id,))
        msg = cur.fetchone()
        if not msg or msg['sender_id'] != session['user_id']:
            return jsonify({'error': 'Forbidden'}), 403

        cur.execute("UPDATE messages SET content=%s, edited_at=NOW() WHERE id=%s", (content, message_id))
        db.commit()
        return jsonify({'success': True, 'content': content})
    except Exception as e:
        app.logger.error(f"Edit message error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'Failed to edit message'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

# ============================================================
# API: GROUP MANAGEMENT
# ============================================================
@app.route('/api/groups', methods=['POST'])
@require_api_csrf
def create_group():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json() or {}
    name = sanitize_input(data.get('name', ''), max_length=100)
    member_ids = data.get('member_ids', [])

    if not name:
        return jsonify({'error': 'Group name required'}), 400
    if len(member_ids) < 1:
        return jsonify({'error': 'At least one member required'}), 400

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor()

        if not isinstance(member_ids, list):
            return jsonify({'error': 'member_ids must be an array'}), 400

        clean_member_ids = set()
        try:
            for member_id in member_ids:
                member_id = int(member_id)
                if member_id != session['user_id']:
                    clean_member_ids.add(member_id)
        except (TypeError, ValueError):
            return jsonify({'error': 'Invalid member ID'}), 400

        clean_member_ids = list(clean_member_ids)

        if clean_member_ids:
            format_strings = ','.join(['%s'] * len(clean_member_ids))
            cur.execute(f"SELECT id FROM users WHERE id IN ({format_strings}) AND is_active=TRUE", tuple(clean_member_ids))
            valid_ids = [r[0] for r in cur.fetchall()]
            if len(valid_ids) != len(clean_member_ids):
                return jsonify({'error': 'One or more invalid members'}), 400
            clean_member_ids = valid_ids

        cur.execute("INSERT INTO chat_groups (name, created_by) VALUES (%s, %s)", (name, session['user_id']))
        group_id = cur.lastrowid

        cur.execute("INSERT INTO group_members (group_id, user_id, role) VALUES (%s, %s, 'owner')",
                    (group_id, session['user_id']))

        for uid in clean_member_ids:
            cur.execute("INSERT INTO group_members (group_id, user_id, role) VALUES (%s, %s, 'member')",
                        (group_id, uid))

        db.commit()
        return jsonify({'success': True, 'group_id': group_id, 'name': name})
    except Exception as e:
        app.logger.error(f"Create group error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'An error occurred while creating the group'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/groups/<int:group_id>')
def get_group(group_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("""
            SELECT g.*, u.username as creator_name 
            FROM chat_groups g 
            JOIN users u ON g.created_by = u.id 
            WHERE g.id=%s AND g.is_deleted=FALSE
        """, (group_id,))
        group = cur.fetchone()
        if not group:
            return jsonify({'error': 'Not found'}), 404

        cur.execute("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, session['user_id']))
        if not cur.fetchone():
            return jsonify({'error': 'Forbidden'}), 403

        return jsonify({
            'id': group['id'],
            'name': group['name'],
            'description': group['description'],
            'creator_name': group['creator_name'],
            'created_at': group['created_at'].isoformat() if group['created_at'] else None
        })
    except Exception as e:
        app.logger.error(f"Get group error: {e}")
        return jsonify({'error': 'Failed to load group'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/groups/<int:group_id>/members')
def get_group_members(group_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, session['user_id']))
        if not cur.fetchone():
            return jsonify({'error': 'Forbidden'}), 403

        cur.execute("""
            SELECT u.id, u.username, u.status, gm.role, gm.joined_at
            FROM group_members gm
            JOIN users u ON gm.user_id = u.id
            WHERE gm.group_id = %s AND u.is_active = TRUE
            ORDER BY gm.role='owner' DESC, u.username ASC
        """, (group_id,))
        members = cur.fetchall()
        return jsonify(members)
    except Exception as e:
        app.logger.error(f"Get group members error: {e}")
        return jsonify({'error': 'Failed to load members'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/groups/<int:group_id>/messages')
def get_group_messages(group_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    try:
        page = max(1, int(request.args.get('page', 1)))
        per_page = min(MAX_PAGE_SIZE, max(1, int(request.args.get('per_page', DEFAULT_PAGE_SIZE))))
    except ValueError:
        page = 1
        per_page = DEFAULT_PAGE_SIZE

    offset = (page - 1) * per_page

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, session['user_id']))
        if not cur.fetchone():
            return jsonify({'error': 'Forbidden'}), 403

        cur.execute("""
            SELECT gm.*, u.username as sender_name
            FROM group_messages gm
            JOIN users u ON u.id = gm.sender_id
            WHERE gm.group_id = %s AND gm.is_deleted = FALSE
            ORDER BY gm.created_at DESC
            LIMIT %s OFFSET %s
        """, (group_id, per_page, offset))
        rows = cur.fetchall()

        if rows:
            last_msg_id = rows[0]['id']
            cur.execute("""
                INSERT INTO group_message_reads (group_id, user_id, last_read_message_id, read_at)
                VALUES (%s, %s, %s, NOW())
                ON DUPLICATE KEY UPDATE last_read_message_id=%s, read_at=NOW()
            """, (group_id, session['user_id'], last_msg_id, last_msg_id))
            db.commit()

        for r in rows:
            r['timestamp'] = r['created_at'].strftime('%Y-%m-%d %H:%M:%S') if r['created_at'] else ''
            r.pop('created_at', None)

        rows.reverse()
        return jsonify(rows)
    except Exception as e:
        app.logger.error(f"Get group messages error: {e}")
        return jsonify({'error': 'Failed to load messages'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/groups/<int:group_id>/members', methods=['POST'])
@require_api_csrf
def add_group_member(group_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json() or {}
    user_id = data.get('user_id')
    if not user_id:
        return jsonify({'error': 'User ID required'}), 400

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT created_by FROM chat_groups WHERE id=%s AND is_deleted=FALSE", (group_id,))
        group = cur.fetchone()
        cur.execute("SELECT role FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, session['user_id']))
        membership = cur.fetchone()

        if not group or not membership:
            return jsonify({'error': 'Forbidden'}), 403
        if group['created_by'] != session['user_id'] and membership['role'] not in ('admin', 'owner'):
            return jsonify({'error': 'Forbidden'}), 403

        cur.execute("SELECT 1 FROM users WHERE id=%s AND is_active=TRUE", (user_id,))
        if not cur.fetchone():
            return jsonify({'error': 'User not found'}), 404

        cur.execute("INSERT INTO group_members (group_id, user_id, role) VALUES (%s, %s, 'member')", (group_id, user_id))
        db.commit()
        return jsonify({'success': True})
    except MySQLError as e:
        if db:
            db.rollback()
        if 'duplicate' in str(e).lower():
            return jsonify({'error': 'User is already a member'}), 409
        return jsonify({'error': 'An error occurred while adding the member'}), 500
    except Exception as e:
        app.logger.error(f"Add member error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'An error occurred while adding the member'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/groups/<int:group_id>/members/<int:user_id>', methods=['DELETE'])
@require_api_csrf
def remove_group_member(group_id, user_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT created_by FROM chat_groups WHERE id=%s AND is_deleted=FALSE", (group_id,))
        group = cur.fetchone()
        cur.execute("SELECT role FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, session['user_id']))
        my_membership = cur.fetchone()

        if not group or not my_membership:
            return jsonify({'error': 'Forbidden'}), 403

        is_owner = group['created_by'] == session['user_id']
        is_admin = my_membership['role'] == 'admin'
        is_self = user_id == session['user_id']

        if not is_self and not is_owner and not is_admin:
            return jsonify({'error': 'Forbidden'}), 403

        if user_id == group['created_by'] and not is_self:
            return jsonify({'error': 'Cannot remove group owner'}), 403

        cur.execute("DELETE FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, user_id))

        if is_self and is_owner:
            cur.execute("UPDATE chat_groups SET is_deleted=TRUE, deleted_at=NOW() WHERE id=%s", (group_id,))

        db.commit()

        if is_self and is_owner:
            socketio.emit('group_deleted', {'group_id': group_id}, room=f"group_{group_id}")

        return jsonify({'success': True})
    except Exception as e:
        app.logger.error(f"Remove member error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'Failed to remove member'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/groups/<int:group_id>', methods=['DELETE'])
@require_api_csrf
def delete_group(group_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT created_by FROM chat_groups WHERE id=%s AND is_deleted=FALSE", (group_id,))
        group = cur.fetchone()
        if not group:
            return jsonify({'error': 'Not found'}), 404

        if group['created_by'] != session['user_id']:
            return jsonify({'error': 'Only the group owner can delete this group'}), 403

        cur.execute("UPDATE chat_groups SET is_deleted=TRUE, deleted_at=NOW() WHERE id=%s", (group_id,))
        cur.execute("UPDATE group_messages SET is_deleted=TRUE WHERE group_id=%s", (group_id,))
        cur.execute("DELETE FROM group_members WHERE group_id=%s", (group_id,))
        db.commit()

        socketio.emit('group_deleted', {'group_id': group_id}, room=f"group_{group_id}")
        return jsonify({'success': True})
    except Exception as e:
        app.logger.error(f"Delete group error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'Failed to delete group'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@app.route('/api/groups/<int:group_id>/messages/<int:message_id>', methods=['DELETE'])
@require_api_csrf
def delete_group_message(group_id, message_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    db = None
    cur = None
    try:
        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute("SELECT sender_id FROM group_messages WHERE id=%s AND group_id=%s AND is_deleted=FALSE", (message_id, group_id))
        msg = cur.fetchone()
        if not msg or msg['sender_id'] != session['user_id']:
            return jsonify({'error': 'Forbidden'}), 403

        cur.execute("UPDATE group_messages SET is_deleted=TRUE, deleted_at=NOW() WHERE id=%s", (message_id,))
        db.commit()
        return jsonify({'success': True})
    except Exception as e:
        app.logger.error(f"Delete group message error: {e}")
        if db:
            db.rollback()
        return jsonify({'error': 'Failed to delete message'}), 500
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

# ============================================================
# SOCKET.IO EVENTS (all wrapped in try-except)
# ============================================================
@socketio.on('connect')
def handle_connect():
    try:
        username = session.get('username')
        if not username:
            return

        with state_lock:
            online_users[username] = request.sid
            current_online_users = list(online_users.keys())

        join_room(username)
        emit('presence', {'username': username, 'status': 'online'}, broadcast=True)
        emit('presence_sync', {'online': current_online_users})
        update_user_status(username, 'online')
    except Exception as e:
        app.logger.error(f"Socket connect error: {e}")

@socketio.on('disconnect')
def handle_disconnect():
    try:
        username = session.get('username')
        if not username:
            return

        with state_lock:
            current_sid = online_users.get(username)
            if current_sid != request.sid:
                return
            online_users.pop(username, None)
            prev_partner = active_chats.pop(username, None)

        socketio.emit('presence', {'username': username, 'status': 'offline'})
        update_user_status(username, 'offline')

        if prev_partner:
            broadcast_active_status(username, prev_partner)

        leave_room(username)
    except Exception as e:
        app.logger.error(f"Socket disconnect error: {e}")

@socketio.on('open_chat')
def handle_open_chat(data):
    try:
        username = session.get('username')
        if not username:
            return

        data = data or {}
        new_partner = sanitize_input(data.get('with', ''), max_length=50)
        if not new_partner or new_partner == username:
            return

        with state_lock:
            prev_partner = active_chats.get(username)
            active_chats[username] = new_partner

        if prev_partner and prev_partner != new_partner:
            broadcast_active_status(username, prev_partner)
        broadcast_active_status(username, new_partner)
    except Exception as e:
        app.logger.error(f"Open chat error: {e}")

@socketio.on('leave_chat')
def handle_leave_chat():
    try:
        username = session.get('username')
        if not username:
            return

        with state_lock:
            prev_partner = active_chats.pop(username, None)

        if prev_partner:
            broadcast_active_status(username, prev_partner)
    except Exception as e:
        app.logger.error(f"Leave chat error: {e}")

@socketio.on('send_message')
def handle_send_message(data):
    db = None
    cur = None
    try:
        sender_id = session.get('user_id')
        sender_name = session.get('username')
        if not sender_id or not sender_name:
            emit('message_error', {'error': 'You are not logged in.'})
            return

        data = data or {}
        receiver_name = sanitize_input(data.get('receiver_name', ''), max_length=50)
        content = sanitize_input(data.get('content', ''), max_length=MAX_MESSAGE_LENGTH)

        try:
            receiver_id = int(data.get('receiver_id'))
        except (TypeError, ValueError):
            emit('message_error', {'error': 'Invalid receiver.'})
            return

        if not receiver_name or not content:
            emit('message_error', {'error': 'Receiver and message are required.'})
            return
        if receiver_id == sender_id:
            emit('message_error', {'error': 'You cannot message yourself.'})
            return

        db = get_db()
        cur = db.cursor(dictionary=True)
        cur.execute(
            "SELECT id, username FROM users WHERE id=%s AND username=%s AND is_active=TRUE",
            (receiver_id, receiver_name)
        )
        receiver = cur.fetchone()
        if not receiver:
            emit('message_error', {'error': 'Receiver not found.'})
            return

        cur.execute(
            "INSERT INTO messages (sender_id, receiver_id, content) VALUES (%s, %s, %s)",
            (sender_id, receiver_id, content)
        )
        db.commit()
        message_id = cur.lastrowid

        payload = {
            'id': message_id,
            'sender_id': sender_id,
            'sender_name': sender_name,
            'receiver_id': receiver_id,
            'receiver_name': receiver_name,
            'content': content,
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'type': 'direct',
            'is_read': False
        }

        socketio.emit('receive_message', payload, room=receiver_name)
        socketio.emit('receive_message', payload, room=sender_name)
    except MySQLError as e:
        if db:
            db.rollback()
        app.logger.error(f"Send message database error: {e}")
        emit('message_error', {'error': 'Database error while sending message.'})
    except Exception as e:
        if db:
            db.rollback()
        app.logger.error(f"Send message error: {e}")
        emit('message_error', {'error': 'Message could not be sent.'})
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@socketio.on('typing')
def handle_typing(data):
    try:
        username = session.get('username')
        receiver_name = data.get('receiver_name')
        if not username or not receiver_name:
            return
        emit('typing', {'sender_name': username}, room=receiver_name)
    except Exception as e:
        app.logger.error(f"Typing error: {e}")

@socketio.on('join_group_room')
def handle_join_group_room(data):
    db = None
    cur = None
    try:
        group_id = data.get('group_id')
        user_id = session.get('user_id')
        if not group_id or not user_id:
            return

        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, user_id))
        if not cur.fetchone():
            return

        room_name = f"group_{group_id}"
        join_room(room_name)
        emit('joined_group', {'group_id': group_id, 'room': room_name})
    except Exception as e:
        app.logger.error(f"Join group room error: {e}")
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@socketio.on('leave_group_room')
def handle_leave_group_room(data):
    try:
        group_id = data.get('group_id')
        if not group_id:
            return
        room_name = f"group_{group_id}"
        leave_room(room_name)
        emit('left_group', {'group_id': group_id, 'room': room_name})
    except Exception as e:
        app.logger.error(f"Leave group room error: {e}")

@socketio.on('send_group_message')
def handle_send_group_message(data):
    db = None
    cur = None
    try:
        sender_id = session.get('user_id')
        sender_name = session.get('username')
        if not sender_id or not sender_name:
            emit('message_error', {'error': 'You are not logged in.'})
            return

        data = data or {}
        try:
            group_id = int(data.get('group_id'))
        except (TypeError, ValueError):
            emit('message_error', {'error': 'Invalid group.'})
            return

        content = sanitize_input(data.get('content', ''), max_length=MAX_MESSAGE_LENGTH)
        if not content:
            emit('message_error', {'error': 'Message cannot be empty.'})
            return

        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, sender_id))
        if not cur.fetchone():
            emit('message_error', {'error': 'You are not a member of this group.'})
            return

        cur.execute(
            "INSERT INTO group_messages (group_id, sender_id, content) VALUES (%s, %s, %s)",
            (group_id, sender_id, content)
        )
        db.commit()
        message_id = cur.lastrowid

        payload = {
            'id': message_id,
            'group_id': group_id,
            'sender_id': sender_id,
            'sender_name': sender_name,
            'content': content,
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'type': 'group'
        }
        socketio.emit('receive_group_message', payload, room=f"group_{group_id}")
    except MySQLError as e:
        if db:
            db.rollback()
        app.logger.error(f"Group message database error: {e}")
        emit('message_error', {'error': 'Database error while sending message.'})
    except Exception as e:
        if db:
            db.rollback()
        app.logger.error(f"Send group message error: {e}")
        emit('message_error', {'error': 'Group message could not be sent.'})
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@socketio.on('group_typing')
def handle_group_typing(data):
    db = None
    cur = None
    try:
        group_id = data.get('group_id')
        username = session.get('username')
        user_id = session.get('user_id')
        if not group_id or not username:
            return

        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, user_id))
        if not cur.fetchone():
            return

        room_name = f"group_{group_id}"
        emit('group_typing', {
            'sender_name': username,
            'group_id': group_id
        }, room=room_name, include_self=False)
    except Exception as e:
        app.logger.error(f"Group typing error: {e}")
    finally:
        if cur:
            cur.close()
        if db:
            db.close()

@socketio.on_error_default
def default_error_handler(e):
    app.logger.error(f"SocketIO error: {e}")

# ============================================================
# ERROR HANDLERS
# ============================================================
@app.errorhandler(404)
def not_found(e):
    if request.is_json or request.path.startswith('/api/'):
        return jsonify({'error': 'Not found'}), 404
    if 'username' in session:
        return redirect(url_for('chat'))
    return redirect(url_for('login'))

@app.errorhandler(500)
def server_error(e):
    app.logger.error(f"Server error: {e}")
    if request.is_json:
        return jsonify({'error': 'Internal server error'}), 500
    return "Internal server error", 500

if __name__ == '__main__':
    socketio.run(
        app,
        debug=os.getenv('FLASK_DEBUG', 'false').lower() == 'true',
        host='0.0.0.0',
        port=int(os.getenv('PORT', 5000))
    )