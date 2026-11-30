"""Across-day repeatability of complete scores on a shared scale."""
import hashlib
import json

import numpy as np
import pandas as pd

from scoring import DIMENSIONS

CONTROLS = ['body_length_cm', 'water_temp_c', 'feeding_interval_h', 'light_lux', 'test_order']
INPUT = ['fish_id', 'test_date', 'context', 'protocol', *CONTROLS,
         'dimension', 'score', 'evidence', 'scale_id']
OUTPUT = ['dimension', 'context', 'protocol', 'status', 'input_fish', 'fish', 'days',
          'observations', 'icc', 'between_variance', 'within_variance', 'day_shift', 'conditions']
METHOD = '单次测量一致性 ICC(C,1)，日期作固定区组。仅分析同一方案、情境和评分基准下完整跨日配对的鱼。'
SCALE_VERSION = '1.3.1'  # The unchanged dimensions keep their existing reference signatures.


def digest(data):
    serialized = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(serialized.encode()).hexdigest()


def score_signatures(cfg, plan, rules, standard, reference_sha):
    signatures = {}
    for name in DIMENSIONS:
        entries = [
            (mid, local, rules[mid]['direction'],
             None if standard == 'reference' else (rules[mid]['low'], rules[mid]['high']))
            for mid, (dim, _, local, _) in plan.items() if dim == name and local > 0
        ]
        signatures[name] = digest([
            SCALE_VERSION, name, standard, reference_sha if standard == 'reference' else None,
            cfg['engine'], cfg['quality'], entries,
            cfg['events'] if name in {'摄食积极性', '应激反应与恢复'} else None,
        ])
    return signatures, digest([signatures, cfg['scoring']['dimensions']])


def load(path, read_csv):
    data = read_csv(path)
    missing = set(INPUT) - set(data.columns)
    if missing:
        raise ValueError('跨日复测表缺少列：' + '、'.join(sorted(missing)))
    data = data[INPUT].copy()
    for key in ('fish_id', 'test_date', 'context', 'protocol', 'dimension', 'evidence', 'scale_id'):
        data[key] = data[key].astype('string').str.strip()
        if data[key].isna().any() or data[key].eq('').any():
            raise ValueError(f'跨日复测表的 {key} 不能为空。')
    dates = pd.to_datetime(data.test_date, format='%Y-%m-%d', errors='coerce')
    if dates.isna().any() or not data.test_date.str.fullmatch(r'\d{4}-\d{2}-\d{2}').all():
        raise ValueError('复测日期须为 YYYY-MM-DD。')
    if not data.dimension.isin(DIMENSIONS).all() or not data.context.isin(['独处', '群体']).all():
        raise ValueError('复测表须使用导出的维度名称及“独处”或“群体”情境。')
    key = ['dimension', 'context', 'protocol', 'fish_id', 'test_date']
    if data.duplicated(key).any():
        raise ValueError('同一鱼、日期、情境、方案和维度只能有一条复测记录。')
    for col in CONTROLS:
        data[col] = pd.to_numeric(data[col], errors='coerce')
        if not np.isfinite(data[col]).all() or (col != 'water_temp_c' and data[col].lt(0).any()):
            raise ValueError(f'跨日复测表须填写有效的 {col}。')
    if data.body_length_cm.le(0).any() or data.test_order.lt(1).any() or data.test_order.mod(1).ne(0).any():
        raise ValueError('体长必须大于零，测试顺序须为正整数。')
    score = pd.to_numeric(data.score, errors='coerce')
    if (data.evidence.eq('通过门槛') & ~score.between(0, 100)).any():
        raise ValueError('通过门槛的复测记录须有 0–100 的数值分。')
    data['score'] = score
    return data


def analyze(data, signatures, disabled=()):
    rows = []
    if data is None or data.empty:
        return (pd.DataFrame([{'dimension': name, 'status': '模块已关闭' if name in disabled else '未提供跨日复测'} for name in DIMENSIONS],
                             columns=OUTPUT), pd.DataFrame(columns=INPUT))
    selected = data[~data.dimension.isin(disabled)]
    for (name, context, protocol), group in selected.groupby(['dimension', 'context', 'protocol'], sort=False):
        row = {'dimension': name, 'context': context, 'protocol': protocol,
               'input_fish': group.fish_id.nunique()}
        usable = group[group.evidence.eq('通过门槛')]
        matrix = usable.pivot(index='fish_id', columns='test_date', values='score').reindex(
            columns=sorted(group.test_date.unique())).dropna()
        n, k = matrix.shape
        row.update(fish=n, days=k, observations=n*k)
        if not usable.scale_id.eq(signatures[name]).all():
            row['status'] = '评分基准或设置不一致'
        elif n < 3 or k < 2:
            row['status'] = '完整配对不足（至少 3 尾鱼、2 天）'
        else:
            x = matrix.to_numpy()
            mean = x.mean()
            fish_mean, day_mean = x.mean(1, keepdims=True), x.mean(0, keepdims=True)
            between_ms = k * ((fish_mean - mean) ** 2).sum() / (n - 1)
            within = ((x - fish_mean - day_mean + mean) ** 2).sum() / ((n - 1) * (k - 1))
            variance = (between_ms - within) / k
            denominator = variance + within
            used = usable[usable.fish_id.isin(matrix.index)]
            conditions = '；'.join(
                f'{label} {used[col].min():g}–{used[col].max():g}' for label, col in zip(
                    ['体长 cm', '水温 °C', '投喂间隔 h', '照度 lx', '测试顺序'], CONTROLS))
            row.update(status='已估计' if denominator > 1e-12 else '个体和残差无可估差异',
                       icc=variance/denominator if denominator > 1e-12 else None,
                       between_variance=max(0, variance), within_variance=within,
                       day_shift=float(np.ptp(day_mean)), conditions=conditions)
        rows.append(row)
    rows.extend({'dimension': name, 'status': '模块已关闭' if name in disabled else '未提供该维度的跨日复测'}
                for name in DIMENSIONS if name not in set(selected.dimension))
    return pd.DataFrame(rows, columns=OUTPUT), data


def daily_records(result):
    rows = result['dimensions'].copy()
    rows['context'] = np.where(rows.fish_id.isin(result['solo_fish']), '独处', '群体')
    return rows.reindex(columns=INPUT)
