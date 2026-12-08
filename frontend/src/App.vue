<template>
  <el-container style="height: 100vh">
    <el-aside width="200px" class="aside">
      <div class="logo">📮 易会邮</div>
      <el-menu router :default-active="$route.path" class="menu">
        <el-menu-item index="/smtp"><el-icon><Connection /></el-icon>SMTP 配置</el-menu-item>
        <el-menu-item index="/meetings"><el-icon><Calendar /></el-icon>会议配置</el-menu-item>
        <el-menu-item index="/stages"><el-icon><Sort /></el-icon>流程配置</el-menu-item>
        <el-menu-item index="/matrix"><el-icon><Grid /></el-icon>会议操作</el-menu-item>
      </el-menu>
      <div class="ver">meetmail v1.0</div>
    </el-aside>
    <el-main style="background:#f5f7fa;overflow:auto">
      <router-view />
    </el-main>
  </el-container>
</template>

<style>
body { margin: 0; font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif; }
.aside { background: #1d2b36; display: flex; flex-direction: column; }
.logo { color: #fff; font-size: 20px; font-weight: 600; padding: 20px 16px; }
.menu { border-right: none; background: #1d2b36; flex: 1; }
.menu .el-menu-item { color: #b8c4ce; }
.menu .el-menu-item.is-active { color: #409eff; background: #16222b; }
.ver { color: #5a6b78; font-size: 12px; text-align: center; padding: 12px; }
.page-title { font-size: 18px; font-weight: 600; margin: 0 0 16px; }
</style>
