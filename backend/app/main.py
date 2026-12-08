"""易会邮 meetmail — FastAPI 入口

菜单:
1 SMTP配置  2 会议配置  3 流程配置  4 会议操作(矩阵)
"""
import os, re, json, time, shutil, threading, smtplib, traceback
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from email.header import Header
from email.utils import formataddr, parseaddr
from typing import Optional, List
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .database import db, get_conn

app = FastAPI(title='易会邮 meetmail')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
UPLOADS_DIR = os.path.join(DATA_DIR, 'uploads')          # 每次发送向导的上传暂存
os.makedirs(UPLOADS_DIR, exist_ok=True)

# ---------------- 工具 ----------------

PLACEHOLDER_RE = re.compile(r'%([^%\s]{1,50})%')
ATTACH_FIELD = '附件'   # 内置字段

def extract_placeholders(text: str) -> set:
    return set(PLACEHOLDER_RE.findall(text or ''))

def render_template(text: str, fields: dict) -> str:
    def sub(m):
        key = m.group(1)
        return str(fields.get(key, ''))
    return PLACEHOLDER_RE.sub(sub, text)

def read_excel_rows(content: bytes):
    """返回 (headers, rows[dict])"""
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    rows_iter = ws.iter_rows(values_only=True)
    headers = []
    for h in next(rows_iter, []):
        headers.append(str(h).strip() if h is not None else '')
    data = []
    for r in rows_iter:
        if all(v is None or str(v).strip() == '' for v in r):
            continue  # 跳过整行空
        row = {}
        for i, h in enumerate(headers):
            if h:
                row[h] = '' if i >= len(r) or r[i] is None else str(r[i]).strip()
        data.append(row)
    wb.close()
    return headers, data

def split_filenames(cell: str) -> List[str]:
    """附件字段: 中英文逗号分隔"""
    return [p.strip() for p in re.split(r'[,，]', cell or '') if p.strip()]

def now_str():
    return time.strftime('%Y-%m-%d %H:%M:%S')

# ---------------- 1. SMTP ----------------

def _clamp_interval(v) -> int:
    """发送间隔合法区间 1~3600 秒；非法/空值回落默认 20"""
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return 20
    return max(1, min(3600, n))

def _clamp_hourly(v) -> int:
    """每小时上限：0=不限；合法区间 0~3600；非法/空值回落 0（不限）"""
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return 0
    return max(0, min(3600, n))

class SmtpIn(BaseModel):
    name: str
    host: str
    port: int = 465
    username: str
    password: str
    sender_name: str = ''
    mode: str = 'ssl'       # ssl / starttls / plain
    no_auth: bool = False   # 本地调试SMTP不登录
    send_interval: int | float | str | None = 20  # 每封邮件间隔秒数（1~3600），防邮箱被封禁；非法值回落 20
    hourly_limit: int | float | str | None = 0    # 滚动 60 分钟最多发几封；0=不限

@app.get('/api/smtp')
def smtp_list():
    with db() as conn:
        rows = conn.execute('SELECT * FROM smtp_configs ORDER BY id').fetchall()
        return [dict(r) for r in rows]

@app.post('/api/smtp')
def smtp_create(item: SmtpIn):
    with db() as conn:
        cur = conn.execute(
            'INSERT INTO smtp_configs(name,host,port,username,password,sender_name,mode,no_auth,send_interval,hourly_limit) VALUES(?,?,?,?,?,?,?,?,?,?)',
            (item.name.strip(), item.host.strip(), item.port, item.username.strip(), item.password,
             item.sender_name.strip(), item.mode, 1 if item.no_auth else 0, _clamp_interval(item.send_interval),
             _clamp_hourly(item.hourly_limit)))
        return {'id': cur.lastrowid}

@app.put('/api/smtp/{sid}')
def smtp_update(sid: int, item: SmtpIn):
    with db() as conn:
        conn.execute(
            'UPDATE smtp_configs SET name=?,host=?,port=?,username=?,password=?,sender_name=?,mode=?,no_auth=?,send_interval=?,hourly_limit=? WHERE id=?',
            (item.name.strip(), item.host.strip(), item.port, item.username.strip(), item.password,
             item.sender_name.strip(), item.mode, 1 if item.no_auth else 0, _clamp_interval(item.send_interval),
             _clamp_hourly(item.hourly_limit), sid))
    return {'ok': True}

@app.delete('/api/smtp/{sid}')
def smtp_delete(sid: int):
    with db() as conn:
        # 会议引用检查
        n = conn.execute('SELECT COUNT(*) c FROM meetings WHERE smtp_config_id=?', (sid,)).fetchone()['c']
        if n:
            raise HTTPException(400, f'该SMTP配置正被 {n} 个会议使用，无法删除')
        conn.execute('DELETE FROM smtp_configs WHERE id=?', (sid,))
    return {'ok': True}

class TestIn(BaseModel):
    to_email: str

@app.post('/api/smtp/{sid}/test')
def smtp_test(sid: int, item: TestIn):
    with db() as conn:
        cfg = conn.execute('SELECT * FROM smtp_configs WHERE id=?', (sid,)).fetchone()
        if not cfg:
            raise HTTPException(404, 'SMTP配置不存在')
        cfg = dict(cfg)
    try:
        msg = MIMEMultipart()
        msg['Subject'] = '易会邮测试邮件'
        msg['From'] = _from_header(cfg)
        msg['To'] = item.to_email.strip()
        msg.attach(MIMEText('这是来自「易会邮」的测试邮件，收到说明SMTP配置正确。', 'html', 'utf-8'))
        _send_via_smtp(cfg, msg, [item.to_email.strip()])
        return {'ok': True, 'message': f'测试邮件已发送至 {item.to_email}'}
    except Exception as e:
        raise HTTPException(400, f'发送失败: {e}')

def _from_header(cfg: dict) -> str:
    if cfg.get('sender_name'):
        return formataddr((str(Header(cfg['sender_name'], 'utf-8')), cfg['username']))
    return cfg['username']

def _smtp_connect(cfg: dict):
    mode = cfg.get('mode') or ('ssl' if cfg.get('use_ssl') else 'starttls')
    if mode == 'ssl':
        server = smtplib.SMTP_SSL(cfg['host'], cfg['port'], timeout=30)
    else:
        server = smtplib.SMTP(cfg['host'], cfg['port'], timeout=30)
        if mode == 'starttls':
            server.starttls()
    if not cfg.get('no_auth'):
        server.login(cfg['username'], cfg['password'])
    return server

def _send_via_smtp(cfg: dict, msg, to_addrs: List[str]):
    server = _smtp_connect(cfg)
    try:
        server.sendmail(cfg['username'], to_addrs, msg.as_string())
    finally:
        try:
            server.quit()
        except Exception:
            pass

# ---------------- 2. 会议 ----------------

class MeetingIn(BaseModel):
    meeting_no: str
    name: str
    smtp_config_id: int

class SortIn(BaseModel):
    ids: List[int]

@app.get('/api/meetings')
def meeting_list():
    with db() as conn:
        rows = conn.execute('SELECT * FROM meetings ORDER BY sort_order, created_at DESC').fetchall()
        return [dict(r) for r in rows]

@app.post('/api/meetings')
def meeting_create(item: MeetingIn):
    with db() as conn:
        if not conn.execute('SELECT 1 FROM smtp_configs WHERE id=?', (item.smtp_config_id,)).fetchone():
            raise HTTPException(400, 'SMTP配置不存在')
        # 新会议排最前：sort_order = min-1，保持「最新在上」
        cur = conn.execute(
            '''INSERT INTO meetings(meeting_no,name,smtp_config_id,sort_order)
               VALUES(?,?,?,(SELECT COALESCE(MIN(sort_order),1)-1 FROM meetings))''',
            (item.meeting_no.strip(), item.name.strip(), item.smtp_config_id))
        return {'id': cur.lastrowid}

@app.put('/api/meetings/{mid}')
def meeting_update(mid: int, item: MeetingIn):
    with db() as conn:
        conn.execute('UPDATE meetings SET meeting_no=?,name=?,smtp_config_id=? WHERE id=?',
                     (item.meeting_no.strip(), item.name.strip(), item.smtp_config_id, mid))
    return {'ok': True}

@app.delete('/api/meetings/{mid}')
def meeting_delete(mid: int):
    with db() as conn:
        conn.execute('DELETE FROM meetings WHERE id=?', (mid,))
    return {'ok': True}

@app.post('/api/meetings/sort')
def meeting_sort(item: SortIn):
    with db() as conn:
        for i, sid in enumerate(item.ids):
            conn.execute('UPDATE meetings SET sort_order=? WHERE id=?', (i, sid))
    return {'ok': True}

# ---------------- 3. 流程 ----------------

class StageIn(BaseModel):
    name: str

@app.get('/api/stages')
def stage_list():
    with db() as conn:
        rows = conn.execute('SELECT * FROM stages ORDER BY sort_order, id').fetchall()
        return [dict(r) for r in rows]

@app.post('/api/stages')
def stage_create(item: StageIn):
    with db() as conn:
        # 追加到末尾：sort_order = max+1，避免全部为 0
        cur = conn.execute(
            'INSERT INTO stages(name, sort_order) VALUES(?, (SELECT COALESCE(MAX(sort_order),-1)+1 FROM stages))',
            (item.name.strip(),))
        return {'id': cur.lastrowid}

@app.put('/api/stages/{sid}')
def stage_update(sid: int, item: StageIn):
    with db() as conn:
        conn.execute('UPDATE stages SET name=? WHERE id=?', (item.name.strip(), sid))
    return {'ok': True}

@app.delete('/api/stages/{sid}')
def stage_delete(sid: int):
    with db() as conn:
        conn.execute('DELETE FROM stages WHERE id=?', (sid,))
        # 模板级联删除靠外键 ON DELETE CASCADE（templates 引用 stages）
    return {'ok': True}

@app.post('/api/stages/sort')
def stage_sort(item: SortIn):
    with db() as conn:
        for i, sid in enumerate(item.ids):
            conn.execute('UPDATE stages SET sort_order=? WHERE id=?', (i, sid))
    return {'ok': True}

# 挂载发送向导/引擎路由（模板、预览、发送、批次、记录）
from . import send  # noqa: E402,F401

@app.get('/api/cleanup/status')
def cleanup_status():
    """清理策略与当前占用概况（手动触发用 /api/cleanup/run）"""
    stat = {'policy': {'finished_batch_keep_days': send.KEEP_FINISHED_DAYS,
                       'orphan_hours': send.ORPHAN_HOURS,
                       'preview_ttl_hours': send.PREVIEW_TTL_HOURS,
                       'scan_interval_sec': send.CLEANUP_INTERVAL},
            'uploads_dir': UPLOADS_DIR,
            'dir_count': 0, 'bytes': 0}
    if os.path.isdir(UPLOADS_DIR):
        for name in os.listdir(UPLOADS_DIR):
            p = os.path.join(UPLOADS_DIR, name)
            if os.path.isdir(p):
                stat['dir_count'] += 1
                stat['bytes'] += send._dir_size(p)
    stat['preview_tokens'] = len(send.PREVIEWS)
    return stat

@app.post('/api/cleanup/run')
def cleanup_run():
    """手动触发一次清理（返回统计）"""
    return send.cleanup_once()

# ---------------- 单机分发模式：伺服前端构建产物 ----------------
# 打包发布时，前端 dist 目录会放在 backend/webdist/ 下。
# 存在则由本进程直接伺服（单进程单端口，收件人无需 Node）；
# 开发时不存在，前端走 Vite 5175 代理，互不影响。
WEBDIST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'webdist')
if os.path.isdir(WEBDIST):
    from fastapi.responses import FileResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException

    app.mount('/', StaticFiles(directory=WEBDIST, html=True), name='web')

    @app.get('/')
    def index():
        return FileResponse(os.path.join(WEBDIST, 'index.html'))

    @app.exception_handler(StarletteHTTPException)
    async def spa_fallback(request, exc):
        """SPA 回退：前端是 history 路由，刷新 /smtp 等路径时回 index.html；
        /api 开头的 404 仍按 JSON 返回"""
        if exc.status_code == 404 and not request.url.path.startswith('/api'):
            return FileResponse(os.path.join(WEBDIST, 'index.html'))
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
