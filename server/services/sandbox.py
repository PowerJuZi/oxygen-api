"""实例沙盒（每个纳管账号一套隔离环境）。

设计目标：降低多号共用同一出口 / 设备特征而被平台关联、降权的风险，同时
**不改变号池的选号与换号重试逻辑**——请求仍由号池统一调度，只是每个账号带
自己的「环境包」：

* 独立目录：`data/sandboxes/<key>/profile.json`
* 独立出口：开启后，未手动绑定线路的账号按线路池顺序轮流分配一条独立线路
  （写入账号文件既有的 `proxy` 字段，上游按它走专属 transport；无线路池时
  仅做逻辑隔离，不会报错）。关闭时把「沙盒分配的」线路解绑，手动绑定不动。
* 独立设备特征：上游会按 uid 稳定派生互不相同的 X-Machine-ID / X-Session-ID
  （见 upstream `deriveAccountStableID`）；沙盒在 profile 里把这两个标识与
  uid 一起登记下来，便于核对每个号确实各自独立。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path

from .. import config
from . import proxyroutes

logger = logging.getLogger('workbuddy.sandbox')

STATE_FILE = config.DATA_DIR / 'sandbox.json'
SANDBOX_ROOT = config.DATA_DIR / 'sandboxes'


# ------------------------------------------------------------------ 状态读写

def _now() -> int:
    return int(time.time())


def _load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            data.setdefault('enabled', False)
            data.setdefault('accounts', {})
            if not isinstance(data.get('accounts'), dict):
                data['accounts'] = {}
            return data
    except FileNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning('sandbox state unreadable: %s', exc)
    return {'enabled': False, 'updated_at': 0, 'accounts': {}}


def _save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state['updated_at'] = _now()
    tmp = STATE_FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, STATE_FILE)


def is_enabled() -> bool:
    return bool(_load_state().get('enabled'))


# ------------------------------------------------------------------ 小工具

def _safe_key(uid: str, filename: str) -> str:
    raw = (uid or '').strip() or Path(filename).stem
    key = re.sub(r'[^A-Za-z0-9_.-]+', '_', raw).strip('._') or 'account'
    return key[:64]


def derive_stable_id(uid: str, purpose: str) -> str:
    """与上游 deriveAccountStableID 同算法（sha256("wb2a:"+purpose+":"+uid)[:36]）。"""
    return hashlib.sha256(('wb2a:' + purpose + ':' + uid).encode('utf-8')).hexdigest()[:36]


def _mask_uid(uid: str) -> str:
    return (uid[:6] + '…' + uid[-4:]) if len(uid) > 12 else (uid or '—')


def _route_pool() -> list[str]:
    """可用的命名出口线路（只取启用中的）。"""
    try:
        names = sorted(proxyroutes.routes().keys())
    except Exception as exc:  # noqa: BLE001
        logger.warning('sandbox read proxy routes failed: %s', exc)
        return []
    try:
        enabled = config.proxy_route_enabled()
    except Exception:  # noqa: BLE001
        enabled = {}
    return [n for n in names if enabled.get(n, True)]


def _accounts(directory: Path) -> list[dict]:
    from . import wb2api

    try:
        rows = wb2api.list_auth_accounts(directory)
    except FileNotFoundError:
        return []
    except Exception as exc:  # noqa: BLE001
        logger.warning('sandbox list accounts failed: %s', exc)
        return []
    out = [a for a in rows if isinstance(a, dict) and a.get('file')]
    out.sort(key=lambda a: (str(a.get('uid') or ''), str(a.get('file') or '')))
    return out


# ------------------------------------------------------------------ 核心同步

def sync(auth_dir: Path | None = None, *, apply_routes: bool | None = None) -> dict:
    """按当前账号目录重建沙盒视图：建目录、写 profile、给未绑线路的号分配线路。

    apply_routes 缺省跟随 enabled 状态；关闭状态下只登记、不绑线路。
    """
    directory = Path(auth_dir) if auth_dir else Path(config.AUTH_DIR)
    state = _load_state()
    enabled = bool(state.get('enabled'))
    if apply_routes is None:
        apply_routes = enabled

    accounts = _accounts(directory)
    pool = _route_pool()
    known: dict = dict(state.get('accounts') or {})
    by_uid = {str(v.get('uid')): v for v in known.values() if v.get('uid')}

    # 各线路当前承载的账号数：新入盒账号优先分给最空闲的一条（并列时按线路池顺序），
    # 这样无论一次同步多少个号，分布都是均匀的，不会全堆到第一条线路上。
    route_counts: dict[str, int] = {r: 0 for r in pool}
    for a in accounts:
        pxy = str(a.get('proxy') or '')
        if pxy in route_counts:
            route_counts[pxy] += 1

    new_map: dict = {}
    dirty = False
    route_changed = 0

    for a in accounts:
        fname = str(a.get('file'))
        uid = str(a.get('uid') or '')
        key = _safe_key(uid, fname)
        prev = known.get(key) or (by_uid.get(uid) if uid else None)
        if key in new_map and prev is not None and prev.get('key') != key:
            prev = None
        current_proxy = str(a.get('proxy') or '')
        now = _now()
        created_at = int(prev.get('created_at') or now) if prev else now
        route = str(prev.get('route') or '') if prev else ''
        route_source = str(prev.get('route_source') or ('auto' if route else '')) if prev else ''

        # 手动改过线路（当前绑定与沙盒记录不一致且非空）：以现值为准，尊重人工选择
        manual = bool(current_proxy) and current_proxy != route
        if manual:
            route = current_proxy
            route_source = 'manual'

        if apply_routes:
            if not current_proxy and route:
                # 之前由沙盒分配的线路被解绑了（或线路表重载后丢失）：尝试重新绑定
                if route in pool:
                    try:
                        proxyroutes.set_binding(route, [fname], auth_dir=directory, bound=True)
                        current_proxy = route
                        route_changed += 1
                        route_source = route_source or 'auto'
                    except Exception as exc:  # noqa: BLE001
                        logger.warning('sandbox rebind route failed for %s: %s', fname, exc)
                else:
                    route = ''
                    route_source = ''
            if not current_proxy:
                if pool:
                    route = min(pool, key=lambda r: (route_counts.get(r, 0), pool.index(r)))
                    try:
                        proxyroutes.set_binding(route, [fname], auth_dir=directory, bound=True)
                        current_proxy = route
                        route_changed += 1
                        route_source = 'auto'
                        route_counts[route] = route_counts.get(route, 0) + 1
                    except Exception as exc:  # noqa: BLE001
                        logger.warning('sandbox bind route failed for %s: %s', fname, exc)
                        route = ''
                        route_source = ''
                elif not route:
                    route_source = ''

        entry = {
            'key': key,
            'uid': uid,
            'file': fname,
            'nickname': str(a.get('nickname') or '未命名'),
            'route': route,
            'route_source': route_source,
            'machine_id': derive_stable_id(uid, 'machine') if uid else '',
            'session_id': derive_stable_id(uid, 'session') if uid else '',
            'sandbox_dir': str(SANDBOX_ROOT / key),
            'created_at': created_at,
            'updated_at': now,
            'enabled': enabled,
            'proxy_bound': bool(current_proxy),
        }
        prev_core = None
        if prev:
            prev_core = (prev.get('file'), prev.get('nickname'), prev.get('route'), prev.get('route_source'),
                         bool(prev.get('enabled')), bool(prev.get('proxy_bound')), prev.get('uid'))
        cur_core = (entry['file'], entry['nickname'], entry['route'], entry['route_source'],
                    entry['enabled'], entry['proxy_bound'], entry['uid'])
        if prev_core != cur_core:
            dirty = True
        else:
            entry['created_at'] = created_at
            entry['updated_at'] = int(prev.get('updated_at') or now)
        new_map[key] = entry

        if enabled:
            sdir = SANDBOX_ROOT / key
            profile_path = sdir / 'profile.json'
            try:
                sdir.mkdir(parents=True, exist_ok=True)
                profile = dict(entry)
                profile['note'] = ('每账号实例沙盒：独立目录 / 独立出口线路（如已配置或分配） / '
                                   '上游按 uid 稳定派生的 X-Machine-ID 与 X-Session-ID；号池选号与换号重试不受影响。')
                text = json.dumps(profile, ensure_ascii=False, indent=2)
                if prev_core != cur_core or not profile_path.is_file() \
                        or profile_path.read_text(encoding='utf-8') != text:
                    profile_path.write_text(text, encoding='utf-8')
            except OSError as exc:  # noqa: BLE001
                logger.warning('sandbox profile write failed (%s): %s', key, exc)

    removed = [k for k in known if k not in new_map]
    if removed:
        dirty = True
    if dirty or state.get('accounts') != new_map:
        state['accounts'] = new_map
        _save_state(state)
    elif enabled:
        pass

    return {
        'enabled': enabled,
        'updated_at': int(state.get('updated_at') or 0),
        'auth_dir': str(directory),
        'routes': pool,
        'changed': route_changed,
        'removed': removed,
        'accounts': [_public(e) for e in new_map.values()],
    }


def _public(entry: dict) -> dict:
    out = dict(entry)
    out['uid_short'] = _mask_uid(str(entry.get('uid') or ''))
    out['sandbox_dir_display'] = str(Path('data') / 'sandboxes' / str(entry.get('key') or ''))
    return out


def set_enabled(enabled: bool, auth_dir: Path | None = None) -> dict:
    """开关沙盒。开启即同步；关闭时解绑由沙盒分配的线路（手动绑定的保留）。"""
    directory = Path(auth_dir) if auth_dir else Path(config.AUTH_DIR)
    state = _load_state()
    if enabled:
        state['enabled'] = True
        _save_state(state)
        return sync(directory, apply_routes=True)

    accounts = {str(a.get('file')): a for a in _accounts(directory)}
    unbound = 0
    for entry in (state.get('accounts') or {}).values():
        route = str(entry.get('route') or '')
        if str(entry.get('route_source') or '') == 'manual':
            continue
        acc = accounts.get(str(entry.get('file') or ''))
        if route and acc is not None and str(acc.get('proxy') or '') == route:
            try:
                proxyroutes.set_binding(route, [str(entry.get('file'))], auth_dir=directory, bound=False)
                unbound += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning('sandbox unbind failed (%s): %s', entry.get('file'), exc)
    state['enabled'] = False
    _save_state(state)
    res = sync(directory, apply_routes=False)
    res['changed'] = unbound
    # 关闭后把 profile 里的 enabled 标记刷新（保留目录与历史）
    for entry in (state.get('accounts') or {}).values():
        p = SANDBOX_ROOT / str(entry.get('key') or '') / 'profile.json'
        try:
            if p.is_file():
                data = json.loads(p.read_text(encoding='utf-8'))
                if isinstance(data, dict) and data.get('enabled'):
                    data['enabled'] = False
                    data['updated_at'] = _now()
                    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception:  # noqa: BLE001
            continue
    return res


def auto_sync_if_enabled(auth_dir: Path | None = None) -> None:
    """账号列表读取时调用：沙盒开启状态下，新纳管账号自动补齐沙盒与线路。"""
    try:
        if not is_enabled():
            return
        sync(auth_dir, apply_routes=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning('sandbox auto sync failed: %s', exc)
