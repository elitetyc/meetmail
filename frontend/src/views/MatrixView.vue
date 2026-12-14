<template>
  <div>
    <h2 class="page-title">会议操作（会议 × 流程 矩阵）</h2>

    <div v-if="!meetings.length || !stages.length" class="empty-block">
      <el-empty :description="!meetings.length ? '还没有会议，请先到「会议配置」新增' : '还没有流程，请先到「流程配置」新增'" />
    </div>

    <div v-else class="matrix-wrap">
      <table class="matrix">
        <thead>
          <tr>
            <th class="corner">会议 ＼ 流程</th>
            <th v-for="st in stages" :key="st.id">{{ st.name }}</th>
          </tr>
        </thead>
        <draggable v-model="meetings" item-key="id" tag="tbody" animation="200" handle=".drag-handle" @end="saveRowOrder">
          <template #item="{ element: meet }">
            <tr>
              <td class="rowhead">
                <span class="drag-handle" title="上下拖动排序">⋮⋮</span>
                <div>
                  <div class="m-no">{{ meet.meeting_no }}</div>
                  <div class="m-name">{{ meet.name }}</div>
                </div>
              </td>
              <td v-for="st in stages" :key="st.id" class="cell">
                <el-tooltip content="模板设置" placement="top">
                  <el-button size="small" :type="tplMap[`${meet.id}-${st.id}`] ? 'primary' : 'default'" @click="openTpl(meet, st)">
                    <el-icon><Document /></el-icon>模板
                  </el-button>
                </el-tooltip>
                <el-tooltip content="批量发送邮件" placement="top">
                  <el-button size="small" type="success" @click="openSend(meet, st)">
                    <el-icon><Promotion /></el-icon>发送
                  </el-button>
                </el-tooltip>
                <el-tooltip content="发送记录" placement="top">
                  <el-button size="small" @click="openLogs(meet, st)">
                    <el-icon><List /></el-icon>记录
                  </el-button>
                </el-tooltip>
              </td>
            </tr>
          </template>
        </draggable>
      </table>
    </div>

    <!-- 模板弹窗 -->
    <el-dialog v-model="tplDlg" :title="`模板设置 — ${cur?.name} / ${curStage?.name}`" width="860" top="4vh" @opened="initEditor">
      <el-form label-width="70px">
        <el-form-item label="收件人">
          <div class="to-line">
            <span class="to-tag">%收件人邮箱%</span>
            <span class="tip">发送时自动取 Excel「收件人邮箱」列，每行填邮箱（多人用逗号分隔），无需写进正文</span>
          </div>
        </el-form-item>
        <el-form-item label="标题">
          <el-input v-model="tpl.subject" placeholder="邮件标题，占位符如：欢迎参加%会议号%" />
        </el-form-item>
        <el-form-item label="正文">
          <div class="ph-toolbar">
            <span class="ph-label">固定：</span>
            <el-tag v-for="p in fixedPlaceholders" :key="'f'+p" size="small" style="cursor:pointer;margin-right:6px" @click="insertPh(`%${p}%`)">%{{ p }}%</el-tag>
            <template v-if="placeholders.length">
              <span class="ph-label">模板中：</span>
              <el-tag v-for="p in placeholders" :key="p" size="small" type="info" effect="plain"
                      style="cursor:pointer;margin-right:6px" @click="insertPh(`%${p}%`)">%{{ p }}%</el-tag>
            </template>
          </div>
          <div class="editor-box">
            <Toolbar class="toolbar" :editor="editorRef" :defaultConfig="toolbarConfig" mode="simple" />
            <Editor class="editor" v-model="tpl.body_html" :defaultConfig="editorConfig" mode="simple"
                    @onCreated="onEditorCreated" />
          </div>
        </el-form-item>
        <el-form-item label=" ">
          <div class="ph-tip">内置字段（自动填充，无需写进Excel）：会议号、会议名称。Excel 必须有「收件人邮箱」列；有「文章ID」列时可自动按文件夹挂 PDF 附件（「附件」列可留空）</div>
        </el-form-item>
        <el-form-item label="预览">
          <div class="mail-preview">
            <div class="mail-head">
              <div class="mail-row"><span class="mail-k">收件人：</span><span>someone@example.com（Excel 每行的收件人邮箱）</span></div>
              <div class="mail-row"><span class="mail-k">标　题：</span><span>{{ previewSubject }}</span></div>
            </div>
            <div class="mail-body" v-html="previewHtml"></div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="downloadSample"><el-icon><Download /></el-icon>下载示例Excel</el-button>
        <el-button @click="tplDlg = false">取消</el-button>
        <el-button type="primary" @click="saveTpl">保存模板</el-button>
      </template>
    </el-dialog>

    <!-- 发送向导 -->
    <el-dialog v-model="sendDlg" :title="`批量发送 — ${cur?.name} / ${curStage?.name}`" width="860" top="4vh" :close-on-click-modal="false">
      <el-steps :active="step" finish-status="success" simple style="margin-bottom:16px">
        <el-step title="上传数据" />
        <el-step title="预览确认" />
        <el-step title="发送" />
      </el-steps>

      <!-- step1 上传 -->
      <div v-if="step === 0">
        <el-form label-width="110px">
          <el-form-item label="数据Excel" required>
            <input ref="excelInput" type="file" accept=".xlsx,.xls" @change="e => excelFile = e.target.files[0]" />
            <div class="tip">一行=一封邮件；一列=一个字段。必须有「收件人邮箱」列</div>
          </el-form-item>
          <el-form-item label="附件文件夹">
            <input ref="dirInput" type="file" webkitdirectory @change="onDirPick" />
            <div v-if="dirCount !== null" class="tip ok">已选文件夹：{{ dirName }}（{{ dirCount }} 个文件，将打包上传）</div>
            <div class="tip">
              <b>文件夹结构：</b>选中的文件夹里，每个子文件夹以 Excel 的「文章ID」列值命名（如 P2026001/、P2026002/），里面放该文章的文件。
              <div class="tip-sub">
                「附件」列<b>留空</b> → 自动发送该文章文件夹内的全部 PDF（没有则不带附件）<br>
                「附件」列<b>填文件名</b>（逗号分隔，任意类型）→ 文件夹内全部 PDF <b>再加</b>指定文件；指定文件先在文章文件夹里找，找不到再到附件根目录找<br>
                附件根目录下可直接放散文件（如 附件1.pdf），供「附件」列按文件名引用<br>
                「附件」列填 <b>无</b> 或 <b>-</b> → 这一封不带附件
              </div>
              「文章ID」列可留空（该行只按「附件」列到附件根目录找文件，找不到就不带附件）
            </div>
          </el-form-item>
        </el-form>
        <el-alert type="info" :closable="false"
          title="点击「校验并预览」后：系统会校验占位符字段、收件人、附件文件是否存在，出错行会列出，全部通过才能发送。" />
      </div>

      <!-- step2 预览 -->
      <div v-if="step === 1">
        <el-alert v-if="previewData.error_count" type="error" :closable="false"
          :title="`发现 ${previewData.error_count} 行错误，需修正 Excel/附件后重新上传`" style="margin-bottom:10px" />
        <el-table :data="previewData.errors" border size="small" v-if="previewData.error_count" style="margin-bottom:12px">
          <el-table-column prop="row" label="Excel行号" width="90" />
          <el-table-column prop="error" label="错误" />
        </el-table>
        <div class="pv-nav">
          <el-button size="small" :disabled="pvIdx <= 0" @click="pvIdx--">← 上一封</el-button>
          <span>第 {{ pvIdx + 1 }} / {{ previewData.previews?.length || 0 }} 封</span>
          <el-button size="small" :disabled="pvIdx >= (previewData.previews?.length || 0) - 1" @click="pvIdx++">下一封 →</el-button>
          <span class="ok" v-if="!previewData.error_count">✓ 全部校验通过</span>
          <span class="eta" v-if="!previewData.error_count && curInterval !== null && (previewData.previews?.length || 0) > 1">
            预计用时约 {{ fmtEta(estimateEta()) }}<template v-if="previewData.hourly_limit">
（每封间隔 {{ curInterval }} 秒，每小时最多 {{ previewData.hourly_limit }} 封，过去 1 小时已发 {{ previewData.sent_last_hour }} 封）</template><template v-else>（每封间隔 {{ curInterval }} 秒）</template>
          </span>
        </div>
        <div v-if="curPreview" class="pv-card">
          <div class="pv-line"><b>收件人：</b>{{ curPreview.to.join(', ') }}</div>
          <div class="pv-line"><b>标题：</b>{{ curPreview.subject }}</div>
          <div class="pv-line"><b>附件：</b>{{ curPreview.attachments.map(a => a.name).join('、') || '（无）' }}<span v-if="curPreview.attach_note" class="attach-note">（{{ curPreview.attach_note }}）</span></div>
          <div class="pv-line" v-if="curPreview.error"><b class="err">错误：</b><span class="err">{{ curPreview.error }}</span></div>
          <div class="pv-body" v-html="curPreview.body_html"></div>
        </div>
      </div>

      <!-- step3 发送进度 -->
      <div v-if="step === 2">
        <div class="send-summary">
          <span>总数 {{ batch.total }}</span>
          <span class="ok">成功 {{ batch.sent_ok }}</span>
          <span class="err">失败 {{ batch.sent_fail }}</span>
          <el-tag v-if="batch.status === 'running'" type="warning">
            <template v-if="batch.throttle_note">{{ batch.throttle_note }}</template>
            <template v-else>发送中…<template v-if="batch.remaining > 0 && batch.send_interval">，约剩 {{ fmtEta(batch.remaining * batch.send_interval) }}</template></template>
            <template v-if="batch.hourly_limit">（{{ batch.sent_last_hour }}/{{ batch.hourly_limit }} 封·本小时）</template>
          </el-tag>
          <el-tag v-else-if="batch.status === 'finished'" type="success">已完成</el-tag>
          <el-tag v-else-if="batch.status === 'cancelled'" type="info">已取消</el-tag>
        </div>
        <el-progress :percentage="Math.round(((batch.sent_ok + batch.sent_fail) / Math.max(batch.total, 1)) * 100)" style="margin:10px 0" />
        <div v-if="batch.latest_error" class="err tip">最近错误：{{ batch.latest_error }}</div>
        <div style="margin-top:8px">
          <el-button v-if="batch.status === 'running'" size="small" type="warning" @click="cancelBatch">取消发送</el-button>
          <el-button v-if="batch.status === 'finished' && batch.sent_fail > 0" size="small" type="danger" @click="retryFail">重发失败行</el-button>
        </div>
      </div>

      <template #footer>
        <template v-if="step === 0">
          <el-button @click="sendDlg = false">取消</el-button>
          <el-button type="primary" :loading="uploading" @click="doPreview">校验并预览</el-button>
        </template>
        <template v-else-if="step === 1">
          <el-button @click="step = 0">返回重传</el-button>
          <el-button type="success" :disabled="!!previewData.error_count" @click="doSend">确认发送</el-button>
        </template>
        <template v-else>
          <el-button type="primary" @click="sendDlg = false">关闭</el-button>
        </template>
      </template>
    </el-dialog>

    <!-- 发送记录 -->
    <el-dialog v-model="logsDlg" :title="`发送记录 — ${cur?.name} / ${curStage?.name}`" width="860" top="5vh">
      <el-table :data="batches" border size="small" @row-click="openBatchDetail" style="cursor:pointer">
        <el-table-column prop="id" label="批次" width="70" />
        <el-table-column prop="created_at" label="时间" width="170" />
        <el-table-column label="总数" width="70"><template #default="{row}">{{ row.total }}</template></el-table-column>
        <el-table-column label="成功" width="70"><template #default="{row}"><span class="ok">{{ row.sent_ok }}</span></template></el-table-column>
        <el-table-column label="失败" width="70"><template #default="{row}"><span :class="row.sent_fail ? 'err' : ''">{{ row.sent_fail }}</span></template></el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{row}">
            <el-tag size="small" :type="row.status === 'finished' ? 'success' : row.status === 'running' ? 'warning' : 'info'">
              {{ { finished: '完成', running: '进行中', cancelled: '已取消' }[row.status] || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180">
          <template #default="{row}">
            <el-button size="small" link type="primary" @click.stop="openBatchDetail(row)">明细</el-button>
            <el-button v-if="row.sent_fail" size="small" link type="danger" @click.stop="retry(row)">重发失败</el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-drawer v-model="detailDlg" :title="`批次 #${curBatchId} 明细`" size="60%">
        <el-table :data="detail" border size="small">
          <el-table-column prop="seq" label="#" width="50" />
          <el-table-column prop="recipient" label="收件人" min-width="160" />
          <el-table-column prop="rendered_subject" label="标题" min-width="180" show-overflow-tooltip />
          <el-table-column label="状态" width="80">
            <template #default="{row}">
              <el-tag size="small" :type="row.status === 'success' ? 'success' : 'danger'">{{ row.status === 'success' ? '成功' : '失败' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="error" label="错误" min-width="140" show-overflow-tooltip />
          <el-table-column prop="sent_at" label="时间" width="160" />
        </el-table>
      </el-drawer>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, shallowRef } from 'vue'
import draggable from 'vuedraggable'
import { ElMessage } from 'element-plus'
import http from '../api/http'
import '@wangeditor/editor/dist/css/style.css'
import { Editor, Toolbar } from '@wangeditor/editor-for-vue'

const meetings = ref([])
const stages = ref([])
const smtps = ref([])
const tplMap = ref({})

const cur = ref(null)
const curStage = ref(null)

// 模板
const tplDlg = ref(false)
const tpl = ref({ subject: '', body_html: '' })
const bodyRef = ref(null)

// wangEditor 富文本
const editorRef = shallowRef(null)
const toolbarConfig = { excludeKeys: ['group-video', 'insertImage', 'uploadImage', 'insertLink', 'insertTable', 'codeBlock', 'todo'] }
const editorConfig = { placeholder: '输入正文… 可选中文字后用工具栏加粗/颜色/字号；点上方占位符标签插入 %字段%' }

function initEditor() { /* el-dialog opened 后编辑器已由 v-model 绑定，无需额外处理 */ }
function onEditorCreated(editor) { editorRef.value = editor }
function insertPh(text) {
  const ed = editorRef.value
  if (!ed) return
  ed.focus()
  const sel = window.getSelection()
  // wangEditor 光标恢复后插入
  ed.insertText(text)
}
onBeforeUnmount(() => {
  const ed = editorRef.value
  if (ed) ed.destroy()
  stopPoll()
})

// 发送向导
const sendDlg = ref(false)
const step = ref(0)
const excelFile = ref(null)
const dirFiles = ref([])
const dirName = ref('')
const dirCount = ref(null)
const uploading = ref(false)
const previewData = ref({})
const pvIdx = ref(0)
const token = ref('')
const batch = ref({ total: 0, sent_ok: 0, sent_fail: 0, status: 'running', latest_error: '', send_interval: null, remaining: 0,
                      hourly_limit: 0, sent_last_hour: 0, throttle_note: '' })
const curInterval = ref(null)
let pollTimer = null

// 预估总用时：逐封模拟（间隔 + 滚动窗口）
function estimateEta() {
  const n = previewData.value.previews?.length || 0
  const iv = curInterval.value || 20
  const limit = previewData.value.hourly_limit || 0
  const used = previewData.value.sent_last_hour || 0
  if (n <= 1) return 0
  let t = 0; const sentAt = []           // 本批每封的相对发出时刻
  const hist = used ? Array.from({ length: used }, (_, i) => -(3600 - (used - i) * iv)) : []   // 过去 1 小时已发：粗略按间隔均匀回推
  const window = [...hist]
  for (let k = 0; k < n; k++) {
    if (k > 0) t += iv
    if (limit > 0) {
      // 滚动窗口：剔除已滑出 60 分钟的，再看名额
      while (window.length && window[0] <= t - 3600) window.shift()
      if (window.length >= limit) { t = window[0] + 3600; while (window.length && window[0] <= t - 3600) window.shift() }
      window.push(t)
    }
    sentAt.push(t)
  }
  return sentAt[n - 1] - sentAt[0]
}

// 秒数 → 「X 小时 Y 分钟」/「Y 分钟」/「Y 秒」
function fmtEta(sec) {
  sec = Math.max(0, Math.round(sec || 0))
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60
  if (h) return `${h} 小时 ${m} 分钟`
  if (m) return s ? `${m} 分 ${s} 秒` : `${m} 分钟`
  return `${s} 秒`
}

// 记录
const logsDlg = ref(false)
const batches = ref([])
const detailDlg = ref(false)
const detail = ref([])
const curBatchId = ref(null)

const curPreview = computed(() => previewData.value.previews?.[pvIdx.value] || null)
// 固定占位符：始终显示，点击插入
const fixedPlaceholders = ['收件人邮箱', '会议号', '会议名称']
const placeholders = computed(() => {
  const s = new Set()
  for (const m of (tpl.value.subject || '').matchAll(/%([^%\s]{1,50})%/g)) s.add(m[1])
  for (const m of (tpl.value.body_html || '').matchAll(/%([^%\s]{1,50})%/g)) s.add(m[1])
  // 固定占位符已在前面单独显示，这里排除
  return [...s].filter(p => !fixedPlaceholders.includes(p) && p !== '收件人')
})
const previewSubject = computed(() => {
  const sample = { 会议号: cur.value?.meeting_no || 'M2026', 会议名称: cur.value?.name || '示例会议' }
  return (tpl.value.subject || '')
    .replace(/%([^%\s]{1,50})%/g, (_, k) => sample[k] !== undefined ? sample[k] : `〔${k}〕`) || '（未填写标题）'
})
const previewHtml = computed(() => {
  const sample = { 收件人邮箱: 'someone@example.com', 收件人: 'someone@example.com', 会议号: cur.value?.meeting_no || 'M2026', 会议名称: cur.value?.name || '示例会议' }
  const sub = (tpl.value.body_html || '')
    .replace(/%([^%\s]{1,50})%/g, (_, k) => sample[k] !== undefined ? sample[k] : `〔${k}〕`)
  return sub || '<span style="color:#bbb">（正文预览，未填字段显示为 〔字段名〕）</span>'
})

async function load() {
  const [m, s, t] = await Promise.all([
    http.get('/meetings'), http.get('/stages'),
    http.get('/cells/templates').catch(() => null)
  ])
  meetings.value = m; stages.value = s
  if (t) tplMap.value = Object.fromEntries(t.map(x => [`${x.meeting_id}-${x.stage_id}`, x]))
}

async function saveRowOrder() {
  await http.post('/meetings/sort', { ids: meetings.value.map(x => x.id) })
  ElMessage.success('行顺序已保存')
}

// ---------- 模板 ----------
async function openTpl(meet, st) {
  cur.value = meet; curStage.value = st
  const r = await http.get(`/cells/${meet.id}/${st.id}/template`)
  tpl.value = { subject: r.subject || '', body_html: r.body_html || '' }
  tplDlg.value = true
}
async function saveTpl() {
  await http.post(`/cells/${cur.value.id}/${curStage.value.id}/template`, tpl.value)
  ElMessage.success('模板已保存')
  tplDlg.value = false
  load()
}
function downloadSample() {
  window.open(`/api/cells/${cur.value.id}/${curStage.value.id}/sample-excel`, '_blank')
}

// ---------- 发送向导 ----------
function openSend(meet, st) {
  cur.value = meet; curStage.value = st
  step.value = 0
  excelFile.value = null; dirFiles.value = []; dirCount.value = null; previewData.value = {}; pvIdx.value = 0
  if (excelInput.value) excelInput.value.value = ''
  if (dirInput.value) dirInput.value.value = ''
  sendDlg.value = true
}
const excelInput = ref(null)
const dirInput = ref(null)

function onDirPick(e) {
  const files = [...e.target.files].filter(f => !f.name.startsWith('.'))
  dirFiles.value = files
  dirCount.value = files.length
  dirName.value = files[0]?.webkitRelativePath?.split('/')[0] || '所选文件夹'
}

async function doPreview() {
  if (!excelFile.value) return ElMessage.warning('请先选择数据Excel')
  uploading.value = true
  try {
    const fd = new FormData()
    fd.append('excel', excelFile.value)
    if (dirFiles.value.length) {
      const zip = await makeZip(dirFiles.value)
      fd.append('attach_dir', zip, 'attachments.zip')
    }
    const r = await http.post(`/cells/${cur.value.id}/${curStage.value.id}/preview`, fd)
    previewData.value = r
    curInterval.value = r.send_interval ?? null
    token.value = r.token
    pvIdx.value = 0
    step.value = 1
  } finally { uploading.value = false }
}

async function makeZip(files) {
  const JSZip = (await import('jszip')).default
  const zip = new JSZip()
  for (const f of files) {
    const rel = (f.webkitRelativePath || f.name).split('/').slice(1).join('/')
    zip.file(rel || f.name, f)
  }
  const blob = await zip.generateAsync({ type: 'blob' })
  return new File([blob], 'attachments.zip', { type: 'application/zip' })
}

async function doSend() {
  const r = await http.post(`/send/${token.value}`)
  batch.value = { total: 0, sent_ok: 0, sent_fail: 0, status: 'running', latest_error: '', send_interval: curInterval.value, remaining: 0,
                  hourly_limit: previewData.value.hourly_limit || 0, sent_last_hour: previewData.value.sent_last_hour || 0, throttle_note: '' }
  step.value = 2
  pollBatch(r.batch_id)
}
function pollBatch(id) {
  stopPoll()
  pollTimer = setInterval(async () => {
    batch.value = await http.get(`/batches/${id}`)
    if (batch.value.status !== 'running') stopPoll()
  }, 1500)
}
function stopPoll() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null } }
async function cancelBatch() {
  await http.post(`/batches/${batch.value.id}/cancel`)
  ElMessage.info('已请求取消')
}
async function retryFail() {
  await http.post(`/batches/${batch.value.id}/retry`)
  batch.value.status = 'running'
  pollBatch(batch.value.id)
}

// ---------- 记录 ----------
async function openLogs(meet, st) {
  cur.value = meet; curStage.value = st
  batches.value = await http.get(`/cells/${meet.id}/${st.id}/logs`)
  logsDlg.value = true
}
async function openBatchDetail(row) {
  curBatchId.value = row.id
  detail.value = await http.get(`/batches/${row.id}/detail`)
  detailDlg.value = true
}
async function retry(row) {
  await http.post(`/batches/${row.id}/retry`)
  ElMessage.success('已重发失败行')
  batches.value = await http.get(`/cells/${cur.value.id}/${curStage.value.id}/logs`)
}

onMounted(load)
</script>

<style scoped>
.matrix-wrap { background: #fff; border-radius: 8px; padding: 4px; overflow: auto; }
table.matrix { border-collapse: collapse; min-width: 100%; }
.matrix th, .matrix td { border: 1px solid #dfe6ee; padding: 8px 12px; }
.matrix thead th { background: #f0f5fa; font-weight: 600; white-space: nowrap; }
.corner { color: #888; font-size: 13px; }
.rowhead { background: #fafcfe; min-width: 180px; white-space: nowrap; }
.drag-handle { cursor: grab; color: #aab8c5; margin-right: 8px; user-select: none; font-size: 14px; }
.drag-handle:active { cursor: grabbing; }
.m-no { font-weight: 600; color: #303133; }
.m-name { font-size: 12px; color: #909399; }
.cell { white-space: nowrap; }
.cell .el-button + .el-button { margin-left: 6px; }

.editor-box { border: 1px solid #dcdfe6; border-radius: 4px; z-index: 10; width: 100%; }
.editor-box .toolbar { border-bottom: 1px solid #e4e9f0; }
.editor-box .editor { height: 260px; overflow-y: auto; }
.ph-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin-bottom: 8px; width: 100%; }
.ph-label { font-size: 12px; color: #909399; }
.ph-tip { color: #999; font-size: 12px; line-height: 1.5; }
.to-line { display: flex; align-items: center; gap: 10px; }
.to-tag { background: #ecf5ff; border: 1px solid #d9ecff; color: #409eff; border-radius: 4px; padding: 3px 10px; font-family: Menlo, Consolas, monospace; font-size: 13px; }
.mail-preview { border: 1px solid #dcdfe6; border-radius: 6px; overflow: hidden; width: 100%; background: #fff; }
.mail-head { background: #f5f7fa; border-bottom: 1px solid #e4e9f0; padding: 8px 12px; font-size: 13px; }
.mail-row { display: flex; gap: 6px; padding: 2px 0; word-break: break-all; }
.mail-k { color: #909399; flex: none; }
.mail-body { padding: 12px; min-height: 60px; max-height: 160px; overflow: auto; }

.tip { color: #999; font-size: 12px; line-height: 1.5; }
.tip-sub { margin: 6px 0 4px 1em; padding: 6px 10px; background: #f5f7fa; border-radius: 4px; line-height: 1.9; }
.attach-note { color: #909399; font-size: 12px; margin-left: 4px; }
.eta { margin-left: 12px; color: #e6a23c; font-size: 12px; }
.tip.ok, .ok { color: #67c23a; }
.err { color: #f56c6c; }
.pv-nav { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.pv-card { border: 1px solid #e4e9f0; border-radius: 8px; padding: 14px; background: #fff; }
.pv-line { margin-bottom: 6px; font-size: 13px; }
.pv-body { border-top: 1px dashed #dfe6ee; margin-top: 10px; padding-top: 10px; min-height: 60px; }
.send-summary { display: flex; gap: 18px; align-items: center; font-size: 14px; }
.empty-block { background: #fff; border-radius: 8px; padding: 40px; }
</style>
