"""Functional acceptance checks for 1.3 scoring, events, reference standardization and export."""
import copy, json, pathlib, tempfile, unittest
import numpy as np
import pandas as pd
from analysis import analyze, default_config, rescore, load_inputs, load_supplement, upgrade_config, ASSETS, VERSION
from exporter import export_all


def event_fixture(path):
    pd.DataFrame([
        {'event': '投喂', 'start_s': 5, 'end_s': 15, 'x_m': .30, 'y_m': 0, 'radius_m': .20},
        {'event': '惊扰', 'start_s': 30, 'end_s': 35},
    ]).to_csv(path, index=False, encoding='utf-8-sig')


class FunctionalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.example = ASSETS / 'examples/合成示例_三条鱼.csv'
        cls.result = analyze([cls.example])

    def test_enabled_and_row_counts(self):
        self.assertEqual(sum(r['weight'] > 0 for r in default_config()['scoring']['rules']), 9)
        s = self.result['scores'].set_index('fish_id').score
        self.assertTrue(s.dropna().between(0, 100).all())
        self.assertEqual(len(self.result['stats']), 58)
        self.assertEqual(len(self.result['details']), 3 * 58)
        self.assertEqual(self.result['config']['version'], VERSION)

    def test_independent_module_controls_and_single_fish(self):
        targets = ('攻击性', '社会性')
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            source = pd.read_csv(self.example)
            fish = source.fish_id.iloc[0]
            one = root/'solo.csv'
            source[source.fish_id.eq(fish)].to_csv(one,index=False)
            supp = root/'supp.csv'
            pd.DataFrame([(fish,28,2,'次/min','人工核验','攻击观察')],
                         columns=['fish_id','metric_id','value','unit','source','protocol']).to_csv(supp,index=False)
            cfg = default_config()
            next(r for r in cfg['scoring']['rules'] if r['id']==28).update(low=0,high=10)
            r = analyze([one],cfg,supplement=supp)
            self.assertTrue(r['dimensions'].query('dimension in @targets').evidence.eq('不适用').all())
            self.assertTrue(r['details'].query('metric_id==28').value.isna().all())

            cfg['input']['modules']['attack'] = False
            r = analyze([self.example],cfg,supplement=supp)
            self.assertTrue(r['dimensions'].query("dimension=='攻击性'").evidence.eq('已关闭').all())
            self.assertTrue(r['dimensions'].query("dimension=='社会性'").score.notna().all())
            cfg['input']['modules'] = {'attack': True, 'social': False}
            r = analyze([self.example],cfg,supplement=supp)
            self.assertTrue(r['pairs'].empty and r['group'].empty)
            self.assertTrue(r['dimensions'].query("dimension=='社会性'").evidence.eq('已关闭').all())
            row = r['dimensions'].query("fish_id==@fish and dimension=='攻击性'").iloc[0]
            self.assertAlmostEqual(row.score,20)

    def test_chase_scoring_and_declared_composite(self):
        timeline = ASSETS/'examples'/'事件时间表_追逐_合成示例.csv'
        cfg = default_config()
        cfg['scoring']['attack_basis'] = 'chase'
        cfg['scoring']['event_rules'] = [{'id':'A05','weight':1,'direction':'正向','low':0,'high':10}]
        for name, weight in [('活跃性',30),('探索性',30),('攻击性',40)]:
            cfg['scoring']['dimensions'][name]['weight'] = weight
        r = analyze([self.example],cfg,events_path=timeline)
        dims = r['dimensions'].set_index(['fish_id','dimension'])
        detail = r['details'].set_index(['fish_id','metric_id'])
        self.assertEqual(detail.loc[('SYNTH_HIGH','A05N'),'value'],2)
        self.assertEqual(detail.loc[('SYNTH_HIGH','A06'),'value'],5)
        self.assertEqual(detail.loc[('SYNTH_HIGH','A00'),'value'],40)
        self.assertEqual(detail.loc[('SYNTH_HIGH','A05'),'value'],3)
        self.assertEqual(detail.loc[('SYNTH_LOW','A05N'),'value'],0)
        self.assertTrue(pd.isna(detail.loc[('SYNTH_MID','A05N'),'value']))
        scores = r['scores'].set_index('fish_id')
        self.assertEqual(r['score_title'],'方案综合分')
        self.assertAlmostEqual(scores.loc['SYNTH_HIGH','score'],
                               .3*dims.loc[('SYNTH_HIGH','活跃性'),'score']+
                               .3*dims.loc[('SYNTH_HIGH','探索性'),'score']+12)
        self.assertTrue(pd.isna(scores.loc['SYNTH_MID','score']))
        weights = r['weights'].set_index('metric_id')
        self.assertEqual(weights.loc[28,'local_weight_pct'],0)
        self.assertEqual(weights.loc['A05','final_weight_pct'],40)
        self.assertEqual(weights.loc['A06','local_weight_pct'],0)
        cfg['input']['modules']['attack'] = False
        disabled = analyze([self.example],cfg,events_path=timeline)
        self.assertTrue(disabled['scores'].score.isna().all())
        self.assertTrue(disabled['details'].query("metric_id=='A05N'").value.isna().all())
        self.assertTrue(disabled['dimensions'].query("dimension=='攻击性'").evidence.eq('已关闭').all())

    def test_chase_mark_requires_observation_and_valid_target(self):
        timeline = ASSETS/'examples'/'事件时间表_追逐_合成示例.csv'
        rows = pd.read_csv(timeline)
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t)/'events.csv'
            cases = [
                (rows[rows.event.eq('追逐')], '缺少追逐观察区间'),
                (rows.assign(target_fish_id='UNKNOWN'), '同一实验内的另一尾'),
                (pd.concat([rows, rows.iloc[1:2]],ignore_index=True), '互不重叠'),
            ]
            for bad, message in cases:
                bad.to_csv(p,index=False)
                with self.assertRaisesRegex(ValueError,message):
                    analyze([self.example],events_path=p)

    def test_zero_and_full_composite_plans(self):
        cfg = default_config()
        blocks = cfg['scoring']['dimensions']
        for dim in blocks.values():
            dim['weight'] = 0
        r = rescore(copy.deepcopy(self.result),cfg)
        self.assertTrue(r['scores'].score.isna().all())
        self.assertTrue(r['scores'].score_status.eq('仅报告维度分').all())
        self.assertTrue(r['dimensions'].query("dimension=='活跃性'").score.notna().all())
        for name in blocks:
            blocks[name]['weight'] = 10
        with self.assertRaisesRegex(ValueError,'合计须为 100%'):
            rescore(copy.deepcopy(self.result),cfg)
        blocks['活跃性']['weight'] = 40
        r = rescore(copy.deepcopy(self.result),cfg)
        self.assertTrue(r['scores'].score.isna().all())
        self.assertAlmostEqual(r['weights'].final_weight_pct.sum(),100)

    def test_contributions_reconcile(self):
        for f, g in self.result['details'].groupby('fish_id'):
            score = self.result['scores'].set_index('fish_id').loc[f, 'score']
            if pd.isna(score):
                continue
            self.assertAlmostEqual(score, g.contribution.fillna(0).sum(), places=8)

    def test_dimension_hierarchy_and_social_separation(self):
        dims = self.result['dimensions']
        comp = dims[dims.in_composite]
        for f, g in comp.groupby('fish_id'):
            score = self.result['scores'].set_index('fish_id').loc[f, 'score']
            if pd.notna(score):
                self.assertAlmostEqual(score, g.score.dropna().mean(), places=8)
        c = default_config()
        for r in c['scoring']['rules']:
            if r['id'] in {26, 48, 49, 50, 51, 52, 53, 54}:
                r['weight'] = 0
        r2 = rescore(copy.deepcopy(self.result), c)
        a = self.result['scores'].set_index('fish_id').score
        b = r2['scores'].set_index('fish_id').score
        for f in a.index:
            if pd.notna(a[f]):
                self.assertAlmostEqual(a[f], b[f], places=8)
        self.assertTrue(r2['scores'].social_score.isna().all())

    def test_redundant_metrics_remain_observations(self):
        for mid in [5, 8, 13, 14, 19, 46, 50, 53]:
            rows = self.result['details'].query('metric_id == @mid')
            self.assertTrue(rows.subscore.isna().all())
            self.assertTrue(rows.value.notna().any())
        per = self.result['individual']
        np.testing.assert_allclose(per.path_per_valid_s_m_s, per.speed_mean)
        np.testing.assert_allclose(per.static_pct + per.ptm_pct, 100)
        np.testing.assert_allclose(per.center_zone_time_s / per.tracked_time_s * 100, per.center_zone_pct)
        weights = self.result['weights']
        active = weights.query('local_weight_pct > 0')
        self.assertAlmostEqual(active.final_weight_pct.sum(), 100)
        np.testing.assert_allclose(active.groupby('dimension').local_weight_pct.sum(), 100)
        np.testing.assert_allclose(active.final_weight_pct, active.block_weight_pct * active.local_weight_pct / 100)

    def test_46_direction_and_legacy_upgrade(self):
        self.assertEqual(next(r for r in default_config()['scoring']['rules'] if r['id'] == 46)['direction'], '反向')
        old = default_config(); old['version'] = '1.2.0'
        next(r for r in old['scoring']['rules'] if r['id'] == 46)['direction'] = '正向'
        self.assertEqual(next(r for r in upgrade_config(old)['scoring']['rules'] if r['id'] == 46)['direction'], '反向')

    def test_event_timeline_adds_metrics(self):
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / 'events.csv'; event_fixture(p)
            r = analyze([self.example], events_path=p)
            self.assertEqual(r['total_metrics'], 63)
            self.assertEqual(len(r['details']), 3 * 63)
            self.assertEqual(len(r['config']['scoring']['event_rules']), 5)
            self.assertTrue(r['event_individual']['F06'].notna().any())
            self.assertIn('摄食积极性', r['dimensions'].dimension.unique())

    def test_reference_sample_standardization(self):
        with tempfile.TemporaryDirectory() as t:
            rows = []
            base = self.result['details']
            for mid in range(1, 59):
                vals = base[base.metric_id == mid].value.dropna().tolist()
                for k in range(6):
                    if vals:
                        rows.append({'fish_id': f'R{k}', 'metric_id': mid,
                                     'value': float(vals[k % len(vals)]) * (1 + 0.03 * k)})
            p = pathlib.Path(t) / 'ref.csv'; pd.DataFrame(rows).to_csv(p, index=False, encoding='utf-8-sig')
            r = analyze([self.example], reference_path=p)
            self.assertEqual(r['standardization'], 'reference')
            self.assertTrue(r['reference']['usable_metrics'] >= 10)
            self.assertTrue(r['scores'].score.notna().any())

    def test_missing_reference_dimension_does_not_redistribute_weight(self):
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / 'ref.csv'
            pd.DataFrame([{'fish_id': f'R{i}', 'metric_id': mid, 'value': i / 10}
                          for i in range(5) for mid in [17, 18]]).to_csv(p,index=False)
            r = analyze([self.example], reference_path=p)
            dims = r['dimensions']
            self.assertTrue(dims.query("dimension == '活跃性'").score.notna().all())
            self.assertTrue(dims.query("dimension == '探索性'").score.isna().all())
            self.assertTrue(r['scores'].score.isna().all())
            self.assertTrue(r['details'].contribution.isna().all())

    def test_changed_engine_requires_reanalysis(self):
        c = default_config(); c['engine']['v_move_m_s'] = .1
        with self.assertRaisesRegex(ValueError, '重新分析'): rescore(copy.deepcopy(self.result), c)

    def test_quality_gate_preserves_missing(self):
        c = default_config(); c['quality']['min_score_duration_s'] = 300
        r = rescore(copy.deepcopy(self.result), c)
        self.assertTrue(r['scores'].score.isna().all())
        self.assertTrue(r['details'].query('metric_id==1').value.isna().all())

    def test_duplicate_input_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '同一鱼'): load_inputs([self.example, self.example], default_config())

    def test_single_short_track_exports_without_social(self):
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / 'tiny.csv'; pd.read_csv(self.example).iloc[:2].to_csv(p, index=False)
            r = analyze([p]); self.assertTrue(r['scores'].score.isna().all())
            self.assertEqual(len(r['details']), 58); export_all(r, pathlib.Path(t) / 'out')

    def test_seconds_alias(self):
        with tempfile.TemporaryDirectory() as t:
            d = pd.read_csv(self.example); d['time_s'] = d.pop('timestamp_ms') / 1000
            p = pathlib.Path(t) / 'seconds.csv'; d.to_csv(p, index=False)
            r = analyze([p]); self.assertAlmostEqual(r['span_s'], self.result['span_s'])

    def test_segment_boundary_does_not_add_distance(self):
        with tempfile.TemporaryDirectory() as t:
            d = pd.DataFrame({'fish_id': ['F'] * 8, 'segment_id': [1] * 4 + [2] * 4,
                              'timestamp_ms': list(range(0, 800, 100)),
                              'x_m': [0] * 4 + [.5] * 4, 'y_m': [0] * 8, 'z_m': [.4] * 8})
            p = pathlib.Path(t) / 'segment.csv'; d.to_csv(p, index=False); r = analyze([p])
            self.assertAlmostEqual(r['individual'].iloc[0].path_length_m, 0)

    def test_supplement_and_custom_mode(self):
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / 'supp.csv'
            pd.DataFrame([{'fish_id': 'SYNTH_MID', 'metric_id': 1, 'value': 30, 'unit': 's',
                           'source': '人工核验视频A', 'protocol': '出避难所潜伏期'}]).to_csv(p, index=False)
            r = analyze([self.example], supplement=p)
            v = r['details'].query("fish_id=='SYNTH_MID' and metric_id==1").iloc[0]
            self.assertEqual(v.source, '人工核验视频A'); self.assertEqual(v.value, 30)
            self.assertTrue(pd.isna(v.subscore))
            c = default_config(); c['scoring']['mode'] = 'custom'
            c['scoring']['rules'][0].update(weight=5, low=0, high=300)
            updated = rescore(r, c)
            bold = updated['dimensions'].query("fish_id == 'SYNTH_MID' and dimension == '勇敢性'").iloc[0]
            self.assertAlmostEqual(bold.score, 90)
            self.assertFalse(bold.in_composite)
            self.assertTrue(updated['dimensions'].query("dimension == '攻击性'").score.isna().all())

    def test_across_day_stability_uses_matched_fish_and_fixed_scale(self):
        from stability import daily_records
        day1 = daily_records(self.result).query("dimension == '活跃性'").copy()
        day1['test_date'] = '2026-11-01'
        day1['protocol'] = '相同水槽和观察时长'
        day1['body_length_cm'] = 12.0
        day1['water_temp_c'] = 24.0
        day1['feeding_interval_h'] = 5.0
        day1['light_lux'] = 100.0
        day1['test_order'] = [1, 2, 3]
        day1['score'] = [75.0, 20.0, 45.0]
        day2 = day1.assign(test_date='2026-11-02', score=day1.score + 5)
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / 'repeat.csv'
            pd.concat([day1, day2]).to_csv(p, index=False)
            r = analyze([self.example], repeat_path=p)
            row = r['stability'].iloc[0]
            self.assertEqual(row.status, '已估计')
            self.assertEqual((row.fish, row.days, row.observations), (3, 2, 6))
            self.assertAlmostEqual(row.icc, 1)
            self.assertAlmostEqual(row.within_variance, 0)
            self.assertAlmostEqual(row.day_shift, 5)
            pd.concat([day1, day2.assign(scale_id='different')]).to_csv(p, index=False)
            r = analyze([self.example], repeat_path=p)
            self.assertEqual(r['stability'].iloc[0].status, '评分基准或设置不一致')
            pd.concat([day1, day2.iloc[:2]]).to_csv(p, index=False)
            r = analyze([self.example], repeat_path=p)
            self.assertEqual(r['stability'].iloc[0].fish, 2)
            self.assertTrue(pd.isna(r['stability'].iloc[0].icc))

    def test_social_context_and_tracking_quality(self):
        source = pd.read_csv(self.example)
        fish = source[source.fish_id == source.fish_id.iloc[0]].copy()
        fish['pos_sd_m'] = 0.012
        first = fish.index[0]
        fish.loc[first, 'point_type'] = 'interpolated'
        fish.iloc[150:, fish.columns.get_loc('segment_id')] = 2
        fish = fish.drop(fish.index[50:60])
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / 'one.csv'
            fish.to_csv(p,index=False)
            r = analyze([p])
            self.assertEqual(r['dimensions'].query("dimension == '社会性'").iloc[0].evidence, '不适用')
            self.assertEqual(r['scores'].iloc[0].track_breaks, 2)
            self.assertAlmostEqual(r['scores'].iloc[0].interpolated_pct, 100 / len(fish))
            self.assertAlmostEqual(r['scores'].iloc[0].pos_sd_mm_median, 12)
            cfg = default_config()
            cfg['input']['context'] = '群体'
            r = analyze([p], cfg)
            self.assertEqual(r['dimensions'].query("dimension == '社会性'").iloc[0].evidence, '证据不足')

    def test_bad_coordinates_and_infinity_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            d = pd.read_csv(self.example).iloc[:5].copy(); d.loc[0, 'x_m'] = float('inf')
            p = pathlib.Path(t) / 'bad.csv'; d.to_csv(p, index=False)
            with self.assertRaisesRegex(ValueError, '无穷'): analyze([p])

    def test_export_values_and_structure(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as t:
            export_all(self.result, t)
            w = openpyxl.load_workbook(pathlib.Path(t) / '58项指标分析.xlsx', read_only=True, data_only=True)
            self.assertEqual(len(w.sheetnames), 10)
            self.assertEqual(w['58项指标明细'].max_row, 175)
            self.assertEqual(w['58项指标统计'].max_row, 59)
            self.assertEqual(w['维度分'].max_row, 22)
            self.assertEqual(w['个体评分']['B2'].value, None if pd.isna(self.result['scores'].iloc[0].score) else self.result['scores'].iloc[0].score)
            self.assertIsNone(w['58项指标明细']['E2'].value)
            w.close()
            cfg = json.loads((pathlib.Path(t) / '分析参数与权重.json').read_text(encoding='utf-8'))
            self.assertEqual(len(cfg['scoring']['rules']), 58)
            self.assertIn('dimensions', cfg['scoring'])
            self.assertTrue((pathlib.Path(t) / '个体维度分.csv').exists())
            self.assertTrue((pathlib.Path(t) / '跨日复测记录_待填.csv').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
