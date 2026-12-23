import asyncio
import copy
from datetime import datetime, timedelta, timezone

import pytest

from app.gateway import GatewayError
from app.runner import RunConfig
from app.schedules import ScheduleConfirmation, ScheduleCreateBody, ScheduleService, ScheduleUpdateBody
from app.storage import Storage
from app.vault import Vault

KEY = 'sk-mock-scheduler-private'

class Clock:
    def __init__(self): self.value = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
    def __call__(self): return self.value
    def advance(self, minutes): self.value += timedelta(minutes=minutes)

class Gateway:
    def __init__(self, delay=0.0, error=None): self.calls, self.delay, self.error = [], delay, error
    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        if self.delay: await asyncio.sleep(self.delay)
        if self.error is not None: raise self.error
        return {'text': 'ok', 'tool_calls': [], 'finish_reason': 'stop', 'metrics': {'total_ms': 42, 'input_tokens': 5, 'output_tokens': 2}}

class Runner:
    def __init__(self, storage, gateway):
        self.storage, self.gateway, self.tasks, self.calls = storage, gateway, {}, []
        self.config = RunConfig(profile_id='mock-profile', models=['mock-model'], case_ids=['mock-case'])
    def rerun_config(self, run_id): return self.config.model_copy(deep=True)
    def rerun_preview(self, run_id, session): return {'config': self.config.model_dump(mode='json'), 'revision': 'r' * 64}
    def preview(self, config): return {'requests': 1, 'worst_requests': 2, 'warnings': []}
    def create(self, config, session, source_run_id=None, schedule_id=None):
        self.calls.append((config.model_dump(mode='json'), session.token_hash, source_run_id, schedule_id))
        run_id = f'run{len(self.calls)}'
        self.storage.save_run({'id': run_id, 'status': 'running', 'config': config.model_dump(mode='json'), 'schedule_id': schedule_id, 'results': []})
        async def work():
            try:
                if self.gateway.delay: await asyncio.sleep(self.gateway.delay)
                self.storage.save_run({'id': run_id, 'status': 'completed', 'config': config.model_dump(mode='json'), 'schedule_id': schedule_id, 'results': [{'metrics': {'total_ms': 12}}]})
            except asyncio.CancelledError:
                self.storage.save_run({'id': run_id, 'status': 'cancelled', 'config': config.model_dump(mode='json'), 'results': []})
                raise
        self.tasks[run_id] = asyncio.create_task(work())
        return run_id
    async def cancel(self, run_id):
        task = self.tasks.get(run_id)
        if task and not task.done():
            task.cancel(); await asyncio.gather(task, return_exceptions=True)
        current = self.storage.run(run_id)
        if current and current['status'] == 'running':
            current['status'] = 'cancelled'; self.storage.save_run(current)

@pytest.fixture
def env(tmp_path):
    storage = Storage(tmp_path / 'bench.sqlite3')
    vault = Vault(storage, 3600)
    token, session = vault.setup('mock-vault-password')
    profile = vault.encrypt_profile(session, 'mock', KEY, 'chat', 'https://mock.invalid/v1')
    gateway, runner, clock = Gateway(), Runner(storage, None), Clock()
    runner.gateway = gateway; runner.config.profile_id = profile['id']
    service = ScheduleService(storage, runner, vault, gateway=gateway, clock=clock)
    yield storage, vault, session, profile, gateway, runner, clock, service
    asyncio.run(service.shutdown()); storage.close()

def probe_body(profile_id, **changes):
    values = dict(name='探活', kind='probe', profile_id=profile_id, model='mock-model', interval_minutes=60)
    values.update(changes)
    return ScheduleCreateBody(**values)

def create(service, body, session):
    if body.enabled:
        preview = service.preview_create(body, session)
        body.confirmation = ScheduleConfirmation(**{**preview["confirmation"], "accepted": True})
    return service.create(body, session)


async def update(service, schedule_id, body):
    session = service.vault.active_session()
    if body.enabled or (body.interval_minutes is not None and service.storage.schedule(schedule_id)["enabled"]):
        preview = service.preview_update(schedule_id, body, session)
        body.confirmation = ScheduleConfirmation(**{**preview["confirmation"], "accepted": True})
    return await service.update(schedule_id, body, session)


def test_disabled_default_interval_validation_and_no_key_persisted(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service,probe_body(profile['id'], max_results=50), session)
    assert plan['enabled'] is False and plan['next_run_at'] is None
    assert plan['interval_minutes'] == 60 and plan['max_results'] == 50
    assert KEY not in storage.connection.execute('SELECT document FROM schedules').fetchone()[0]
    assert gateway.calls == []
    for bad in ({'interval_minutes': 4}, {'interval_minutes': 10081}, {'interval_minutes': True}, {'max_results': 0}, {'max_results': 201}):
        with pytest.raises(ValueError): probe_body(profile['id'], **bad)
    with pytest.raises(ValueError): ScheduleCreateBody(name='run', kind='run', source_run_id='missing', profile_id=profile['id'], model='mock-model')

async def test_enabled_probe_runs_once_and_reschedules_before_request(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service,probe_body(profile['id'], interval_minutes=15, enabled=True), session)
    service.start()
    clock.advance(60)
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if gateway.calls: break
        assert len(gateway.calls) == 1
        assert gateway.calls[0]['key'] == KEY and gateway.calls[0]['max_tokens'] == 256 and gateway.calls[0]['timeout'] == 60
        saved = storage.schedule(plan['id'])
        assert saved['next_run_at'] == (clock() + timedelta(minutes=15)).isoformat()
        await service.tick(); await service.tick()
        assert len(gateway.calls) == 1
        for _ in range(20):
            await asyncio.sleep(0.01)
            if not service.busy(): break
        clock.advance(15)
        for _ in range(50):
            await asyncio.sleep(0.01)
            if len(gateway.calls) == 2: break
        await service.tick()
        for _ in range(50):
            await asyncio.sleep(0.01)
            if len(gateway.calls) == 2: break
        assert len(gateway.calls) == 2
        history = service.results(plan['id'])
        assert [row['status'] for row in history] == ['passed', 'passed']
        assert all('text' not in row and KEY not in str(row) for row in history)
    finally: await service.shutdown()

async def test_missed_offline_and_locked_do_not_catch_up(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service,probe_body(profile['id'], interval_minutes=5, enabled=True), session)
    doc = storage.schedule(plan['id']); doc['next_run_at'] = (clock() - timedelta(hours=3)).isoformat(); doc['_rev'] += 1; storage.save_schedule(doc, doc['_rev'] - 1)
    service.start()
    try:
        for _ in range(40): await asyncio.sleep(0.01)
        assert gateway.calls == []
        assert [row['status'] for row in service.results(plan['id'])] == ['skipped_offline']
        assert storage.schedule(plan['id'])['next_run_at'] == (clock() + timedelta(minutes=5)).isoformat()
        clock.advance(5); await service.tick()
        assert gateway.calls == []
        assert service.results(plan['id'])[0]['status'] == 'skipped_offline'
        await update(service,plan['id'], ScheduleUpdateBody(enabled=False))
        await update(service,plan['id'], ScheduleUpdateBody(enabled=True))
        vault.lock(session); clock.advance(5); await service.tick()
        assert gateway.calls == [] and service.results(plan['id'])[0]['status'] == 'skipped_locked'
        assert vault.active_session() is None
    finally: await service.shutdown()

async def test_no_overlap_or_burst_after_long_probe(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    gateway.delay = 0.2
    plan = create(service,probe_body(profile['id'], interval_minutes=5, enabled=True), session)
    service.start()
    clock.advance(60)
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if gateway.calls: break
        assert len(gateway.calls) == 1
        for _ in range(7):
            clock.advance(5); await service.tick(); assert len(gateway.calls) == 1
        assert service.busy()
        for _ in range(100):
            await asyncio.sleep(0.01)
            if not service.busy(): break
        await service.tick(); assert len(gateway.calls) == 1
        history = service.results(plan['id'])
        assert history[0]['status'] == 'passed' and sum(row['status'] == 'skipped_busy' for row in history) == 7
    finally: await service.shutdown()

async def test_lock_cancels_running_probe(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    gateway.delay = 5
    plan = create(service,probe_body(profile['id'], enabled=True), session)
    service.start()
    clock.advance(60)
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if gateway.calls: break
        assert len(gateway.calls) == 1
        await service.cancel_owner(session.token_hash); vault.lock(session)
        assert not service.busy() and service.results(plan['id'])[0]['status'] == 'cancelled'
        assert vault.active_session() is None
        await service.tick(); assert len(gateway.calls) == 1
    finally: await service.shutdown()

async def test_run_copies_config_keeps_source_and_limits_history(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    storage.save_run({'id': 'original', 'status': 'completed', 'results': [{'answer': 'preserve'}]})
    original = copy.deepcopy(storage.run('original'))
    plan = create(service,ScheduleCreateBody(name='重测', kind='run', interval_minutes=60, source_run_id='original', enabled=True, max_results=2), session)
    service.start()
    clock.advance(60)
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if service.results(plan['id']): break
        assert len(runner.calls) == 1
        config, owner, source, schedule_id = runner.calls[0]
        assert owner == session.token_hash and source == 'original' and schedule_id == plan['id']
        assert storage.run('original') == original
        assert service.results(plan['id'])[0]['status'] == 'completed'
        assert service.results(plan['id'])[0]['result_counts'] == {'unknown': 1}
        for _ in range(3):
            clock.advance(60); await service.tick()
            for _ in range(50):
                await asyncio.sleep(0.01)
                if not service.busy(): break
        assert len(runner.calls) == 4 and len(service.results(plan['id'])) == 2 and len(storage.runs()) == 5
    finally: await service.shutdown()

async def test_pause_and_delete_cancel_run_but_keep_report(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    gateway.delay = 5
    plan = create(service,ScheduleCreateBody(name='重测', kind='run', interval_minutes=60, source_run_id='missing', enabled=True), session)
    service.start()
    clock.advance(60)
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if service.busy(): break
        paused = await update(service,plan['id'], ScheduleUpdateBody(enabled=False))
        assert not paused['enabled'] and paused['next_run_at'] is None
        assert service.results(plan['id'])[0]['status'] == 'cancelled' and len(storage.runs()) == 1
        await update(service,plan['id'], ScheduleUpdateBody(enabled=True))
        clock.advance(60)
        for _ in range(50):
            await asyncio.sleep(0.01)
            if service.busy(): break
        await service.delete(plan['id'])
        archived = storage.schedule(plan['id'])
        assert archived['deleted_at'] and not archived['enabled'] and archived['next_run_at'] is None
        assert service.results(plan['id'])[0]['status'] == 'cancelled'
        assert len(storage.runs()) == 2
        assert storage.runs()[0]['results'] == []
    finally: await service.shutdown()

async def test_probe_failure_bounded_redacted_and_rescheduled(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    gateway.error = GatewayError('upstream', retryable=True, detail=f'upstream refused {KEY}')
    plan = create(service,probe_body(profile['id'], enabled=True), session)
    service.start()
    clock.advance(60)
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if service.results(plan['id']): break
        result = service.results(plan['id'])[0]
        assert result['status'] == 'failed' and 'upstream refused' in result['error'] and KEY not in result['error']
        assert storage.schedule(plan['id'])['enabled'] is True
        assert storage.schedule(plan['id'])['next_run_at'] == (clock() + timedelta(minutes=60)).isoformat()
    finally: await service.shutdown()


def test_in_use_checks_probe_and_run_config_profiles(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    assert service.in_use(profile["id"]) is False
    probe = create(service,probe_body(profile["id"]), session)
    assert service.in_use(profile["id"]) is True
    service.storage.delete_schedule(probe["id"])
    assert service.in_use(profile["id"]) is False
    create(service,ScheduleCreateBody(name="重测", kind="run", interval_minutes=60, source_run_id="old"), session)
    assert service.in_use(profile["id"]) is True


async def test_enabled_run_creation_rejects_over_budget_config(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    runner.preview = lambda config: (_ for _ in ()).throw(ValueError("单轮最多 240 次预计请求"))
    with pytest.raises(ValueError, match="240"):
        create(service,ScheduleCreateBody(name="重测", kind="run", interval_minutes=60, source_run_id="old", enabled=True), session)
    assert service.list() == []
    plan = create(service,ScheduleCreateBody(name="重测", kind="run", interval_minutes=60, source_run_id="old"), session)
    assert plan["enabled"] is False and plan["next_run_at"] is None


async def test_manual_probe_counts_as_busy_and_due_schedule_skips(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service,probe_body(profile['id'], enabled=True), session)
    service.start()
    clock.advance(60)
    service.begin_manual_probe()
    try:
        assert service.busy() is True
        await service.tick()
        assert gateway.calls == []
        assert service.results(plan['id'])[0]['status'] == 'skipped_busy'
        assert storage.schedule(plan['id'])['next_run_at'] == (clock() + timedelta(minutes=60)).isoformat()
    finally:
        service.end_manual_probe()
    assert service.busy() is False
    clock.advance(60)
    try:
        await service.tick()
        for _ in range(50):
            await asyncio.sleep(0.01)
            if gateway.calls: break
        assert len(gateway.calls) == 1
    finally:
        await service.shutdown()


async def test_rename_and_increased_history_do_not_cancel_running_plan(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    gateway.delay = 5
    plan = create(service,probe_body(profile['id'], max_results=50, enabled=True), session)
    service.start()
    clock.advance(60)
    try:
        for _ in range(50):
            await asyncio.sleep(0.01)
            if gateway.calls: break
        assert gateway.calls and service.busy()
        renamed = await update(service,plan['id'], ScheduleUpdateBody(name='新名字'))
        assert renamed['name'] == '新名字' and service.busy()
        expanded = await update(service,plan['id'], ScheduleUpdateBody(max_results=60))
        assert expanded['max_results'] == 60 and service.busy()
        for _ in range(80):
            await asyncio.sleep(0.1)
            if not service.busy(): break
        assert service.results(plan['id'])[0]['status'] == 'passed'
        assert len(gateway.calls) == 1
    finally:
        await service.shutdown()



def test_busy_safe_outside_running_event_loop(env):
    """busy()/executing() 不应在无事件循环的同步上下文里抛 RuntimeError。"""
    storage, vault, session, profile, gateway, runner, clock, service = env
    assert service.busy() is False
    assert service.executing() is False
    service.begin_manual_probe()
    assert service.busy() is True and service.executing() is False
    service.end_manual_probe()
    assert service.busy() is False


def test_update_cas_conflict_is_not_reported_as_missing(env, monkeypatch):
    """CAS 连续失败时提示冲突/稍后重试，不能误报“定时计划不存在”。"""
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service,probe_body(profile['id']), session)
    calls = {"n": 0}
    original = storage.save_schedule

    def always_conflict(doc, expected_revision=None):
        calls["n"] += 1
        return False

    monkeypatch.setattr(storage, "save_schedule", always_conflict)
    with pytest.raises(ValueError, match="冲突"):
        asyncio.run(service.update(plan['id'], ScheduleUpdateBody(name="新名字")))
    assert calls["n"] == 8 and storage.schedule(plan['id'])["name"] == plan["name"]
    monkeypatch.setattr(storage, "save_schedule", original)


def test_enabled_plan_requires_explicit_matching_confirmation(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    body = probe_body(profile["id"], enabled=True)
    with pytest.raises(ValueError, match="明确确认"):
        service.create(body, session)
    preview = service.preview_create(body, session)
    body.confirmation = ScheduleConfirmation(**preview["confirmation"])
    with pytest.raises(ValueError, match="明确确认"):
        service.create(body, session)
    body.confirmation = ScheduleConfirmation(**{**preview["confirmation"], "accepted": True, "worst_requests": 2})
    with pytest.raises(ValueError, match="重新预览"):
        service.create(body, session)
    assert service.list() == [] and gateway.calls == []


async def test_interval_change_while_enabled_requires_fresh_confirmation(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service, probe_body(profile["id"], enabled=True), session)
    with pytest.raises(ValueError, match="明确确认"):
        await service.update(plan["id"], ScheduleUpdateBody(interval_minutes=30), session)
    preview = service.preview_update(plan["id"], ScheduleUpdateBody(interval_minutes=30), session)
    stale = ScheduleConfirmation(**{**preview["confirmation"], "accepted": True, "interval_minutes": 60})
    with pytest.raises(ValueError, match="重新预览"):
        await service.update(plan["id"], ScheduleUpdateBody(interval_minutes=30, confirmation=stale), session)
    changed = await update(service, plan["id"], ScheduleUpdateBody(interval_minutes=30))
    assert changed["interval_minutes"] == 30 and changed["enabled"] is True


async def test_archived_plan_keeps_history_and_releases_profile_reference(env):
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service, probe_body(profile["id"]), session)
    service._finish(plan["id"], service._entry(clock(), "passed", total_ms=42))
    await service.delete(plan["id"])
    archived = service.get(plan["id"])
    assert archived["deleted_at"] and service.results(plan["id"])[0]["status"] == "passed"
    assert service.in_use(profile["id"]) is False
    assert service._wait_seconds() == 30.0
    with pytest.raises(ValueError, match="不存在"):
        await service.update(plan["id"], ScheduleUpdateBody(name="不能编辑"), session)


async def test_internal_schedule_error_is_not_persisted_with_exception_text(env, monkeypatch):
    storage, vault, session, profile, gateway, runner, clock, service = env
    plan = create(service, probe_body(profile["id"]), session)
    def fail(*args):
        raise RuntimeError("sk-internal-schedule-secret Cookie=private")
    monkeypatch.setattr(vault, "decrypt_profile", fail)
    await service._execute_claimed(storage.schedule(plan["id"]), session)
    entry = storage.schedule(plan["id"])["history"][-1]
    assert entry["status"] == "failed" and entry["error"] == "内部处理失败；详情见本地诊断日志"
    assert "sk-internal-schedule-secret" not in storage.connection.execute("SELECT document FROM schedules WHERE id=?", (plan["id"],)).fetchone()[0]
