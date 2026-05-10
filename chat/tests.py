import json
import uuid
import pytest
from channels.testing import WebsocketCommunicator
from django.test import TestCase, override_settings
from django.contrib.auth.models import User
from channels.db import database_sync_to_async
from chat.models import Agent, Visitor, Session, Message


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
class TestVisitorConsumer:
    async def test_visitor_can_connect(self, channel_layers):
        user = await database_sync_to_async(User.objects.create_user)(
            username='testuser',
            password='testpass123'
        )
        agent = await database_sync_to_async(Agent.objects.create)(
            user=user,
            is_online=False
        )

        visitor = await database_sync_to_async(Visitor.objects.create)(
            session_key='test_session_key_visitor_connect'
        )

        session = await database_sync_to_async(Session.objects.create)(
            visitor=visitor,
            status='waiting'
        )

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter
        from channels.testing import HttpCommunicator

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            f'/ws/visitor/{session.id}/'
        )

        connected, _ = await communicator.connect()
        assert connected

        await communicator.disconnect()

    async def test_visitor_can_send_message(self, channel_layers):
        visitor = await database_sync_to_async(Visitor.objects.create)(
            session_key='test_session_key_send_message'
        )

        session = await database_sync_to_async(Session.objects.create)(
            visitor=visitor,
            status='waiting'
        )

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            f'/ws/visitor/{session.id}/'
        )

        connected, _ = await communicator.connect()
        assert connected

        await communicator.send_json_to({
            'message': 'Hello, I need help!',
            'action': 'send'
        })

        response = await communicator.receive_json_from()
        assert response['type'] == 'chat_message'
        assert response['message'] == 'Hello, I need help!'
        assert response['sender_type'] == 'visitor'

        messages_count = await database_sync_to_async(
            lambda: Message.objects.filter(session=session).count()
        )()
        assert messages_count == 1

        await communicator.disconnect()

    async def test_visitor_invalid_session_disconnects(self, channel_layers):
        fake_session_id = str(uuid.uuid4())

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            f'/ws/visitor/{fake_session_id}/'
        )

        connected, _ = await communicator.connect()
        assert not connected

    async def test_visitor_receives_history_on_connect(self, channel_layers):
        visitor = await database_sync_to_async(Visitor.objects.create)(
            session_key='test_session_key_history'
        )

        session = await database_sync_to_async(Session.objects.create)(
            visitor=visitor,
            status='waiting'
        )

        await database_sync_to_async(Message.objects.create)(
            session=session,
            sender_type='visitor',
            sender_id=visitor.id,
            content='First message'
        )

        await database_sync_to_async(Message.objects.create)(
            session=session,
            sender_type='agent',
            content='Response from agent'
        )

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            f'/ws/visitor/{session.id}/'
        )

        connected, _ = await communicator.connect()
        assert connected

        msg1 = await communicator.receive_json_from()
        assert msg1['message'] == 'First message'
        assert msg1['sender_type'] == 'visitor'

        msg2 = await communicator.receive_json_from()
        assert msg2['message'] == 'Response from agent'
        assert msg2['sender_type'] == 'agent'

        await communicator.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
class TestAgentConsumer:
    async def test_unauthenticated_agent_disconnects(self, channel_layers):
        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            '/ws/agent/'
        )

        connected, _ = await communicator.connect()
        assert not connected

    async def test_agent_sets_online_on_connect(self, channel_layers):
        user = await database_sync_to_async(User.objects.create_user)(
            username='agent_user',
            password='testpass123'
        )
        agent = await database_sync_to_async(Agent.objects.create)(
            user=user,
            is_online=False
        )

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            '/ws/agent/'
        )
        communicator.scope['user'] = user

        connected, _ = await communicator.connect()
        assert connected

        agent = await database_sync_to_async(Agent.objects.get)(id=agent.id)
        assert agent.is_online == True

        await communicator.disconnect()

    async def test_agent_sets_offline_on_disconnect(self, channel_layers):
        user = await database_sync_to_async(User.objects.create_user)(
            username='agent_user_offline',
            password='testpass123'
        )
        agent = await database_sync_to_async(Agent.objects.create)(
            user=user,
            is_online=True
        )

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            '/ws/agent/'
        )
        communicator.scope['user'] = user

        connected, _ = await communicator.connect()
        assert connected

        await communicator.disconnect()

        agent = await database_sync_to_async(Agent.objects.get)(id=agent.id)
        assert agent.is_online == False

    async def test_agent_receives_waiting_sessions_on_connect(self, channel_layers):
        user = await database_sync_to_async(User.objects.create_user)(
            username='agent_user_waiting',
            password='testpass123'
        )
        agent = await database_sync_to_async(Agent.objects.create)(
            user=user,
            is_online=False
        )

        visitor = await database_sync_to_async(Visitor.objects.create)(
            session_key='test_waiting_visitor'
        )

        session = await database_sync_to_async(Session.objects.create)(
            visitor=visitor,
            status='waiting',
            initial_message='I need help'
        )

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            '/ws/agent/'
        )
        communicator.scope['user'] = user

        connected, _ = await communicator.connect()
        assert connected

        messages_received = []
        for _ in range(3):
            try:
                msg = await communicator.receive_json_from(timeout=2)
                messages_received.append(msg)
            except Exception:
                break

        waiting_msg = next((m for m in messages_received if m['type'] == 'waiting_sessions'), None)
        assert waiting_msg is not None
        assert len(waiting_msg['sessions']) == 1
        assert waiting_msg['sessions'][0]['id'] == str(session.id)

        await communicator.disconnect()

    async def test_agent_can_accept_session(self, channel_layers):
        user = await database_sync_to_async(User.objects.create_user)(
            username='agent_accept',
            password='testpass123'
        )
        agent = await database_sync_to_async(Agent.objects.create)(
            user=user,
            is_online=False
        )

        visitor = await database_sync_to_async(Visitor.objects.create)(
            session_key='test_accept_visitor'
        )

        session = await database_sync_to_async(Session.objects.create)(
            visitor=visitor,
            status='waiting'
        )

        from chat.routing import websocket_urlpatterns
        from channels.routing import URLRouter

        application = URLRouter(websocket_urlpatterns)

        communicator = WebsocketCommunicator(
            application,
            '/ws/agent/'
        )
        communicator.scope['user'] = user

        connected, _ = await communicator.connect()
        assert connected

        await communicator.send_json_to({
            'action': 'accept_session',
            'session_id': str(session.id)
        })

        session = await database_sync_to_async(Session.objects.get)(id=session.id)
        assert session.status == 'active'
        assert session.agent_id == agent.id

        await communicator.disconnect()


@pytest.mark.django_db
class TestSessionModel(TestCase):
    def test_create_waiting_session(self):
        visitor = Visitor.objects.create(
            session_key='test_model_session'
        )

        session = Session.objects.create(
            visitor=visitor,
            status='waiting'
        )

        assert session.status == 'waiting'
        assert session.agent is None

    def test_close_session(self):
        visitor = Visitor.objects.create(
            session_key='test_close_session'
        )

        session = Session.objects.create(
            visitor=visitor,
            status='active'
        )

        session.close()

        assert session.status == 'closed'
        assert session.closed_at is not None

    def test_message_mark_as_read(self):
        visitor = Visitor.objects.create(
            session_key='test_message_read'
        )

        session = Session.objects.create(
            visitor=visitor,
            status='active'
        )

        message = Message.objects.create(
            session=session,
            sender_type='visitor',
            sender_id=visitor.id,
            content='Test message',
            is_read=False
        )

        message.mark_as_read()

        message.refresh_from_db()
        assert message.is_read == True

    def test_agent_unread_count(self):
        user = User.objects.create_user(
            username='count_agent',
            password='testpass123'
        )
        agent = Agent.objects.create(
            user=user,
            is_online=True
        )

        visitor = Visitor.objects.create(
            session_key='test_count_visitor'
        )

        session = Session.objects.create(
            visitor=visitor,
            agent=agent,
            status='active'
        )

        Message.objects.create(
            session=session,
            sender_type='visitor',
            sender_id=visitor.id,
            content='Unread message 1',
            is_read=False
        )

        Message.objects.create(
            session=session,
            sender_type='visitor',
            sender_id=visitor.id,
            content='Unread message 2',
            is_read=False
        )

        Message.objects.create(
            session=session,
            sender_type='agent',
            sender_id=agent.id,
            content='Agent message',
            is_read=False
        )

        assert agent.get_unread_count() == 2
