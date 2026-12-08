# 易会邮 meetmail

会议 × 流程 邮件批量发送工作台。

- 菜单1 SMTP配置：多邮箱发信账号，支持测试发送
- 菜单2 会议配置：会议号 + 会议名称 + 关联SMTP
- 菜单3 流程配置：全局流程，横向拖拽排序
- 菜单4 会议操作：会议(行) × 流程(列) 矩阵，交叉点=模板设置 / 批量发送 / 发送记录

技术栈：FastAPI + SQLite / Vue3 + Element Plus + vuedraggable

启动：
```bash
# 后端
cd backend && python3 -m venv venv && source venv/bin/activate
pip install fastapi uvicorn openpyxl python-multipart
uvicorn app.main:app --port 8800

# 前端
cd frontend && npm i && npm run dev   # vite 5175
```

Excel 数据规范：一行=一封邮件，一列=一个占位符字段。内置字段「附件」：中英文逗号分隔的文件名，发送时从上传的附件文件夹匹配，如 `a.pdf,c.pdf`。
