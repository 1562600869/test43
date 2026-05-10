from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    path('', views.visitor_view, name='visitor_view'),
    path('agent/', views.agent_view, name='agent_view'),
    path('agent/login/', views.agent_login_view, name='agent_login'),
    path('agent/logout/', auth_views.LogoutView.as_view(next_page='agent_login'), name='agent_logout'),
    path('api/session/create/', views.create_session_api, name='create_session_api'),
    path('api/agents/online/', views.get_online_agents_api, name='get_online_agents_api'),
    path('api/agent/create/', views.create_agent_user, name='create_agent_user'),
]
