from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd


OZ_TO_TONNE = 31.1034768 / 1_000_000


def clean_series(frame, date_col, value_col, scale=1.0):
    out = pd.DataFrame({
        "date": pd.to_datetime(frame[date_col], errors="coerce"),
        "value": pd.to_numeric(frame[value_col], errors="coerce") * scale,
    }).dropna()
    out = out[out["value"] >= 0].sort_values("date").drop_duplicates("date", keep="last")
    return out


def records(frame):
    return [[d.strftime("%Y-%m-%d"), round(float(v), 3)] for d, v in frame[["date", "value"]].itertuples(index=False, name=None)]


class AGInventoryHTMLGenerator:
    """Build the global silver inventory dashboard from local CSV files."""

    def __init__(
        self,
        shfe_csv="data/ag_shfe_stock.csv",
        sge_csv="data/ag_sge_stock.csv",
        lbma_csv="data/ag_lbma_stock.csv",
        comex_csv="data/comex_ag_stock.csv",
    ):
        self.shfe_csv = Path(shfe_csv)
        self.sge_csv = Path(sge_csv)
        self.lbma_csv = Path(lbma_csv)
        self.comex_csv = Path(comex_csv)

    @staticmethod
    def _two_column_csv(path: Path, scale: float) -> pd.DataFrame:
        frame = pd.read_csv(path, encoding="gb18030").astype(object)
        if frame.shape[1] < 2:
            raise ValueError(f"Unexpected inventory CSV layout: {path}")
        values = frame.iloc[:, 1].astype(str).str.replace(",", "", regex=False).str.strip()
        frame[frame.columns[1]] = pd.to_numeric(values, errors="coerce").to_numpy()
        return clean_series(frame, frame.columns[0], frame.columns[1], scale)

    def _payload(self):
        shfe = self._two_column_csv(self.shfe_csv, 1 / 1000)
        sge = self._two_column_csv(self.sge_csv, 1 / 1000)
        lbma = self._two_column_csv(self.lbma_csv, 1000 * OZ_TO_TONNE)
        lbma["date"] = lbma["date"] + pd.offsets.MonthEnd(0)

        comex_raw = pd.read_csv(self.comex_csv, encoding="gb18030")
        comex = clean_series(
            comex_raw.iloc[1:], comex_raw.columns[0], comex_raw.columns[1], OZ_TO_TONNE
        )
        registered = clean_series(
            comex_raw.iloc[1:], comex_raw.columns[0], comex_raw.columns[2], OZ_TO_TONNE
        )
        return {
            "sge": records(sge),
            "shfe": records(shfe),
            "lbma": records(lbma),
            "comex": records(comex),
            "registered": records(registered),
        }

    def generate(self, output_file="site/pgm/ag_inventory.html") -> Path:
        payload = self._payload()
        fragment = PAGE_FRAGMENT.replace(
            "__DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )
        document = build_document(fragment)
        output = Path(output_file)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(document, encoding="utf-8")
        print(f"Silver inventory dashboard generated: {output}")
        print({key: len(value) for key, value in payload.items()})
        return output


PAGE_FRAGMENT = r'''<div id="silver-inventory-report">
  <style>
    #silver-inventory-report { color: var(--foreground); width: min(1680px, calc(100% - 40px)); margin: 0 auto; padding: 28px 0 48px; }
    #silver-inventory-report .hero { padding: 22px 26px; margin-bottom: 18px; background: linear-gradient(135deg, color-mix(in srgb, var(--card) 92%, var(--viz-series-1) 8%), var(--card)); border: 1px solid var(--border); border-radius: 14px; box-shadow: 0 14px 34px rgba(0,0,0,.22); }
    #silver-inventory-report .eyebrow { color: var(--viz-series-1); letter-spacing: .12em; font-size: 12px; margin-bottom: 6px; }
    #silver-inventory-report .hero h1 { margin: 0 0 4px; font-size: 30px; font-weight: 500; }
    #silver-inventory-report .sub { color: var(--muted-foreground); margin: 0; }
    #silver-inventory-report .summary { margin: 14px 0 20px; }
    #silver-inventory-report .viz-stat-value { white-space: nowrap; }
    #silver-inventory-report .section-title { margin: 30px 0 14px; padding-left: 12px; border-left: 4px solid var(--viz-series-1); font-size: 22px; font-weight: 500; }
    #silver-inventory-report .chart-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 26px 24px; }
    #silver-inventory-report .season-feature-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 26px 20px; margin-bottom: 26px; }
    #silver-inventory-report .chart-section { min-width: 0; padding: 18px 18px 12px; background: var(--card); border: 1px solid var(--border); border-radius: 12px; box-shadow: 0 10px 26px rgba(0,0,0,.16); }
    #silver-inventory-report .chart-section h2 { margin-bottom: 3px; }
    #silver-inventory-report .chart-note { color: var(--muted-foreground); margin: 0 0 8px; }
    #silver-inventory-report .legend { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 4px 0 6px; }
    #silver-inventory-report .legend button { appearance: none; border: 0; background: transparent; color: var(--foreground); padding: 2px 0; display: inline-flex; align-items: center; gap: 6px; }
    #silver-inventory-report .legend button[aria-pressed="false"] { color: var(--muted-foreground); text-decoration: line-through; }
    #silver-inventory-report .swatch { width: 18px; height: 3px; display: inline-block; }
    #silver-inventory-report .chart { width: 100%; min-height: 300px; position: relative; }
    #silver-inventory-report svg { display: block; overflow: visible; }
    #silver-inventory-report .axis text { fill: var(--muted-foreground); font-size: 12px; }
    #silver-inventory-report .axis path, #silver-inventory-report .axis line { stroke: var(--border); }
    #silver-inventory-report .grid line { stroke: var(--border); stroke-opacity: .55; }
    #silver-inventory-report .grid path { display: none; }
    #silver-inventory-report .axis-title { fill: var(--foreground); font-size: 12px; }
    #silver-inventory-report .tooltip { position: absolute; pointer-events: none; z-index: 20; background: var(--popover); color: var(--popover-foreground); border: 1px solid var(--border); padding: 8px 10px; border-radius: 6px; box-shadow: 0 8px 24px color-mix(in srgb, var(--foreground) 14%, transparent); opacity: 0; white-space: nowrap; }
    #silver-inventory-report .tooltip .date { color: var(--muted-foreground); margin-bottom: 4px; }
    #silver-inventory-report .tooltip-row { display: flex; justify-content: space-between; gap: 18px; }
    #silver-inventory-report .table-wrap { margin-top: 24px; padding: 18px; background: var(--card); border: 1px solid var(--border); border-radius: 12px; box-shadow: 0 10px 26px rgba(0,0,0,.16); }
    #silver-inventory-report .history-scroll { max-height: 620px; overflow: auto; position: relative; }
    #silver-inventory-report .history-scroll thead th { position: sticky; background: var(--card); z-index: 3; }
    #silver-inventory-report .history-scroll thead tr:first-child th { top: 0; }
    #silver-inventory-report .history-scroll thead tr:nth-child(2) th { top: 34px; }
    #silver-inventory-report .history-scroll tbody tr:hover { background: color-mix(in srgb, var(--muted) 55%, transparent); }
    #silver-inventory-report .table th + th, #silver-inventory-report .table td + td { border-left: 1px solid var(--border); }
    #silver-inventory-report .method { margin-top: 18px; padding: 15px 18px; color: var(--muted-foreground); background: var(--card); border: 1px solid var(--border); border-radius: 10px; }
    #silver-inventory-report .method p { margin: 4px 0; }
    @media (max-width: 760px) {
      #silver-inventory-report .chart-grid { grid-template-columns: 1fr; }
      #silver-inventory-report .season-feature-grid { grid-template-columns: 1fr; }
      #silver-inventory-report { width: min(100% - 20px, 1680px); }
    }
  </style>
  <div class="hero">
    <div class="eyebrow">SILVER INVENTORY RESEARCH</div>
    <h1>全球白银库存</h1>
    <p class="sub">交易所可交割库存与伦敦场外市场库存的历史对比，统一换算为吨</p>
  </div>
  <div class="viz-grid summary" id="inventory-summary"></div>
  <h2 class="section-title">白银库存时序图</h2>
  <div class="chart-grid">
    <section class="chart-section">
      <h2>全球总库存</h2>
      <p class="chart-note text-small">LBMA、COMEX、上期所仓单与上金所库存月末值合计</p>
      <div class="legend" id="total-legend"></div>
      <div class="chart" id="total-chart"></div>
    </section>
    <section class="chart-section">
      <h2>国内库存与海外库存</h2>
      <p class="chart-note text-small">国内＝上期所仓单＋上金所；海外＝LBMA＋COMEX</p>
      <div class="legend" id="region-legend"></div>
      <div class="chart" id="region-chart"></div>
    </section>
    <section class="chart-section">
      <h2>国内库存</h2>
      <p class="chart-note text-small">上期所仓单与上金所库存月末值合计</p>
      <div class="legend" id="domestic-total-legend"></div>
      <div class="chart" id="domestic-total-chart"></div>
    </section>
    <section class="chart-section">
      <h2>海外库存</h2>
      <p class="chart-note text-small">LBMA与COMEX库存月末值合计</p>
      <div class="legend" id="overseas-total-legend"></div>
      <div class="chart" id="overseas-total-chart"></div>
    </section>
    <section class="chart-section">
      <h2>全球主要市场库存</h2>
      <p class="chart-note text-small">月末值；国内库存为上期所仓单与上金所库存之和</p>
      <div class="legend" id="global-legend"></div>
      <div class="chart" id="global-chart"></div>
    </section>
    <section class="chart-section">
      <h2>库存变化指数</h2>
      <p class="chart-note text-small">各市场2021年1月＝100，比较库存变化方向与幅度</p>
      <div class="legend" id="index-legend"></div>
      <div class="chart" id="index-chart"></div>
    </section>
    <section class="chart-section">
      <h2>国内白银库存</h2>
      <p class="chart-note text-small">上期所为交易日仓单；上金所为周末库存</p>
      <div class="legend" id="china-legend"></div>
      <div class="chart" id="china-chart"></div>
    </section>
    <section class="chart-section">
      <h2>COMEX白银库存结构</h2>
      <p class="chart-note text-small">注册仓单与非注册库存，非注册库存＝总库存－注册仓单</p>
      <div class="legend" id="comex-legend"></div>
      <div class="chart" id="comex-chart"></div>
    </section>
  </div>
  <h2 class="section-title">白银库存季节图</h2>
  <div class="season-feature-grid">
    <section class="chart-section">
      <h2>全球库存季节图</h2>
      <p class="chart-note text-small">近5年；国内与海外库存月末值合计</p>
      <div class="legend" id="global-season-legend"></div>
      <div class="chart" id="global-season-chart"></div>
    </section>
    <section class="chart-section">
      <h2>海外库存季节图</h2>
      <p class="chart-note text-small">近5年；LBMA与COMEX月末库存合计</p>
      <div class="legend" id="overseas-season-legend"></div>
      <div class="chart" id="overseas-season-chart"></div>
    </section>
    <section class="chart-section">
      <h2>国内库存季节图</h2>
      <p class="chart-note text-small">近5年；上期所仓单与上金所库存月末值合计</p>
      <div class="legend" id="china-season-legend"></div>
      <div class="chart" id="china-season-chart"></div>
    </section>
  </div>
  <div class="chart-grid">
    <section class="chart-section">
      <h2>LBMA库存季节图</h2>
      <p class="chart-note text-small">近5年；月度库存</p>
      <div class="legend" id="lbma-season-legend"></div>
      <div class="chart" id="lbma-season-chart"></div>
    </section>
    <section class="chart-section">
      <h2>COMEX库存季节图</h2>
      <p class="chart-note text-small">近5年；总库存</p>
      <div class="legend" id="comex-season-legend"></div>
      <div class="chart" id="comex-season-chart"></div>
    </section>
    <section class="chart-section">
      <h2>上期所仓单量季节图</h2>
      <p class="chart-note text-small">近5年；交易日仓单库存</p>
      <div class="legend" id="shfe-season-legend"></div>
      <div class="chart" id="shfe-season-chart"></div>
    </section>
    <section class="chart-section">
      <h2>上金所仓单量季节图</h2>
      <p class="chart-note text-small">近5年；周度库存</p>
      <div class="legend" id="sge-season-legend"></div>
      <div class="chart" id="sge-season-chart"></div>
    </section>
  </div>
  <section class="table-wrap">
    <h2>最新库存概览</h2>
    <div class="table-responsive"><table class="table table-sm" id="latest-table"></table></div>
  </section>
  <section class="table-wrap">
    <h2>日度库存</h2>
    <p class="chart-note text-small">最近7个有库存数据的日期；变化量和变化率均较该市场上一期有效数据计算</p>
    <div class="table-responsive history-scroll"><table class="table table-sm" id="daily-inventory-table"></table></div>
  </section>
  <section class="table-wrap">
    <h2>周度历史库存</h2>
    <p class="chart-note text-small">仅展示2026年起数据；每周取各市场该周最后一个有效库存值，日期为当周实际最后数据日</p>
    <div class="table-responsive history-scroll"><table class="table table-sm" id="history-inventory-table"></table></div>
  </section>
  <div class="method text-small">
    <p>口径：国内原始数据为千克；COMEX原始数据为金衡盎司；LBMA原始值按官方“千金衡盎司”口径解释。1金衡盎司＝31.1034768克。</p>
    <p>频率：上期所、COMEX为交易日；上金所为周度；LBMA为月度。不同市场的“库存”可交割属性不同，适合观察趋势和结构，不宜直接视为完全等价的可用供应。</p>
  </div>
  <div class="tooltip" id="inventory-tooltip" role="tooltip"></div>
  <script src="assets/vendor/d3-7.9.0.min.js"></script>
  <script>
  (() => {
    const root = document.getElementById('silver-inventory-report');
    const raw = __DATA__;
    const parse = d3.timeParse('%Y-%m-%d');
    const chartStart = new Date(2016,0,1);
    const make = (rows, name, color, dash='') => ({name, color, dash, values: rows.map(d => ({date: parse(d[0]), value: d[1]})).filter(d=>d.date>=chartStart).sort((a,b)=>a.date-b.date)});
    const colors = ['var(--viz-series-1)','var(--viz-series-2)','var(--viz-series-3)','var(--viz-series-4)','var(--viz-series-5)','var(--viz-series-6)'];
    const shfe = make(raw.shfe, '上期所仓单', colors[0]);
    const sge = make(raw.sge, '上金所库存', colors[1], '5 4');
    const lbma = make(raw.lbma, 'LBMA库存', colors[2]);
    const comex = make(raw.comex, 'COMEX总库存', colors[3]);
    const registered = make(raw.registered, 'COMEX注册仓单', colors[4]);
    const regMap = new Map(registered.values.map(d=>[+d.date,d.value]));
    const eligible = {name:'COMEX非注册库存',color:colors[5],dash:'5 4',values:comex.values.map(d=>({date:d.date,value:Math.max(0,d.value-(regMap.get(+d.date)||0))})).filter(d=>regMap.has(+d.date))};

    function monthEnd(series) {
      const grouped = d3.group(series.values, d => d3.timeFormat('%Y-%m')(d.date));
      return { ...series, values: Array.from(grouped.values(), v => v[v.length-1]).sort((a,b)=>a.date-b.date) };
    }
    const shfeM=monthEnd(shfe), sgeM=monthEnd(sge), lbmaM=monthEnd(lbma), comexM=monthEnd(comex);
    function combinedChina() {
      const sm=new Map(shfeM.values.map(d=>[d3.timeFormat('%Y-%m')(d.date),d]));
      const gm=new Map(sgeM.values.map(d=>[d3.timeFormat('%Y-%m')(d.date),d]));
      return {name:'国内交易所合计',color:colors[0],values:Array.from(sm.keys()).filter(k=>gm.has(k)).map(k=>({date:sm.get(k).date,value:sm.get(k).value+gm.get(k).value})).sort((a,b)=>a.date-b.date)};
    }
    const chinaM=combinedChina();
    function combineMonthly(name,color,parts) {
      const maps=parts.map(s=>new Map(s.values.map(d=>[d3.timeFormat('%Y-%m')(d.date),d])));
      const keys=Array.from(maps[0].keys()).filter(k=>maps.every(m=>m.has(k)));
      return {name,color,values:keys.map(k=>({date:maps[0].get(k).date,value:d3.sum(maps,m=>m.get(k).value)})).sort((a,b)=>a.date-b.date)};
    }
    const overseasM=combineMonthly('海外库存',colors[2],[lbmaM,comexM]);
    const globalTotalM=combineMonthly('全球总库存',colors[0],[lbmaM,comexM,shfeM,sgeM]);
    const globalSeries=[lbmaM,comexM,chinaM];
    function indexed(series) {
      const base=series.values.find(d=>d.date>=new Date(2021,0,1));
      return {...series,values:base?series.values.filter(d=>d.date>=base.date).map(d=>({date:d.date,value:d.value/base.value*100})):[]};
    }

    function nearest(values, date) {
      return values[d3.bisector(d=>d.date).center(values,date)];
    }
    function change(series, months) {
      const latest=series.values.at(-1); if(!latest) return null;
      const target=d3.timeMonth.offset(latest.date,-months);
      const prior=nearest(series.values,target);
      return prior && prior.value ? (latest.value/prior.value-1)*100 : null;
    }
    const latestDefs=[lbmaM,comexM,shfe,sge,registered];
    const summary=root.querySelector('#inventory-summary');
    [lbmaM,comexM,chinaM].forEach(s=>{
      const d=s.values.at(-1), c=change(s,12);
      summary.insertAdjacentHTML('beforeend',`<div class="card viz-stat"><div class="text-muted">${s.name}</div><div class="viz-stat-value tabular-nums">${d3.format(',.0f')(d.value)} 吨</div><div class="text-small text-muted">${d3.timeFormat('%Y-%m-%d')(d.date)}${c==null?'':` · 同比 ${c>=0?'+':''}${c.toFixed(1)}%`}</div></div>`);
    });

    const table=root.querySelector('#latest-table');
    table.innerHTML='<thead><tr><th>市场</th><th>库存口径</th><th class="text-end">最新值（吨）</th><th class="text-end">最新日期</th><th class="text-end">较前值</th><th class="text-end">同比</th></tr></thead><tbody></tbody>';
    const tbody=table.querySelector('tbody');
    latestDefs.forEach(s=>{
      const d=s.values.at(-1), p=s.values.at(-2), yoy=change(s,12), delta=p?(d.value/p.value-1)*100:null;
      const scope=s.name==='LBMA库存'?'伦敦金库总量':s.name==='COMEX总库存'?'注册＋非注册':s.name==='上期所仓单'?'期货仓单':s.name==='上金所库存'?'指定仓库':'已注册可交割';
      tbody.insertAdjacentHTML('beforeend',`<tr><td>${s.name}</td><td>${scope}</td><td class="text-end tabular-nums">${d3.format(',.1f')(d.value)}</td><td class="text-end text-nowrap">${d3.timeFormat('%Y-%m-%d')(d.date)}</td><td class="text-end tabular-nums">${delta==null?'—':`${delta>=0?'+':''}${delta.toFixed(1)}%`}</td><td class="text-end tabular-nums">${yoy==null?'—':`${yoy>=0?'+':''}${yoy.toFixed(1)}%`}</td></tr>`);
    });

    function metricHeader(defs) {
      return `<thead><tr><th rowspan="2" class="text-nowrap">日期</th>${defs.map(d=>`<th colspan="3" class="text-center">${d.series.name}</th>`).join('')}</tr><tr>${defs.map(()=>'<th class="text-end text-nowrap">库存量（吨）</th><th class="text-end text-nowrap">变化量（吨）</th><th class="text-end text-nowrap">变化率</th>').join('')}</tr></thead><tbody></tbody>`;
    }
    function metricCells(value,prior) {
      if(value==null)return '<td class="text-end">—</td><td class="text-end">—</td><td class="text-end">—</td>';
      const amount=prior==null?null:value-prior,rate=prior?amount/prior*100:null;
      return `<td class="text-end tabular-nums">${d3.format(',.1f')(value)}</td><td class="text-end tabular-nums">${amount==null?'—':`${amount>=0?'+':''}${d3.format(',.1f')(amount)}`}</td><td class="text-end tabular-nums">${rate==null?'—':`${rate>=0?'+':''}${rate.toFixed(1)}%`}</td>`;
    }

    const dailyDefs=[shfe,comex,registered].map(series=>({series,map:new Map(series.values.map((d,i)=>[+d.date,{value:d.value,prior:i?series.values[i-1].value:null}]))}));
    const dailyKeys=Array.from(new Set(dailyDefs.flatMap(d=>Array.from(d.map.keys())))).sort((a,b)=>a-b).slice(-7);
    const dailyTable=root.querySelector('#daily-inventory-table');dailyTable.innerHTML=metricHeader(dailyDefs);const dailyBody=dailyTable.querySelector('tbody');
    dailyKeys.forEach(key=>{const cells=dailyDefs.map(d=>{const row=d.map.get(key);return metricCells(row?.value,row?.prior)}).join('');dailyBody.insertAdjacentHTML('beforeend',`<tr><td class="text-nowrap">${d3.timeFormat('%Y-%m-%d')(new Date(key))}</td>${cells}</tr>`);});

    function weekly(series) {
      const groups=d3.group(series.values,d=>+d3.timeMonday.floor(d3.timeDay.floor(d.date)));
      return new Map(Array.from(groups,([key,values])=>{const last=values.sort((a,b)=>a.date-b.date).at(-1);return [key,{date:last.date,value:last.value}]}));
    }
    const weeklyDefs=[shfe,sge,comex,registered].map(series=>({series,map:weekly(series)}));
    const weekKeys=Array.from(new Set(weeklyDefs.flatMap(d=>Array.from(d.map.keys())))).filter(key=>new Date(key)>=new Date(2025,11,29)).sort((a,b)=>a-b);
    const historyInventory=root.querySelector('#history-inventory-table');historyInventory.innerHTML=metricHeader(weeklyDefs);const inventoryBody=historyInventory.querySelector('tbody'),weeklyPrev=new Map();
    weekKeys.forEach(key=>{const present=weeklyDefs.map(d=>d.map.get(key)).filter(Boolean);if(!present.length)return;const actualDate=d3.max(present,d=>d.date);let cells='';weeklyDefs.forEach(d=>{const row=d.map.get(key),prior=weeklyPrev.get(d.series.name);cells+=metricCells(row?.value,prior);if(row)weeklyPrev.set(d.series.name,row.value);});inventoryBody.insertAdjacentHTML('beforeend',`<tr><td class="text-nowrap">${d3.timeFormat('%Y-%m-%d')(actualDate)}</td>${cells}</tr>`);});

    const tooltip=root.querySelector('#inventory-tooltip');
    const charts=[];
    function drawChart(containerId, legendId, series, unit='吨', zero=false) {
      const container=root.querySelector(containerId), legend=root.querySelector(legendId);
      const state=new Map(series.map(s=>[s.name,true]));
      legend.innerHTML='';
      series.forEach(s=>{
        const b=document.createElement('button'); b.type='button'; b.setAttribute('aria-pressed','true'); b.className='cursor-interaction';
        b.innerHTML=`<span class="swatch" style="background:${s.color}"></span>${s.name}`;
        b.addEventListener('click',()=>{const v=!state.get(s.name);state.set(s.name,v);b.setAttribute('aria-pressed',String(v));draw();}); legend.appendChild(b);
      });
      function draw(){
        container.innerHTML=''; const width=Math.max(320,container.clientWidth||480),height=300,m={top:10,right:16,bottom:45,left:68};
        const active=series.filter(s=>state.get(s.name)), all=active.flatMap(s=>s.values); if(!all.length)return;
        const svg=d3.select(container).append('svg').attr('viewBox',`0 0 ${width} ${height}`).attr('role','img').attr('aria-label',`${series.map(s=>s.name).join('、')}历史走势`);
        const x=d3.scaleTime().domain(d3.extent(all,d=>d.date)).range([m.left,width-m.right]);
        const ext=d3.extent(all,d=>d.value), pad=(ext[1]-ext[0]||1)*.08;
        const y=d3.scaleLinear().domain([zero?0:Math.max(0,ext[0]-pad),ext[1]+pad]).nice().range([height-m.bottom,m.top]);
        svg.append('g').attr('class','grid').attr('transform',`translate(${m.left},0)`).call(d3.axisLeft(y).ticks(5).tickSize(-(width-m.left-m.right)).tickFormat(''));
        svg.append('g').attr('class','grid').attr('transform',`translate(0,${height-m.bottom})`).call(d3.axisBottom(x).ticks(d3.timeYear.every(1)).tickSize(-(height-m.top-m.bottom)).tickFormat(''));
        svg.append('g').attr('class','axis').attr('transform',`translate(0,${height-m.bottom})`).call(d3.axisBottom(x).ticks(width<460?4:6).tickFormat(d3.timeFormat('%Y-%m')));
        svg.append('g').attr('class','axis').attr('transform',`translate(${m.left},0)`).call(d3.axisLeft(y).ticks(5).tickFormat(d3.format('~s')));
        svg.append('text').attr('class','axis-title').attr('data-axis','y').attr('x',m.left).attr('y',9).attr('text-anchor','start').text(unit);
        const line=d3.line().defined(d=>Number.isFinite(d.value)).x(d=>x(d.date)).y(d=>y(d.value));
        active.forEach(s=>svg.append('path').datum(s.values).attr('fill','none').attr('stroke',s.color).attr('stroke-width',2).attr('stroke-dasharray',s.dash||null).attr('d',line));
        const guide=svg.append('line').attr('data-chart-hover-guide','').attr('y1',m.top).attr('y2',height-m.bottom).attr('stroke','var(--foreground)').attr('stroke-opacity',.35).style('display','none');
        const markers=new Map(active.map(s=>[s.name,svg.append('circle').attr('r',3.5).attr('fill',s.color).attr('stroke','var(--background)').attr('stroke-width',1.5).style('display','none')]));
        svg.append('rect').attr('data-chart-hit','').attr('data-chart-hover-overlay','cross-series').attr('x',m.left).attr('y',m.top).attr('width',width-m.left-m.right).attr('height',height-m.top-m.bottom).attr('fill','transparent')
          .on('pointermove',function(event){const [chartX]=d3.pointer(event,this),date=x.invert(chartX);guide.attr('x1',chartX).attr('x2',chartX).style('display',null);let rows=[];active.forEach(s=>{const d=nearest(s.values,date);markers.get(s.name).attr('cx',x(d.date)).attr('cy',y(d.value)).style('display',null);rows.push(`<div class="tooltip-row"><span>${s.name}</span><strong>${d3.format(',.1f')(d.value)} ${unit}</strong></div>`)});tooltip.innerHTML=`<div class="date">${d3.timeFormat('%Y-%m-%d')(date)}</div>${rows.join('')}`;tooltip.style.opacity=1;const rect=root.getBoundingClientRect();tooltip.style.left=Math.min(event.clientX-rect.left+14,rect.width-tooltip.offsetWidth-6)+'px';tooltip.style.top=(event.clientY-rect.top+14)+'px';})
          .on('pointerleave',()=>{guide.style('display','none');markers.forEach(m=>m.style('display','none'));tooltip.style.opacity=0;});
      }
      charts.push(draw); draw();
    }
    function seasonal(series) {
      const years=Array.from(new Set(series.values.map(d=>d.date.getFullYear()))).sort((a,b)=>b-a).slice(0,5).sort();
      return years.map((year,i)=>({name:String(year),color:colors[i%colors.length],dash:'',values:series.values.filter(d=>d.date.getFullYear()===year).map(d=>({date:new Date(2000,d.date.getMonth(),d.date.getDate()),value:d.value,actual:d.date}))}));
    }
    function drawSeasonal(containerId,legendId,source) {
      const series=seasonal(source),container=root.querySelector(containerId),legend=root.querySelector(legendId),state=new Map(series.map(s=>[s.name,true]));
      legend.innerHTML='';
      series.forEach(s=>{const b=document.createElement('button');b.type='button';b.setAttribute('aria-pressed','true');b.className='cursor-interaction';b.innerHTML=`<span class="swatch" style="background:${s.color}"></span>${s.name}`;b.addEventListener('click',()=>{const v=!state.get(s.name);state.set(s.name,v);b.setAttribute('aria-pressed',String(v));draw();});legend.appendChild(b);});
      function draw(){
        container.innerHTML='';const width=Math.max(320,container.clientWidth||480),height=300,m={top:10,right:16,bottom:45,left:68},active=series.filter(s=>state.get(s.name)),all=active.flatMap(s=>s.values);if(!all.length)return;
        const svg=d3.select(container).append('svg').attr('viewBox',`0 0 ${width} ${height}`).attr('role','img').attr('aria-label',`${source.name}季节图`);
        const x=d3.scaleTime().domain([new Date(2000,0,1),new Date(2000,11,31)]).range([m.left,width-m.right]);const ext=d3.extent(all,d=>d.value),pad=(ext[1]-ext[0]||1)*.08;const y=d3.scaleLinear().domain([Math.max(0,ext[0]-pad),ext[1]+pad]).nice().range([height-m.bottom,m.top]);
        svg.append('g').attr('class','grid').attr('transform',`translate(${m.left},0)`).call(d3.axisLeft(y).ticks(5).tickSize(-(width-m.left-m.right)).tickFormat(''));
        svg.append('g').attr('class','grid').attr('transform',`translate(0,${height-m.bottom})`).call(d3.axisBottom(x).ticks(d3.timeMonth.every(1)).tickSize(-(height-m.top-m.bottom)).tickFormat(''));
        svg.append('g').attr('class','axis').attr('transform',`translate(0,${height-m.bottom})`).call(d3.axisBottom(x).ticks(width<460?4:6).tickFormat(d3.timeFormat('%m-%d')));
        svg.append('g').attr('class','axis').attr('transform',`translate(${m.left},0)`).call(d3.axisLeft(y).ticks(5).tickFormat(d3.format('~s')));svg.append('text').attr('class','axis-title').attr('data-axis','y').attr('x',m.left).attr('y',9).text('吨');
        const line=d3.line().defined(d=>Number.isFinite(d.value)).x(d=>x(d.date)).y(d=>y(d.value));active.forEach(s=>svg.append('path').datum(s.values).attr('fill','none').attr('stroke',s.color).attr('stroke-width',s.name===String(d3.max(series,d=>+d.name))?2.5:1.7).attr('stroke-opacity',s.name===String(d3.max(series,d=>+d.name))?1:.72).attr('d',line));
        const guide=svg.append('line').attr('data-chart-hover-guide','').attr('y1',m.top).attr('y2',height-m.bottom).attr('stroke','var(--foreground)').attr('stroke-opacity',.35).style('display','none');const markers=new Map(active.map(s=>[s.name,svg.append('circle').attr('r',3.5).attr('fill',s.color).attr('stroke','var(--background)').attr('stroke-width',1.5).style('display','none')]));
        svg.append('rect').attr('data-chart-hit','').attr('data-chart-hover-overlay','cross-series').attr('x',m.left).attr('y',m.top).attr('width',width-m.left-m.right).attr('height',height-m.top-m.bottom).attr('fill','transparent').on('pointermove',function(event){const [chartX]=d3.pointer(event,this),date=x.invert(chartX);guide.attr('x1',chartX).attr('x2',chartX).style('display',null);let rows=[];active.forEach(s=>{const d=nearest(s.values,date);markers.get(s.name).attr('cx',x(d.date)).attr('cy',y(d.value)).style('display',null);rows.push(`<div class="tooltip-row"><span>${s.name}</span><strong>${d3.format(',.1f')(d.value)} 吨</strong></div>`)});tooltip.innerHTML=`<div class="date">${d3.timeFormat('%m-%d')(date)}</div>${rows.join('')}`;tooltip.style.opacity=1;const rect=root.getBoundingClientRect();tooltip.style.left=Math.min(event.clientX-rect.left+14,rect.width-tooltip.offsetWidth-6)+'px';tooltip.style.top=(event.clientY-rect.top+14)+'px';}).on('pointerleave',()=>{guide.style('display','none');markers.forEach(m=>m.style('display','none'));tooltip.style.opacity=0;});
      }
      charts.push(draw);draw();
    }
    drawChart('#total-chart','#total-legend',[globalTotalM],'吨');
    drawChart('#region-chart','#region-legend',[chinaM,overseasM],'吨');
    drawChart('#domestic-total-chart','#domestic-total-legend',[chinaM],'吨');
    drawChart('#overseas-total-chart','#overseas-total-legend',[overseasM],'吨');
    drawChart('#global-chart','#global-legend',globalSeries,'吨');
    drawChart('#index-chart','#index-legend',globalSeries.map(indexed),'指数');
    drawChart('#china-chart','#china-legend',[shfe,sge],'吨');
    drawChart('#comex-chart','#comex-legend',[registered,eligible],'吨',true);
    drawSeasonal('#lbma-season-chart','#lbma-season-legend',lbma);
    drawSeasonal('#comex-season-chart','#comex-season-legend',comex);
    drawSeasonal('#shfe-season-chart','#shfe-season-legend',shfe);
    drawSeasonal('#sge-season-chart','#sge-season-legend',sge);
    drawSeasonal('#china-season-chart','#china-season-legend',chinaM);
    drawSeasonal('#overseas-season-chart','#overseas-season-legend',overseasM);
    drawSeasonal('#global-season-chart','#global-season-legend',globalTotalM);
    const ro=new ResizeObserver(()=>charts.forEach(fn=>fn())); ro.observe(root);
  })();
  </script>
</div>'''

def build_document(fragment: str) -> str:
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="全球白银库存历史与季节性分析"><title>全球白银库存</title>
<style>
:root{{--background:#08111f;--foreground:#e8eef7;--card:#101c2d;--card-foreground:#e8eef7;--popover:#17263a;--popover-foreground:#f5f8fc;--muted:#18273a;--muted-foreground:#9fb0c5;--border:#26384d;--input:#26384d;--ring:#68b5ff;--viz-series-1:#61aefc;--viz-series-2:#f5ad55;--viz-series-3:#48c9a5;--viz-series-4:#b88cff;--viz-series-5:#f06f78;--viz-series-6:#dfc65b;font-family:"Microsoft YaHei","PingFang SC",Arial,sans-serif}}
*{{box-sizing:border-box}}html{{background:var(--background)}}body{{margin:0;background:radial-gradient(circle at 15% 0%,#132847 0,transparent 34%),var(--background);color:var(--foreground);min-height:100vh}}h1,h2{{line-height:1.25}}h2{{font-size:18px;font-weight:500;margin-top:0}}button{{font:inherit}}.viz-grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}}.card{{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px;box-shadow:0 10px 26px rgba(0,0,0,.16)}}.viz-stat-value{{font-size:25px;font-weight:500;margin:5px 0}}.text-muted{{color:var(--muted-foreground)}}.text-small{{font-size:12px}}.tabular-nums{{font-variant-numeric:tabular-nums}}.table-responsive{{overflow-x:auto}}.table{{width:100%;border-collapse:collapse;font-size:13px}}.table th,.table td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:middle}}.table th{{font-weight:500;color:var(--muted-foreground)}}.text-end{{text-align:right}}.text-center{{text-align:center}}.text-nowrap{{white-space:nowrap}}
@media(max-width:760px){{.viz-grid{{grid-template-columns:1fr}}}}
</style></head><body>{fragment}</body></html>'''


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the silver inventory dashboard")
    parser.add_argument("--output", default="site/pgm/ag_inventory.html")
    parser.add_argument("--shfe-csv", default="data/ag_shfe_stock.csv")
    parser.add_argument("--sge-csv", default="data/ag_sge_stock.csv")
    parser.add_argument("--lbma-csv", default="data/ag_lbma_stock.csv")
    parser.add_argument("--comex-csv", default="data/comex_ag_stock.csv")
    args = parser.parse_args()
    AGInventoryHTMLGenerator(
        shfe_csv=args.shfe_csv,
        sge_csv=args.sge_csv,
        lbma_csv=args.lbma_csv,
        comex_csv=args.comex_csv,
    ).generate(args.output)


if __name__ == "__main__":
    main()


