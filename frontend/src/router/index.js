import { createRouter, createWebHistory } from 'vue-router'
import HomeView from '../views/HomeView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'home', component: HomeView },
    {
      path: '/courses/:id',
      name: 'course',
      component: () => import('../views/CourseView.vue'),
      props: true,
    },
    {
      path: '/courses/:id/graph',
      name: 'course-graph',
      component: () => import('../views/CourseGraphView.vue'),
      props: true,
    },
    {
      path: '/jobs/:id',
      name: 'job',
      component: () => import('../views/JobView.vue'),
      props: true,
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

export default router
