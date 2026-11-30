"""FishBehavior58: reproducible CSV analysis, 58-row registry and fixed-anchor scores."""
from __future__ import annotations
import copy, hashlib, json, math, pathlib, sys, warnings
from datetime import datetime
import stability
import numpy as np
import pandas as pd
import legacy_metrics as fm
import scoring as sc
import events as ev

VERSION = '1.4.1'
ASSETS = pathlib.Path(getattr(sys, '_MEIPASS', pathlib.Path(__file__).parent)) / 'assets'
CATALOG = json.loads((ASSETS / 'catalog.json').read_text(encoding='utf-8'))
MAP = {
 5:('wall_zone_pct','%'), 7:('top_third_pct','%'), 8:('freeze_pct','%'),
 12:('speed_median_moving','m/s'),13:('ptm_pct','%'),14:('path_length_m','m'),
 16:('grid_coverage_pct','%'),17:('ptm_pct','%'),18:('speed_mean','m/s'),
 19:('moving_time_s','s'),20:('bouts_per_min','次/min'),21:('turn_rate_median_deg_s','°/s'),
 26:('nnd_median_m','m'),34:('hb_trips_per_min','次/min'),35:('hb_trip_path_mean_m','m'),
 36:('hb_stops_per_trip','次'),38:('corr_dim',''),39:('spatial_entropy_norm',''),
 40:('bout_duration_median_s','s'),41:('ibi_median_s','s'),42:('bout_displacement_median_m','m'),
 43:('bout_peak_speed_median','m/s'),44:('accel_mean_abs','m/s²'),45:('speed_cv',''),
 46:('dist_center_mean_m','m'),47:('fast_pct','%'),48:('centroid_dist_mean_m','m'),
 49:('pair_proximity_mean','0–1'),50:('strength',''),51:('clustering_barrat',''),
 52:('nn_episode_mean_s','s'),53:('pair_nn_freq_mean','次/min'),54:('strongest_partner_share','0–1')}
FINE = {20,21,40,41,42,43,44}
SOCIAL = {26,48,49,50,51,52,53,54}
ATTACK = {27,28,29,55,56,57,58}
ACTIVITY = {8,12,13,14,17,18,19,20,21,40,41,42,43,44,45,47}
NOTES = {
 5:'采用贴壁时间比例；中心区时间等其他分量见原始个体指标。',
 7:'仅上三分之一水层比例，属于空间偏好变体；不能替代新异水槽首次进入潜伏期。',
 8:'以速度阈值识别持续低运动片段，未识别姿态；不能直接诊断焦虑。',
 12:'仅运动步速度中位数；静止个体该值缺失，不补零。',
 13:'与 #17 同一计算量，默认仅 #17 进入评分。',
 14:'总路程随观测时长变化，跨实验应统一时长。',
 19:'代表值采用移动时长；路程见原始个体指标。',
 26:'代表值采用最近邻距离；群体平均距离和水平极化度见群体逐帧。未识别领导事件。',
 34:'代表值采用基地外出回合频率；基地为本次观测中停留最长网格。',
 38:'相关维数需合适尺度区间；拟合 R² 不能证明分形结构。',
 49:'个体代表值为与已共同观测伙伴的接近比例算术均值；各鱼对结果单独导出。',
 51:'使用 Barrat 公式；全连通网络可饱和为 1。',
 53:'个体代表值为与已共同观测伙伴最近邻片段频率的算术均值。',
 46:'距水槽中心的平均水平距离，用于描述空间偏好。',
 20:'方向待定，展示游动回合数。',
 34:'方向待定，基地外出回合数受基地判定影响。',
 45:'方向待定，速度变异同时受运动强度和不规则运动影响。'}

# Exploratory engineering anchors: weight, lower, upper, direction. These are
# NOT published weights or validated species-independent biological cutoffs.
EXTENDED = {
 5:(2,0,100,'反向'),7:(2,0,100,'正向'),8:(6,0,100,'反向'),
 12:(4,0,.20,'正向'),14:(2,0,12,'正向'),16:(4,0,100,'正向'),
 17:(9,0,100,'正向'),18:(9,0,.20,'正向'),20:(3,0,30,'正向'),
 21:(2,0,180,'正向'),26:(3,0,1,'反向'),34:(3,0,10,'正向'),
 35:(2,0,3,'正向'),36:(2,0,10,'反向'),38:(2,0,3,'正向'),
 39:(3,0,1,'正向'),40:(2,0,10,'正向'),41:(2,0,10,'反向'),
 42:(2,0,1,'正向'),43:(3,0,.50,'正向'),44:(2,0,2,'正向'),
 45:(2,0,2,'正向'),46:(2,0,1,'反向'),47:(5,0,100,'正向'),
 48:(2,0,1,'反向'),49:(3,0,1,'正向'),50:(2,0,5,'正向'),
 51:(1,0,1,'正向'),52:(2,0,30,'正向'),53:(2,0,10,'正向'),54:(1,0,1,'正向')}

def finite(v):
    try: return math.isfinite(float(v))
    except (TypeError, ValueError): return False

PROFILE_IDS = {mid for ids, _ in sc.DIMENSIONS.values() for mid in ids if isinstance(mid, int)}
DEFAULT_RULES = {mid: EXTENDED[mid] for mid in PROFILE_IDS if mid in EXTENDED}
DEFAULT_RULES.update({1: (1, None, None, '反向'), 28: (1, None, None, '正向')})


def metric_block(mid, plan):
    if mid in plan:
        return plan[mid][0]
    if mid in ATTACK or mid in {rule['id'] for rule in ev.CHASE_RULES}:
        return '攻击性'
    if mid in SOCIAL:
        return '社会性'
    if mid in ACTIVITY:
        return '活跃性'
    for rule in ev.EVENT_RULES:
        if mid == rule['id']:
            return rule['dimension']
    return '展示项'


def default_config():
    engine = fm.load_config(None)
    engine['corrdim']['max_points'] = 800
    cfg = {'version':VERSION,'engine':engine,'input':{'format':'自动识别','time_unit':'自动','length_unit':'m'},
      'quality':{'min_score_duration_s':30.0,'min_score_coverage_pct':50.0,'min_score_steps':20,
                 'max_bad_step_pct':10.0,'min_available_weight_pct':60.0},
      'events':{'baseline_s':60.0,'reaction_s':10.0,'recovery_s':10.0,'max_recovery_s':900.0,'feeding_zone_m':0.30},
      'scoring':{'name':'1.3 分维度画像','calibrated':False,'rules':[
        {'id':m['id'],'weight':DEFAULT_RULES.get(m['id'],(0,None,None,'正向'))[0],
         'direction':DEFAULT_RULES.get(m['id'],EXTENDED.get(m['id'],(0,None,None,'正向')))[3],
         'low':DEFAULT_RULES.get(m['id'],EXTENDED.get(m['id'],(0,None,None,'正向')))[1],
         'high':DEFAULT_RULES.get(m['id'],EXTENDED.get(m['id'],(0,None,None,'正向')))[2]}
        for m in CATALOG['metrics']]}}
    sc.apply_defaults(cfg['scoring'])
    cfg['input']['modules'] = dict.fromkeys(sc.MODULES, True)
    return cfg

def upgrade_config(cfg):
    """Accept a 1.2 JSON scheme and add the 1.3 scoring/event keys without touching it."""
    cfg = copy.deepcopy(cfg)
    old=str(cfg.get('version','1.2.0'))
    cfg['version']=VERSION
    if old<'1.3':
        for r in cfg.get('scoring',{}).get('rules',[]):
            if r.get('id')==46: r['direction']='反向'
    cfg.setdefault('input', {'format':'自动识别','time_unit':'自动','length_unit':'m'})
    modules = cfg['input'].setdefault('modules', {})
    if not isinstance(modules, dict):
        raise ValueError('实验模块设置须为对象。')
    for name in sc.MODULES:
        modules.setdefault(name, True)
    cfg.setdefault('quality', {'min_score_duration_s':30.0,'min_score_coverage_pct':50.0,
                              'min_score_steps':20,'max_bad_step_pct':10.0,'min_available_weight_pct':60.0})
    cfg.setdefault('events', {'baseline_s':60.0,'reaction_s':10.0,'recovery_s':10.0,
                              'max_recovery_s':900.0,'feeding_zone_m':0.30})
    scfg = cfg.setdefault('scoring', {})
    scfg.setdefault('name', '1.3 分维度画像')
    scfg.setdefault('rules', [])
    scfg.setdefault('event_rules', [])
    if tuple(int(part) for part in old.split('.')) < (1, 3, 1):
        for rule in scfg['rules']:
            mid = rule['id']
            if mid not in PROFILE_IDS:
                rule['weight'] = 0
            elif mid in sc.ASSAY_UNITS and rule['weight'] == 0:
                rule['weight'], rule['low'], rule['high'], rule['direction'] = DEFAULT_RULES[mid]
        for key in ('groups', 'pending_direction', 'suspend_pending_direction', 'social_separate', 'dimensions'):
            scfg.pop(key, None)
        scfg['name'] = '1.3 分维度画像（已迁移）'
    sc.apply_defaults(scfg)
    return cfg

def validate_config(cfg):
    e=cfg['engine']; q=cfg['quality']; rules=cfg['scoring']['rules']
    for obj,keys in [(e['tank'],['radius_m','water_depth_m']),(e,['v_move_m_s','v_fast_m_s','v_freeze_m_s','freeze_min_s','speed_cap_m_s','grid_cell_m','max_gap_factor'])]:
        for k in keys:
            if not finite(obj[k]) or float(obj[k])<=0: raise ValueError(f'参数 {k} 必须为正数。')
    if e['v_fast_m_s'] <= e['v_move_m_s']: raise ValueError('快速游动阈值必须大于运动阈值。')
    if e['v_move_m_s'] >= e['speed_cap_m_s']: raise ValueError('跳点速度上限必须大于运动阈值。')
    if 2*e['tank']['radius_m']/e['grid_cell_m']>500: raise ValueError('空间网格过密，请增大 grid_cell_m（直径方向最多500格）。')
    if not 4<=e['corrdim']['max_points']<=2000: raise ValueError('相关维数 max_points 须为4–2000，避免内存溢出。')
    if e.get('body_length_m') is not None and (not finite(e['body_length_m']) or e['body_length_m']<=0): raise ValueError('体长须为正数或留空。')
    for k,v in q.items():
        if not finite(v) or float(v)<0 or ('pct' in k and float(v)>100): raise ValueError(f'质量门槛 {k} 无效。')
    if len(rules)!=58 or {r['id'] for r in rules}!=set(range(1,59)): raise ValueError('权重方案必须包含编号 1–58，每个编号恰好一次。')
    for r in rules:
        if not finite(r['weight']) or r['weight']<0: raise ValueError(f"#{r['id']} 权重须为非负数。")
        if r['direction'] not in ['正向','反向']: raise ValueError('指标方向必须为正向或反向。')
        if r['weight']>0 and r['id'] not in PROFILE_IDS:
            raise ValueError(f"#{r['id']} 为展示指标，独立计分权重须为 0。")
        reference_only = r['id'] in sc.ASSAY_UNITS and r['low'] is None and r['high'] is None
        if r['weight']>0 and not reference_only and (not finite(r['low']) or not finite(r['high']) or r['low']>=r['high']):
            raise ValueError(f"#{r['id']} 已启用权重，请设置有效的数值下限、上限（上限大于下限）。")
    s=cfg['scoring']
    if s.get('mode','hierarchy') not in ['hierarchy','custom']: raise ValueError('评分结构必须为 hierarchy 或 custom。')
    if s.get('standardization','reference') not in ['reference','fixed']: raise ValueError('标准化方式必须为 reference 或 fixed。')
    if s.get('attack_basis', 'all_attacks') not in {'all_attacks', 'chase'}:
        raise ValueError('攻击性计分依据须为明确攻击频率或追逐频率。')
    event_ids=set()
    for r in s.get('event_rules',[]):
        event_ids.add(str(r.get('id')))
        if r.get('direction') not in ['正向','反向']: raise ValueError(f"事件指标 {r.get('id')} 方向必须为正向或反向。")
        if not finite(r.get('weight',0)) or float(r.get('weight',0))<0: raise ValueError(f"事件指标 {r.get('id')} 权重须为非负数。")
        unset = r.get('id') == 'A05' and r.get('low') is None and r.get('high') is None
        if float(r.get('weight',0))>0 and not unset and (not finite(r.get('low')) or not finite(r.get('high')) or float(r['low'])>=float(r['high'])):
            raise ValueError(f"事件指标 {r.get('id')} 已启用权重，请设置有效的上下限。")
    event_rules = ev.event_rules(cfg)
    all_rules = {r['id']: r for r in rules + event_rules}
    if len(event_ids) != len(s.get('event_rules', [])) or event_ids - {r['id'] for r in event_rules}:
        raise ValueError('事件指标编号无效或重复。')
    block_total = 0
    for name, dim in s['dimensions'].items():
        weight = dim['weight']
        if not finite(weight) or not isinstance(weight, (int, float)) or weight < 0:
            raise ValueError(f'板块“{name}”权重须为非负数。')
        block_total += weight
    if block_total != 0 and not math.isclose(block_total, 100, abs_tol=1e-8):
        raise ValueError('板块权重合计须为 100%；全部填 0 时仅报告维度分。')
    plan = sc.weight_plan(s, all_rules)
    for name, dim in s['dimensions'].items():
        if dim['weight'] and not any(plan[mid][2] > 0 for mid in dim['indicators']):
            raise ValueError(f'板块“{name}”需要至少一个启用的计分指标。')
    if cfg['input'].get('context', '自动') not in {'自动', '独处', '群体'}:
        raise ValueError('实验情境必须为自动、独处或群体。')
    modules = cfg['input'].get('modules', dict.fromkeys(sc.MODULES, True))
    if set(modules) != set(sc.MODULES) or any(type(value) is not bool for value in modules.values()):
        raise ValueError('攻击性和社会性模块的设置必须为布尔开关。')

def read_csv(path):
    error=None
    for enc in ['utf-8-sig','gb18030']:
        try: return pd.read_csv(path,encoding=enc,dtype={'fish_id':'string','segment_id':'string','session_id':'string'})
        except UnicodeDecodeError as exc: error=exc
    raise ValueError(f'无法识别 CSV 编码：{path}') from error

def load_inputs(paths,cfg,progress=lambda x:None):
    parts=[]; audit=[]; e=cfg['engine']; inp=cfg['input']
    for path in paths:
        path=pathlib.Path(path); progress(f'读取 {path.name}')
        d=read_csv(path); d.columns=d.columns.str.strip()
        aliases={'鱼编号':'fish_id','鱼ID':'fish_id','id':'fish_id','时间戳':'timestamp_ms',
          'time_s':'timestamp_s','time':'timestamp_s','timestamp':'timestamp_s',
          'X':'x_m','Y':'y_m','Z':'z_m','x':'x_m','y':'y_m','z':'z_m'}
        d=d.rename(columns={a:b for a,b in aliases.items() if a in d and b not in d})
        if d.columns.duplicated().any(): raise ValueError(f'{path.name} 存在重复列名。')
        sim = inp['format']=='仿真原始坐标' or (inp['format']=='自动识别' and 'physics_time_s' in d)
        required=['fish_id','x_m','y_m','z_m']
        missing=[c for c in required if c not in d]
        if missing: raise ValueError(f'{path.name} 缺少列：{", ".join(missing)}。可在模板中查看格式。')
        if d['fish_id'].isna().any(): raise ValueError(f'{path.name} 有空鱼编号。')
        d['fish_id']=d['fish_id'].astype(str).str.strip()
        if d['fish_id'].eq('').any(): raise ValueError('鱼编号不能为空。')
        if 'session_id' in d:
            if d['session_id'].isna().any(): raise ValueError('session_id 存在空值。')
            d['session_id']=d['session_id'].astype(str).str.strip()
            if d['session_id'].eq('').any(): raise ValueError('session_id 不能为空。')
            d['fish_id']=d['session_id']+'::'+d['fish_id']
        else:
            d['session_id']=''
        for c in ['x_m','y_m','z_m']: d[c]=pd.to_numeric(d[c],errors='coerce')
        scale={'m':1.,'cm':.01,'mm':.001}[inp['length_unit']]
        d[['x_m','y_m','z_m']]*=scale
        if sim:
            oldy=d['y_m'].copy();d['y_m']=d['z_m'];d['z_m']=oldy+e['tank']['water_depth_m']
            if 'physics_time_s' not in d: raise ValueError('仿真格式需要 physics_time_s，避免误用墙钟时间。')
            d['timestamp_ms']=pd.to_numeric(d['physics_time_s'],errors='coerce')*1000
            if 'alive' in d: d['point_type']=np.where(d['alive'].astype(str).str.lower().isin(['1','1.0','true']),'observed','dead')
            audit.append(f'{path.name}：仿真坐标换算为水平 X/Y、离底高度 Z；使用 physics_time_s。')
        else:
            if 'timestamp_ms' in d:
                d['timestamp_ms']=pd.to_numeric(d['timestamp_ms'],errors='coerce')
                if inp['time_unit']=='秒': d['timestamp_ms']*=1000
            elif 'timestamp_s' in d:
                d['timestamp_ms']=pd.to_numeric(d['timestamp_s'],errors='coerce')*(1 if inp['time_unit']=='毫秒' else 1000)
            else: raise ValueError('缺少 timestamp_ms 或 timestamp_s/time_s 时间列。')
        if 'segment_id' not in d:
            d['segment_id']='1';audit.append(f'{path.name}：未提供 segment_id，按单段处理；无法据此确认身份连续。')
        if d['segment_id'].isna().any(): raise ValueError('segment_id 存在空值。')
        if 'point_type' not in d: d['point_type']='observed';audit.append(f'{path.name}：未提供 point_type，按 observed 导入。')
        d['point_type']=d['point_type'].astype(str).str.lower().str.strip()
        unknown=set(d['point_type'])-{'observed','interpolated','predicted','dead'}
        if unknown: raise ValueError(f'未知 point_type：{unknown}')
        if 'confidence' not in d: d['confidence']=np.nan
        d['confidence']=pd.to_numeric(d['confidence'],errors='coerce')
        d['pos_sd_m']=pd.to_numeric(d['pos_sd_m'], errors='coerce') if 'pos_sd_m' in d else np.nan
        d['pos_sd_m']=d['pos_sd_m'].where(np.isfinite(d['pos_sd_m']) & d['pos_sd_m'].ge(0))
        if 'covariance_m2' in d:
            def sd(v):
                try:
                    a=np.asarray(json.loads(v),float)
                    return float(np.sqrt(np.trace(a))) if a.shape==(3,3) and np.isfinite(a).all() and np.allclose(a,a.T) and np.linalg.eigvalsh(a).min()>=-1e-12 and np.trace(a)>=0 else np.nan
                except (ValueError,TypeError,np.linalg.LinAlgError): return np.nan
            d['pos_sd_m']=d['covariance_m2'].map(sd).combine_first(d['pos_sd_m'])
        bad=~np.isfinite(d[['x_m','y_m','z_m','timestamp_ms']]).all(axis=1)
        if bad.any(): raise ValueError(f'{path.name} 有 {int(bad.sum())} 条空值/非数值/无穷坐标或时间。请修正后导入。')
        parts.append(d)
    if not parts: raise ValueError('请先选择轨迹 CSV。')
    d=pd.concat(parts,ignore_index=True)
    if len(d)>1500000: raise ValueError('单次最多 150 万行，请按实验拆分。')
    if d.duplicated(['fish_id','timestamp_ms']).any():
        raise ValueError('同一鱼在同一时间有多条记录。请移除重复文件；不同实验请增加 session_id 列。')
    if d['timestamp_ms'].nunique()<2: raise ValueError('至少需要两个不同时间点。')
    # Canonical frame keys use actual shared timestamps, not possibly reused local frame ids.
    d['timestamp_ms']-=d['timestamp_ms'].min()
    times=np.sort(d['timestamp_ms'].unique());d['frame_id']=np.searchsorted(times,d['timestamp_ms'])
    d=d.sort_values(['fish_id','segment_id','timestamp_ms']).reset_index(drop=True)
    return d,audit

def social_safe(pos,kin,ids,frame_dt,cfg):
    """Fixed-time simultaneous frames only; large missing intervals never count as contact."""
    base={f:{k:np.nan for k in ['co_present_time_s','nnd_median_m','centroid_dist_mean_m','strength','clustering_barrat','nn_episode_mean_s','strongest_partner_share']} for f in ids}
    if len(ids)<2 or pos.empty: return base,pd.DataFrame(),pd.DataFrame(),''
    # Legacy social uses regular frames: restrict it to a uniform timestamp lattice explicitly.
    ts=np.sort(pos['timestamp_ms'].unique()); delta=np.diff(ts)/1000
    if len(delta) and not np.allclose(delta/frame_dt,np.round(delta/frame_dt),rtol=0,atol=.001):
        return base,pd.DataFrame(),pd.DataFrame(),'社会指标未计算：时间不在统一采样网格，请同步或重采样后导入。'
    if len(ts)*len(ids)**2>12000000:
        return base,pd.DataFrame(),pd.DataFrame(),'社会指标未计算：同步帧数×鱼数²超出内存保护上限，请分时段分析。'
    pos=pos.copy();kin=kin.copy()
    pos['frame_id']=np.round(pos.timestamp_ms/(frame_dt*1000)).astype('int64')
    if len(kin): kin['frame_id']=np.round(kin.timestamp_ms/(frame_dt*1000)).astype('int64')
    if kin.empty:
        kin=pd.DataFrame(columns=['valid','speed_h','heading','frame_id','fish_id'])
        kin['valid']=kin['valid'].astype(bool)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        soc,pairs,group=fm.social_metrics(pos,kin,ids,frame_dt,cfg)
    for f in ids:
        ps=pairs[pairs.fish_i==f] if len(pairs) else pd.DataFrame()
        if ps.empty:
            soc[f].update({k:np.nan for k in ['strength','clustering_barrat','strongest_partner_share']})
        soc[f]['pair_proximity_mean']=float(ps.proximity_prop.mean()) if len(ps) else np.nan
        soc[f]['pair_nn_freq_mean']=float(ps.nn_episode_freq_per_min.mean()) if len(ps) else np.nan
    return soc,pairs,group,''

def load_supplement(path,ids):
    if not path: return {},[]
    d=read_csv(path);required=['fish_id','metric_id','value','unit','source','protocol']
    if not all(c in d for c in required): raise ValueError('实验指标 CSV 必须含 fish_id,metric_id,value,unit,source,protocol。')
    out={};audit=[];units={}
    for _,r in d.iterrows():
        f=str(r.fish_id);mid=pd.to_numeric(r.metric_id,errors='coerce')
        if f not in ids: raise ValueError(f'补充实验鱼编号 {f} 不在轨迹中。多实验编号需含 session_id:: 前缀。')
        if not finite(mid) or int(mid)!=mid or not 1<=mid<=58: raise ValueError('metric_id 必须为 1–58 整数。')
        mid=int(mid)
        if not finite(r.value): raise ValueError(f'{f} #{mid} 的补充值无效。')
        for c in ['source','protocol','unit']:
            if pd.isna(r[c]) or not str(r[c]).strip(): raise ValueError(f'{f} #{mid} 缺少 {c}，无法追溯实验数据。')
        if (f,mid) in out: raise ValueError(f'实验指标重复：{f} #{mid}')
        if mid in units and units[mid]!=str(r.unit).strip(): raise ValueError(f'#{mid} 的补充实验单位不一致，请先统一单位。')
        units[mid]=str(r.unit).strip()
        if mid in sc.ASSAY_UNITS and (str(r.unit).strip() != sc.ASSAY_UNITS[mid] or float(r.value) < 0):
            raise ValueError(f'#{mid} 的实验补充必须为非负值，单位须为 {sc.ASSAY_UNITS[mid]}。')
        if mid in MAP and str(r.unit).strip()!=MAP[mid][1]:
            expected=MAP[mid][1] or '无量纲（此类请使用原始计算值）'
            raise ValueError(f'#{mid} 补充实验单位必须为 {expected}，不自动换算。')
        out[f,mid]={'value':float(r.value),'unit':str(r.unit).strip(),'source':str(r.source),'protocol':str(r.protocol)}
    audit.append(f'补充实验导入 {len(out)} 个鱼×指标值，独立保留来源与实验定义。')
    return out,audit

def load_reference(path,cfg):
    """Reference sample: long (fish_id,metric_id,value) or wide metric columns."""
    if not path: return None,[]
    d=read_csv(path);d.columns=d.columns.str.strip()
    vals={}
    if {'fish_id','metric_id','value'} <= set(d.columns):
        if 'status' in d: d=d[~d['status'].astype(str).isin(['不可用','缺少条件','不适用','已关闭'])]
        d = d.copy()
        d['metric_id'] = d['metric_id'].astype(str).str.strip().str.upper().str.replace(r'^(\d+)\.0+$', r'\1', regex=True)
        d['fish_id'] = d['fish_id'].astype('string').str.strip()
        if d['fish_id'].isna().any() or d['fish_id'].eq('').any() or d.duplicated(['fish_id', 'metric_id']).any():
            raise ValueError('固定参考样本每尾鱼每项指标只允许一条记录，且鱼编号不能为空。')
        for mid,g in d.groupby('metric_id'):
            v=pd.to_numeric(g['value'],errors='coerce').dropna().tolist()
            if v: vals[mid]=v
    else:
        if 'fish_id' not in d or d['fish_id'].isna().any() or d['fish_id'].astype(str).str.strip().duplicated().any():
            raise ValueError('宽表参考样本须包含唯一的 fish_id，每尾鱼一行。')
        for mid in range(1,59):
            key=MAP.get(mid,(None,''))[0];col=None
            if key:
                for c in d.columns:
                    if f'[{key}]' in c: col=c;break
                if col is None and key in d.columns: col=key
            if col is None:
                for cand in (f'm{mid}',str(mid)):
                    if cand in d.columns: col=cand;break
            if col: vals[str(mid)]=pd.to_numeric(d[col],errors='coerce').dropna().tolist()
        for r in ev.event_rules(cfg):
            c=str(r['id'])
            if c in d.columns: vals[c]=pd.to_numeric(d[c],errors='coerce').dropna().tolist()
    if not vals: raise ValueError('参考样本中没有可识别的指标列。可用长表 fish_id,metric_id,value，或本程序导出的“原始个体特征.csv”。')
    stats=sc.reference_stats(vals)
    if not stats: raise ValueError('参考样本中每个指标的有效值都不足 5 个，无法建立标准化基准。')
    audit=[f'参考样本：{len(d)} 行，{len(stats)} 项指标有足够数据（每项≥5）。标准化采用中位数与 MAD（1.4826×MAD，必要时改用 IQR 或标准差）。']
    return {'metrics':stats,'file':str(pathlib.Path(path).resolve()),
            'sha256':hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest(),
            'fish_count':d['fish_id'].nunique(),'usable_metrics':len(stats)},audit

def analyze(paths,cfg=None,supplement=None,progress=lambda s:None,events_path=None,reference_path=None,repeat_path=None):
    cfg=upgrade_config(cfg or default_config());validate_config(cfg)
    d,audit=load_inputs(paths,cfg,progress); e=cfg['engine']
    dif=d.groupby(['fish_id','segment_id'],sort=False).timestamp_ms.diff()/1000
    vals=dif[dif>0]
    if vals.empty: raise ValueError('没有同一鱼、同一片段的连续时间点。')
    frame_dt=float(vals.median());span=float(d.timestamp_ms.max()/1000+frame_dt)
    ids=sorted(d.fish_id.unique()); rows=[];ks=[]
    tracks = dict(tuple(d.groupby('fish_id', sort=False)))
    sessions = d.groupby('session_id')
    session_sizes = sessions.fish_id.nunique()
    session_spans = (sessions.timestamp_ms.max() - sessions.timestamp_ms.min()) / 1000 + frame_dt
    context = cfg['input'].get('context', '自动')
    if context == '独处' and (session_sizes > 1).any():
        raise ValueError('独处实验每个 session_id 只能包含一尾鱼。')
    solo = {f for f, track in tracks.items()
            if context == '独处' or (context == '自动' and session_sizes[track.session_id.iloc[0]] == 1)}
    grouped = {f for f, track in tracks.items() if session_sizes[track.session_id.iloc[0]] >= 2}
    module_settings = cfg['input']['modules']
    for key, label in sc.MODULES.items():
        audit.append(f'{label}模块 · {"开启" if module_settings[key] else "关闭"}，仅适用于群体实验。')
    repeat_data = stability.load(repeat_path, read_csv) if repeat_path else None
    for i,f in enumerate(ids):
        progress(f'计算个体 {i+1}/{len(ids)}：{f}')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',RuntimeWarning)
            m,k=fm.fish_metrics(tracks[f],f,frame_dt,float(session_spans[tracks[f].session_id.iloc[0]]),e)
        m['fish_id']=f
        if 'valid' in k:
            m['valid_steps']=int(k.valid.sum());m['valid_step_time_s']=float(k.step_dt.sum())
            ks.append(k)
        else: m['valid_steps']=0;m['valid_step_time_s']=0.
        track = tracks[f]
        dt = track.groupby('segment_id').timestamp_ms.diff() / 1000
        m['raw_points'] = len(track)
        m['static_pct'] = 100 - m['ptm_pct'] if finite(m.get('ptm_pct')) else np.nan
        m['path_per_valid_s_m_s'] = m.get('speed_mean', np.nan)
        m['center_zone_time_s'] = (m['center_zone_pct'] * m['tracked_time_s'] / 100
                                   if finite(m.get('center_zone_pct')) else np.nan)
        m['long_gaps'] = int((dt > e['max_gap_factor'] * frame_dt).sum())
        m['track_breaks'] = int(track.segment_id.nunique() - 1 + m['long_gaps'])
        m['interpolated_pct'] = 100 * track.point_type.eq('interpolated').mean()
        m['position_error_points'] = int(track.loc[track.point_type.isin(e['point_types_position']), 'pos_sd_m'].notna().sum())
        m['out_of_bounds'] = bool(track.z_m.lt(0).any())
        good = dt[(dt > 0) & (dt <= e['max_gap_factor'] * frame_dt)]
        m['irregular_steps'] = bool(len(good) and not np.allclose(good, frame_dt, rtol=.05, atol=1e-6))
        if m['long_gaps']:
            m['warnings'] = (m.get('warnings','') + '；存在长缺口，跨缺口运动步已排除').strip('；')
        rows.append(m)
    per=pd.DataFrame(rows).set_index('fish_id',drop=False)
    progress('计算同步鱼对与群体指标')
    pos=d[d.point_type.isin(e['point_types_position'])]
    kin=pd.concat(ks,ignore_index=True) if ks else pd.DataFrame()
    pair_tables, group_tables, social_warnings = [], [], []
    for session, part in d.groupby('session_id', sort=False):
        session_ids = part.fish_id.unique()
        if not module_settings['social'] or len(session_ids) < 2:
            continue
        soc, pairs, group, warning = social_safe(
            pos[pos.fish_id.isin(session_ids)], kin[kin.fish_id.isin(session_ids)] if len(kin) else kin,
            session_ids, frame_dt, e,
        )
        if warning:
            social_warnings.append(warning)
        if len(pairs):
            pair_tables.append(pairs)
        if len(group):
            group_tables.append(group.assign(session_id=session))
        for f, metrics in soc.items():
            for key, value in metrics.items():
                per.loc[f, key] = value
    pairs = pd.concat(pair_tables, ignore_index=True) if pair_tables else pd.DataFrame()
    group = pd.concat(group_tables, ignore_index=True) if group_tables else pd.DataFrame()
    socwarn = '；'.join(dict.fromkeys(social_warnings))
    if socwarn:
        audit.append(socwarn)
    extras,extraudit=load_supplement(supplement,ids);audit+=extraudit
    event_ind=None;event_notes={};events_df=None;event_file=None;event_sha=None
    active_event_ids = set()
    chase = {}
    if events_path:
        progress('读取事件时间表并计算事件条件指标')
        events_df=ev.load_events(events_path,ids,cfg)
        run_cfg=copy.deepcopy(cfg);run_cfg['_frame_dt']=frame_dt
        present=set(events_df['event'])
        if present & {'feeding', 'disturbance'}:
            event_ind,event_notes=ev.compute(d,ids,events_df,run_cfg)
        if present & ev.CHASE_TYPES and module_settings['attack'] and grouped:
            chase_rows = events_df[events_df.fish_id.isin(grouped) | events_df.fish_id.isna()]
            chase = ev.chase_metrics(d, chase_rows, grouped)
        active_event_ids = ev.active_rule_ids(present)
        overrides = {r['id'] for r in cfg['scoring']['event_rules']}
        cfg['scoring']['event_rules'] = [r for r in ev.event_rules(cfg)
                                         if r['id'] in active_event_ids | overrides]
        event_file=str(pathlib.Path(events_path).resolve())
        event_sha=hashlib.sha256(pathlib.Path(events_path).read_bytes()).hexdigest()
        audit.append(f'事件时间表：{len(events_df)} 条记录，{len(active_event_ids)} 项事件条件指标。')
    reference=None
    if reference_path:
        reference,refaudit=load_reference(reference_path,cfg);audit+=refaudit
    elif cfg['scoring'].get('standardization')=='reference':
        audit.append('未提供参考样本，本次回退为固定上下限演示。正式跨条件比较请使用同一个固定参考群体。')
    result={'version':VERSION,'created':datetime.now().astimezone().isoformat(timespec='seconds'),
      'config':cfg,'input_files':[str(pathlib.Path(p).resolve()) for p in paths],
      'input_sha256':[hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in paths],
      'supplement_file':str(supplement) if supplement else None,
      'supplement_sha256':hashlib.sha256(pathlib.Path(supplement).read_bytes()).hexdigest() if supplement else None,
      'events_file':event_file,'events_sha256':event_sha,
      'reference_file':reference['file'] if reference else None,
      'reference_sha256':reference['sha256'] if reference else None,
      'audit':audit,'frame_dt_s':frame_dt,'span_s':span,'rows':len(d),'fish_ids':ids,
      'individual':per.reset_index(drop=True),'pairs':pairs,'group':group,'trajectories':d,
      'supplement':extras,'social_warning':socwarn,
      'events':events_df,'event_individual':event_ind,'event_notes':event_notes,
      'active_event_ids':active_event_ids,'chase':chase,
      'reference':reference, 'solo_fish':solo, 'grouped_fish':grouped, 'repeat_data':repeat_data,
      'repeat_file':str(pathlib.Path(repeat_path).resolve()) if repeat_path else None,
      'repeat_sha256':hashlib.sha256(pathlib.Path(repeat_path).read_bytes()).hexdigest() if repeat_path else None}
    return rescore(result,cfg)

def rescore(result,cfg):
    cfg=upgrade_config(cfg)
    validate_config(cfg)
    if any(cfg[k]!=result['config'][k] for k in ['engine','input','events']):
        raise ValueError('计算参数或输入单位已经改变，请重新分析轨迹后评分。')
    result['config']=copy.deepcopy(cfg);rules={r['id']:r for r in cfg['scoring']['rules']}
    event_rules = {r['id']: r for r in ev.event_rules(cfg)}
    erules = {mid: r for mid, r in event_rules.items() if mid in result['active_event_ids']}
    settings = cfg['scoring']
    planned_rules = {**rules, **event_rules}
    plan = sc.weight_plan(settings, planned_rules)
    ref = (result.get('reference') or {}).get('metrics') or {}
    standard = settings['standardization']
    if standard == 'reference' and not ref:
        standard = 'fixed'
    result['standardization'] = standard
    q=cfg['quality'];e=cfg['engine'];total_metrics=58+len(erules)
    blocks = {name: dim['weight'] for name, dim in settings['dimensions'].items() if dim['weight'] > 0}
    result['composite_blocks'] = blocks
    result['score_title'] = ('活动与探索参考分' if blocks.keys() == {'活跃性', '探索性'} else '方案综合分')
    metric_names = {m['id']: m['name'] for m in CATALOG['metrics']}
    metric_names.update({mid: r['name'] for mid, r in event_rules.items()})
    result['weights'] = pd.DataFrame([
        (mid, metric_names[mid], dim, block * 100, local * 100, final * 100, basis)
        for mid in [*plan, *(mid for mid in metric_names if mid not in plan)]
        for owner in [metric_block(mid, plan)]
        for dim, block, local, final in [plan.get(mid, (owner, blocks.get(owner, 0)/100, 0, 0))]
        for basis in [sc.BASIS.get(mid, '用于展示与质量检查')]
    ], columns=sc.WEIGHT_COLUMNS)
    signatures, scale_id = stability.score_signatures(cfg, plan, planned_rules, standard, result.get('reference_sha256'))
    result['scale_id'] = scale_id
    per=result['individual'].set_index('fish_id',drop=False)
    ein=result.get('event_individual');enotes=result.get('event_notes') or {}
    details=[];scores=[];dimrows=[]
    event_targets = {f: set(ev.for_fish(result['events'], f).event)
                     for f in result['fish_ids']} if result.get('events') is not None else {}
    for f in result['fish_ids']:
        m=per.loc[f].to_dict() if f in per.index else {};reasons=[];my=[];subs={}
        missing = {}
        for key, name in sc.MODULES.items():
            if f in result['solo_fish']:
                missing[name] = ('不适用', '独处实验')
            elif not cfg['input']['modules'][key]:
                missing[name] = ('已关闭', '本次方案关闭了该模块')
            elif f not in result['grouped_fish']:
                missing[name] = ('证据不足', '本场实验仅跟踪到一尾鱼')
        if m.get('valid_steps',0)<q['min_score_steps']: reasons.append('有效运动步不足')
        if m.get('valid_step_time_s',0)<q['min_score_duration_s']: reasons.append('有效运动时长不足')
        if not finite(m.get('coverage_pct')) or m.get('coverage_pct',0)<q['min_score_coverage_pct']: reasons.append('跟踪覆盖率不足')
        if m.get('n_steps_over_cap',0)/max(1,m.get('raw_points',0)-m.get('n_segments',0))*100>q['max_bad_step_pct']: reasons.append('跳点比例过高')
        if m.get('n_outside_tank',0)>0 or m.get('n_above_water',0)>0 or m['out_of_bounds']:
            reasons.append('坐标超出水体边界')
        irregular = m['irregular_steps']
        for meta in CATALOG['metrics']:
            mid=meta['id'];rule=rules[mid];value=None;unit='';status='缺少条件';reason='需要对应实验装置、事件标注或独立重复实验。';source='';note=NOTES.get(mid,'')
            if mid in MAP:
                key,unit=MAP[mid];value=m.get(key);source=f'轨迹计算：{key}'
                if finite(value):
                    status='已计算';reason=''
                    if m.get('tracked_time_s',0)<e['min_tracked_time_s']: status='谨慎使用';reason='有效跟踪时长低于配置的研究建议时长'
                    if mid in FINE and (1/result['frame_dt_s']<e['min_fps_fine_kinematics'] or irregular):
                        status='不可用';reason='采样率不足或采样不规则，不进入评分'
                    if mid in {5,7,34,35,36}: status='谨慎使用';reason='自由游动情境的变体，不能直接解释为原实验性格'
                else: value=None;reason=result['social_warning'] if mid in SOCIAL and result['social_warning'] else '无满足计算条件的数据（例如无运动回合、同帧同伴或相关维数点数不足）。'
            module = '社会性' if mid in SOCIAL else '攻击性' if mid in ATTACK else None
            extra=result['supplement'].get((f,mid))
            if module in missing:
                value = None
                status, reason = missing[module]
            elif extra:
                value=extra['value'];unit=extra['unit'];status='实验补充';reason='';source=extra['source'];note='实验定义：'+extra['protocol']
            sub = None
            if mid in plan and plan[mid][2] > 0 and finite(value) and status not in ['不可用','缺少条件','不适用']:
                sub, subreason = sc.indicator_subscore(value,rule,standard,ref)
                if sub is None:
                    status, reason = '缺少评分基准', subreason
                else:
                    subs[mid] = sub
            my.append({'fish_id':f,'metric_id':mid,'name':meta['name'],'dimension':meta['dimension'].replace('\n',' '),
              'value':float(value) if finite(value) else None,'unit':unit,'status':status,'reason':reason,
              'weight':rule['weight'],'direction':rule['direction'],'low':rule['low'],'high':rule['high'],
              'subscore':sub,'contribution':None,'source':source,'notes':note,'references':meta['references'],
              'direction_pending':mid in {20, 34, 45}})
        for mid,er in erules.items():
            value=None;status='缺少条件';reason='未提供事件时间表';note=er.get('note','')
            source = '事件时间表计算'
            if mid.startswith('A'):
                source = '人工核验追逐事件与观察区间'
                if '攻击性' in missing:
                    status, reason = missing['攻击性']
                elif f in result['chase']:
                    value, status, reason = result['chase'][f][mid], '已计算', ''
                else:
                    reason = '未提供该鱼的追逐观察区间'
            elif ein is not None and f in ein.index:
                value=ein.loc[f,mid] if mid in ein.columns else None
                if finite(value): status='已计算';reason=''
                else: status='缺少条件';reason=enotes.get(f,{}).get(mid,'事件窗口内无有效数据')
            sub = None
            if mid in plan and plan[mid][2] > 0 and finite(value):
                sub, subreason = sc.indicator_subscore(value,er,standard,ref)
                if sub is None:
                    status, reason = '缺少评分基准', subreason
                else:
                    subs[mid] = sub
            my.append({'fish_id':f,'metric_id':mid,'name':er['name'],'dimension':er.get('dimension',''),
              'value':float(value) if finite(value) else None,'unit':er.get('unit',''),'status':status,'reason':reason,
              'weight':float(er.get('weight') or 0),'direction':er.get('direction','正向'),'low':er.get('low'),'high':er.get('high'),
              'subscore':sub,'contribution':None,'source':source,'notes':note,
              'references':er.get('references',''),'direction_pending':False})
        if (f, 1) not in result['supplement']:
            missing['勇敢性'] = ('缺少实验', '缺少熟悉风险情境下的避难所实验记录 #1')
        if '攻击性' not in missing:
            if settings['attack_basis'] == 'chase' and f not in result['chase']:
                missing['攻击性'] = ('缺少实验', '缺少该鱼的追逐观察区间')
            elif settings['attack_basis'] == 'all_attacks' and (f, 28) not in result['supplement']:
                missing['攻击性'] = ('缺少实验', '缺少独立攻击实验的人工标注 #28')
        for dimension, event in (('摄食积极性', 'feeding'), ('应激反应与恢复', 'disturbance')):
            if event not in event_targets.get(f, set()):
                missing[dimension] = ('缺少实验', '未提供该鱼的对应事件')
        dims, score, contributions = sc.aggregate(subs, plan, reasons, missing, q['min_available_weight_pct'])
        weight_pct = sum(final * 100 for mid, (_, _, _, final) in plan.items() if mid in subs)
        for row in my:
            row['contribution'] = contributions.get(row['metric_id'])
        details.extend(my)
        dcols = {f'维度_{name}': d['score'] for name, d in dims.items()}
        limited = [name for name, d in dims.items() if d['in_composite'] and d['evidence'] != '通过门槛']
        if not blocks:
            score_status = '仅报告维度分'
        elif score is not None:
            score_status = '完整维度'
        else:
            score_status = '；'.join(reasons) or '暂缺：' + '、'.join(limited)
        quality = {key: m.get(key) for key in ('valid_steps', 'track_breaks', 'interpolated_pct',
                    'pos_sd_mm_median', 'position_error_points', 'coverage_pct', 'valid_step_time_s')}
        scores.append({'fish_id':f, 'score':score, 'social_score':dims['社会性']['score'], **dcols,
          'label':sc.grade(score), 'score_status':score_status,
          'available_metrics':sum(r['value'] is not None for r in my),'total_metrics':total_metrics,
          'scored_metrics':len(subs),'available_weight_pct':weight_pct, **quality,
          'warnings':m.get('warnings','')})
        for name, dim in dims.items():
            dimrows.append({'fish_id': f, 'dimension': name, **dim, **quality,
                            'scale_id': signatures[name]})
    result['details']=pd.DataFrame(details);result['scores']=pd.DataFrame(scores)
    result['total_metrics']=total_metrics
    result['dimensions']=pd.DataFrame(dimrows)
    disabled = {label for key, label in sc.MODULES.items() if not cfg['input']['modules'][key]}
    result['stability'], result['repeat_observations'] = stability.analyze(result.get('repeat_data'), signatures, disabled)
    order=[m['id'] for m in CATALOG['metrics']]+list(erules)
    stats=[]
    for mid in order:
        rs=result['details'][result['details'].metric_id.astype(str)==str(mid)]
        values=rs.value.dropna();valid=rs[~rs.status.isin(['不可用','不适用','已关闭'])].value.dropna()
        stats.append({'metric_id':mid,'name':rs.iloc[0]['name'],'unit':rs.iloc[0]['unit'],
          'total_fish':len(rs),'numeric_count':len(values),'usable_count':len(valid),'missing_count':int(rs.value.isna().sum()),
          'mean':float(valid.mean()) if len(valid) else None,'median':float(valid.median()) if len(valid) else None,
          'std':float(valid.std(ddof=1)) if len(valid)>1 else None,'min':float(valid.min()) if len(valid) else None,'max':float(valid.max()) if len(valid) else None})
    result['stats']=pd.DataFrame(stats)
    return result
