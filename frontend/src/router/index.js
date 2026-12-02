import { createRouter, createWebHistory } from 'vue-router'
import { loadMe, session } from '../session'
import AppLayout from '../layouts/AppLayout.vue'

const routes = [
  { path: '/', name: 'landing', component: () => import('../views/LandingView.vue') },
  { path: '/login', name: 'login', component: () => import('../views/LoginView.vue') },
  { path: '/register', name: 'register', component: () => import('../views/RegisterView.vue') },
  { path: '/forgot-password', name: 'forgot-password', component: () => import('../views/ForgotPasswordView.vue') },
  { path: '/reset-password/:uid/:token', name: 'reset-password', component: () => import('../views/ResetPasswordView.vue') },
  {
    path: '/app',
    component: AppLayout,
    meta: { requiresAuth: true },
    children: [
      { path: '', redirect: () => (session.me?.platform ? '/app/platform' : '/app/ask') },
      { path: 'change-password', name: 'change-password', component: () => import('../views/ChangePasswordView.vue'), meta: { anyone: true } },
      { path: 'two-step', name: 'two-step', component: () => import('../views/TwoFactorRequiredView.vue') },
      { path: 'organization', name: 'organization', component: () => import('../views/OrganizationView.vue'), meta: { perm: 'manage_org' } },
      { path: 'platform', name: 'platform', component: () => import('../views/PlatformView.vue'), meta: { perm: 'platform', anyone: true } },
      { path: 'ask', name: 'ask', component: () => import('../views/AssistantView.vue') },
      { path: 'ask/:conversationId', name: 'conversation', component: () => import('../views/AssistantView.vue') },
      { path: 'documents', name: 'documents', component: () => import('../views/DocumentsView.vue') },
      { path: 'documents/:id', name: 'document', component: () => import('../views/DocumentDetailView.vue') },
      { path: 'records', name: 'records', component: () => import('../views/RecordsView.vue') },
      { path: 'review', name: 'review', component: () => import('../views/ReviewView.vue'), meta: { perm: 'verify' } },
      { path: 'team', name: 'team', component: () => import('../views/TeamView.vue'), meta: { perm: 'manage_team' } },
      { path: 'audit', name: 'audit', component: () => import('../views/AuditView.vue'), meta: { perm: 'view_audit' } },
      { path: 'profile', name: 'profile', component: () => import('../views/ProfileView.vue'), meta: { anyone: true } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({ history: createWebHistory(import.meta.env.BASE_URL), routes })

router.beforeEach(async to => {
  if (to.matched.some(r => r.meta.requiresAuth)) {
    const me = await loadMe()        // uses the session cookie after a page reload
    if (!me) return { name: 'login', query: { next: to.fullPath } }
    const home = me.platform ? { name: 'platform' } : { name: 'ask' }
    // a password an admin chose must be replaced before anything else
    if (me.must_change_password && to.name !== 'change-password') return { name: 'change-password' }
    // the organization requires two-step sign-in and it is not set up yet
    if (!me.must_change_password && me.must_set_up_two_factor && to.name !== 'two-step') return { name: 'two-step' }
    // platform staff only have the platform pages and their profile
    if (me.platform && !to.meta.anyone) return home
    if (to.meta.perm && !session.me.can[to.meta.perm]) return home
  }
  if (to.name === 'login' || to.name === 'register') {
    const me = await loadMe()
    if (me) return me.platform ? { name: 'platform' } : { name: 'ask' }
  }
})

export default router
