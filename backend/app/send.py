"""模板 + 发送向导(校验/渲染/预览) + 发送引擎 + 记录 + 定期清理"""
import os, re, json, time, io, shutil, uuid, smtplib, threading, traceback
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from email.header import Header
from email.utils import formataddr
from typing import List, Optional
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .database import db
from .main import (app, DATA_DIR, UPLOADS_DIR, PLACEHOLDER_RE, ATTACH_FIELD,
                   extract_placeholders, render_template, read_excel_rows,
                   split_filenames, now_str, _from_header, _send_via_smtp)

# ---------------- 4. 附件文件夹按文章ID分目录 ----------------
# Excel 中「文章ID」列的候选列名（取第一个存在的）；该列值 = 附件文件夹里的子文件夹名
ARTICLE_ID_KEYS = ['文章ID', '文章id', '稿号', '论文ID', '论文id', 'ID', 'id']
# 「附件」列：空=发该文件夹下全部PDF；填了=只发指定文件；填 无/- = 不发附件
NO_ATTACH_MARKS = {'无', '-', '—', '不附', 'none', 'NONE'}
PDF_EXTS = ('.pdf',)

def _find_article_key(headers: list) -> str:
    for k in ARTICLE_ID_KEYS:
        if k in headers:
            return k
    return ''

def _is_no_attach(cell: str) -> bool:
    return (cell or '').strip() in NO_ATTACH_MARKS

def _scan_article_dir(dir_path: str) -> dict:
    # 扫描一个文章文件夹（含子目录），返回 {文件名: 路径, 相对路径: 路径}
    index = {}
    if not dir_path or not os.path.isdir(dir_path):
        return index
    for root, _, files in os.walk(dir_path):
        for f in files:
            if f.startswith('.') or f.startswith('__MACOSX'):
                continue
            p = os.path.join(root, f)
            index.setdefault(f, p)
            rel = os.path.relpath(p, dir_path).replace('\\', '/')
            index.setdefault(rel, p)
    return index

def resolve_attachments(attach_files: dict, article_dirs: dict, article_id: str,
                        attach_cell: str) -> tuple:
    # 附件解析规则（返回 [附件], [缺失/错误], 说明文案）
    #  ① 「附件」列填了具体文件名 → 在文章文件夹里精确找（任意类型），找不到记缺失
    #  ② 「附件」列为空           → 发文章文件夹下全部 PDF；没有 PDF 则记错误
    #  ③ 「附件」列填 无/-       → 不发附件
    #  文章ID列为空且附件列也为空 → 不发附件（纯正文流程）
    note = ''
    if _is_no_attach(attach_cell):
        return [], [], ''
    art_dir = article_dirs.get((article_id or '').strip(), '') if article_id else ''
    names = split_filenames(attach_cell)
    if names:
        idx = _scan_article_dir(art_dir) if art_dir else {}
        found, miss = [], []
        for a in names:
            p = idx.get(a) or attach_files.get(a)
            if p and os.path.exists(p):
                found.append({'name': a, 'path': p, 'size': os.path.getsize(p)})
            else:
                miss.append(a)
        if miss:
            hint = f'（在文件夹 {article_id} 中未找到）' if art_dir else f'（附件文件夹里没有名为 {article_id} 的子文件夹）'
            miss = [f'{m}{hint}' for m in miss]
        return found, miss, ''
    # 附件列为空 → 全部 PDF
    if not art_dir:
        return [], [], ''
    idx = _scan_article_dir(art_dir)
    pdfs = sorted({p for n, p in idx.items() if n.lower().endswith(PDF_EXTS)})
    if not pdfs:
        return [], [f'文件夹 {article_id} 内没有 PDF，且「附件」列为空'], ''
    note = f'自动附带 {len(pdfs)} 个 PDF'
    return [{'name': os.path.basename(p), 'path': p, 'size': os.path.getsize(p)} for p in pdfs], [], note

# ---------------- 4. 模板 ----------------

class TemplateIn(BaseModel):
    subject: str
    body_html: str

@app.get('/api/cells/templates')
def all_templates():
    with db() as conn:
        rows = conn.execute('SELECT meeting_id, stage_id, subject, updated_at FROM templates').fetchall()
        return [dict(r) for r in rows]

@app.get('/api/cells/{meeting_id}/{stage_id}/template')
def template_get(meeting_id: int, stage_id: int):
    with db() as conn:
        r = conn.execute('SELECT * FROM templates WHERE meeting_id=? AND stage_id=?',
                         (meeting_id, stage_id)).fetchone()
        return dict(r) if r else {'subject': '', 'body_html': '', 'placeholders': []}

@app.post('/api/cells/{meeting_id}/{stage_id}/template')
def template_save(meeting_id: int, stage_id: int, item: TemplateIn):
    with db() as conn:
        conn.execute('''INSERT INTO templates(meeting_id,stage_id,subject,body_html,updated_at)
                        VALUES(?,?,?,?,?)
                        ON CONFLICT(meeting_id,stage_id) DO UPDATE SET
                        subject=excluded.subject, body_html=excluded.body_html, updated_at=excluded.updated_at''',
                     (meeting_id, stage_id, item.subject, item.body_html, now_str()))
    return {'ok': True}

@app.get('/api/cells/{meeting_id}/{stage_id}/sample-excel')
def sample_excel(meeting_id: int, stage_id: int):
    """按模板占位符生成示例 Excel：自定义字段 + 收件人(必填) + 附件(内置)
    会议号/会议名称为内置自动填充字段，不出现在 Excel 中"""
    with db() as conn:
        r = conn.execute('SELECT subject,body_html FROM templates WHERE meeting_id=? AND stage_id=?',
                         (meeting_id, stage_id)).fetchone()
        if not r:
            raise HTTPException(400, '请先保存模板，再下载示例Excel')
        ph = extract_placeholders(r['subject']) | extract_placeholders(r['body_html'])
    builtin = {'会议号', '会议名称'}          # 自动取会议配置
    custom = sorted(p for p in ph if p not in builtin and p not in ('收件人邮箱', '收件人') and p not in ARTICLE_ID_KEYS)
    headers = custom + ['文章ID', '收件人邮箱', ATTACH_FIELD]   # 文章ID=附件子文件夹名；收件人邮箱必填；附件可空
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active
    ws.append(headers)
    ws.append([f'{h}示例' for h in custom] + ['P2026001', 'someone@example.com', ''])
    # 列说明写在表头批注里，不污染数据
    from openpyxl.comments import Comment
    ws.cell(row=1, column=headers.index(ATTACH_FIELD) + 1).comment = Comment(
        '留空 = 自动发送「文章ID」同名文件夹内的全部 PDF\n'
        '填文件名(逗号分隔) = 只发指定文件(任意类型)\n'
        '填 无 或 - = 不发附件', '易会邮')
    ws.cell(row=1, column=headers.index('文章ID') + 1).comment = Comment(
        '附件文件夹里以该值命名的子文件夹 = 这一行的附件目录', '易会邮')
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    from urllib.parse import quote
    fname = quote(f'数据模板-{meeting_id}-{stage_id}.xlsx')
    return StreamingResponse(buf, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             headers={'Content-Disposition': f"attachment; filename*=UTF-8''{fname}"})

# ---------------- 5. 发送向导: 校验 + 渲染预览 ----------------

PREVIEWS = {}   # preview_token -> dict
PREVIEW_TTL = 3600 * 6

def _fix_zip_name(info):
    """修复 zip 中文文件名乱码：
    - flag bit11=1 → 本身就是 UTF-8，直接用
    - 否则 zip 规范默认 CP437，但 macOS/Windows 实际存的是 UTF-8/GBK
      先按 UTF-8 解码试试，失败再按 GBK，最后回退原名"""
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        fixed = name.encode('cp437')
    except UnicodeEncodeError:
        return name
    for enc in ('utf-8', 'gbk'):
        try:
            return fixed.decode(enc)
        except UnicodeDecodeError:
            continue
    return name

@app.post('/api/cells/{meeting_id}/{stage_id}/preview')
async def send_preview(meeting_id: int, stage_id: int, excel: UploadFile = File(...),
                       attach_dir: UploadFile = File(None)):
    """上传 excel(+可选zip) → 校验+渲染，返回预览数据与token"""
    content = await excel.read()
    try:
        headers, rows = read_excel_rows(content)
    except Exception as e:
        raise HTTPException(400, f'Excel 解析失败: {e}')
    if not headers or not rows:
        raise HTTPException(400, 'Excel 为空或没有数据行')

    # 收件人邮箱列必须有（兼容旧「收件人」列名）
    if '收件人邮箱' not in headers and '收件人' not in headers:
        raise HTTPException(400, 'Excel 缺少「收件人邮箱」列（该列必须有，作为收件邮箱）')

    with db() as conn:
        tpl = conn.execute('SELECT * FROM templates WHERE meeting_id=? AND stage_id=?',
                           (meeting_id, stage_id)).fetchone()
        if not tpl:
            raise HTTPException(400, '该交叉点还没有配置模板，请先设置模板')
        tpl = dict(tpl)
        meet = conn.execute('SELECT meeting_no,name,smtp_config_id FROM meetings WHERE id=?', (meeting_id,)).fetchone()
        if not meet:
            raise HTTPException(404, '会议不存在')
        meet = dict(meet)
        si = conn.execute('SELECT send_interval, hourly_limit FROM smtp_configs WHERE id=?', (meet['smtp_config_id'],)).fetchone()
        si_interval = (si['send_interval'] if si and si['send_interval'] else None) or int(SEND_INTERVAL_DEFAULT)
        si_hourly = (si['hourly_limit'] if si else 0) or 0
        since = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() - 3600))
        sent_last_hour = conn.execute("SELECT COUNT(*) c FROM send_logs WHERE smtp_config_id=? AND status='success' AND sent_at>=?",
                                      (meet['smtp_config_id'], since)).fetchone()['c']

    # 基础字段：会议号/会议名称 始终可用
    base_fields = {'会议号': meet['meeting_no'], '会议名称': meet['name']}

    # 双保险第一层：模板占位符 vs Excel 列
    ph = extract_placeholders(tpl['subject']) | extract_placeholders(tpl['body_html'])
    missing_cols = [p for p in sorted(ph) if p not in headers and p not in base_fields]
    if missing_cols:
        raise HTTPException(400, f'模板中的占位符 %{missing_cols[0]}% 在 Excel 中没有对应列，'
                                 f'请补列或修改模板（缺少: {"、".join(missing_cols)}）')

    # 附件文件夹
    attach_files = {}
    article_dirs = {}
    article_key = _find_article_key(headers)
    workdir = None
    if attach_dir is not None:
        zip_content = await attach_dir.read()
        if zip_content:
            workdir = os.path.join(UPLOADS_DIR, uuid.uuid4().hex)
            os.makedirs(workdir, exist_ok=True)
            import zipfile
            try:
                with zipfile.ZipFile(io.BytesIO(zip_content)) as zf:
                    for info in zf.infolist():
                        info.filename = _fix_zip_name(info)
                        zf.extract(info, workdir)
            except zipfile.BadZipFile:
                raise HTTPException(400, '附件不是有效的 zip 文件（请上传压缩后的文件夹）')
            # 收集全部文件（含子目录），文件名冲突时以后者覆盖，key=相对路径与纯文件名双索引
            for root, _, files in os.walk(workdir):
                for f in files:
                    p = os.path.join(root, f)
                    attach_files[f] = p                      # 纯文件名索引
                    rel = os.path.relpath(p, workdir)
                    attach_files.setdefault(rel, p)          # 相对路径索引
            # 一级子目录 = 文章ID 文件夹（zip 外层若包了一层同名目录则剥掉）
            entries = os.listdir(workdir)
            top = [d for d in entries if os.path.isdir(os.path.join(workdir, d))]
            base = workdir
            if len(top) == 1 and not any(os.path.isfile(os.path.join(workdir, f)) for f in entries):
                base = os.path.join(workdir, top[0])
            for d in os.listdir(base):
                dp = os.path.join(base, d)
                if os.path.isdir(dp) and not d.startswith('__MACOSX') and not d.startswith('.'):
                    article_dirs[d.strip()] = dp

    errors, previews = [], []
    for idx, row in enumerate(rows, start=2):   # excel 第2行起是数据
        row_err = []
        fields = dict(base_fields)
        fields.update({k: v for k, v in row.items() if k})
        # 第二层：行级校验
        for p in sorted(ph):
            if p not in fields:
                row_err.append(f'缺少字段 %{p}%')
            elif str(fields.get(p, '')).strip() == '':
                row_err.append(f'字段 %{p}% 为空')
        # 收件人格式
        to_raw = fields.get('收件人邮箱', '') or fields.get('收件人', '')
        to_list = [t.strip() for t in re.split(r'[,，;；]', to_raw) if t.strip()]
        if not to_list:
            row_err.append('收件人邮箱为空')
        else:
            for t in to_list:
                if '@' not in t or '.' not in t:
                    row_err.append(f'收件人邮箱格式异常: {t}')
        # 附件匹配（按文章ID文件夹）
        article_id = fields.get(article_key, '') if article_key else ''
        if article_key and not article_id and not _is_no_attach(fields.get(ATTACH_FIELD, '')) and attach_dir is not None:
            row_err.append(f'字段 {article_key} 为空（无法定位附件文件夹）')
        att_paths, att_miss, att_note = resolve_attachments(
            attach_files, article_dirs, article_id, fields.get(ATTACH_FIELD, ''))
        if att_miss:
            row_err.append(f'附件: {"、".join(att_miss)}')
        err = '; '.join(row_err)
        if err:
            errors.append({'row': idx, 'error': err})
        r_subj = render_template(tpl['subject'], fields)
        r_body = render_template(tpl['body_html'], fields)
        previews.append({
            'row': idx, 'to': to_list, 'fields': fields,
            'subject': r_subj, 'body_html': r_body,
            'attachments': att_paths, 'attach_note': att_note, 'error': err,
        })

    token = uuid.uuid4().hex
    PREVIEWS[token] = {'meeting_id': meeting_id, 'stage_id': stage_id,
                       'template_id': tpl['id'],
                       'previews': previews, 'errors': errors,
                       'total': len(rows), 'ts': time.time(),
                       'workdir': workdir or ''}
    return {'token': token, 'total': len(rows), 'errors': errors,
            'error_count': len(errors), 'has_attachments': bool(attach_files),
            'article_dirs': sorted(article_dirs.keys()),
            'send_interval': si_interval, 'hourly_limit': si_hourly, 'sent_last_hour': sent_last_hour,
            'previews': previews}

@app.post('/api/send/{token}')
def send_start(token: str):
    p = PREVIEWS.get(token)
    if not p:
        raise HTTPException(404, '预览已过期，请重新上传')
    if p['errors']:
        raise HTTPException(400, f'还有 {len(p["errors"])} 行错误未解决，不能发送')

    # 已发送过的行跳过（同批次重发保护在 send 引擎内）
    with db() as conn:
        smtp_id = conn.execute('SELECT smtp_config_id FROM meetings WHERE id=?', (p['meeting_id'],)).fetchone()['smtp_config_id']
        cur = conn.execute('''INSERT INTO batches(meeting_id,stage_id,template_id,smtp_config_id,total,workdir)
                              SELECT ?,?,?,m.smtp_config_id,?,? FROM meetings m WHERE m.id=?''',
                           (p['meeting_id'], p['stage_id'], p['template_id'], p['total'],
                            p.get('workdir', ''), p['meeting_id']))
        batch_id = cur.lastrowid
        for i, pv in enumerate(p['previews']):
            conn.execute('''INSERT INTO send_logs(batch_id,meeting_id,stage_id,seq,recipient,subject,
                          rendered_subject,rendered_body,attachments,smtp_config_id,status)
                          VALUES(?,?,?,?,?,?,?,?,?,?,'pending')''',
                         (batch_id, p['meeting_id'], p['stage_id'], i,
                          ','.join(pv['to']), p.get('subject', ''), pv['subject'], pv['body_html'],
                          json.dumps(pv['attachments'], ensure_ascii=False), smtp_id))
    start_sender(batch_id)
    return {'batch_id': batch_id}

def _hourly_release_ts(conn, smtp_id: int, limit: int, now: float) -> float:
    """滚动 60 分钟窗口：返回「可以发下一封」的时间戳；不受限时返回 now。
    窗口内已发 limit 封 → 要等窗口内最早那封满 60 分钟。"""
    if not limit or limit <= 0:
        return now
    since = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now - 3600))
    rows = conn.execute("""SELECT sent_at FROM send_logs
                           WHERE smtp_config_id=? AND status='success' AND sent_at>=?
                           ORDER BY sent_at ASC LIMIT ?""", (smtp_id, since, limit)).fetchall()
    if len(rows) < limit:
        return now
    # rows[0] 是窗口内最早的一封；它满 60 分钟后窗口腾出 1 个名额
    earliest = time.mktime(time.strptime(rows[0]['sent_at'][:19], '%Y-%m-%d %H:%M:%S'))
    return max(now, earliest + 3600)

def start_sender(batch_id: int):
    t = threading.Thread(target=_sender_worker, args=(batch_id,), daemon=True)
    t.start()

SEND_INTERVAL_DEFAULT = 20.0   # 兜底间隔（SMTP 配置未设时）

def _sender_worker(batch_id: int):
    with db() as conn:
        b = conn.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
        if not b:
            return
        b = dict(b)
    cfg = None
    with db() as conn:
        r = conn.execute('SELECT * FROM smtp_configs WHERE id=?', (b['smtp_config_id'],)).fetchone()
        if r:
            cfg = dict(r)
    if not cfg:
        with db() as conn:
            conn.execute("UPDATE batches SET status='finished', finished_at=? WHERE id=?", (now_str(), batch_id))
            conn.execute("UPDATE send_logs SET status='fail', error='SMTP配置不存在' WHERE batch_id=? AND status='pending'", (batch_id,))
        return
    try:
        send_interval = float(cfg.get('send_interval') or SEND_INTERVAL_DEFAULT)
    except (TypeError, ValueError):
        send_interval = SEND_INTERVAL_DEFAULT
    send_interval = max(1.0, min(3600.0, send_interval))
    hourly_limit = int(cfg.get('hourly_limit') or 0)
    next_send_at = 0.0   # 首封立即；之后按间隔 / 滚动窗口
    server = None
    try:
        server = _smtp_connect_imported(cfg)
    except Exception as e:
        # 初连失败不整批复死：逐封独立尝试（每封重连），失败原因记录在行上
        pass
    try:
        with db() as conn:
            logs = conn.execute("SELECT * FROM send_logs WHERE batch_id=? AND status='pending' ORDER BY seq",
                                (batch_id,)).fetchall()
        for log in logs:
            log = dict(log)
            # 重新检查是否被取消
            with db() as conn:
                st = conn.execute('SELECT status FROM batches WHERE id=?', (batch_id,)).fetchone()
                if not st or st['status'] == 'cancelled':
                    return
            # 滚动 60 分钟窗口：名额满了要等最早那封满 60 分钟（跨批次累计，按邮箱算）
            if hourly_limit > 0:
                with db() as conn:
                    release = _hourly_release_ts(conn, b['smtp_config_id'], hourly_limit, time.time())
                if release > time.time():
                    note = f'每小时限 {hourly_limit} 封，下一封 {time.strftime("%H:%M:%S", time.localtime(release))}'
                    with db() as conn:
                        conn.execute("UPDATE batches SET throttle_note=? WHERE id=?", (note, batch_id))
                    if not _wait_until(release, batch_id):
                        return
                    with db() as conn:
                        conn.execute("UPDATE batches SET throttle_note='' WHERE id=?", (batch_id,))
            atts = json.loads(log['attachments'] or '[]')
            # 复用连接；连接断开则重连一次
            if server is not None:
                try:
                    server.noop()
                except Exception:
                    try: server.quit()
                    except Exception: pass
                    server = None
            if server is None:
                try:
                    server = _smtp_connect_imported(cfg)
                except Exception as e:
                    server = None
                    with db() as conn:
                        conn.execute("UPDATE send_logs SET status='fail', error=?, sent_at=? WHERE id=?",
                                     (f'SMTP连接失败: {e}', now_str(), log['id']))
                        conn.execute("UPDATE batches SET sent_fail=sent_fail+1 WHERE id=?", (batch_id,))
                    next_send_at = time.time() + send_interval
                    if not _wait_until(next_send_at, batch_id):
                        return
                    continue
            ok, err = _send_one(cfg, server, log['recipient'], log['rendered_subject'],
                                log['rendered_body'], atts)
            with db() as conn:
                conn.execute("UPDATE send_logs SET status=?, error=?, sent_at=? WHERE id=?",
                             ('success' if ok else 'fail', err, now_str(), log['id']))
                if ok:
                    conn.execute("UPDATE batches SET sent_ok=sent_ok+1 WHERE id=?", (batch_id,))
                else:
                    conn.execute("UPDATE batches SET sent_fail=sent_fail+1 WHERE id=?", (batch_id,))
            next_send_at = time.time() + send_interval
            if not _wait_until(next_send_at, batch_id):
                return
    finally:
        try:
            if server:
                server.quit()
        except Exception:
            pass
        with db() as conn:
            conn.execute("UPDATE batches SET status='finished', finished_at=? WHERE id=?", (now_str(), batch_id))

def _wait_until(next_ts: float, batch_id: int) -> bool:
    # 等到 next_ts 再发下一封；每秒醒一次查批次是否被取消（取消立即返回 False）
    while True:
        with db() as conn:
            st = conn.execute('SELECT status FROM batches WHERE id=?', (batch_id,)).fetchone()
        if not st or st['status'] == 'cancelled':
            return False
        remain = next_ts - time.time()
        if remain <= 0:
            return True
        time.sleep(min(1.0, remain))

def _smtp_connect_imported(cfg):
    from .main import _smtp_connect
    return _smtp_connect(cfg)

def _fail_all(batch_id: int, err: str):
    with db() as conn:
        conn.execute("UPDATE send_logs SET status='fail', error=?, sent_at=? WHERE batch_id=? AND status='pending'",
                     (err, now_str(), batch_id))
        conn.execute("UPDATE batches SET status='finished', finished_at=? WHERE id=?", (now_str(), batch_id))

def _send_one(cfg, server, recipient: str, subject: str, body_html: str, atts: list):
    try:
        to_list = [t.strip() for t in re.split(r'[,，;；]', recipient) if t.strip()]
        msg = MIMEMultipart()
        msg['Subject'] = Header(subject, 'utf-8')
        msg['From'] = _from_header(cfg)
        msg['To'] = ', '.join(to_list)
        msg.attach(MIMEText(body_html, 'html', 'utf-8'))
        att_miss = []
        for a in atts:
            if not os.path.exists(a['path']):          # 附件目录已被定期清理
                att_miss.append(a['name'])
                continue
            with open(a['path'], 'rb') as f:
                part = MIMEApplication(f.read())
            part.add_header('Content-Disposition', 'attachment',
                            filename=Header(a['name'], 'utf-8').encode())
            msg.attach(part)
        server.sendmail(cfg['username'], to_list, msg.as_string())
        if att_miss:
            return True, f'已发出，但附件已过期未附上: {"、".join(att_miss)}（附件仅保留7天）'
        return True, ''
    except Exception as e:
        return False, f'{type(e).__name__}: {e}'

# ---------------- 6. 发送进度/记录 ----------------

@app.get('/api/batches/{batch_id}')
def batch_progress(batch_id: int):
    with db() as conn:
        b = conn.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
        if not b:
            raise HTTPException(404, '批次不存在')
        b = dict(b)
        b['latest_error'] = ''
        r = conn.execute("SELECT error FROM send_logs WHERE batch_id=? AND status='fail' ORDER BY id DESC LIMIT 1",
                         (batch_id,)).fetchone()
        if r and r['error']:
            b['latest_error'] = r['error']
        # 前端据此估算剩余时长（每封间隔 × 剩余封数）
        si = conn.execute('SELECT send_interval, hourly_limit FROM smtp_configs WHERE id=?', (b.get('smtp_config_id'),)).fetchone()
        b['send_interval'] = (si['send_interval'] if si and si['send_interval'] else None) or int(SEND_INTERVAL_DEFAULT)
        b['hourly_limit'] = (si['hourly_limit'] if si else 0) or 0
        since = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() - 3600))
        b['sent_last_hour'] = conn.execute("SELECT COUNT(*) c FROM send_logs WHERE smtp_config_id=? AND status='success' AND sent_at>=?",
                                           (b.get('smtp_config_id'), since)).fetchone()['c']
        b['remaining'] = max(0, (b.get('total') or 0) - (b.get('sent_ok') or 0) - (b.get('sent_fail') or 0))
        return b

@app.get('/api/cells/{meeting_id}/{stage_id}/logs')
def cell_logs(meeting_id: int, stage_id: int):
    with db() as dialog_conn:
        rows = dialog_conn.execute('''SELECT b.id AS id, b.created_at, b.status, b.total,
                                      b.sent_ok, b.sent_fail
                                      FROM batches b WHERE b.meeting_id=? AND b.stage_id=?
                                      ORDER BY b.id DESC LIMIT 50''',
                                   (meeting_id, stage_id)).fetchall()
        result = [dict(r) for r in rows]
    return result

@app.get('/api/batches/{batch_id}/detail')
def batch_detail(batch_id: int):
    with db() as conn:
        logs = conn.execute('''SELECT id,seq,recipient,rendered_subject,status,error,sent_at,attachments
                               FROM send_logs WHERE batch_id=? ORDER BY seq''',
                            (batch_id,)).fetchall()
        return [dict(r) for r in logs]

@app.post('/api/batches/{batch_id}/cancel')
def batch_cancel(batch_id: int):
    with db() as conn:
        conn.execute("UPDATE batches SET status='cancelled', finished_at=? WHERE id=? AND status='running'",
                     (now_str(), batch_id))
    return {'ok': True}

@app.post('/api/batches/{batch_id}/retry')
def batch_retry(batch_id: int):
    """失败重发：仅失败行重置 pending 并重启发送"""
    with db() as conn:
        conn.execute("UPDATE send_logs SET status='pending', error='' WHERE batch_id=? AND status='fail'",
                     (batch_id,))
        b = conn.execute('SELECT meeting_id FROM batches WHERE id=?', (batch_id,)).fetchone()
        if not b:
            raise HTTPException(404, '批次不存在')
        conn.execute("UPDATE batches SET status='running', sent_fail=0 WHERE id=?", (batch_id,))
    start_sender(batch_id)
    return {'ok': True}

@app.post('/api/batches/{batch_id}/resend')
def batch_resend(batch_id: int):
    """整批重发（全部行重置 pending）"""
    with db() as conn:
        conn.execute("UPDATE send_logs SET status='pending', error='' WHERE batch_id=?", (batch_id,))
        b = conn.execute('SELECT meeting_id FROM batches WHERE id=?', (batch_id,)).fetchone()
        if not b:
            raise HTTPException(404, '批次不存在')
        conn.execute("UPDATE batches SET status='running', sent_ok=0, sent_fail=0 WHERE id=?", (batch_id,))
    start_sender(batch_id)
    return {'ok': True}

# ---------------- 6. 定期清理 ----------------
# 策略：
#   ① 已结束批次超过 KEEP_FINISHED_DAYS 天 → 删其附件目录（此后重发只重发无附件邮件）
#   ② 孤儿目录（预览上传了附件但从未点发送）超过 ORPHAN_HOURS 小时 → 删
#   ③ 预览 token 超过 PREVIEW_TTL_HOURS 小时 → 从内存清除
#   ④ 后端重启导致线程丢失的 running 批次（finished_at 为空且创建超 1 天）→ 标记 finished，纳入清理
#   ⑤ 顺带清理 send_logs 中指向已删附件的悬空路径（防止重发报文件不存在）

KEEP_FINISHED_DAYS = 7      # 完成批次附件保留天数（期间可失败重发/整批重发）
ORPHAN_HOURS = 24           # 未发送的预览附件保留小时数
PREVIEW_TTL_HOURS = 2       # 预览 token 有效期（内存）
CLEANUP_INTERVAL = 3600     # 清理线程扫描周期（秒）

def _parse_ts(s):
    """SQLite datetime('now','localtime') 格式 → epoch，失败返回 None"""
    if not s:
        return None
    try:
        return datetime.strptime(s[:19], '%Y-%m-%d %H:%M:%S').timestamp()
    except Exception:
        return None

def cleanup_once():
    """单次清理，返回统计 dict（供测试与日志）"""
    stat = {'batch_dirs': 0, 'orphan_dirs': 0, 'tokens': 0, 'zombie_batches': 0, 'bytes': 0}
    now = time.time()

    # ④ 僵尸批次：running 且无 finished_at、创建超 1 天（后端重启线程丢失）
    with db() as conn:
        zombies = conn.execute(
            "SELECT id, created_at FROM batches WHERE status='running' AND (finished_at IS NULL OR finished_at='')"
        ).fetchall()
    for z in zombies:
        ts = _parse_ts(z['created_at'])
        if ts and now - ts > 86400:
            with db() as conn:
                conn.execute("UPDATE batches SET status='finished', finished_at=? WHERE id=?",
                             (now_str(), z['id']))
            stat['zombie_batches'] += 1

    # ① 已结束批次超期 → 删附件目录
    with db() as conn:
        finished = conn.execute(
            "SELECT id, workdir, finished_at, created_at FROM batches WHERE workdir != '' AND status != 'running'"
        ).fetchall()
    keep = {p.get('workdir') for p in PREVIEWS.values() if p.get('workdir')}
    for b in finished:
        ts = _parse_ts(b['finished_at']) or _parse_ts(b['created_at'])
        if not ts or now - ts <= KEEP_FINISHED_DAYS * 86400:
            continue
        wd = b['workdir']
        if wd in keep:
            continue
        if os.path.isdir(wd):
            try:
                stat['bytes'] += _dir_size(wd)
                shutil.rmtree(wd, ignore_errors=True)
                stat['batch_dirs'] += 1
            except Exception:
                pass
        with db() as conn:
            conn.execute("UPDATE batches SET workdir='' WHERE id=?", (b['id'],))

    # ② 孤儿目录：uploads 下不被任何批次/PREVIEWS 引用的目录，mtime 超 ORPHAN_HOURS
    referenced = {b['workdir'] for b in finished} | keep
    if os.path.isdir(UPLOADS_DIR):
        for name in os.listdir(UPLOADS_DIR):
            p = os.path.join(UPLOADS_DIR, name)
            if not os.path.isdir(p) or p in referenced:
                continue
            try:
                mtime = os.path.getmtime(p)
            except OSError:
                continue
            if now - mtime > ORPHAN_HOURS * 3600 and not _dir_recently_used(p, hours=ORPHAN_HOURS):
                stat['bytes'] += _dir_size(p)
                shutil.rmtree(p, ignore_errors=True)
                stat['orphan_dirs'] += 1

    # ③ 过期预览 token
    for tk in [k for k, v in PREVIEWS.items() if now - v.get('ts', 0) > PREVIEW_TTL_HOURS * 3600]:
        PREVIEWS.pop(tk, None)
        stat['tokens'] += 1

    return stat

def _dir_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total

def _dir_recently_used(path, hours):
    """目录内任一文件在 hours 小时内被访问/修改过则视为仍在用"""
    cutoff = time.time() - hours * 3600
    for root, _, files in os.walk(path):
        for f in files:
            try:
                p = os.path.join(root, f)
                if max(os.path.getatime(p), os.path.getmtime(p)) > cutoff:
                    return True
            except OSError:
                continue
    return False

def _cleanup_worker():
    while True:
        time.sleep(CLEANUP_INTERVAL)
        try:
            stat = cleanup_once()
            if any(stat.values()):
                print(f'[cleanup] {stat}', flush=True)
        except Exception:
            traceback.print_exc()

def start_cleanup_thread():
    # 启动即扫一轮（处理上次运行遗留），之后每小时一轮
    t = threading.Thread(target=_cleanup_worker, daemon=True)
    t.start()
    return t

# 模块加载完成即启动清理线程（放文件末尾，避免循环导入问题）
start_cleanup_thread()
