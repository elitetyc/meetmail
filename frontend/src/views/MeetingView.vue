<template>
  <div>
    <h2 class="page-title">会议配置</h2>
    <el-button type="primary" @click="openDialog()" style="margin-bottom:12px">
      <el-icon><Plus /></el-icon>新增会议
    </el-button>

    <el-table :data="list" border stripe>
      <el-table-column prop="meeting_no" label="会议号" width="140" />
      <el-table-column prop="name" label="会议名称" min-width="200" />
      <el-table-column label="发信邮箱(SMTP)" min-width="180">
        <template #default="{ row }">
          {{ smtpMap[row.smtp_config_id]?.name || `#${row.smtp_config_id}` }}
          <span style="color:#999">（{{ smtpMap[row.smtp_config_id]?.username }}）</span>
        </template>
      </el-table-column>
      <el-table-column prop="created_at" label="创建时间" width="170" />
      <el-table-column label="操作" width="150" fixed="right">
        <template #default="{ row }">
          <el-button size="small" @click="openDialog(row)">编辑</el-button>
          <el-popconfirm title="删除会议将同时删除其模板与发送记录，确定？" @confirm="del(row.id)">
            <template #reference><el-button size="small" type="danger">删除</el-button></template>
          </el-popconfirm>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dlg" :title="form.id ? '编辑会议' : '新增会议'" width="480">
      <el-form :model="form" label-width="100px">
        <el-form-item label="会议号" required>
          <el-input v-model="form.meeting_no" placeholder="如 M2026" />
          <div class="tip">模板中可用 %会议号% 引用</div>
        </el-form-item>
        <el-form-item label="会议名称" required>
          <el-input v-model="form.name" placeholder="如 第六届测试大会" />
          <div class="tip">模板中可用 %会议名称% 引用</div>
        </el-form-item>
        <el-form-item label="发信邮箱" required>
          <el-select v-model="form.smtp_config_id" placeholder="选择 SMTP 配置" style="width:100%">
            <el-option v-for="s in smtps" :key="s.id" :label="`${s.name}（${s.username}）`" :value="s.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg = false">取消</el-button>
        <el-button type="primary" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import http from '../api/http'

const list = ref([])
const smtps = ref([])
const dlg = ref(false)
const smtpMap = computed(() => Object.fromEntries(smtps.value.map(s => [s.id, s])))
const empty = () => ({ id: null, meeting_no: '', name: '', smtp_config_id: null })
const form = ref(empty())

async function load() {
  const [m, s] = await Promise.all([http.get('/meetings'), http.get('/smtp')])
  list.value = m; smtps.value = s
}
function openDialog(row) { form.value = row ? { ...row } : empty(); dlg.value = true }

async function save() {
  if (form.value.id) await http.put(`/meetings/${form.value.id}`, form.value)
  else await http.post('/meetings', form.value)
  ElMessage.success('已保存'); dlg.value = false; load()
}
async function del(id) { await http.delete(`/meetings/${id}`); ElMessage.success('已删除'); load() }

onMounted(load)
</script>

<style scoped>
.tip { font-size: 12px; color: #999; line-height: 1.4; }
</style>
