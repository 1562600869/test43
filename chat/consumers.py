import json
import uuid
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from asgiref.sync import sync_to_async
from .models import Visitor, Session, Message, Agent


class VisitorConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.session_id = self.scope['url_route']['kwargs']['session_id']
        self.session_group_name = f'visitor_{self.session_id}'

        session = await self.get_session(self.session_id)
        if not session:
            await self.close()
            return

        await self.channel_layer.group_add(
            self.session_group_name,
            self.channel_name
        )

        await self.accept()

        history = await self.get_message_history(self.session_id)
        for msg in history:
            await self.send(text_data=json.dumps({
                'type': 'chat_message',
                'message': msg['content'],
                'sender_type': msg['sender_type'],
                'timestamp': msg['created_at'],
            }))

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            self.session_group_name,
            self.channel_name
        )

    async def receive(self, text_data):
        text_data_json = json.loads(text_data)
        message = text_data_json['message']
        action = text_data_json.get('action', 'send')

        if action == 'send':
            await self.save_message(message, 'visitor')

            session = await self.get_session(self.session_id)
            agent_id = await self.get_agent_id(session)

            if agent_id:
                await self.channel_layer.group_send(
                    f'agent_{agent_id}',
                    {
                        'type': 'chat_message',
                        'session_id': self.session_id,
                        'message': message,
                        'sender_type': 'visitor',
                        'visitor_id': str(session.visitor_id),
                    }
                )
            else:
                await self.channel_layer.group_send(
                    'agents_broadcast',
                    {
                        'type': 'waiting_session',
                        'session_id': self.session_id,
                        'message': message,
                        'visitor_id': str(session.visitor_id),
                    }
                )

            await self.channel_layer.group_send(
                self.session_group_name,
                {
                    'type': 'chat_message',
                    'message': message,
                    'sender_type': 'visitor',
                }
            )

    async def chat_message(self, event):
        message = event['message']
        sender_type = event['sender_type']

        await self.send(text_data=json.dumps({
            'type': 'chat_message',
            'message': message,
            'sender_type': sender_type,
        }))

    async def session_status(self, event):
        await self.send(text_data=json.dumps({
            'type': 'session_status',
            'status': event['status'],
            'agent_name': event.get('agent_name'),
        }))

    async def session_transferred(self, event):
        await self.send(text_data=json.dumps({
            'type': 'system_message',
            'message': event['message'],
        }))

    @database_sync_to_async
    def get_session(self, session_id):
        try:
            return Session.objects.get(id=session_id)
        except Session.DoesNotExist:
            return None

    @database_sync_to_async
    def get_message_history(self, session_id):
        messages = Message.objects.filter(session_id=session_id).order_by('created_at')
        return [
            {
                'content': msg.content,
                'sender_type': msg.sender_type,
                'created_at': msg.created_at.isoformat(),
            }
            for msg in messages
        ]

    @database_sync_to_async
    def save_message(self, message, sender_type):
        session = Session.objects.get(id=self.session_id)
        sender_id = session.visitor_id
        Message.objects.create(
            session=session,
            sender_type=sender_type,
            sender_id=sender_id,
            content=message,
        )

    @database_sync_to_async
    def get_agent_id(self, session):
        if session.agent and session.agent.is_online:
            return str(session.agent.id)
        return None


class AgentConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        if not self.scope['user'].is_authenticated:
            await self.close()
            return

        self.agent = await self.get_agent(self.scope['user'])
        if not self.agent:
            await self.close()
            return

        self.agent_group_name = f'agent_{self.agent.id}'

        await self.set_agent_online(self.agent, True)

        await self.channel_layer.group_add(
            self.agent_group_name,
            self.channel_name
        )

        await self.channel_layer.group_add(
            'agents_broadcast',
            self.channel_name
        )

        await self.accept()

        unread_count = await self.get_unread_count(self.agent)
        await self.send(text_data=json.dumps({
            'type': 'unread_count',
            'count': unread_count,
        }))

        waiting_sessions = await self.get_waiting_sessions()
        await self.send(text_data=json.dumps({
            'type': 'waiting_sessions',
            'sessions': waiting_sessions,
        }))

        my_sessions = await self.get_my_active_sessions(self.agent)
        await self.send(text_data=json.dumps({
            'type': 'my_sessions',
            'sessions': my_sessions,
        }))

    async def disconnect(self, close_code):
        await self.set_agent_online(self.agent, False)

        await self.channel_layer.group_discard(
            self.agent_group_name,
            self.channel_name
        )

        await self.channel_layer.group_discard(
            'agents_broadcast',
            self.channel_name
        )

    async def receive(self, text_data):
        text_data_json = json.loads(text_data)
        action = text_data_json.get('action')

        if action == 'accept_session':
            session_id = text_data_json['session_id']
            result = await self.accept_session(session_id, self.agent)
            if result:
                await self.send_accept_notifications(session_id, result)

        elif action == 'send_message':
            session_id = text_data_json['session_id']
            message = text_data_json['message']
            await self.handle_send_message(session_id, message, self.agent)

        elif action == 'transfer_session':
            session_id = text_data_json['session_id']
            target_agent_id = text_data_json['target_agent_id']
            result = await self.transfer_session(session_id, target_agent_id, self.agent)
            if result:
                await self.send_transfer_notifications(session_id, result)

        elif action == 'close_session':
            session_id = text_data_json['session_id']
            await self.close_session(session_id, self.agent)

        elif action == 'get_online_agents':
            agents = await self.get_online_agents(self.agent)
            await self.send(text_data=json.dumps({
                'type': 'online_agents',
                'agents': agents,
            }))

    async def chat_message(self, event):
        await self.send(text_data=json.dumps({
            'type': 'chat_message',
            'session_id': event['session_id'],
            'message': event['message'],
            'sender_type': event['sender_type'],
        }))

    async def waiting_session(self, event):
        await self.send(text_data=json.dumps({
            'type': 'waiting_session',
            'session_id': event['session_id'],
            'message': event['message'],
            'visitor_id': event['visitor_id'],
        }))

    async def session_accepted(self, event):
        await self.send(text_data=json.dumps({
            'type': 'session_accepted',
            'session_id': event['session_id'],
            'agent_name': event['agent_name'],
        }))

    async def session_transferred(self, event):
        await self.send(text_data=json.dumps({
            'type': 'session_transferred',
            'session_id': event['session_id'],
            'from_agent': event['from_agent'],
            'to_agent': event['to_agent'],
            'message': event['message'],
        }))

    async def session_closed(self, event):
        await self.send(text_data=json.dumps({
            'type': 'session_closed',
            'session_id': event['session_id'],
        }))

    async def handle_send_message(self, session_id, message, agent):
        await self.save_message(session_id, message, 'agent', agent.id)

        await self.channel_layer.group_send(
            f'visitor_{session_id}',
            {
                'type': 'chat_message',
                'message': message,
                'sender_type': 'agent',
            }
        )

        await self.send(text_data=json.dumps({
            'type': 'chat_message',
            'session_id': session_id,
            'message': message,
            'sender_type': 'agent',
        }))

    async def send_accept_notifications(self, session_id, result):
        await self.channel_layer.group_send(
            f'visitor_{session_id}',
            {
                'type': 'session_status',
                'status': 'active',
                'agent_name': result['agent_name'],
            }
        )

        await self.channel_layer.group_send(
            'agents_broadcast',
            {
                'type': 'session_accepted',
                'session_id': session_id,
                'agent_name': result['agent_name'],
            }
        )

        history = await self.get_message_history(session_id)
        await self.send(text_data=json.dumps({
            'type': 'session_history',
            'session_id': session_id,
            'messages': history,
        }))

    async def send_transfer_notifications(self, session_id, result):
        await self.channel_layer.group_send(
            f'visitor_{session_id}',
            {
                'type': 'session_transferred',
                'message': result['visitor_message'],
            }
        )

        await self.channel_layer.group_send(
            f'agent_{result["target_agent_id"]}',
            {
                'type': 'session_transferred',
                'session_id': session_id,
                'from_agent': result['from_agent_name'],
                'to_agent': result['target_agent_name'],
                'message': result['target_message'],
            }
        )

        history = await self.get_message_history(session_id)
        await self.channel_layer.group_send(
            f'agent_{result["target_agent_id"]}',
            {
                'type': 'session_history',
                'session_id': session_id,
                'messages': history,
            }
        )

    @database_sync_to_async
    def get_agent(self, user):
        try:
            return Agent.objects.select_related('user').get(user=user)
        except Agent.DoesNotExist:
            return None

    @database_sync_to_async
    def set_agent_online(self, agent, is_online):
        agent.is_online = is_online
        agent.save()

    @database_sync_to_async
    def get_unread_count(self, agent):
        return Message.objects.filter(
            session__agent=agent,
            sender_type='visitor',
            is_read=False
        ).count()

    @database_sync_to_async
    def get_waiting_sessions(self):
        sessions = Session.objects.filter(
            status='waiting'
        ).select_related('visitor').order_by('created_at')
        return [
            {
                'id': str(s.id),
                'visitor_id': str(s.visitor_id),
                'initial_message': s.initial_message or '',
                'created_at': s.created_at.isoformat(),
            }
            for s in sessions
        ]

    @database_sync_to_async
    def get_my_active_sessions(self, agent):
        sessions = Session.objects.filter(
            agent=agent,
            status='active'
        ).select_related('visitor').order_by('-updated_at')
        return [
            {
                'id': str(s.id),
                'visitor_id': str(s.visitor_id),
                'initial_message': s.initial_message or '',
                'created_at': s.created_at.isoformat(),
            }
            for s in sessions
        ]

    @database_sync_to_async
    def accept_session(self, session_id, agent):
        try:
            session = Session.objects.select_related('visitor').get(id=session_id, status='waiting')
            session.agent = agent
            session.status = 'active'
            session.save()
            Message.objects.create(
                session=session,
                sender_type='system',
                content=f'客服 {agent.user.username} 已接入会话',
            )
            return {
                'agent_name': agent.user.username,
            }
        except Session.DoesNotExist:
            return None

    @database_sync_to_async
    def save_message(self, session_id, message, sender_type, sender_id):
        session = Session.objects.get(id=session_id)
        Message.objects.create(
            session=session,
            sender_type=sender_type,
            sender_id=sender_id,
            content=message,
        )

    @database_sync_to_async
    def get_message_history(self, session_id):
        messages = Message.objects.filter(session_id=session_id).order_by('created_at')
        return [
            {
                'content': msg.content,
                'sender_type': msg.sender_type,
                'created_at': msg.created_at.isoformat(),
            }
            for msg in messages
        ]

    @database_sync_to_async
    def transfer_session(self, session_id, target_agent_id, from_agent):
        try:
            session = Session.objects.select_related('visitor', 'agent').get(
                id=session_id,
                agent=from_agent,
                status='active'
            )
            target_agent = Agent.objects.select_related('user').get(id=target_agent_id, is_online=True)

            session.agent = target_agent
            session.save()

            Message.objects.create(
                session=session,
                sender_type='system',
                content=f'会话已从 {from_agent.user.username} 转接到 {target_agent.user.username}',
            )

            return {
                'target_agent_id': str(target_agent.id),
                'from_agent_name': from_agent.user.username,
                'target_agent_name': target_agent.user.username,
                'visitor_message': f'您的会话已转接到客服 {target_agent.user.username}',
                'target_message': f'收到来自 {from_agent.user.username} 转接的会话',
            }
        except (Session.DoesNotExist, Agent.DoesNotExist):
            return None

    @database_sync_to_async
    def close_session(self, session_id, agent):
        try:
            session = Session.objects.get(id=session_id, agent=agent, status='active')
            session.close()
            Message.objects.create(
                session=session,
                sender_type='system',
                content=f'客服 {agent.user.username} 已结束会话',
            )

            sync_to_async(self.channel_layer.group_send)(
                f'visitor_{session_id}',
                {
                    'type': 'session_status',
                    'status': 'closed',
                }
            )

            sync_to_async(self.channel_layer.group_send)(
                f'agent_{agent.id}',
                {
                    'type': 'session_closed',
                    'session_id': session_id,
                }
            )
        except Session.DoesNotExist:
            pass

    @database_sync_to_async
    def get_online_agents(self, exclude_agent):
        agents = Agent.objects.filter(
            is_online=True
        ).exclude(id=exclude_agent.id).select_related('user')
        return [
            {
                'id': str(a.id),
                'username': a.user.username,
            }
            for a in agents
        ]
