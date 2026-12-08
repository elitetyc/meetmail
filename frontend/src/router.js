import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/', redirect: '/smtp' },
  { path: '/smtp', component: () => import('./views/SmtpView.vue'), meta: { title: 'SMTP配置' } },
  { path: '/meetings', component: () => import('./views/MeetingView.vue'), meta: { title: '会议配置' } },
  { path: '/stages', component: () => import('./views/StageView.vue'), meta: { title: '流程配置' } },
  { path: '/matrix', component: () => import('./views/MatrixView.vue'), meta: { title: '会议操作' } },
]

export default createRouter({ history: createWebHistory(), routes })
