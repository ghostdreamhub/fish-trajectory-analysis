"""Continuous scoring against a fixed baseline and a declared weight plan."""
import math
import numpy as np

DIMENSIONS = {
    '活跃性': ([17, 18], 50),
    '探索性': ([16, 39], 50),
    '勇敢性': ([1], 0),
    '攻击性': ([28, 'A05'], 0),
    '社会性': ([26, 49, 52], 0),
    '摄食积极性': (['F03', 'F06'], 0),
    '应激反应与恢复': (['R07'], 0),
}
ASSAY_UNITS = {1: 's', 28: '次/min'}
MODULES = {'attack': '攻击性', 'social': '社会性'}
BASIS = {
    17: '以运动时间比例代表活动时间；静止比例和移动时长仅展示',
    18: '以全程平均游速代表运动强度；总路程和单位时间路程仅展示',
    16: '到访网格比例描述空间覆盖范围',
    39: '空间熵描述停留分布均匀性；中心时间、比例和贴壁距离仅展示',
    1: '熟悉有风险的避难所实验，人工核验出避难所潜伏期',
    28: '独立攻击实验，人工核验每有效分钟明确攻击的次数',
    'A05': '人工核验的追逐频率，可替代 #28，避免与明确攻击次数重复计分',
    26: '同步最近邻距离描述群游间距',
    49: '接近比例描述群游接近程度，网络强度另作描述',
    52: '最近邻片段时长描述关系保持时间，片段频率另作描述',
    'F03': '投喂区进入潜伏期', 'F06': '投喂区停留比例',
    'R07': '惊扰后回到活动基线的时间',
}
WEIGHT_COLUMNS = ['metric_id', 'name', 'dimension', 'block_weight_pct', 'local_weight_pct',
                  'final_weight_pct', 'basis']


def apply_defaults(settings):
    settings.setdefault('mode', 'hierarchy')
    settings.setdefault('standardization', 'reference')
    settings.setdefault('event_rules', [])
    settings.setdefault('attack_basis', 'all_attacks')
    supplied = settings.get('dimensions', {})
    settings['dimensions'] = {
        name: {'indicators': list(ids), 'weight': supplied.get(name, {}).get('weight', weight)}
        for name, (ids, weight) in DIMENSIONS.items()
    }
    return settings


def weight_plan(settings, rules):
    block_total = sum(d['weight'] for d in settings['dimensions'].values())
    plan = {}
    for name, dim in settings['dimensions'].items():
        inactive_attack = 'A05' if settings['attack_basis'] == 'all_attacks' else 28
        active = {
            mid: (1 if settings['mode'] == 'hierarchy' else rules[mid]['weight'])
            for mid in dim['indicators'] if mid != inactive_attack and mid in rules and rules[mid]['weight'] > 0
        }
        local_total = sum(active.values())
        block = dim['weight'] / block_total if block_total else 0
        for mid in dim['indicators']:
            local = active.get(mid, 0) / local_total if local_total else 0
            plan[mid] = (name, block, local, block * local)
    return plan


def reference_stats(values_by_metric, min_n=5):
    stats = {}
    for mid, values in values_by_metric.items():
        v = np.asarray([x for x in values if math.isfinite(float(x))], float)
        if len(v) < min_n:
            continue
        median = float(np.median(v))
        scale = 1.4826 * float(np.median(np.abs(v - median)))
        if scale <= 0:
            q1, q3 = np.percentile(v, [25, 75])
            scale = float((q3 - q1) / 1.349)
        if scale <= 0:
            scale = float(np.std(v, ddof=1))
        stats[str(mid)] = {'median': median, 'scale': scale, 'n': len(v)}
    return stats


def indicator_subscore(value, rule, standard, ref):
    if standard == 'reference':
        st = ref.get(str(rule['id']))
        if not st or st['scale'] <= 0:
            return None, '固定参考群体缺少该指标的有效基准'
        sub = 50 + 20 * np.clip((value - st['median']) / st['scale'], -2.5, 2.5)
    else:
        lo, hi = rule.get('low'), rule.get('high')
        if lo is None or hi is None or hi <= lo:
            return None, '需要固定参考样本，或设置同一实验方案的固定上下限'
        sub = 100 * np.clip((value - lo) / (hi - lo), 0, 1)
    return float(100 - sub if rule['direction'] == '反向' else sub), ''


def grade(score):
    if score is None:
        return '—'
    return '低' if score < 30 else '中' if score < 70 else '高'


def aggregate(subs, plan, quality_issues, missing_assays, min_pct):
    dimensions = {}
    for name in DIMENSIONS:
        planned = {mid: local for mid, (dim, _, local, _) in plan.items() if dim == name and local > 0}
        available = {mid: w for mid, w in planned.items() if mid in subs}
        weight = sum(available.values())
        percentage = min(100.0, 100 * weight)
        if name in missing_assays:
            evidence, reason = missing_assays[name]
        elif quality_issues:
            evidence, reason = '质量不足', '；'.join(quality_issues)
        elif not available or percentage + 1e-9 < min_pct:
            evidence, reason = '证据不足', '可用指标权重未达到门槛或暂无基准'
        elif len(available) < len(planned):
            evidence, reason = '部分证据', '维度分仅按可用指标计算'
        else:
            evidence, reason = '通过门槛', ''
        score = (sum(subs[mid] * w for mid, w in available.items()) / weight
                 if evidence in {'通过门槛', '部分证据'} else None)
        block = next(block for dim, block, _, _ in plan.values() if dim == name)
        dimensions[name] = {
            'score': score, 'grade': grade(score), 'evidence': evidence, 'reason': reason,
            'slots_used': len(available), 'slots_total': len(planned),
            'available_pct': percentage, 'in_composite': block > 0,
        }
    required = [d for d in dimensions.values() if d['in_composite']]
    complete = bool(required) and all(d['evidence'] == '通过门槛' for d in required)
    contribution = {mid: subs[mid] * final for mid, (_, _, _, final) in plan.items()
                    if complete and final > 0 and mid in subs}
    return dimensions, sum(contribution.values()) if complete else None, contribution
