"""Event-timeline metrics (feeding / disturbance) added in 1.3.

Event CSV columns: event,start_s,end_s; optional fish_id, session_id,
x_m, y_m, radius_m (feeding zone centre and radius).
"""
from __future__ import annotations
import math
import pathlib
import numpy as np
import pandas as pd

EVENT_RULES = [
    {'id': 'F03', 'name': '首次进入投喂区潜伏期', 'unit': 's', 'direction': '反向',
     'weight': 3, 'low': 0, 'high': 600, 'dimension': '摄食积极性',
     'note': '从投喂开始到首次进入投喂区的时长；越短表示摄食启动越积极。',
     'references': 'Øverli 等 2007；Castanheira 等 2017'},
    {'id': 'F06', 'name': '投喂时段投喂区停留比例', 'unit': '%', 'direction': '正向',
     'weight': 3, 'low': 0, 'high': 100, 'dimension': '摄食积极性',
     'note': '投喂时段内在投喂区内的时间占投喂窗口的比例。',
     'references': 'Øverli 等 2007；Castanheira 等 2017'},
    {'id': 'R07', 'name': '惊扰后恢复基线活动时间', 'unit': 's', 'direction': '反向',
     'weight': 3, 'low': 0, 'high': 900, 'dimension': '应激反应与恢复',
     'note': '惊扰结束后，速度持续回到惊扰前基线水平所需时间。',
     'references': 'Øverli 等 2007；Castanheira 等 2017'},
    {'id': 'R03', 'name': '惊扰后初始反应幅度', 'unit': 'm/s', 'direction': '正向',
     'weight': 0, 'low': 0, 'high': 1, 'dimension': '应激反应与恢复',
     'note': '观察项，暂不计分：惊扰后短时最大速度相对基线的增量。',
     'references': 'Øverli 等 2007；Castanheira 等 2017'},
    {'id': 'R12', 'name': '惊扰前后空间位置变化', 'unit': 'm', 'direction': '正向',
     'weight': 0, 'low': 0, 'high': 2, 'dimension': '应激反应与恢复',
     'note': '观察项，暂不计分：惊扰前后平均位置的距离。',
     'references': 'Øverli 等 2007；Castanheira 等 2017'},
]

CHASE_RULES = [
    {'id': 'A05', 'name': '追逐频率', 'unit': '次/min', 'weight': 1, 'low': None, 'high': None,
     'direction': '正向', 'dimension': '攻击性',
     'note': '人工核验的追逐次数除以该鱼有效标注时长（分钟）。', 'references': ''},
    {'id': 'A05N', 'name': '追逐次数', 'unit': '次', 'weight': 0, 'low': None, 'high': None,
     'direction': '正向', 'dimension': '攻击性',
     'note': '仅统计人工标注的追逐发起者。', 'references': ''},
    {'id': 'A06', 'name': '追逐累计时长', 'unit': 's', 'weight': 0, 'low': None, 'high': None,
     'direction': '正向', 'dimension': '攻击性',
     'note': '各追逐事件的起止时间差之和。', 'references': ''},
    {'id': 'A00', 'name': '追逐观察时长', 'unit': 's', 'weight': 0, 'low': None, 'high': None,
     'direction': '正向', 'dimension': '攻击性',
     'note': '人工完成逐鱼判读的窗口合计时长。', 'references': ''},
]
CHASE_TYPES = {'chase', 'chase_observation'}


def active_rule_ids(present):
    return {r['id'] for r in EVENT_RULES if
            (r['id'].startswith('F') and 'feeding' in present)
            or (r['id'].startswith('R') and 'disturbance' in present)
            } | ({r['id'] for r in CHASE_RULES} if present & CHASE_TYPES else set())

ALIASES = {'事件': 'event', '类型': 'event', 'event_type': 'event', 'event_name': 'event',
           '开始_s': 'start_s', '开始秒': 'start_s', 'start': 'start_s', 't0_s': 'start_s',
           '结束_s': 'end_s', '结束秒': 'end_s', 'end': 'end_s', 't1_s': 'end_s',
           '鱼编号': 'fish_id', '鱼ID': 'fish_id', 'x': 'x_m', 'y': 'y_m', 'X': 'x_m', 'Y': 'y_m',
           '半径': 'radius_m', 'radius': 'radius_m', '目标鱼编号': 'target_fish_id'}
FEEDING = {'feeding', 'feed', '投喂', '摄食', '喂食'}
FEEDING_FEED = {'投喂', '饲料', '食物'}
DISTURB = {'disturbance', 'startle', 'shock', '惊扰', '干扰', '惊吓', '应激'}


def read_csv(path):
    error = None
    for enc in ['utf-8-sig', 'gb18030']:
        try:
            return pd.read_csv(path, encoding=enc, dtype={'fish_id': 'string', 'session_id': 'string',
                                                          'target_fish_id': 'string'})
        except UnicodeDecodeError as exc:
            error = exc
    raise ValueError(f'无法识别事件时间表编码：{path}') from error


def normalize_event(v):
    s = str(v).strip().lower()
    if s in {'chase', '追逐'}:
        return 'chase'
    if s in {'chase_observation', '追逐观察'}:
        return 'chase_observation'
    if s in FEEDING or s in FEEDING_FEED or 'feed' in s or '投喂' in s:
        return 'feeding'
    if s in DISTURB or 'disturb' in s or 'startle' in s or '惊扰' in s or '干扰' in s:
        return 'disturbance'
    return ''


def load_events(path, ids, cfg):
    d = read_csv(path)
    d.columns = d.columns.str.strip()
    d = d.rename(columns={a: b for a, b in ALIASES.items() if a in d and b not in d})
    if 'start_s' not in d or 'end_s' not in d:
        raise ValueError('事件时间表必须包含 start_s 与 end_s 两列，单位为秒。')
    if 'event' not in d:
        raise ValueError('事件时间表必须包含 event 列。')
    raw_events = d['event']
    d['event'] = raw_events.map(normalize_event)
    if (d['event'] == '').any():
        bad = sorted({str(x) for x in raw_events[d['event'] == '']})
        raise ValueError(f'无法识别的事件类型：{", ".join(bad)}。请使用投喂、惊扰、追逐观察或追逐。')
    if 'session_id' in d:
        d['session_id'] = d['session_id'].str.strip().replace('', pd.NA)
        if 'fish_id' in d:
            scoped = d['session_id'].notna() & d['fish_id'].notna()
            d.loc[scoped, 'fish_id'] = d.loc[scoped, 'session_id'] + '::' + d.loc[scoped, 'fish_id'].str.strip()
        else:
            d['fish_id'] = pd.NA
    if 'fish_id' in d:
        d['fish_id'] = d['fish_id'].astype('string').str.strip()
        invalid = d['fish_id'].dropna()[~d['fish_id'].dropna().isin(ids)]
        if len(invalid):
            raise ValueError(f'事件表中的鱼编号不在轨迹中：{invalid.iloc[0]}')
    else:
        d['fish_id'] = pd.NA
    if 'target_fish_id' in d:
        d['target_fish_id'] = d['target_fish_id'].astype('string').str.strip().replace('', pd.NA)
        if 'session_id' in d:
            scoped = d.session_id.notna() & d.target_fish_id.notna()
            d.loc[scoped, 'target_fish_id'] = d.loc[scoped, 'session_id'] + '::' + d.loc[scoped, 'target_fish_id']
    elif d.event.isin(CHASE_TYPES).any():
        d['target_fish_id'] = pd.NA
    for c in ['start_s', 'end_s', 'x_m', 'y_m', 'radius_m']:
        d[c] = pd.to_numeric(d[c], errors='coerce') if c in d else np.nan
    if not np.isfinite(d[['start_s', 'end_s']]).all().all():
        raise ValueError('事件时间表存在空值或非数值的起止时间。')
    if (d['end_s'] < d['start_s']).any():
        raise ValueError('事件结束时间必须晚于开始时间。')
    d = d.sort_values(['start_s', 'end_s']).reset_index(drop=True)
    for _, r in d.iterrows():
        if r['event'] == 'feeding' and (not math.isfinite(r.get('x_m', float('nan')))
                                        or not math.isfinite(r.get('y_m', float('nan')))):
            # Fall back to the tank centre; record the assumption in the audit.
            d.loc[_, 'x_m'] = 0.0
            d.loc[_, 'y_m'] = 0.0
            d.loc[_, 'radius_m'] = r.get('radius_m') if pd.notna(r.get('radius_m')) else 0.30
    return d


def chase_metrics(data, events, eligible):
    """Summarize manually labelled chases within explicitly observed windows."""
    chase = events[events.event.isin(CHASE_TYPES)]
    if chase.empty:
        return {}
    if chase.fish_id.isna().any() or not chase.fish_id.isin(eligible).all():
        raise ValueError('追逐观察和追逐须填写参与本次群体分析的发起鱼编号。')
    sessions = data.drop_duplicates('fish_id').set_index('fish_id').session_id
    timestamps = data.groupby('session_id').timestamp_ms.agg(['min','max'])
    result = {}
    for fish, rows in chase.groupby('fish_id'):
        session = sessions[fish]
        max_s = (timestamps.loc[session, 'max'] - timestamps.loc[session, 'min']) / 1000
        windows = rows[rows.event.eq('chase_observation')]
        actions = rows[rows.event.eq('chase')]
        targets = actions.target_fish_id
        if (not targets.isin(sessions.index).all() or targets.eq(fish).any()
                or not targets.map(sessions).eq(session).all()):
            raise ValueError(f'{fish} 的追逐须指定同一实验内的另一尾目标鱼。')
        for records in (windows, actions):
            starts = records.start_s.to_numpy()
            ends = records.end_s.to_numpy()
            if (np.any(starts < 0) or np.any(ends > max_s + 1e-6)
                    or np.any(ends <= starts) or np.any(starts[1:] < ends[:-1])):
                raise ValueError(f'{fish} 的追逐观察或追逐区间必须在记录时段内，时长为正且同类区间互不重叠。')
        if windows.empty:
            raise ValueError(f'{fish} 缺少追逐观察区间，无法计算追逐频率。')
        for action in actions.itertuples():
            if not ((windows.start_s <= action.start_s) & (windows.end_s >= action.end_s)).any():
                raise ValueError(f'{fish} 的每段追逐必须完整落在一个追逐观察区间内。')
        observed = float((windows.end_s - windows.start_s).sum())
        result[fish] = {'A00': observed, 'A05N': len(actions), 'A05': len(actions) / observed * 60,
                        'A06': float((actions.end_s - actions.start_s).sum())}
    return result


def _steps(fd, max_gap, frame_dt):
    t = fd['timestamp_ms'].to_numpy(float) / 1000.0
    seg = fd['segment_id'].to_numpy()
    dt = np.full(len(fd), np.nan)
    if len(fd) > 1:
        raw = np.diff(t)
        same = seg[1:] == seg[:-1]
        dt[:-1] = np.where(same, raw, np.nan)
    valid = np.isfinite(dt) & (dt > 0) & (dt <= max_gap)
    d = np.sqrt(np.diff(fd[['x_m', 'y_m', 'z_m']].to_numpy(float), axis=0) ** 2).sum(axis=1)
    speed = np.full(len(fd), np.nan)
    speed[:-1] = np.where(valid[:-1], d / dt[:-1], np.nan)
    weight = np.where(valid, dt, frame_dt)
    return t, dt, valid, speed, weight


def for_fish(events, fish_id):
    selection = events.fish_id.isna() | events.fish_id.eq(fish_id)
    if 'session_id' in events:
        session = fish_id.partition('::')[0] if '::' in fish_id else ''
        selection &= events.session_id.isna() | events.session_id.eq(session)
    return events[selection]


def compute(d, ids, events, cfg):
    """Return per-fish event metrics plus {fish: {metric_id: reason}} notes."""
    e = cfg.get('engine', {})
    ev = cfg.get('events', {})
    frame_dt = float(cfg.get('_frame_dt') or 0.0) or 0.4
    max_gap = float(e.get('max_gap_factor', 3.0)) * frame_dt
    baseline_s = float(ev.get('baseline_s', 60.0))
    reaction_s = float(ev.get('reaction_s', 10.0))
    recovery_s = float(ev.get('recovery_s', 10.0))
    max_recovery_s = float(ev.get('max_recovery_s', 900.0))
    default_r = float(ev.get('feeding_zone_m', 0.30))
    rows, notes = [], {}
    session_starts = d.groupby('session_id').timestamp_ms.min()
    for f in ids:
        fd = d[d.fish_id == f].sort_values('timestamp_ms')
        note = {}
        vals = {r['id']: np.nan for r in EVENT_RULES}
        if fd.empty:
            notes[f] = {k: '该鱼没有轨迹' for k in vals}
            rows.append({'fish_id': f, **vals})
            continue
        base_ts = session_starts[fd.session_id.iloc[0]]
        t, dt, valid, speed, weight = _steps(fd, max_gap, frame_dt)
        t = t - float(base_ts) / 1000.0
        x = fd['x_m'].to_numpy(float)
        y = fd['y_m'].to_numpy(float)
        z = fd['z_m'].to_numpy(float)
        fish_events = for_fish(events, f)
        feed = fish_events[fish_events.event.eq('feeding')]
        dist = fish_events[fish_events.event.eq('disturbance')]

        lat, res = [], []
        for _, r in feed.iterrows():
            win = (t >= r.start_s) & (t <= r.end_s)
            if not win.any():
                continue
            cx = r.x_m if pd.notna(r.x_m) else 0.0
            cy = r.y_m if pd.notna(r.y_m) else 0.0
            rad = r.radius_m if pd.notna(r.radius_m) else default_r
            inside = win & (np.hypot(x - cx, y - cy) <= rad)
            if inside.any():
                lat.append(float(t[inside][0] - r.start_s))
            wsum = float(weight[win].sum())
            if wsum > 0:
                res.append(100.0 * float(weight[inside].sum()) / wsum)
        if len(feed) == 0:
            note['F03'] = note['F06'] = '该鱼没有可用投喂事件'
        else:
            vals['F03'] = float(np.median(lat)) if lat else np.nan
            vals['F06'] = float(np.median(res)) if res else np.nan
            if not lat:
                note['F03'] = '投喂窗口内没有进入投喂区的记录'
            if not res:
                note['F06'] = '投喂窗口内没有有效位置记录'

        react, rec, poschg = [], [], []
        for _, r in dist.iterrows():
            pre = (t >= r.start_s - baseline_s) & (t < r.start_s) & valid
            if pre.sum() < 3:
                pre = (t >= r.start_s - 30.0) & (t < r.start_s) & valid
            b = float(np.nanmedian(speed[pre])) if pre.sum() >= 3 else np.nan
            post = (t >= r.start_s) & (t <= r.start_s + reaction_s) & valid
            if math.isfinite(b) and post.any():
                react.append(max(0.0, float(np.nanmax(speed[post])) - b))
            if math.isfinite(b):
                thr = max(b * 1.5, b + 0.01)
                idx = np.where((t >= r.end_s) & (t <= r.end_s + max_recovery_s))[0]
                found = None
                for i in idx:
                    seg = (t >= t[i]) & (t <= t[i] + recovery_s) & valid
                    sp = speed[seg]
                    sp = sp[np.isfinite(sp)]
                    if len(sp) >= 3 and np.all(sp <= thr):
                        found = t[i] - r.end_s
                        break
                if found is None:
                    note['R07'] = '观察窗内未恢复到惊扰前基线活动'
                else:
                    rec.append(float(found))
            pre30 = (t >= r.start_s - 30.0) & (t < r.start_s)
            post30 = (t >= r.end_s) & (t <= r.end_s + 30.0)
            if pre30.any() and post30.any():
                poschg.append(float(np.sqrt((x[pre30].mean() - x[post30].mean()) ** 2 +
                                            (y[pre30].mean() - y[post30].mean()) ** 2 +
                                            (z[pre30].mean() - z[post30].mean()) ** 2)))
        if len(dist) == 0:
            note['R07'] = note['R03'] = note['R12'] = '该鱼没有可用惊扰事件'
        else:
            vals['R03'] = float(np.median(react)) if react else np.nan
            vals['R07'] = float(np.median(rec)) if rec else np.nan
            vals['R12'] = float(np.median(poschg)) if poschg else np.nan
            if not react:
                note['R03'] = '惊扰前基线活动不足，无法计算反应幅度'
            if not poschg:
                note['R12'] = '惊扰前后有效位置不足'
        notes[f] = note
        rows.append({'fish_id': f, **vals})
    return pd.DataFrame(rows).set_index('fish_id', drop=False), notes


def event_rules(cfg):
    """Event rules for the run: defaults merged with any user overrides in config."""
    overrides = {str(r.get('id')): r for r in cfg.get('scoring', {}).get('event_rules', [])}
    out = []
    for base in (*EVENT_RULES, *CHASE_RULES):
        r = dict(base)
        r.update({k: v for k, v in overrides.get(base['id'], {}).items() if k not in ('id',)})
        out.append(r)
    return out
