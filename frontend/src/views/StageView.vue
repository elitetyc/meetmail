<template>
  <div>
    <h2 class="page-title">流程配置（横向展示 · 拖动调整顺序）</h2>
    <el-input v-model="newName" placeholder="新流程名称，如：投稿通知" style="width:260px;margin-right:8px"
              @keyup.enter="add" />
    <el-button type="primary" @click="add"><el-icon><Plus /></el-icon>新增流程</el-button>
    <span class="tip">左右拖动卡片改变流程顺序（即会议操作表格的列顺序）</span>

    <div class="lane">
      <draggable v-model="list" item-key="id" animation="200" class="lane-inner" @end="saveOrder">
        <template #item="{ element }">
          <div class="stage-card" :class="{ editing: editId === element.id }">
            <template v-if="editId === element.id">
              <el-input v-model="editName" size="small" @keyup.enter="saveEdit" style="width:130px" />
              <el-button size="small" type="primary" link @click="saveEdit">存</el-button>
              <el-button size="small" link @click="editId = null">消</el-button>
            </template>
            <template v-else>
              <span class="idx">{{ element.sort_order + 1 }}</span>
              <span class="name" @dblclick="startEdit(element)">{{ element.name }}</span>
              <el-button size="small" type="danger" link @click="del(element.id)">×</el-button>
            </template>
          </div>
        </template>
      </draggable>
      <div v-if="!list.length" class="empty">还没有流程，先新增一个（如：投稿通知 → 审稿提醒 → 录用通知 → 注册确认）</div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import draggable from 'vuedraggable'
import { ElMessage } from 'element-plus'
import http from '../api/http'

const list = ref([])
const newName = ref('')
const editId = ref(null)
const editName = ref('')

async function load() { list.value = await http.get('/stages') }
async function add() {
  if (!newName.value.trim()) return
  await http.post('/stages', { name: newName.value.trim() })
  newName.value = ''
  load()
}
function startEdit(row) { editId.value = row.id; editName.value = row.name }
async function saveEdit() {
  await http.put(`/stages/${editId.value}`, { name: editName.value.trim() })
  editId.value = null; load()
}
async function del(id) {
  await http.delete(`/stages/${id}`)
  ElMessage.success('已删除（关联模板一并删除）')
  load()
}
async function saveOrder() {
  await http.post('/stages/sort', { ids: list.value.map(s => s.id) })
  ElMessage.success('顺序已保存')
  load()
}

onMounted(load)
</script>

<style scoped>
.tip { color: #999; font-size: 12px; margin-left: 12px; }
.lane { margin-top: 18px; background: #fff; border: 1px dashed #c0c8d0; border-radius: 8px; padding: 18px; overflow-x: auto; }
.lane-inner { display: flex; gap: 12px; min-width: min-content; }
.stage-card { background: #f0f5fa; border: 1px solid #c9d6e2; border-radius: 8px; padding: 10px 14px; display: flex; align-items: center; gap: 8px; cursor: grab; min-width: 140px; }
.stage-card.editing { background: #fffbe6; }
.stage-card:active { cursor: grabbing; }
.idx { background: #409eff; color: #fff; border-radius: 50%; width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; flex: none; }
.name { font-weight: 500; }
.empty { color: #999; padding: 20px; text-align: center; }
</style>
