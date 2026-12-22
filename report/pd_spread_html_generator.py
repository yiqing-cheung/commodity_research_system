from __future__ import annotations

import json
from pathlib import Path
import pandas as pd
from report.gfex_payment_calendar import third_trading_day


class PDSpreadHTMLGenerator:
    """Build the GFEX palladium spread page exclusively from local CSV files."""

    def __init__(self, futures_csv, inventory_csv, delivery_csv, template_file=None):
        self.futures_csv = Path(futures_csv)
        self.inventory_csv = Path(inventory_csv)
        self.delivery_csv = Path(delivery_csv)
        self.template_file = Path(template_file or Path(__file__).with_name("pd_spread_template.html"))

    _third_trading_day = staticmethod(third_trading_day)

    @staticmethod
    def _tenth_trading_day(dates, year, month):
        values = sorted({d for d in dates if d.year == year and d.month == month})
        return values[9] if len(values) >= 10 else pd.Timestamp(year, month, 1) + pd.offsets.BDay(9)

    def _payload(self):
        futures = pd.read_csv(self.futures_csv)
        futures["date"] = pd.to_datetime(futures["date"], errors="coerce")
        for c in ("close", "settle", "volume", "open_interest"):
            futures[c] = pd.to_numeric(futures[c], errors="coerce")
        futures["is_active"] = futures["is_active"].astype(str).str.lower().isin(["true", "1"])
        futures = futures.dropna(subset=["date", "contract", "close"]).sort_values(["date", "contract"])
        dates = sorted(pd.Timestamp(x) for x in futures["date"].unique())
        by_contract = {c: g.set_index("date").sort_index() for c, g in futures.groupby("contract")}

        contracts = sorted(by_contract)
        pairs = []
        for near in contracts:
            y, m = 2000 + int(near[2:4]), int(near[4:6])
            later = [c for c in contracts if (int(c[2:4]), int(c[4:6])) > (int(near[2:4]), int(near[4:6]))]
            if later:
                pairs.append((near, later[0]))

        def pair_rows(near, far):
            joined = by_contract[near][["close", "open_interest"]].join(
                by_contract[far][["close"]], how="inner", lsuffix="_near", rsuffix="_far"
            )
            ny, nm = 2000 + int(near[2:4]), int(near[4:6])
            fy, fm = 2000 + int(far[2:4]), int(far[4:6])
            days = (self._third_trading_day(dates, fy, fm) - self._third_trading_day(dates, ny, nm)).days
            return [{"date": d.strftime("%Y-%m-%d"), "nearPrice": round(r.close_near, 2), "farPrice": round(r.close_far, 2), "spread": round(r.close_near-r.close_far, 2), "days": int(days), "openInterest": None if pd.isna(r.open_interest) else round(r.open_interest)} for d, r in joined.iterrows()]

        fixed = {}
        pair_contracts = {}
        for near, far in pairs:
            label = f"{int(near[4:6])}-{int(far[4:6])}"
            if label in ("6-8", "8-10", "10-12") and label not in fixed:
                fixed[label] = pair_rows(near, far)
                pair_contracts[label] = near

        active = []
        prior_pair = None
        for dt, day in futures.groupby("date"):
            flagged = day[day["is_active"]]
            if flagged.empty:
                flagged = day.loc[[day["open_interest"].idxmax()]] if day["open_interest"].notna().any() else day.iloc[:1]
            near = flagged.iloc[0]["contract"]
            possible = [(n, f) for n, f in pairs if n == near]
            if not possible:
                continue
            n, f = possible[0]
            nrow, frow = by_contract[n].loc[dt], by_contract[f].loc[dt] if dt in by_contract[f].index else None
            if frow is None:
                continue
            ny, nm, fy, fm = 2000+int(n[2:4]), int(n[4:6]), 2000+int(f[2:4]), int(f[4:6])
            try:
                carry_days = int((self._third_trading_day(dates, fy, fm)-self._third_trading_day(dates, ny, nm)).days)
            except ValueError:
                carry_days = None  # Keep prices; unknown payment dates cannot yield an annual return.
            active.append({"date": dt.strftime("%Y-%m-%d"), "near": n, "far": f, "nearPrice": round(float(nrow.close),2), "farPrice": round(float(frow.close),2), "spread": round(float(nrow.close-frow.close),2), "days": carry_days})

        inventory = pd.read_csv(self.inventory_csv)
        inventory["date"] = pd.to_datetime(inventory["date"].astype(str), errors="coerce")
        inventory["today_receipt"] = pd.to_numeric(inventory["today_receipt"], errors="coerce")
        inventory_daily = inventory.groupby("date")["today_receipt"].sum().sort_index()
        delivery = pd.read_csv(self.delivery_csv) if self.delivery_csv.exists() else pd.DataFrame(columns=["match_date", "contract", "delivery_qty"])
        delivery["match_date"] = pd.to_datetime(delivery.get("match_date"), errors="coerce")
        delivery["delivery_qty"] = pd.to_numeric(delivery.get("delivery_qty"), errors="coerce")

        history = []
        for label, rows in fixed.items():
            near = pair_contracts[label]
            ny, nm = 2000+int(near[2:4]), int(near[4:6])
            usable = [r for r in rows if r["openInterest"] is not None]
            for r in usable:
                dt = pd.Timestamp(r["date"])
                available = inventory_daily[inventory_daily.index <= dt]
                receipt = float(available.iloc[-1]) if len(available) else 0
                receipt_date = available.index[-1].strftime("%Y-%m-%d") if len(available) else None
                paired = delivery.loc[(delivery["contract"].astype(str).str.upper()==near) & (delivery["match_date"]<=dt), "delivery_qty"].sum()
                take = 1.0
                warrant_lots = receipt / 1.13
                unpaired = max(0, warrant_lots-paired)
                expected = min(unpaired*.5, r["openInterest"])
                capacity = min(r["openInterest"]*take, 150*30)
                pressure = expected/capacity if capacity else None
                history.append({"pair": label, "date": r["date"], "receiptDate": receipt_date, "warehouseReceipt": round(receipt), "nearOpenInterest": r["openInterest"], "deliveryUnit": 1.13, "warrantLots": round(warrant_lots,2), "paired": round(paired), "unpaired": round(unpaired,2), "expectedDeliveryRatio": .5, "expectedDelivery": round(expected,2), "longTakeRatio": take, "clients": 150, "perClientLimit": 30, "limitCapacity": 4500, "remainingCapacity": round(capacity,2), "pressureMultiple": None if pressure is None else round(pressure,4)})
        latest = [x for x in history if x["pair"] == "10-12"]
        pressure = [] if not latest else [{"pair":"10-12", "referenceDate":latest[-1]["date"], "receiptDate":latest[-1]["receiptDate"], "warehouseReceipt":latest[-1]["warehouseReceipt"], "nearOpenInterest":latest[-1]["nearOpenInterest"], "paired":latest[-1]["paired"], "longTakeRatio":latest[-1]["longTakeRatio"]}]
        return {"active": active, "fixed": fixed, "pressure": pressure, "historyPressure": history}

    def generate(self, output_file):
        payload = json.dumps(self._payload(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        fragment = self.template_file.read_text(encoding="utf-8").replace("__DATA__", payload)
        # The project page carries its own theme shell; the chart fragment remains reusable.
        html = """<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>广期所钯月差</title><style>:root{--background:#07111f;--foreground:#edf6ff;--muted-foreground:#89a0b8;--border:#213852;--popover:#10233a;--popover-foreground:#edf6ff;--viz-series-1:#31d7c5;--viz-series-2:#f0bd63;--viz-series-3:#ff7285}*{box-sizing:border-box}body{margin:0;background:#07111f;color:var(--foreground);font-family:Inter,'Segoe UI','Microsoft YaHei',sans-serif}.shell{width:min(1600px,calc(100% - 32px));margin:auto;padding:28px 0 52px}.viz-controls{display:flex;gap:12px;flex-wrap:wrap;align-items:end}.form-label{display:flex;gap:8px;align-items:center}.form-control{background:#10233a;color:#edf6ff;border:1px solid #213852;border-radius:7px;padding:7px}.tooltip{position:fixed;opacity:0;pointer-events:none;background:var(--popover);color:var(--popover-foreground);padding:8px 10px;border:1px solid var(--border);z-index:20;font-size:12px}.text-small{font-size:12px}.tabular-nums{font-variant-numeric:tabular-nums}</style></head><body><main class='shell'>""" + fragment + "</main></body></html>"
        output = Path(output_file)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(html, encoding="utf-8")
        print(f"GFEX PD spread dashboard saved: {output.resolve()}")
