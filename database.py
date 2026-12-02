import os
import psycopg2
from datetime import datetime

DATABASE_URL = os.environ.get("DATABASE_URL")

def get_conn():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS admins (
        user_id BIGINT PRIMARY KEY,
        added_by BIGINT
    )""")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS channels (
        channel_id TEXT PRIMARY KEY,
        title TEXT,
        invite_link TEXT
    )""")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id BIGINT PRIMARY KEY,
        full_name TEXT,
        username TEXT,
        joined_at TEXT
    )""")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS tests (
        id SERIAL PRIMARY KEY,
        title TEXT,
        subject TEXT,
        file_id TEXT,
        file_type TEXT,
        answers TEXT,
        is_timed INTEGER,
        duration_min INTEGER,
        is_active INTEGER DEFAULT 1,
        created_by BIGINT
    )""")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS results (
        id SERIAL PRIMARY KEY,
        user_id BIGINT,
        test_id INTEGER,
        score INTEGER,
        total INTEGER,
        submitted_at TEXT,
        wrong_qs TEXT DEFAULT ''
    )""")
    conn.commit()
    cursor.close()
    conn.close()

def add_admin(user_id, added_by):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO admins (user_id, added_by) VALUES (%s, %s) ON CONFLICT DO NOTHING", (user_id, added_by))
    conn.commit()
    cursor.close()
    conn.close()

def remove_admin(user_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM admins WHERE user_id = %s", (user_id,))
    conn.commit()
    cursor.close()
    conn.close()

def is_admin(user_id, super_admin_id):
    if user_id == super_admin_id:
        return True
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM admins WHERE user_id = %s", (user_id,))
    res = cursor.fetchone() is not None
    cursor.close()
    conn.close()
    return res

def get_all_admins():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM admins")
    res = [row[0] for row in cursor.fetchall()]
    cursor.close()
    conn.close()
    return res

def add_channel(channel_id, title, invite_link):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO channels (channel_id, title, invite_link) VALUES (%s, %s, %s)
    ON CONFLICT (channel_id) DO UPDATE SET title = EXCLUDED.title, invite_link = EXCLUDED.invite_link
    """, (channel_id, title, invite_link))
    conn.commit()
    cursor.close()
    conn.close()

def remove_channel(channel_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM channels WHERE channel_id = %s", (channel_id,))
    conn.commit()
    cursor.close()
    conn.close()

def get_all_channels():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT channel_id, title, invite_link FROM channels")
    res = cursor.fetchall()
    cursor.close()
    conn.close()
    return res

def get_user(user_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, full_name FROM users WHERE user_id = %s", (user_id,))
    res = cursor.fetchone()
    cursor.close()
    conn.close()
    return res

def save_user(user_id, full_name, username):
    conn = get_conn()
    cursor = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    cursor.execute("""
    INSERT INTO users (user_id, full_name, username, joined_at) VALUES (%s, %s, %s, %s)
    ON CONFLICT (user_id) DO UPDATE SET full_name = EXCLUDED.full_name, username = EXCLUDED.username
    """, (user_id, full_name, username, now))
    conn.commit()
    cursor.close()
    conn.close()

def get_users_count():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM users")
    res = cursor.fetchone()[0]
    cursor.close()
    conn.close()
    return res

def get_all_users():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, full_name, username, joined_at FROM users ORDER BY joined_at DESC LIMIT 30")
    res = cursor.fetchall()
    cursor.close()
    conn.close()
    return res

def get_all_user_ids():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM users")
    res = [row[0] for row in cursor.fetchall()]
    cursor.close()
    conn.close()
    return res

def create_test(title, subject, file_id, file_type, answers, is_timed, duration_min, created_by):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO tests (title, subject, file_id, file_type, answers, is_timed, duration_min, is_active, created_by)
    VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s) RETURNING id
    """, (title, subject, file_id, file_type, answers, is_timed, duration_min, created_by))
    test_id = cursor.fetchone()[0]
    conn.commit()
    cursor.close()
    conn.close()
    return test_id

def get_active_tests():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT id, title, subject, is_timed, duration_min FROM tests WHERE is_active = 1")
    res = cursor.fetchall()
    cursor.close()
    conn.close()
    return res

def get_all_tests():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT id, title, subject, is_active FROM tests ORDER BY id DESC LIMIT 20")
    res = cursor.fetchall()
    cursor.close()
    conn.close()
    return res

def get_test_by_id(test_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tests WHERE id = %s", (test_id,))
    res = cursor.fetchone()
    cursor.close()
    conn.close()
    return res

def stop_test(test_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("UPDATE tests SET is_active = 0 WHERE id = %s", (test_id,))
    conn.commit()
    cursor.close()
    conn.close()

def save_result(user_id, test_id, score, total, wrong_qs=''):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM results WHERE user_id = %s AND test_id = %s", (user_id, test_id))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        return False
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    cursor.execute("""
    INSERT INTO results (user_id, test_id, score, total, submitted_at, wrong_qs)
    VALUES (%s, %s, %s, %s, %s, %s)
    """, (user_id, test_id, score, total, now, wrong_qs))
    conn.commit()
    cursor.close()
    conn.close()
    return True

def has_user_taken_test(user_id, test_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM results WHERE user_id = %s AND test_id = %s", (user_id, test_id))
    res = cursor.fetchone() is not None
    cursor.close()
    conn.close()
    return res

def get_user_results(user_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT t.subject, t.title, r.score, r.total, r.submitted_at
    FROM results r JOIN tests t ON r.test_id = t.id WHERE r.user_id = %s ORDER BY r.id DESC
    """, (user_id,))
    res = cursor.fetchall()
    cursor.close()
    conn.close()
    return res

def get_test_rating(test_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT u.full_name, r.score, r.total, r.submitted_at, u.username, u.user_id
    FROM results r JOIN users u ON r.user_id = u.user_id WHERE r.test_id = %s ORDER BY r.score DESC, r.submitted_at ASC
    """, (test_id,))
    res = cursor.fetchall()
    cursor.close()
    conn.close()
    return res

def get_global_top20():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT u.full_name, SUM(r.score) as total_score, SUM(r.total) as max_score, COUNT(r.id) as tests_count, u.user_id
    FROM results r JOIN users u ON r.user_id = u.user_id
    GROUP BY u.user_id, u.full_name
    ORDER BY total_score DESC, tests_count ASC LIMIT 20
    """)
    res = cursor.fetchall()
    cursor.close()
    conn.close()
    return res

def get_test_wrong_stats(test_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT wrong_qs FROM results WHERE test_id = %s", (test_id,))
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    total_students = len(rows)
    if total_students == 0:
        return [], 0
    counts = {}
    for (w_str,) in rows:
        if w_str:
            for q in w_str.split(","):
                if q.isdigit():
                    q_num = int(q)
                    counts[q_num] = counts.get(q_num, 0) + 1
    sorted_wrong = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:5]
    return sorted_wrong, total_students
