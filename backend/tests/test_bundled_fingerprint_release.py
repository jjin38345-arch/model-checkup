import hashlib, json
from pathlib import Path
import asyncio
from unittest.mock import Mock
import pytest
import app.fingerprint_updates as updates
from vendor.modeltrace.validation import BUNDLED_BANK, BUNDLED_COMMIT, BUNDLED_SHA256, CODE_COMMIT, validated_bank
from app.dubias_store import BUNDLED_DIR

def test_bundled_modeltrace_commit_and_provenance_consistency(tmp_path, monkeypatch):
    raw = BUNDLED_BANK.read_bytes()
    bank = validated_bank(raw)
    assert len(bank['models']) == 23
    store = updates.FingerprintStore(tmp_path)
    snapshot = store.snapshot()
    assert snapshot['data_commit'] == BUNDLED_COMMIT
    assert snapshot['code_commit'] == CODE_COMMIT
    assert snapshot['sha256'] == hashlib.sha256(raw).hexdigest()
    provenance = json.loads((BUNDLED_BANK.parent.parent / 'provenance.json').read_text('utf-8'))
    assert provenance['bundled_data_commit'] == BUNDLED_COMMIT
    assert provenance['code_commit'] == CODE_COMMIT
    # Simulate GitHub returning the same upstream data commit as bundled: must report current (no false update prompt).
    metadata = {'type': 'file', 'path': updates.DATA_PATH, 'encoding': 'none', 'content': '', 'sha': updates._git_blob_sha(raw), 'size': len(raw)}
    monkeypatch.setattr(updates, '_fetch', Mock(side_effect=[json.dumps([{'sha': BUNDLED_COMMIT}]).encode(), json.dumps(metadata).encode()]))
    checked = asyncio.run(store.check())
    assert checked['status'] == 'current' and checked['available'] is False
    # The bundled version ID matches the data commit and content checksum
    assert store.status()['active'] == f'mt-{BUNDLED_COMMIT}-{snapshot["sha256"]}'

def test_bundled_dubias_data_built_at_and_provenance_match():
    bundle = json.loads((BUNDLED_DIR / 'bundle.json').read_text('utf-8'))
    provenance = json.loads((BUNDLED_DIR.parent / 'provenance.json').read_text('utf-8'))
    assert provenance['data_built_at'] == bundle['built_at']
    assert provenance['data_commit'] == '10d6bf291a03424066f7e6fa6854f51d58600371'
    assert provenance['files']['data/shared_detector.bin']['vendored_sha256'] == bundle['files']['shared_detector.bin']['sha256']
    assert provenance['code_commit'] == '103600fbfaab6fc03487810d52a11ab918a3ee0b'
    assert len(bundle['models']) == 90 and len({m['family'] for m in bundle['models']}) == 17
    fams = {m['family'] for m in bundle['models']}
    assert 'mistral' in fams
    ids = {m['id'] for m in bundle['models']}
    for added in ('claude-opus-5.6', 'claude-sonnet-5.6', 'kimi-k3.2-flash', 'mistral-5-flash', 'mistral-5-nano', 'hy4.1-flash'):
        assert added in ids

@pytest.mark.skipif(not (Path(__file__).resolve().parents[2] / 'README.md').is_file(), reason='README.md is not present in this runtime layout')
def test_readme_model_table_matches_bundled_dubias_exactly():
    root = Path(__file__).resolve().parents[2]
    readme = (root / 'README.md').read_text('utf-8')
    section = readme[readme.index('## 支持检测的模型'):readme.index('## 截图')]
    assert '共 17 个家族、90 个模型' in section and '2026-12-27 版' in section
    assert '23 个模型' in section and '22 个模型' not in section
    bundle = json.loads((BUNDLED_DIR / 'bundle.json').read_text('utf-8'))
    mentioned = []
    for model in bundle['models']:
        token = f"`{model['id']}`"
        assert token in section, f"README missing {model['id']}"
        mentioned.append(model['id'])
    # Table counts sum to 90 and each family row count matches
    table_part = section[section.index('| 家族 | 数量 |'):section.index('<details>')]
    rows = [l for l in table_part.splitlines() if l.startswith('| ') and not l.startswith('| 家族') and not l.startswith('|---')]
    assert len(rows) == 17
    counts = [int(l.split('|')[2].strip()) for l in rows]
    assert sum(counts) == 90
    # Every model ID appears exactly once across table + folded list, in its declared family section.
    import re
    table_and_fold = section[section.index('| 家族 | 数量 |'):section.index('- 参考库可以在')]
    tokens = re.findall(r"`([a-zA-Z0-9._-]+)`", table_and_fold)
    assert sorted(tokens) == sorted(mentioned) and len(tokens) == 90
    from collections import defaultdict
    actual_by_family = defaultdict(set)
    for model in bundle['models']:
        actual_by_family[model['family_name']].add(model['id'])
    for line in rows:
        cells = [cell.strip() for cell in line.split('|')[1:-1]]
        fam_label, count_str, models_str = cells
        fam_short = fam_label.split('（')[0]
        row_ids = set(re.findall(r"`([a-zA-Z0-9._-]+)`", models_str))
        # Determine family key via labels map from row label
        key_map = {'GPT':'gpt','Claude':'claude','Gemini':'gemini','DeepSeek':'deepseek','Qwen':'qwen','GLM':'glm','Kimi':'kimi','MiMo':'mimo','Muse':'muse','Hunyuan':'hunyuan','Seed':'seed','Step':'step','MiniMax':'minimax','Grok':'grok','SWE':'swe','Amazon Ergo':'ergo','Mistral':'mistral'}
        fam_key = key_map[fam_short]
        expected_fam_ids = {m['id'] for m in bundle['models'] if m['family'] == fam_key}
        assert int(count_str) == len(expected_fam_ids)
        assert row_ids <= expected_fam_ids
    labels_to_key = {m['family_name']: m['family'] for m in bundle['models']}
    labels_to_key.update({'Qwen（通义千问）': 'qwen', 'GLM（智谱）': 'glm', 'Kimi（月之暗面）': 'kimi', 'MiMo（小米）': 'mimo', 'Hunyuan（混元）': 'hunyuan', 'Seed（字节跳动）': 'seed', 'Step（阶跃）': 'step'})
    for line in section[section.index('<details>'):section.index('</details>')].splitlines():
        if line.startswith('- **'):
            fam_short = line.split('**')[1]
            matched_key = next((fam_key for full_name, fam_key in labels_to_key.items() if full_name.split('（')[0] == fam_short or full_name == fam_short), None)
            assert matched_key is not None, f'Unknown family label in README fold: {fam_short}'
            expected_fam_ids = {m['id'] for m in bundle['models'] if m['family'] == matched_key}
            fold_ids = set(re.findall(r"`([a-zA-Z0-9._-]+)`", line))
            assert fold_ids <= expected_fam_ids

def test_old_bundled_active_switches_to_new_bundled_but_user_picked_stays(tmp_path, monkeypatch):
    # Simulate an older program's initial bundled install (origin='bundled', old commit + old sha).
    old_bytes = BUNDLED_BANK.read_bytes()
    import app.fingerprint_updates as fu
    legacy_dir = tmp_path / 'legacy-store'
    s1 = fu.FingerprintStore(legacy_dir)
    # Write a legacy 'bundled' manifest with a distinct sha that passes _manifest structure and bank validation (revised bank)
    bank_obj = json.loads(old_bytes)
    bank_obj['source_scope'] = bank_obj['source_scope'] + ' legacy-bundled'
    raw_old = json.dumps(bank_obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    legacy_version = s1._install(raw_old, '09a0ae5009d943aa6cb5dd3c914b83b7e70826ac', 'github', activate=False)
    # Change manifest origin to 'bundled' (same sha) to represent an old bundled default
    mdir = legacy_dir / 'fingerprints' / 'versions' / legacy_version
    manifest = json.loads((mdir / 'manifest.json').read_text('utf-8'))
    manifest['origin'] = 'bundled'
    manifest['id'] = f"mt-09a0ae5009d943aa6cb5dd3c914b83b7e70826ac-{hashlib.sha256(raw_old).hexdigest()}"
    new_legacy_dir = mdir.parent / manifest['id']
    (mdir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
    mdir.rename(new_legacy_dir)
    s1._write_pointer({'active': manifest['id'], 'previous': None})
    # Now open store with program upgrade: should switch to current bundled default and keep old version
    s2 = fu.FingerprintStore(legacy_dir)
    status = s2.status()
    assert status['active'] == f'mt-{BUNDLED_COMMIT}-{BUNDLED_SHA256}'
    assert manifest['id'] in [v['id'] for v in status['versions']]  # old kept for rollback
    assert json.loads(s2.pointer.read_text('utf-8'))['previous'] == manifest['id']
    # Re-opening keeps new bundled (idempotent)
    assert fu.FingerprintStore(legacy_dir).status()['active'] == status['active']
    # User manually switches back to the old bundled version: restart must respect user's choice
    s3 = fu.FingerprintStore(legacy_dir)
    s3.rollback(manifest['id'])
    assert fu.FingerprintStore(legacy_dir).status()['active'] == manifest['id']

def test_user_online_version_is_never_auto_replaced_on_program_upgrade(tmp_path):
    import app.fingerprint_updates as fu
    s1 = fu.FingerprintStore(tmp_path)
    bank_obj = json.loads(BUNDLED_BANK.read_bytes())
    bank_obj['source_scope'] = bank_obj['source_scope'] + ' user-online'
    raw_online = json.dumps(bank_obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    online_version = s1._install(raw_online, 'b' * 40, 'github', activate=True)
    s2 = fu.FingerprintStore(tmp_path)
    assert s2.status()['active'] == online_version
    assert s2.snapshot()['data_commit'] == 'b' * 40


def test_bundled_follow_reuses_existing_online_dir_and_tolerates_corrupt_marker(tmp_path, monkeypatch):
    import app.fingerprint_updates as fu
    # Case A: existing online copy with the exact new bundled commit + sha in version dir (origin='github').
    online_version = f"mt-{BUNDLED_COMMIT}-{BUNDLED_SHA256}"
    s = fu.FingerprintStore(tmp_path / 'a')
    # Force an online-origin manifest for the same bytes via _install(origin='github') and set active to another version, then remove marker
    s._install(BUNDLED_BANK.read_bytes(), BUNDLED_COMMIT, 'github', activate=False)
    assert (tmp_path / 'a' / 'fingerprints' / 'versions' / online_version / 'manifest.json').is_file()
    # Corrupt marker JSON -> store still initializes and stays on current active
    (tmp_path / 'a' / 'fingerprints' / 'bundled-followed.json').write_text('{bad json', encoding='utf-8')
    s2 = fu.FingerprintStore(tmp_path / 'a')
    assert s2.status()['active']
    # Marker write raising OSError during switch must not break startup
    legacy = tmp_path / 'b'
    s3 = fu.FingerprintStore(legacy)
    bank_obj = json.loads(BUNDLED_BANK.read_bytes())
    bank_obj['source_scope'] = bank_obj['source_scope'] + ' legacy-b2'
    raw_old = json.dumps(bank_obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    vid = s3._install(raw_old, CODE_COMMIT, 'github', activate=False)
    mdir = legacy / 'fingerprints' / 'versions' / vid
    m = json.loads((mdir / 'manifest.json').read_text('utf-8'))
    m['origin'] = 'bundled'
    new_id = f"mt-{CODE_COMMIT}-{hashlib.sha256(raw_old).hexdigest()}"
    m['id'] = new_id
    (mdir / 'manifest.json').write_text(json.dumps(m, ensure_ascii=False), encoding='utf-8')
    mdir.rename(mdir.parent / new_id)
    s3._write_pointer({'active': new_id, 'previous': None})
    real_os_replace = fu.os.replace
    def failing_marker_replace(src, dst):
        if str(dst).endswith('bundled-followed.json'):
            raise PermissionError('antivirus lock')
        return real_os_replace(src, dst)
    monkeypatch.setattr(fu.os, 'replace', failing_marker_replace)
    s4 = fu.FingerprintStore(legacy)
    assert s4.status()['active'] != new_id  # switched successfully, marker failure did not abort


def test_bundled_follow_install_failure_keeps_old_active_and_still_starts(tmp_path, monkeypatch):
    import app.fingerprint_updates as fu
    root = tmp_path / 'c'
    s = fu.FingerprintStore(root)
    bank_obj = json.loads(BUNDLED_BANK.read_bytes())
    bank_obj['source_scope'] = bank_obj['source_scope'] + ' legacy-c'
    raw_old = json.dumps(bank_obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    vid = s._install(raw_old, CODE_COMMIT, 'github', activate=False)
    mdir = root / 'fingerprints' / 'versions' / vid
    m = json.loads((mdir / 'manifest.json').read_text('utf-8'))
    m['origin'] = 'bundled'
    new_id = f"mt-{CODE_COMMIT}-{hashlib.sha256(raw_old).hexdigest()}"
    m['id'] = new_id
    (mdir / 'manifest.json').write_text(json.dumps(m, ensure_ascii=False), encoding='utf-8')
    mdir.rename(mdir.parent / new_id)
    s._write_pointer({'active': new_id, 'previous': None})
    monkeypatch.setattr(fu.FingerprintStore, '_install', _raise_oserror)
    s2 = fu.FingerprintStore(root)
    assert s2.status()['active'] == new_id

def _raise_oserror(*args, **kwargs):
    raise OSError('disk full')
