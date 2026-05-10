import uuid
from django.shortcuts import render, redirect
from django.contrib.auth import login, authenticate
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from .models import Visitor, Session, Message, Agent
import json


def visitor_view(request):
    session_key = request.session.session_key
    if not session_key:
        request.session.create()
        session_key = request.session.session_key

    visitor, created = Visitor.objects.get_or_create(
        session_key=session_key,
        defaults={
            'ip_address': request.META.get('REMOTE_ADDR'),
            'user_agent': request.META.get('HTTP_USER_AGENT'),
        }
    )

    session_id = request.session.get('active_session_id')
    session = None

    if session_id:
        try:
            session = Session.objects.get(id=session_id, visitor=visitor)
            if session.status == 'closed':
                session = None
        except Session.DoesNotExist:
            session = None

    if not session:
        session = Session.objects.create(
            visitor=visitor,
            status='waiting'
        )
        request.session['active_session_id'] = str(session.id)

    context = {
        'session_id': str(session.id),
        'visitor_id': str(visitor.id),
    }
    return render(request, 'chat/visitor.html', context)


@login_required
def agent_view(request):
    try:
        agent = Agent.objects.get(user=request.user)
    except Agent.DoesNotExist:
        agent = Agent.objects.create(user=request.user)

    return render(request, 'chat/agent.html', {
        'agent': agent,
        'username': request.user.username,
    })


def agent_login_view(request):
    if request.user.is_authenticated:
        return redirect('agent_view')

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            try:
                Agent.objects.get(user=user)
            except Agent.DoesNotExist:
                Agent.objects.create(user=user)
            return redirect('agent_view')
        else:
            return render(request, 'chat/login.html', {
                'error': '用户名或密码错误'
            })

    return render(request, 'chat/login.html')


@require_POST
@csrf_exempt
def create_session_api(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)

    session_key = request.session.session_key
    if not session_key:
        request.session.create()
        session_key = request.session.session_key

    visitor, _ = Visitor.objects.get_or_create(
        session_key=session_key,
        defaults={
            'ip_address': request.META.get('REMOTE_ADDR'),
            'user_agent': request.META.get('HTTP_USER_AGENT'),
        }
    )

    initial_message = data.get('initial_message', '')

    session = Session.objects.create(
        visitor=visitor,
        status='waiting',
        initial_message=initial_message,
    )

    if initial_message:
        Message.objects.create(
            session=session,
            sender_type='visitor',
            sender_id=visitor.id,
            content=initial_message,
        )

    return JsonResponse({
        'session_id': str(session.id),
        'visitor_id': str(visitor.id),
        'status': 'waiting',
    })


@login_required
def get_online_agents_api(request):
    agents = Agent.objects.filter(is_online=True).exclude(user=request.user).select_related('user')
    return JsonResponse({
        'agents': [
            {
                'id': str(a.id),
                'username': a.user.username,
            }
            for a in agents
        ]
    })


@login_required
@require_POST
def create_agent_user(request):
    if not request.user.is_superuser:
        return JsonResponse({'error': 'Permission denied'}, status=403)

    from django.contrib.auth.models import User

    try:
        data = json.loads(request.body)
        username = data.get('username')
        password = data.get('password')

        if not username or not password:
            return JsonResponse({'error': 'Username and password required'}, status=400)

        if User.objects.filter(username=username).exists():
            return JsonResponse({'error': 'Username already exists'}, status=400)

        user = User.objects.create_user(username=username, password=password)
        Agent.objects.create(user=user)

        return JsonResponse({'success': True, 'username': username})
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
