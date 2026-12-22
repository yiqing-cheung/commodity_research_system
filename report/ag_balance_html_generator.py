from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd


HS_CODES = {
    "71069110": "纯度≥99.99%未锻造银",
    "71069190": "其他未锻造银",
    "71061011": "平均粒径<3微米的非片状银粉",
    "71061021": "平均粒径<10微米的片状银粉",
    "71061029": "其他片状银粉",
    "71061019": "其他非片状银粉",
    "71069210": "纯度≥99.99%半制成的银",
    "71069290": "其他半制成的银",
}


def _number(value):
    if pd.isna(value):
        return None
    text = str(value).replace(",", "").strip()
    if not text:
        return None
    return pd.to_numeric(text, errors="coerce")


class AGBalanceHTMLGenerator:
    """Generate China's monthly and annual silver supply-demand balance page."""

    def __init__(self, production_csv, trade_csv, shfe_csv, sge_csv):
        self.production_csv = Path(production_csv)
        self.trade_csv = Path(trade_csv)
        self.shfe_csv = Path(shfe_csv)
        self.sge_csv = Path(sge_csv)

    def _production(self):
        raw = pd.read_csv(self.production_csv, encoding="gb18030", header=None)
        ids = raw.iloc[1].astype(str)
        matches = ids[ids.eq("a10147165")]
        if matches.empty:
            raise ValueError("ag_cn_production.csv lacks SMM national silver output (a10147165)")
        col = matches.index[0]
        out = pd.DataFrame({
            "period": pd.to_datetime(raw.iloc[7:, 0], errors="coerce").dt.to_period("M"),
            "production": raw.iloc[7:, col].map(_number),
        }).dropna()
        return out.drop_duplicates("period", keep="last").set_index("period")["production"].sort_index()

    def _trade(self):
        raw = pd.read_csv(self.trade_csv, encoding="gb18030", header=None)
        # SMM export layout: one date column followed by 16 columns arranged
        # as import/export pairs.  Values are already in tonnes.
        if raw.shape[1] == 17 and raw.shape[0] > 7:
            descriptors = raw.iloc[0].astype(str)
            import_cols = [c for c in range(1, raw.shape[1]) if "进口量" in descriptors.iloc[c]]
            export_cols = [c for c in range(1, raw.shape[1]) if "出口量" in descriptors.iloc[c]]
            if len(import_cols) == len(HS_CODES) and len(export_cols) == len(HS_CODES):
                dates = pd.to_datetime(raw.iloc[7:, 0], errors="coerce").dt.to_period("M")
                imports = raw.iloc[7:, import_cols].apply(lambda s: s.map(_number)).sum(axis=1, min_count=1)
                exports = raw.iloc[7:, export_cols].apply(lambda s: s.map(_number)).sum(axis=1, min_count=1)
                return (
                    pd.Series(imports.to_numpy(), index=dates).dropna().groupby(level=0).last().sort_index(),
                    pd.Series(exports.to_numpy(), index=dates).dropna().groupby(level=0).last().sort_index(),
                )
        descriptors = raw.iloc[2].astype(str)
        blocks = ((4, 15, "import"), (16, 27, "export"))
        result = {}
        for start, end, name in blocks:
            selected = []
            for col in range(start + 1, min(end, raw.shape[1])):
                code = next((code for code in HS_CODES if code in descriptors.iloc[col]), None)
                if code:
                    selected.append(col)
            if len(selected) != len(HS_CODES):
                found = [re.findall(r"71\d{6}", descriptors.iloc[c]) for c in selected]
                raise ValueError(f"{name} block found {len(selected)}/8 selected HS codes: {found}")
            date_text = raw.iloc[6:, start].astype(str).str.strip()
            dates = pd.to_datetime(date_text, format="%Y-%m", errors="coerce")
            # Wind CSV exports may switch the display format to ``Oct-26``
            # after a workbook refresh.  Accept both layouts without requiring
            # the user to edit the source file manually.
            missing = dates.isna()
            dates.loc[missing] = pd.to_datetime(
                date_text.loc[missing], format="%b-%y", errors="coerce"
            )
            dates = dates.dt.to_period("M")
            values = raw.iloc[6:, selected].apply(lambda s: s.map(_number)).sum(axis=1, min_count=1) / 1_000_000
            series = pd.Series(values.to_numpy(), index=dates).dropna()
            result[name] = series[~series.index.duplicated(keep="last")].sort_index()
        return result["import"], result["export"]

    @staticmethod
    def _inventory(path):
        raw = pd.read_csv(path, encoding="gb18030")
        dates = pd.to_datetime(raw.iloc[:, 0], errors="coerce")
        values = raw.iloc[:, 1].map(_number) / 1000
        frame = pd.DataFrame({"date": dates, "value": values}).dropna().sort_values("date")
        frame["period"] = frame["date"].dt.to_period("M")
        return frame.groupby("period")["value"].last()

    @staticmethod
    def _ratio(current, previous):
        if current is None or previous is None or pd.isna(current) or pd.isna(previous) or previous == 0:
            return None
        return float(current / previous - 1)

    def _records(self):
        production = self._production()
        imports, exports = self._trade()
        shfe, sge = self._inventory(self.shfe_csv), self._inventory(self.sge_csv)
        total_inventory = (shfe + sge).dropna()
        periods = production.index.sort_values()
        rows = []
        for period in periods:
            p = production.get(period)
            im, ex = imports.get(period), exports.get(period)
            sv, gv = shfe.get(period), sge.get(period)
            inventory = None if pd.isna(sv) or pd.isna(gv) else float(sv + gv)
            net_export = None if pd.isna(im) or pd.isna(ex) else float(ex - im)
            rows.append({"period": str(period), "production": float(p),
                         "import": None if pd.isna(im) else float(im),
                         "export": None if pd.isna(ex) else float(ex),
                         "netExport": net_export, "inventory": inventory,
                         "shfe": None if pd.isna(sv) else float(sv),
                         "sge": None if pd.isna(gv) else float(gv)})
        by = {r["period"]: r for r in rows}
        for r in rows:
            period = pd.Period(r["period"], freq="M")
            pm, py = by.get(str(period - 1), {}), by.get(str(period - 12), {})
            prior_inventory = total_inventory.get(period - 1)
            r["inventoryChange"] = None if r["inventory"] is None or pd.isna(prior_inventory) else r["inventory"] - float(prior_inventory)
            r["consumption"] = None if r["netExport"] is None or r["inventoryChange"] is None else r["production"] - r["netExport"] - r["inventoryChange"]
            for field in ("production", "import", "export", "consumption"):
                r[field + "MoM"] = self._ratio(r.get(field), pm.get(field))
                r[field + "YoY"] = self._ratio(r.get(field), py.get(field))
            r["netExportMoMChange"] = None if r["netExport"] is None or pm.get("netExport") is None else r["netExport"] - pm["netExport"]
            r["netExportYoYChange"] = None if r["netExport"] is None or py.get("netExport") is None else r["netExport"] - py["netExport"]
            for field in ("production", "import", "export"):
                current = [by.get(f"{period.year}-{m:02d}", {}).get(field) for m in range(1, period.month + 1)]
                prior = [by.get(f"{period.year-1}-{m:02d}", {}).get(field) for m in range(1, period.month + 1)]
                if all(v is not None for v in current) and all(v is not None for v in prior):
                    r[field + "CumYoY"] = self._ratio(sum(current), sum(prior))
                else:
                    r[field + "CumYoY"] = None
        return rows

    def generate(self, output_file="site/pgm/ag_balance.html"):
        data = json.dumps(self._records(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        html = HTML.replace("__DATA__", data)
        output = Path(output_file)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(html, encoding="utf-8")
        print(f"China silver balance dashboard generated: {output}")
        return output


HTML = r'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>中国白银供需平衡</title><script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script><style>
:root{--bg:#07111f;--panel:#0d1b2d;--text:#edf6ff;--muted:#8ea5bb;--line:#213852;--group-line:#52718f;--cyan:#31d7c5}*{box-sizing:border-box}body{margin:0;background:radial-gradient(circle at 8% 0,#12314b 0,transparent 32%),var(--bg);color:var(--text);font-family:Inter,"Segoe UI","Microsoft YaHei",sans-serif}.shell{width:calc(100% - 16px);max-width:none;margin:auto;padding:30px 0 55px}.eyebrow{color:var(--cyan);font-size:12px;font-weight:700;letter-spacing:.16em}h1{font-size:clamp(30px,5vw,52px);margin:7px 0 5px}.subtitle,.muted{color:var(--muted)}.subtitle{margin:0 0 18px}.panel{background:linear-gradient(145deg,rgba(17,38,61,.95),rgba(10,25,42,.97));border:1px solid var(--line);box-shadow:0 18px 50px rgba(0,0,0,.16);border-radius:18px;padding:18px}.note{margin-bottom:14px;line-height:1.75;color:var(--muted)}.formula{color:var(--text);font-weight:700}.filter{display:flex;gap:11px;align-items:end;flex-wrap:wrap;margin-bottom:14px}.field{display:grid;gap:6px}.field label{font-size:12px;color:var(--muted)}input{color:var(--text);color-scheme:dark;background:#081625;border:1px solid var(--line);padding:9px 11px;border-radius:9px}.btn{border:0;background:var(--cyan);color:#04131c;padding:10px 15px;border-radius:9px;font-weight:700;cursor:pointer}.seasonal-grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:14px}.chart{height:390px}.head{display:flex;justify-content:space-between}.head h2{font-size:16px;margin:0}.table-wrap{overflow-x:hidden;overflow-y:auto;margin-top:14px;max-height:70vh;position:relative;isolation:isolate}.annual-wrap{max-height:45vh}.table-wrap table{border-collapse:separate;border-spacing:0;width:100%;min-width:0;table-layout:fixed;font-size:clamp(9px,.66vw,12px)}.table-wrap thead{position:sticky;top:0;z-index:20;filter:drop-shadow(0 5px 5px rgba(0,0,0,.45))}th,td{padding:8px 3px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);text-align:right;white-space:normal;overflow-wrap:anywhere;line-height:1.25}th{background:#0d1b2d;color:var(--muted)}th:first-child,td:first-child{text-align:left;width:72px}.title-row th{text-align:center;color:var(--text);font-size:19px;background:#122a43;padding:14px;position:relative;width:auto}.title-row th:after{content:'单位：吨';position:absolute;right:16px;color:var(--muted);font-size:12px;font-weight:400}.group th{text-align:center;color:var(--cyan);font-size:clamp(10px,.82vw,14px)}.sub th{text-align:center}.group th:not(:last-child),.table-wrap tbody td:first-child{border-right:2px solid var(--group-line)}.table-wrap:not(.annual-wrap) .sub th:nth-child(4),.table-wrap:not(.annual-wrap) .sub th:nth-child(8),.table-wrap:not(.annual-wrap) .sub th:nth-child(12),.table-wrap:not(.annual-wrap) .sub th:nth-child(15),.table-wrap:not(.annual-wrap) .sub th:nth-child(19),.table-wrap:not(.annual-wrap) tbody td:nth-child(5),.table-wrap:not(.annual-wrap) tbody td:nth-child(9),.table-wrap:not(.annual-wrap) tbody td:nth-child(13),.table-wrap:not(.annual-wrap) tbody td:nth-child(16),.table-wrap:not(.annual-wrap) tbody td:nth-child(20){border-right:2px solid var(--group-line)}.annual-wrap .sub th:nth-child(2),.annual-wrap .sub th:nth-child(4),.annual-wrap .sub th:nth-child(6),.annual-wrap .sub th:nth-child(8),.annual-wrap .sub th:nth-child(12),.annual-wrap tbody td:nth-child(3),.annual-wrap tbody td:nth-child(5),.annual-wrap tbody td:nth-child(7),.annual-wrap tbody td:nth-child(9),.annual-wrap tbody td:nth-child(13){border-right:2px solid var(--group-line)}.year-start td{border-top:3px solid var(--cyan)}footer{text-align:center;color:var(--muted);font-size:12px;margin-top:18px}@media(max-width:760px){.seasonal-grid{grid-template-columns:1fr}.shell{width:calc(100% - 8px)}.table-wrap table{font-size:8px}th,td{padding:6px 1px}.panel{padding:10px}}
</style></head><body><main class="shell"><div class="eyebrow">CHINA SILVER · SUPPLY DEMAND BALANCE</div><h1>中国白银供需平衡</h1><p class="subtitle">SMM国内产量、海关进出口、国内库存与表观消费</p><section class="panel note"><div class="formula">表观消费量＝产量－净出口量－（当月库存－上月库存）；净出口量＝出口量－进口量。</div><div>海关进出口统计范围：银锭包括71069110（纯度≥99.99%未锻造银）、71069190（其他未锻造银）；银粉包括71061011（平均粒径&lt;3微米的非片状银粉）、71061021（平均粒径&lt;10微米的片状银粉）、71061029（其他片状银粉）、71061019（其他非片状银粉）；半制成银包括71069210（纯度≥99.99%半制成的银）、71069290（其他半制成的银）。国内库存合计＝上金所库存＋上期所仓单库存，取各月最后一个有效观测值。</div></section><section class="panel filter"><div class="field"><label>开始月份</label><input id="start" type="month"></div><div class="field"><label>结束月份</label><input id="end" type="month"></div><button class="btn" id="apply">应用筛选</button></section><section class="seasonal-grid" id="charts"></section><section class="panel table-wrap annual-wrap"><table><thead><tr class="title-row"><th colspan="15">白银年度供需平衡表</th></tr><tr class="group"><th rowspan="2">年份</th><th colspan="2">产量</th><th colspan="2">进口量</th><th colspan="2">出口量</th><th colspan="2">净出口量</th><th colspan="4">库存合计</th><th colspan="2">表观消费量</th></tr><tr class="sub"><th>SMM</th><th>环比</th><th>海关</th><th>环比</th><th>海关</th><th>环比</th><th>海关</th><th>环比变化</th><th>合计</th><th>环比变化</th><th>金交所库存</th><th>SHFE库存</th><th>合计</th><th>环比</th></tr></thead><tbody id="annual"></tbody></table></section><section class="panel table-wrap"><table><thead><tr class="title-row"><th colspan="23">白银月度供需平衡表</th></tr><tr class="group"><th rowspan="2">日期</th><th colspan="4">产量</th><th colspan="4">进口量</th><th colspan="4">出口量</th><th colspan="3">净出口量</th><th colspan="4">库存合计</th><th colspan="3">表观消费量</th></tr><tr class="sub"><th>SMM</th><th>环比</th><th>同比</th><th>累计同比</th><th>海关</th><th>环比</th><th>同比</th><th>累计同比</th><th>海关</th><th>环比</th><th>同比</th><th>累计同比</th><th>海关</th><th>环比变化</th><th>同比变化</th><th>合计</th><th>环比变化</th><th>金交所库存</th><th>SHFE库存</th><th>合计</th><th>环比</th><th>同比</th></tr></thead><tbody id="monthly"></tbody></table></section><footer>数据来源：SMM、海关总署、上海黄金交易所、上海期货交易所；所有数量统一为吨</footer></main><script>
const D=__DATA__,$=x=>document.getElementById(x),ok=x=>x!==null&&Number.isFinite(Number(x)),f=(x,d=1)=>ok(x)?Number(x).toLocaleString('zh-CN',{minimumFractionDigits:d,maximumFractionDigits:d}):'—',p=x=>ok(x)?(Number(x)*100).toFixed(1)+'%':'—';const cfg={responsive:true,displaylogo:false,modeBarButtonsToRemove:['lasso2d','select2d']},base={paper_bgcolor:'rgba(0,0,0,0)',plot_bgcolor:'rgba(0,0,0,0)',font:{color:'#b8cbe0',family:'Inter,"Microsoft YaHei",sans-serif'},margin:{l:62,r:18,t:25,b:48},hovermode:'closest',legend:{orientation:'h',y:1.12},xaxis:{gridcolor:'#17304a',tickmode:'array',tickvals:[1,2,3,4,5,6,7,8,9,10,11,12],ticktext:['1月','2月','3月','4月','5月','6月','7月','8月','9月','10月','11月','12月'],range:[.5,12.5]},yaxis:{gridcolor:'#17304a',zerolinecolor:'#718096'}};const defs=[['国内白银产量','production'],['国内白银净出口','netExport'],['国内白银库存','inventory'],['国内白银表观消费量','consumption']],colors=['#31d7c5','#f0bd63','#65a7ff','#ff7285','#a78bfa','#fb923c','#22c55e','#e879f9'];$('charts').innerHTML=defs.map((x,i)=>`<article class="panel"><div class="head"><h2>${x[0]}季节图</h2><span class="muted">吨</span></div><div class="chart" id="c${i}"></div></article>`).join('');function charts(){const lo=$('start').value,hi=$('end').value;defs.forEach((def,i)=>{const rows=D.filter(x=>x.period>=lo&&x.period<=hi&&ok(x[def[1]])),years=[...new Set(rows.map(x=>x.period.slice(0,4)))];const traces=years.map((y,j)=>{const a=rows.filter(x=>x.period.startsWith(y+'-'));return{x:a.map(x=>+x.period.slice(5)),y:a.map(x=>x[def[1]]),name:y,mode:'lines+markers',line:{color:colors[j%colors.length],width:y===years.at(-1)?3:1.5},marker:{size:y===years.at(-1)?6:4},hovertemplate:y+'年%{x}月<br>%{y:.2f}吨<extra></extra>'}});Plotly.react('c'+i,traces,base,cfg)})}
function annual(){const years=[...new Set(D.map(x=>x.period.slice(0,4)))],sum=(a,k)=>{const v=a.map(x=>x[k]).filter(ok);return v.length?v.reduce((s,x)=>s+Number(x),0):null},last=(a,k)=>[...a].reverse().find(x=>ok(x[k]))?.[k]??null,ratio=(a,b)=>ok(a)&&ok(b)&&b!=0?a/b-1:null;let prev=null;$('annual').innerHTML=years.map(y=>{const a=D.filter(x=>x.period.startsWith(y+'-')),r={y,pr:sum(a,'production'),im:sum(a,'import'),ex:sum(a,'export'),ne:sum(a,'netExport'),iv:last(a,'inventory'),sg:last(a,'sge'),sh:last(a,'shfe'),co:sum(a,'consumption')};r.p=prev;r.ic=prev&&ok(r.iv)&&ok(prev.iv)?r.iv-prev.iv:null;r.nc=prev&&ok(r.ne)&&ok(prev.ne)?r.ne-prev.ne:null;const h=`<tr><td>${y}</td><td>${f(r.pr)}</td><td>${p(ratio(r.pr,prev?.pr))}</td><td>${f(r.im)}</td><td>${p(ratio(r.im,prev?.im))}</td><td>${f(r.ex)}</td><td>${p(ratio(r.ex,prev?.ex))}</td><td>${f(r.ne)}</td><td>${f(r.nc)}</td><td>${f(r.iv)}</td><td>${f(r.ic)}</td><td>${f(r.sg)}</td><td>${f(r.sh)}</td><td>${f(r.co)}</td><td>${p(ratio(r.co,prev?.co))}</td></tr>`;prev=r;return h}).join('')}
function monthly(){const a=D.filter(x=>x.period>=$('start').value&&x.period<=$('end').value);$('monthly').innerHTML=a.map((x,i)=>`<tr class="${i&&x.period.slice(0,4)!==a[i-1].period.slice(0,4)?'year-start':''}"><td>${x.period}</td><td>${f(x.production)}</td><td>${p(x.productionMoM)}</td><td>${p(x.productionYoY)}</td><td>${p(x.productionCumYoY)}</td><td>${f(x.import)}</td><td>${p(x.importMoM)}</td><td>${p(x.importYoY)}</td><td>${p(x.importCumYoY)}</td><td>${f(x.export)}</td><td>${p(x.exportMoM)}</td><td>${p(x.exportYoY)}</td><td>${p(x.exportCumYoY)}</td><td>${f(x.netExport)}</td><td>${f(x.netExportMoMChange)}</td><td>${f(x.netExportYoYChange)}</td><td>${f(x.inventory)}</td><td>${f(x.inventoryChange)}</td><td>${f(x.sge)}</td><td>${f(x.shfe)}</td><td>${f(x.consumption)}</td><td>${p(x.consumptionMoM)}</td><td>${p(x.consumptionYoY)}</td></tr>`).join('')}
const first=D[0].period,last=D.at(-1).period;$('start').min=first;$('start').max=last;$('start').value=first;$('end').min=first;$('end').max=last;$('end').value=last;$('apply').onclick=()=>{charts();monthly()};charts();annual();monthly();
</script></body></html>'''


if __name__ == "__main__":
    AGBalanceHTMLGenerator("data/ag_cn_production.csv", "data/ag_cn_trade_smm.csv", "data/ag_shfe_stock.csv", "data/ag_sge_stock.csv").generate()
