"""易会邮 meetmail — 数据库模型"""
import sqlite3, threading, os, json, time, uuid
from contextlib import contextmanager

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'meetmail.db')

_local = threading.local()

def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, 'conn', None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA journal_mode=WAL')
        _local.conn = conn
    return conn

@contextmanager
def db():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise

SCHEMA = """
CREATE TABLE IF NOT EXISTS smtp_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,              -- 显示名
    host TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 465,
    username TEXT NOT NULL,
    password TEXT NOT NULL,                 -- 明文（单机工具）
    sender_name TEXT DEFAULT '',            -- 发件人显示名
    mode TEXT DEFAULT 'ssl',                -- ssl / starttls / plain
    no_auth INTEGER DEFAULT 0,              -- 1=不登录（本地调试SMTP）
    send_interval INTEGER DEFAULT 20,       -- 每封邮件发送间隔（秒），防邮箱被封禁
    hourly_limit INTEGER DEFAULT 0,          -- 滚动 60 分钟内最多发几封；0=不限
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_no TEXT NOT NULL UNIQUE,        -- 会议号
    name TEXT NOT NULL,                     -- 会议名称
    smtp_config_id INTEGER NOT NULL REFERENCES smtp_configs(id),
    sort_order INTEGER DEFAULT 0,           -- 矩阵行顺序
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS stages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,              -- 流程名（全局）
    sort_order INTEGER DEFAULT 0,           -- 矩阵列顺序
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    stage_id INTEGER NOT NULL REFERENCES stages(id) ON DELETE CASCADE,
    subject TEXT NOT NULL DEFAULT '',       -- 标题模板
    body_html TEXT NOT NULL DEFAULT '',     -- 正文HTML模板
    updated_at TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(meeting_id, stage_id)
);

-- 发送批次
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    stage_id INTEGER NOT NULL REFERENCES stages(id) ON DELETE CASCADE,
    template_id INTEGER,
    smtp_config_id INTEGER,                 -- 快照
    total INTEGER DEFAULT 0,
    sent_ok INTEGER DEFAULT 0,
    sent_fail INTEGER DEFAULT 0,
    status TEXT DEFAULT 'running',          -- running/finished/cancelled
    created_at TEXT DEFAULT (datetime('now','localtime')),
    finished_at TEXT
);

-- 发送记录（每封邮件）
CREATE TABLE IF NOT EXISTS send_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    meeting_id INTEGER NOT NULL,
    stage_id INTEGER NOT NULL,
    seq INTEGER DEFAULT 0,                  -- 批内序号
    recipient TEXT DEFAULT '',              -- 收件人（可能多个逗号分隔）
    subject TEXT DEFAULT '',
    rendered_subject TEXT DEFAULT '',
    rendered_body TEXT DEFAULT '',
    attachments TEXT DEFAULT '[]',          -- json: [{name,path,size}]
    smtp_config_id INTEGER,                 -- 快照：该封用的邮箱（用于滚动窗口限速）
    status TEXT DEFAULT 'pending',          -- pending/sending/success/fail/skipped
    error TEXT DEFAULT '',
    sent_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_logs_batch ON send_logs(batch_id);
CREATE INDEX IF NOT EXISTS idx_logs_cell ON send_logs(meeting_id, stage_id);
"""

def init_db():
    with db() as conn:
        conn.executescript(SCHEMA)
        # 存量表补列（幂等）
        cols = {r['name'] for r in conn.execute("PRAGMA table_info(send_logs)")}
        if 'rendered_subject' not in cols:
            conn.execute("ALTER TABLE send_logs ADD COLUMN rendered_subject TEXT DEFAULT ''")
        if 'rendered_body' not in cols:
            conn.execute("ALTER TABLE send_logs ADD COLUMN rendered_body TEXT DEFAULT ''")
        # 批次表补列：记录附件解压目录，供重发/定期清理
        bcols = {r['name'] for r in conn.execute("PRAGMA table_info(batches)")}
        if 'workdir' not in bcols:
            conn.execute("ALTER TABLE batches ADD COLUMN workdir TEXT DEFAULT ''")
        # SMTP 表补列：每封发送间隔（存量配置默认 20 秒）
        scols = {r['name'] for r in conn.execute("PRAGMA table_info(smtp_configs)")}
        if 'send_interval' not in scols:
            conn.execute('ALTER TABLE smtp_configs ADD COLUMN send_interval INTEGER DEFAULT 20')
        if 'hourly_limit' not in scols:
            conn.execute('ALTER TABLE smtp_configs ADD COLUMN hourly_limit INTEGER DEFAULT 0')
        # 滚动窗口查询要按 smtp_config_id + sent_at 扫 send_logs，加列 + 索引
        lcols = {r['name'] for r in conn.execute("PRAGMA table_info(send_logs)")}
        if 'smtp_config_id' not in lcols:
            conn.execute('ALTER TABLE send_logs ADD COLUMN smtp_config_id INTEGER')
            conn.execute('''UPDATE send_logs SET smtp_config_id =
                            (SELECT smtp_config_id FROM batches WHERE batches.id = send_logs.batch_id)
                            WHERE smtp_config_id IS NULL''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_logs_smtp_sent ON send_logs(smtp_config_id, sent_at)')
        # 批次限速提示（等滚动窗口释放时给前端看的「下一封 xx:xx:xx」）
        bcols = {r['name'] for r in conn.execute("PRAGMA table_info(batches)")}
        if 'throttle_note' not in bcols:
            conn.execute("ALTER TABLE batches ADD COLUMN throttle_note TEXT DEFAULT ''")

init_db()
