#!/usr/bin/env python
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'chat_system.settings')
django.setup()

from django.contrib.auth.models import User
from chat.models import Agent

print("创建初始数据...")

if not User.objects.filter(username='admin').exists():
    admin_user = User.objects.create_superuser(
        username='admin',
        email='admin@example.com',
        password='admin123'
    )
    print(f"已创建超级用户: admin / admin123")
else:
    admin_user = User.objects.get(username='admin')
    print("超级用户已存在: admin")

agents = [
    {'username': 'agent1', 'password': 'agent123'},
    {'username': 'agent2', 'password': 'agent123'},
]

for agent_data in agents:
    if not User.objects.filter(username=agent_data['username']).exists():
        user = User.objects.create_user(
            username=agent_data['username'],
            password=agent_data['password']
        )
        Agent.objects.create(user=user)
        print(f"已创建客服: {agent_data['username']} / {agent_data['password']}")
    else:
        print(f"客服已存在: {agent_data['username']}")

print("\n初始数据创建完成！")
print("\n默认账号:")
print("  管理员: admin / admin123")
print("  客服1: agent1 / agent123")
print("  客服2: agent2 / agent123")
