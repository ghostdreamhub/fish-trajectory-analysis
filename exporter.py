"""Fill the bundled, Artifact Tool authored XLSX template; export standalone HTML."""
from __future__ import annotations
import html, json, math, pathlib, re, zipfile
from datetime import datetime
from xml.etree import ElementTree as ET
import numpy as np
import pandas as pd
from analysis import ASSETS,CATALOG,VERSION,finite
import stability

NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
ET.register_namespace('',NS)

def clean(v):
    if isinstance(v,(dict,list,tuple)):return json.dumps(v,ensure_ascii=False,default=str)
    if v is None:return None
    if isinstance(v,(np.integer,)):return int(v)
    if isinstance(v,(np.floating,)):return float(v) if finite(v) else None
    if isinstance(v,float) and not finite(v):return None
    return v

def clean_json(o):
    if isinstance(o,dict):return {str(k):clean_json(v) for k,v in o.items()}
    if isinstance(o,(list,tuple)):return [clean_json(v) for v in o]
    return clean(o)

def colname(i):
    s=''
    while i:
        i,r=divmod(i-1,26);s=chr(65+r)+s
    return s

def frame_rows(df,headers=None):
    if df.empty and len(df.columns)==0:return [['说明'],['没有符合条件的数据']]
    return [headers or list(df.columns)]+[[clean(v) for v in row] for row in df.itertuples(index=False,name=None)]

WEIGHT_HEADERS = ['编号', '指标', '所属板块', '板块权重/%', '板块内权重/%', '最终权重/%', '设置依据']
QUALITY_FIELDS = ['valid_step_time_s', 'valid_steps', 'coverage_pct', 'track_breaks',
                  'interpolated_pct', 'pos_sd_mm_median', 'position_error_points']
QUALITY_HEADERS = ['有效时长/s', '有效步数', '覆盖率/%', '轨迹断点', '插值/%', '定位误差中位数/mm', '有定位误差记录的点数']
DIM_FIELDS = ['fish_id', 'dimension', 'score', 'grade', 'evidence', 'reason',
              'slots_used', 'slots_total', 'available_pct', 'in_composite']
DIM_HEADERS = ['鱼编号', '维度', '连续得分', '等级', '证据状态', '证据说明', '可用项', '计划项', '可用权重/%', '计入参考分']
STABILITY_HEADERS = ['维度', '情境', '实验方案', '状态', '录入鱼数', '完整配对鱼数',
                     '天数', '观测数', 'ICC(C,1)', '鱼间方差', '鱼内残差方差', '跨日均值最大差', '实验条件范围']


def workbook_data(result):
    scores=result['scores']; dims=result['dimensions']
    columns = ['fish_id', 'score', *[c for c in scores if c.startswith('维度_')], 'label',
               'score_status', 'available_metrics', 'total_metrics', *QUALITY_FIELDS, 'warnings']
    summary=frame_rows(scores[columns], [
        '鱼编号',result['score_title'],*[c.replace('维度_','') for c in columns if c.startswith('维度_')],
        '参考分等级','参考分状态','有数值的指标数','指标总数',*QUALITY_HEADERS,'质量提示'])
    detail=frame_rows(result['details'], ['鱼编号','指标编号','指标名称','目录原维度','数值','单位','状态','证据说明',
        '配置权重','方向','数值下限','数值上限','单项分（0–100）','参考分贡献','来源','计算说明','参考文献','方向待定'])
    stats=frame_rows(result['stats'], ['编号','指标名称','单位','鱼数','有数值鱼数','可用鱼数','缺失鱼数',
        '均值','中位数','标准差','最小值','最大值'])
    per=result['individual']
    per=per[['fish_id']+[c for c in per.columns if c!='fish_id']]
    per=per.rename(columns={k:f'{v[0]} [{k}]'+(f' ({v[1]})' if v[1] else '') for k,v in __import__('legacy_metrics').METRICS.items()})
    q=frame_rows(per)
    pairs=frame_rows(result['pairs'])
    standard=result['standardization']
    formula=('单项分 = 50 + 20 × clip((x − 参考中位数)/稳健标准差, −2.5, 2.5)'
             if standard=='reference' else '单项分 = 100 × clip((x − 下限)/(上限 − 下限), 0, 1)')
    cfg=[['项目','取值'],['软件版本',VERSION],['生成时间',result['created']],
      ['评分名称',result['score_title']],['基准识别码',result['scale_id']],
      ['综合方案',' / '.join(f'{name} {weight:g}%' for name,weight in result['composite_blocks'].items()) or '仅报告维度分'],
      ['攻击性依据','#28 明确攻击频率' if result['config']['scoring']['attack_basis']=='all_attacks' else 'A05 人工标注追逐频率'],
      ['标准化方式','固定参考样本' if standard=='reference' else '固定上下限（演示）'],
      ['评分公式',formula+'，反向取 100 − 单项分。完整板块按计划权重计算参考分。'],
      ['缺失处理','缺失值留空。任一计入的板块或指标缺失，参考分留空。'],
      ['等级','连续得分用于计算，30 与 70 为展示分界。'],
      ['定位误差','来自有效位置点的 pos_sd_m 或 covariance_m2 的协方差迹平方根。'],
      ['跨日重复性',stability.METHOD],
      ['权重性质','工程初值，待物种与实验方案验证。']]
    cfg += [['输入文件',p] for p in result['input_files']]
    cfg += [['输入SHA256',p] for p in result['input_sha256']]
    for key, name in [('events','事件时间表'), ('reference','固定参考样本'), ('repeat','跨日复测记录')]:
        if result.get(f'{key}_file'):
            cfg += [[name,result[f'{key}_file']],[name+' SHA256',result[f'{key}_sha256']]]
    cfg += [['处理记录',p] for p in result['audit']]
    cfg += [['配置JSON',json.dumps(result['config'],ensure_ascii=False)]]
    refs=[['编号','简称','完整引用','DOI / 链接','用途']]+CATALOG['references']
    dimsheet=frame_rows(dims[DIM_FIELDS+QUALITY_FIELDS+['scale_id']], DIM_HEADERS+QUALITY_HEADERS+['维度基准识别码'])
    return [summary,detail,stats,q,pairs,cfg,refs,dimsheet,
            frame_rows(result['weights'], WEIGHT_HEADERS), frame_rows(result['stability'], STABILITY_HEADERS)]

RELNS='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKGNS='http://schemas.openxmlformats.org/package/2006/relationships'
ET.register_namespace('r',RELNS)

def _fill_sheet(root,rows,styles):
    header_style,body_style,float_style=styles
    sd=root.find(f'{{{NS}}}sheetData')
    if sd is None:sd=ET.SubElement(root,f'{{{NS}}}sheetData')
    sd.clear();ncols=max(len(r) for r in rows)
    for ri,values in enumerate(rows,1):
        rr=ET.SubElement(sd,f'{{{NS}}}row',{'r':str(ri),'ht':'34' if ri==1 else '32','customHeight':'1'})
        for ci,v in enumerate(values,1):
            v=clean(v)
            if v is None:continue
            attrs={'r':f'{colname(ci)}{ri}','s':header_style if ri==1 else float_style if isinstance(v,float) else body_style}
            cell=ET.SubElement(rr,f'{{{NS}}}c',attrs)
            if isinstance(v,(int,float)) and not isinstance(v,bool):ET.SubElement(cell,f'{{{NS}}}v').text=str(v)
            else:
                cell.set('t','inlineStr');ss=ET.SubElement(cell,f'{{{NS}}}is');tt=ET.SubElement(ss,f'{{{NS}}}t')
                tt.set('{http://www.w3.org/XML/1998/namespace}space','preserve')
                tt.text=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',str(v))[:32767]
    dim=root.find(f'{{{NS}}}dimension')
    if dim is None:
        dim=ET.Element(f'{{{NS}}}dimension');root.insert(0,dim)
    dim.set('ref',f'A1:{colname(ncols)}{len(rows)}')
    af=root.find(f'{{{NS}}}autoFilter')
    if af is None:af=ET.SubElement(root,f'{{{NS}}}autoFilter')
    af.set('ref',f'A1:{colname(ncols)}{len(rows)}')

def write_xlsx(path,sheets):
    """Fill the bundled template, appending extra worksheets when needed."""
    with zipfile.ZipFile(ASSETS/'report_template.xlsx') as src:
        entries={n:src.read(n) for n in src.namelist()}
    n_template=sum(1 for n in entries if re.fullmatch(r'xl/worksheets/sheet\d+\.xml',n))
    s1=ET.fromstring(entries['xl/worksheets/sheet1.xml'])
    styles_map={c.attrib.get('r'):c.attrib.get('s','0') for r in s1.iter(f'{{{NS}}}row') for c in r.iter(f'{{{NS}}}c')}
    styles=(styles_map.get('A1','0'),styles_map.get('A2','0'),styles_map.get('B2',styles_map.get('A2','0')))
    for idx in range(1,min(n_template,len(sheets))+1):
        name=f'xl/worksheets/sheet{idx}.xml'
        root=ET.fromstring(entries[name]);rows=sheets[idx-1]
        if len(rows)>1048576:raise ValueError('Excel 工作表行数超过上限，请分批导出。')
        _fill_sheet(root,rows,styles)
        entries[name]=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    extra=list(range(n_template+1,len(sheets)+1))
    if extra:
        wb=ET.fromstring(entries['xl/workbook.xml']);sheets_el=wb.find(f'{{{NS}}}sheets')
        rels=ET.fromstring(entries['xl/_rels/workbook.xml.rels'])
        types=ET.fromstring(entries['[Content_Types].xml'])
        for idx in extra:
            nm=f'sheet{idx}.xml';rid=f'R13sheet{idx}'
            root=ET.Element(f'{{{NS}}}worksheet');ET.SubElement(root,f'{{{NS}}}dimension')
            ET.SubElement(root,f'{{{NS}}}sheetData');_fill_sheet(root,sheets[idx-1],styles)
            entries[f'xl/worksheets/{nm}']=ET.tostring(root,encoding='utf-8',xml_declaration=True)
            sheet_name={8:'维度分',9:'评分权重',10:'跨日稳定性'}[idx]
            sh=ET.SubElement(sheets_el,f'{{{NS}}}sheet',{'name':sheet_name,'sheetId':str(idx),f'{{{RELNS}}}id':rid})
            ET.SubElement(rels,f'{{{PKGNS}}}Relationship',{'Type':'http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet','Target':f'/xl/worksheets/{nm}','Id':rid})
            ET.SubElement(types,'{http://schemas.openxmlformats.org/package/2006/content-types}Override',{'PartName':f'/xl/worksheets/{nm}','ContentType':'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'})
        entries['xl/workbook.xml']=ET.tostring(wb,encoding='utf-8',xml_declaration=True)
        entries['xl/_rels/workbook.xml.rels']=ET.tostring(rels,encoding='utf-8',xml_declaration=True)
        entries['[Content_Types].xml']=ET.tostring(types,encoding='utf-8',xml_declaration=True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as dst:
        for name,data in entries.items():dst.writestr(name,data)

def fmt(v):
    if v is None or isinstance(v,float) and not finite(v):return '—'
    if isinstance(v,(float,np.floating)):return f'{v:.4g}'
    return str(v)

def table(df,cols,headers):
    esc=lambda v:html.escape(fmt(v))
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+html.escape(s)+'</th>' for s in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(r[c])+'</td>' for c in cols)+'</tr>' for r in df.to_dict('records'))+'</tbody></table></div>'

def trajectory_svg(df):
    points=[];colors=['#008c95','#5974df','#e09342','#b864b4','#419c67']
    for j,(fid,fish) in enumerate(df.groupby('fish_id',sort=True)):
        if j>=30:break
        for _,g in fish.groupby('segment_id',sort=False):
            if len(g)>800:g=g.iloc[np.linspace(0,len(g)-1,800).astype(int)]
            points.append((j,g[['x_m','y_m']].to_numpy()))
    if not points:return ''
    p=np.concatenate([v for _,v in points]);mn=p.min(0);span=np.maximum(p.max(0)-mn,.01)
    paths=''
    for j,p in points:
        xy=(p-mn)/span*np.array([680,250])+[30,25]
        paths+=f'<polyline fill="none" stroke="{colors[j%len(colors)]}" stroke-width="1.3" opacity=".7" points="'+ ' '.join(f'{x:.1f},{300-y:.1f}' for x,y in xy)+'"/>'
    return '<svg viewBox="0 0 740 310" role="img" aria-label="三维轨迹的水平投影">'+paths+'</svg>'

def radar_svg(dimrows, size=240):
    axes=[(r.dimension,float(r.score)) for r in dimrows.itertuples() if finite(r.score)]
    if len(axes)<3:return ''
    cx=cy=size/2;R=size*0.33
    def pt(i,frac):
        a=-math.pi/2+2*math.pi*i/len(axes)
        return cx+R*frac*math.cos(a),cy+R*frac*math.sin(a)
    grid=''
    for frac in (0.25,0.5,0.75,1.0):
        pts=' '.join(f'{x:.1f},{y:.1f}' for x,y in (pt(i,frac) for i in range(len(axes))))
        grid+=f'<polygon points="{pts}" fill="none" stroke="#d8e4e8" stroke-width="1"/>'
    line=''
    for i in range(len(axes)):
        x,y=pt(i,1.0);line+=f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="#d8e4e8"/>'
    pts=' '.join(f'{x:.1f},{y:.1f}' for x,y in (pt(i,max(0,min(100,axes[i][1]))/100) for i in range(len(axes))))
    labels=''
    for i,(name,_) in enumerate(axes):
        x,y=pt(i,1.16)
        anchor='middle' if abs(x-cx)<8 else ('start' if x>cx else 'end')
        labels+=f'<text x="{x:.1f}" y="{y:.1f}" font-size="10" fill="#40596b" text-anchor="{anchor}">{html.escape(name)}</text>'
    return (f'<svg viewBox="0 0 {size} {size}" role="img" aria-label="维度雷达图">{grid}{line}'
            f'<polygon points="{pts}" fill="#008c95" fill-opacity=".18" stroke="#008c95" stroke-width="2"/>{labels}</svg>')

def write_html(path,r):
    e=html.escape
    scores=r['scores']
    byfish=[]
    details=[]
    for fid, g in r['dimensions'].groupby('fish_id',sort=True):
        chart=''.join(
            '<div class="barrow"><span>'+e(v.dimension)+'</span>'
            + '<div class="track"><div style="width:'+f'{v.score:.4f}'+'%"></div></div><strong>'
            + fmt(v.score)+'</strong></div>'
            for v in g.itertuples() if finite(v.score)
        )
        rows = table(g,DIM_FIELDS[1:-1],DIM_HEADERS[1:-1])
        byfish.append('<details open><summary>'+e(str(fid))+'</summary>'+chart+rows+'</details>')
    for fid,g in r['details'].groupby('fish_id',sort=True):
        details.append('<details><summary>'+e(str(fid))+' · '+str(len(g))+' 条指标</summary>'
                       +table(g,['metric_id','name','value','unit','status','subscore','reason','notes'],
                              ['编号','指标','数值','单位','状态','单项分','原因','说明'])+'</details>')
    refhtml=''.join('<li>'+e(str(x[2]))+' '+e(str(x[3] or ''))+'</li>' for x in CATALOG['references'])
    notices=''.join('<li>'+e(str(x))+'</li>' for x in r['audit']) or '<li>未记录额外导入转换。</li>'
    standard=r['standardization']
    method=('固定参考样本（中位数与稳健标准差） · SHA256 '+e(r['reference_sha256'])
            if standard=='reference' else '固定上下限 · 演示')
    summary=scores[['fish_id',*QUALITY_FIELDS,'score','score_status']]
    composite=' / '.join(f'{name} {weight:g}%' for name,weight in r['composite_blocks'].items()) or '仅报告维度分'
    attack_basis='#28 明确攻击频率' if r['config']['scoring']['attack_basis']=='all_attacks' else 'A05 人工标注追逐频率'
    text=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>鱼类轨迹分析报告</title>
<style>body{{font:15px "Microsoft YaHei",Arial,sans-serif;color:#183446;background:#ffffff;margin:0}}main{{max-width:1140px;margin:auto;padding:36px}}h1{{font-size:29px;margin:8px 0}}h2{{font-size:20px}}.muted{{color:#607687}}.hero,.panel{{background:white;border:1px solid #dce6eb;border-radius:14px;padding:26px;margin:20px 0}}.hero{{border-top:5px solid #008c95}}.cards{{display:flex;gap:16px;flex-wrap:wrap}}.card{{flex:1;min-width:130px;background:#f2f8f9;padding:18px;border-radius:9px}}.card strong{{display:block;font-size:30px;color:#00818a;margin:5px 0}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{text-align:left;padding:10px;border-bottom:1px solid #e3eaef;vertical-align:top;max-width:380px;overflow-wrap:anywhere}}th{{background:#eaf4f5;position:sticky;top:0}}.scroll{{overflow:auto;max-height:650px}}details{{margin:12px 0;border:1px solid #dce6eb;border-radius:8px;padding:14px}}summary{{cursor:pointer;font-weight:bold}}.barrow{{display:flex;gap:15px;align-items:center;margin:10px 0}}.barrow span{{width:150px;overflow-wrap:anywhere}}.track{{background:#e7eef3;height:13px;flex:1;border-radius:7px;overflow:hidden}}.track div{{height:100%;background:#008c95}}button{{background:#008c95;color:white;border:0;padding:10px 18px;border-radius:6px;cursor:pointer}}.note{{background:#fff6df;border-left:4px solid #d99a22;padding:15px;line-height:1.8}}svg{{width:100%;max-height:350px}}li{{line-height:1.8}}.radars{{display:flex;flex-wrap:wrap;gap:12px}}.radar{{width:230px;background:#f7fbfc;border:1px solid #e1eaef;border-radius:10px;padding:8px}}.radarname{{font-weight:bold;font-size:13px;margin:4px 6px}}@media print{{body{{background:white}}main{{padding:0}}button{{display:none}}details{{break-inside:avoid}}.scroll{{max-height:none;overflow:visible}}.panel{{break-inside:auto}}th{{position:static}}}}</style>
<main><div class="hero"><div class="muted">FISH BEHAVIOR · v{VERSION}</div><h1>鱼类三维轨迹行为分析报告</h1><p class="muted">生成时间：{e(r['created'])}</p><button onclick="document.querySelectorAll('details').forEach(x=>x.open=true);window.print()">打印 / 保存为 PDF</button></div>
<div class="cards"><div class="card">分析个体<strong>{len(scores)}</strong></div><div class="card">轨迹点数<strong>{r['rows']:,}</strong></div><div class="card">指标数<strong>{r['total_metrics']}</strong></div></div>
<div class="panel"><h2>维度画像</h2><p>{method}</p><p>各维度使用连续得分，30 与 70 为等级展示分界。攻击性采用 {attack_basis}。摄食及惊扰恢复默认作为补充维度。</p>{''.join(byfish)}</div>
<div class="panel"><h2>轨迹质量与{e(r['score_title'])}</h2><p>板块及权重 · {composite}</p><p>断点包含片段切换与段内长缺口。插值比例按导入点统计。定位误差留空表示无有效估计。方案所需指标齐全时才显示综合结果。</p>{table(summary,list(summary.columns),['鱼编号',*QUALITY_HEADERS,r['score_title'],'综合证据'])}</div>
<div class="panel"><h2>跨日稳定性</h2><p>{e(stability.METHOD)} 同一鱼跨日波动以残差方差表示；负 ICC 表示本次样本的重复性估计较弱。体长、水温、投喂间隔、照度与测试顺序由实验控制，表中列出观察范围。</p>{table(r['stability'],stability.OUTPUT,STABILITY_HEADERS)}</div>
<div class="panel"><h2>评分权重</h2><p>板块权重 × 板块内权重 = 最终权重。仅用于画像的板块最终权重为 0。</p>{table(r['weights'],list(r['weights'].columns),WEIGHT_HEADERS)}</div>
<div class="panel"><h2>轨迹水平投影</h2>{trajectory_svg(r['trajectories'])}<p class="muted">最多展示前30尾鱼，每片段最多800个绘图点。完整轨迹仍保存在输入CSV中。</p></div>
<div class="panel"><h2>指标统计</h2><p>统计仅纳入有数值且未标为“不可用”的个体；谨慎使用与实验补充值保留并在明细中注明。标准差采用样本标准差。</p>{table(r['stats'],['metric_id','name','unit','usable_count','missing_count','mean','median','std','min','max'],['编号','指标','单位','可用鱼数','缺失鱼数','均值','中位数','标准差','最小','最大'])}</div>
<div class="panel"><h2>逐鱼指标明细</h2>{''.join(details)}</div>
<div class="panel"><h2>数据来源与处理</h2><p>轨迹时间跨度：{r['span_s']:.3f} 秒；采样间隔中位数：{r['frame_dt_s']:.6f} 秒。时间来自轨迹时间列，仿真采用物理推进时间。</p><ul>{notices}</ul><p>输入文件：</p><ul>{''.join('<li>'+e(x)+'</li>' for x in r['input_files'])}</ul><p>完整参数、文件校验值、鱼对结果及原始个体特征见同目录 Excel、CSV、JSON。</p></div>
<div class="panel"><h2>文献依据</h2><p>文献支持指标定义与实验范式；本工具的方法学权重不来自已验证的物种量表。ICC(C,1) 见 McGraw 与 Wong（1996，doi:10.1037/1082-989X.1.1.30）。</p><ol>{refhtml}</ol></div></main></html>'''
    pathlib.Path(path).write_text(text,encoding='utf-8')

def export_all(result,folder,progress=lambda s:None):
    folder=pathlib.Path(folder);folder.mkdir(parents=True,exist_ok=True)
    progress('导出 Excel 与 CSV')
    write_xlsx(folder/'58项指标分析.xlsx',workbook_data(result))
    names={'scores':'个体评分.csv','details':'指标明细.csv','stats':'指标统计.csv','individual':'原始个体特征.csv','pairs':'鱼对关系.csv','group':'群体逐帧.csv','dimensions':'个体维度分.csv','weights':'评分权重.csv','stability':'跨日稳定性.csv'}
    for key,name in names.items(): result[key].to_csv(folder/name,index=False,encoding='utf-8-sig')
    stability.daily_records(result).to_csv(folder/'跨日复测记录_待填.csv',index=False,encoding='utf-8-sig')
    if not result['repeat_observations'].empty:
        result['repeat_observations'].to_csv(folder/'跨日复测记录_已导入.csv',index=False,encoding='utf-8-sig')
    if result.get('events') is not None: result['events'].to_csv(folder/'事件时间表_标准化.csv',index=False,encoding='utf-8-sig')
    (folder/'分析参数与权重.json').write_text(json.dumps(clean_json(result['config']),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    audit={k:result.get(k) for k in ['version','created','input_files','input_sha256','supplement_file','supplement_sha256','events_file','events_sha256','reference_file','reference_sha256','repeat_file','repeat_sha256','scale_id','audit','frame_dt_s','span_s','rows','fish_ids','score_title','composite_blocks','standardization','total_metrics']}
    (folder/'数据来源与处理记录.json').write_text(json.dumps(clean_json(audit),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    progress('生成独立 HTML 分析报告')
    write_html(folder/'鱼类行为分析报告.html',result)
    return folder
