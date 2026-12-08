<template>
  <div>
    <h2 class="page-title">SMTP 配置（发信邮箱）</h2>
    <el-button type="primary" @click="openDialog()" style="margin-bottom:12px">
      <el-icon><Plus /></el-icon>新增邮箱
    </el-button>

    <el-table :data="list" border stripe>
      <el-table-column prop="name" label="名称" width="140" />
      <el-table-column prop="username" label="发件邮箱" min-width="200" />
      <el-table-column prop="host" label="服务器" width="180" />
      <el-table-column prop="port" label="端口" width="80" />
      <el-table-column label="加密" width="110">
        <template #default="{ row }">
          <el-tag size="small" :type="row.mode === 'ssl' ? 'success' : row.mode === 'starttls' ? 'warning' : 'info'">
            {{ { ssl: 'SSL', starttls: 'STARTTLS', plain: '明文' }[row.mode] || row.mode }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="sender_name" label="发件人显示名" width="140" />
      <el-table-column label="发送策略" width="200">
        <template #default="{ row }">
          <el-tag size="small" type="warning">{{ row.send_interval ?? 20 }} 秒/封</el-tag>
          <el-tag v-if="row.hourly_limit" size="small" type="danger" style="margin-left:4px">{{ row.hourly_limit }} 封/小时</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="230" fixed="right">
        <template #default="{ row }">
          <el-button size="small" @click="openDialog(row)">编辑</el-button>
          <el-button size="small" type="success" @click="testSmtp(row)">测试</el-button>
          <el-popconfirm title="确定删除？" @confirm="del(row.id)">
            <template #reference><el-button size="small" type="danger">删除</el-button></template>
          </el-popconfirm>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dlg" :title="form.id ? '编辑 SMTP' : '新增 SMTP'" width="520">
      <el-form :model="form" label-width="110px">
        <el-form-item label="名称" required><el-input v-model="form.name" placeholder="如：会务组QQ邮箱" /></el-form-item>
        <el-form-item label="SMTP服务器" required><el-input v-model="form.host" placeholder="如 smtp.qq.com" /></el-form-item>
        <el-form-item label="端口" required><el-input-number v-model="form.port" :min="1" :max="65535" /></el-form-item>
        <el-form-item label="加密方式">
          <el-radio-group v-model="form.mode">
            <el-radio value="ssl">SSL(465)</el-radio>
            <el-radio value="starttls">STARTTLS(587)</el-radio>
            <el-radio value="plain">明文</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="账号" required><el-input v-model="form.username" placeholder="发件邮箱地址" /></el-form-item>
        <el-form-item label="密码/授权码" required><el-input v-model="form.password" type="password" show-password /></el-form-item>
        <el-form-item label="发件人显示名"><el-input v-model="form.sender_name" placeholder="如：第六届测试大会会务组" /></el-form-item>
        <el-form-item label="发送间隔">
          <el-input-number v-model="form.send_interval" :min="1" :max="3600" :step="5" />
          <span class="interval-unit">秒/封</span>
          <div class="interval-tip">两封邮件之间的等待时间。建议 20 秒以上，间隔太短容易被邮箱服务商判为群发而封禁。批量发送时生效，测试邮件不受影响。</div>
        </el-form-item>
        <el-form-item label="每小时上限">
          <el-input-number v-model="form.hourly_limit" :min="0" :max="3600" :step="5" />
          <span class="interval-unit">封/小时</span>
          <div class="interval-tip">任意 60 分钟内最多发几封（滚动计算，不是按整点）。填 0 = 不限。例：5 封/小时 + 5 分钟/封 → 前 25 分钟发完 5 封，第 6 封要等第 1 封满 60 分钟。上限按邮箱计算，跨批次累计。</div>
        </el-form-item>
        <el-form-item label="免登录"><el-switch v-model="form.no_auth" active-text="本地调试SMTP不登录" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg = false">取消</el-button>
        <el-button type="primary" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="testDlg" title="发送测试邮件" width="420">
      <el-input v-model="testTo" placeholder="收件邮箱，如 someone@example.com">
        <template #prepend>收件人</template>
      </el-input>
      <template #footer>
        <el-button @click="testDlg = false">取消</el-button>
        <el-button type="primary" :loading="testing" @click="doTest">发送测试</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../api/http'

const list = ref([])
const dlg = ref(false)
const testDlg = ref(false)
const testing = ref(false)
const testTo = ref('')
const testId = ref(null)
const empty = () => ({ id: null, name: '', host: '', port: 465, username: '', password: '', sender_name: '', mode: 'ssl', no_auth: false, send_interval: 20, hourly_limit: 0 })
const form = ref(empty())

async function load() { list.value = await http.get('/smtp') }
function openDialog(row) { form.value = row ? { ...row } : empty(); if (form.value.send_interval == null) form.value.send_interval = 20; if (form.value.hourly_limit == null) form.value.hourly_limit = 0; dlg.value = true }

async function save() {
  if (form.value.id) await http.put(`/smtp/${form.value.id}`, form.value)
  else await http.post('/smtp', form.value)
  ElMessage.success('已保存')
  dlg.value = false
  load()
}

async function del(id) { await http.delete(`/smtp/${id}`); ElMessage.success('已删除'); load() }

function testSmtp(row) { testId.value = row.id; testTo.value = ''; testDlg.value = true }

async function doTest() {
  if (!testTo.value.includes('@')) return ElMessage.warning('请输入有效收件邮箱')
  testing.value = true
  try {
    const r = await http.post(`/smtp/${testId.value}/test`, { to_email: testTo.value })
    ElMessage.success(r.message || '测试邮件已发送')
    testDlg.value = false
  } finally { testing.value = false }
}

onMounted(load)
</script>

<style scoped>
.interval-unit { margin-left: 8px; color: #606266; }
.interval-tip { margin-top: 6px; font-size: 12px; line-height: 1.6; color: #909399; white-space: normal; }
</style>
