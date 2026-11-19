"""What AutoSocial costs to run.
- AI: every Claude call (judge.ask) and Polly voiceover is metered here: tokens -> dollars at the prices in
  Settings, per day, per feature (the module that asked) and per item (a short, a Director video, an Editor edit).
- Server: the EC2 instance, its disk, its public IP and S3 storage, from AWS list prices (Settings) and uptime.
- AWS bill: the real month-to-date bill per service from Cost Explorer (whole AWS account, ~1 day behind).
Local GPU work (Whisper, open-source TTS, rendering) is part of the server's hourly price, not extra."""
import contextlib
import contextvars
import time
from datetime import datetime, timedelta, timezone

from . import db

REF: contextvars.ContextVar = contextvars.ContextVar("cost_ref", default=None)


@contextlib.contextmanager
def ref(kind, item_id):
    """AI calls inside this block are charged to one item, e.g. with ref("moment", 12)."""
    tok = REF.set(f"{kind}:{item_id}")
    try:
        yield
    finally:
        REF.reset(tok)


def _day(ts=None):
    return datetime.fromtimestamp(ts or time.time(), timezone.utc).strftime("%Y-%m-%d")


def _add(kind, feature, usd, **counts):
    inc = {"usd": usd, "calls": 1, **counts}
    db.col("costs").update_one({"_id": f"{_day()}|{kind}|{feature}"},
                               {"$inc": inc, "$set": {"day": _day(), "kind": kind, "feature": feature}}, upsert=True)
    r = REF.get()
    if r:
        db.col("cost_items").update_one({"_id": r}, {"$inc": {"usd": usd, "calls": 1}, "$set": {"ts": time.time()}},
                                        upsert=True)


def claude(usage, output_model=None):
    """Meter one Claude response's usage, charged to the feature (module) whose output schema was asked for.
    Never raises: costs must not break the pipeline."""
    try:
        cfg = db.settings()
        tin = getattr(usage, "input_tokens", 0) or 0
        tout = getattr(usage, "output_tokens", 0) or 0
        cr = getattr(usage, "cache_read_input_tokens", 0) or 0
        cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
        usd = (tin * float(cfg["price_claude_in"]) + tout * float(cfg["price_claude_out"]) +
               cr * float(cfg["price_claude_cache_read"]) + cw * float(cfg["price_claude_cache_write"])) / 1e6
        feature = (getattr(output_model, "__module__", "") or "other").rsplit(".", 1)[-1]
        _add("claude", feature, usd, tin=tin, tout=tout, cache_read=cr, cache_write=cw)
    except Exception as e:
        print(f"cost meter failed: {e}", flush=True)


def polly(chars, engine):
    try:
        per_m = float(db.settings()["price_polly_generative" if engine == "generative" else "price_polly_neural"])
        _add("polly", "voiceover", chars * per_m / 1e6, chars=chars)
    except Exception as e:
        print(f"cost meter failed: {e}", flush=True)


# ---------------------------------------------------------------- server and storage
def _month_start(now):
    d = datetime.fromtimestamp(now, timezone.utc)
    return datetime(d.year, d.month, 1, tzinfo=timezone.utc).timestamp()


def _month_hours(now):
    d = datetime.fromtimestamp(now, timezone.utc)
    nxt = datetime(d.year + (d.month == 12), d.month % 12 + 1, 1, tzinfo=timezone.utc).timestamp()
    return (nxt - _month_start(now)) / 3600


def _s3_gb():
    from . import storage
    if not storage.enabled():
        return 0.0
    total = 0
    for page in storage._s3().get_paginator("list_objects_v2").paginate(Bucket=storage.BUCKET):
        total += sum(o["Size"] for o in page.get("Contents", []))
    return total / 1e9


GROUPS = {"service": "SERVICE", "region": "REGION", "usage": "USAGE_TYPE", "instance": "INSTANCE_TYPE",
          "operation": "OPERATION", "type": "RECORD_TYPE", "name": "TAG:Name"}


def _gb(group):
    """Cost Explorer GroupBy entry: a dimension, or a tag for TAG:<key> (needs that cost allocation tag active)."""
    g = GROUPS[group]
    return {"Type": "TAG", "Key": g[4:]} if g.startswith("TAG:") else {"Type": "DIMENSION", "Key": g}
PERIODS = ("month", "last_month", "7d", "30d", "90d", "12m", "year", "lifetime", "custom")


def _months_back(d, n):
    y, m = d.year, d.month - n
    while m < 1:
        y, m = y - 1, m + 12
    return d.replace(year=y, month=m, day=1)


def _period(name, now, start=None, end=None, months=38):
    """(start, end) dates, end exclusive. lifetime = as far back as Cost Explorer keeps (38 months with the
    multi-year option on, else ~13). custom = start/end as YYYY-MM-DD (or a month as YYYY-MM)."""
    d = datetime.fromtimestamp(now, timezone.utc).date()
    tomorrow = d + timedelta(days=1)
    if name == "custom":
        from datetime import date
        a = date.fromisoformat(start + "-01" if len(start or "") == 7 else start)
        b = _months_back(a, -1) if len(start or "") == 7 and not end else \
            date.fromisoformat(end + "-01" if len(end or "") == 7 else end)
        b = min(b, tomorrow)
        if b <= a:
            raise ValueError("the end date must be after the start date")
        return a, b
    if name == "lifetime":
        return _months_back(d, months), tomorrow
    if name == "12m":
        return _months_back(d, 11), tomorrow
    if name == "last_month":
        first = d.replace(day=1)
        start = (first - timedelta(days=1)).replace(day=1)
        return start, first
    if name in ("7d", "30d", "90d"):
        return tomorrow - timedelta(days=int(name[:-1])), tomorrow
    if name == "year":
        return d.replace(month=1, day=1), tomorrow
    return d.replace(day=1), tomorrow


def aws_bill(period="month", group="service", now=None, group2="", start=None, end=None, _months=38):
    """The real AWS bill (whole account) from Cost Explorer: charges before credits grouped by `group`, the
    credits applied, and a daily total. Cost Explorer bills $0.01 a request, so each view is cached 6 hours."""
    now = now or time.time()
    period = period if period in PERIODS else "month"
    group = group if group in GROUPS else "service"
    group2 = group2 if group2 in GROUPS and group2 != group else ""
    key = f"aws_bill|{period}|{group}|{group2}" + (f"|{start}|{end}" if period == "custom" else "")
    cached = db.col("cost_cache").find_one({"_id": key})
    if cached and now - cached["ts"] < 6 * 3600:
        return {**cached["data"], "fetched": cached["ts"]}
    try:
        import boto3
        a, b = _period(period, now, start, end, _months)
        tp = {"Start": a.isoformat(), "End": b.isoformat()}
        gran = "DAILY" if (b - a).days <= 92 else "MONTHLY"          # long periods chart by month
        ce = boto3.client("ce", region_name="us-east-1")
        no_credits = {"Not": {"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Credit", "Refund"]}}}
        # charges before credits (credits would net most lines to 0)
        gb = [_gb(group)] + ([_gb(group2)] if group2 else [])
        kw = {} if "type" in (group, group2) else {"Filter": no_credits}
        sums, subs, token = {}, {}, None
        while True:                                   # every page: all regions, all services, all usage types
            r = ce.get_cost_and_usage(TimePeriod=tp, Granularity="MONTHLY", Metrics=["UnblendedCost", "UsageQuantity"],
                                      GroupBy=gb, **kw, **({"NextPageToken": token} if token else {}))
            for t in r["ResultsByTime"]:
                for g in t["Groups"]:
                    k = (g["Keys"][0] or "").split("$", 1)[-1] or ("(no Name tag)" if group == "name" else "(none)")
                    cost, qty = float(g["Metrics"]["UnblendedCost"]["Amount"]), float(g["Metrics"]["UsageQuantity"]["Amount"])
                    u = sums.setdefault(k, [0.0, 0.0])
                    u[0] += cost
                    u[1] += qty
                    if group2:
                        k2 = (g["Keys"][1] or "").split("$", 1)[-1] or ("(no Name tag)" if group2 == "name" else "(none)")
                        s2 = subs.setdefault(k, {}).setdefault(k2, [0.0, 0.0])
                        s2[0] += cost
                        s2[1] += qty
            token = r.get("NextPageToken")
            if not token:
                break
        rows = [{"name": k, "usd": round(v[0], 2), "qty": round(v[1], 2),
                 "sub": sorted(({"name": n, "usd": round(x[0], 2), "qty": round(x[1], 2)} for n, x in subs.get(k, {}).items()
                                if abs(x[0]) >= 0.005), key=lambda x: -x["usd"])}
                for k, v in sums.items() if abs(v[0]) >= 0.005]
        rows.sort(key=lambda x: -x["usd"])
        c = ce.get_cost_and_usage(TimePeriod=tp, Granularity="MONTHLY", Metrics=["UnblendedCost"],
                                  Filter={"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Credit", "Refund"]}})
        credits = sum(float(t["Total"]["UnblendedCost"]["Amount"]) for t in c["ResultsByTime"])
        dd = ce.get_cost_and_usage(TimePeriod=tp, Granularity=gran, Metrics=["UnblendedCost"], Filter=no_credits)
        days = [{"day": t["TimePeriod"]["Start"], "usd": round(float(t["Total"]["UnblendedCost"]["Amount"]), 2)}
                for t in dd["ResultsByTime"]]
        gross = sum(x["usd"] for x in rows if group != "type" or x["name"] not in ("Credit", "Refund"))
        data = {"rows": rows, "days": days, "total": round(gross, 2), "credits": round(credits, 2),
                "paid": round(gross + credits, 2), "start": tp["Start"], "end": tp["End"], "period": period,
                "group": group, "group2": group2, "gran": gran, "ok": True}
    except Exception as e:
        if period == "lifetime" and _months > 13 and ("istor" in str(e) or "Validation" in type(e).__name__ or "start date" in str(e)):
            return aws_bill(period, group, now, group2, start, end, _months=13)   # multi-year history isn't on
        data = {"rows": [], "days": [], "total": None, "ok": False, "error": str(e)[:300], "period": period, "group": group,
                "group2": group2}
    db.col("cost_cache").replace_one({"_id": key}, {"_id": key, "ts": now, "data": data}, upsert=True)
    return {**data, "fetched": now}


_PRICE_FILTERS = [("operatingSystem", "Linux"), ("tenancy", "Shared"), ("preInstalledSw", "NA"), ("capacitystatus", "Used")]


def _hourly(itype, region, windows=False):
    """On-demand $/hour for an instance type in a region (AWS Pricing API, cached 7 days)."""
    key = f"price|{itype}|{region}|{'win' if windows else 'linux'}"
    hit = db.col("cost_cache").find_one({"_id": key})
    if hit and time.time() - hit["ts"] < 7 * 86400:
        return hit["usd"]
    import json as _json
    import boto3
    usd = None
    try:
        f = [{"Type": "TERM_MATCH", "Field": "instanceType", "Value": itype},
             {"Type": "TERM_MATCH", "Field": "regionCode", "Value": region}] + \
            [{"Type": "TERM_MATCH", "Field": k, "Value": ("Windows" if windows and k == "operatingSystem" else v)} for k, v in _PRICE_FILTERS]
        r = boto3.client("pricing", region_name="us-east-1").get_products(ServiceCode="AmazonEC2", Filters=f, MaxResults=5)
        for p in r["PriceList"]:
            term = next(iter(_json.loads(p)["terms"]["OnDemand"].values()))
            usd = float(next(iter(term["priceDimensions"].values()))["pricePerUnit"]["USD"])
            if usd:
                break
    except Exception:
        pass
    db.col("cost_cache").replace_one({"_id": key}, {"_id": key, "ts": time.time(), "usd": usd}, upsert=True)
    return usd


def instances(period="month", start=None, end=None, now=None):
    """Every EC2 instance in every enabled region: Name tag, ID, type, state, and an ESTIMATED compute cost for
    the period (on-demand price x hours it has been running in it). Only for instances that exist now and are
    running; stopped/terminated ones and discounts (savings plans, spot, credits) aren't counted. Cached 1 hour."""
    import boto3
    from concurrent.futures import ThreadPoolExecutor
    now = now or time.time()
    a, b = _period(period, now, start, end, 13)
    key = f"instances|{a}|{b}"
    hit = db.col("cost_cache").find_one({"_id": key})
    if hit and now - hit["ts"] < 3600:
        return {**hit["data"], "fetched": hit["ts"]}
    p0 = datetime(a.year, a.month, a.day, tzinfo=timezone.utc).timestamp()
    p1 = min(now, datetime(b.year, b.month, b.day, tzinfo=timezone.utc).timestamp())

    def scan(region):
        out = []
        try:
            for page in boto3.client("ec2", region_name=region).get_paginator("describe_instances").paginate():
                for res in page["Reservations"]:
                    for i in res["Instances"]:
                        tags = {t["Key"]: t["Value"] for t in i.get("Tags") or []}
                        st = i["State"]["Name"]
                        launch = i["LaunchTime"].timestamp()
                        hours = max(0.0, (p1 - max(p0, launch)) / 3600) if st == "running" else 0.0
                        win = "windows" in (i.get("PlatformDetails") or "").lower()
                        spot = i.get("InstanceLifecycle") == "spot"
                        hourly = _hourly(i["InstanceType"], region, win)
                        out.append({"id": i["InstanceId"], "name": tags.get("Name") or "", "type": i["InstanceType"],
                                    "state": st, "region": region, "az": i.get("Placement", {}).get("AvailabilityZone"),
                                    "launched": launch, "hours": round(hours, 1), "hourly": hourly, "spot": spot,
                                    "est": round(hours * hourly, 2) if hourly and not spot else None,
                                    "month": round(hourly * 730, 2) if hourly and st == "running" and not spot else None,
                                    "platform": i.get("PlatformDetails") or "Linux/UNIX",
                                    # clues for instances without a Name tag
                                    "sgs": [g.get("GroupName") or g.get("GroupId") for g in i.get("SecurityGroups") or []],
                                    "key": i.get("KeyName"), "vpc": i.get("VpcId"),
                                    "role": (i.get("IamInstanceProfile") or {}).get("Arn", "").rsplit("/", 1)[-1] or None,
                                    "group": tags.get("aws:autoscaling:groupName") or tags.get("eks:nodegroup-name"),
                                    "cluster": tags.get("eks:cluster-name") or tags.get("aws:eks:cluster-name"),
                                    "stack": tags.get("aws:cloudformation:stack-name"),
                                    "ip": i.get("PublicIpAddress") or i.get("PrivateIpAddress")})
        except Exception as e:
            out.append({"error": f"{region}: {str(e)[:120]}"})
        return out

    try:
        regions = [r["RegionName"] for r in boto3.client("ec2", region_name="us-east-1").describe_regions()["Regions"]]
        with ThreadPoolExecutor(8) as ex:
            found = [x for xs in ex.map(scan, regions) for x in xs]
        rows = sorted((x for x in found if "id" in x), key=lambda x: -(x["est"] or 0))
        data = {"ok": True, "rows": rows, "errors": [x["error"] for x in found if "error" in x],
                "start": a.isoformat(), "end": b.isoformat(), "regions": len(regions),
                "running": sum(1 for x in rows if x["state"] == "running"),
                "est_total": round(sum(x["est"] or 0 for x in rows), 2),
                "month_total": round(sum(x["month"] or 0 for x in rows), 2)}
    except Exception as e:
        data = {"ok": False, "rows": [], "error": str(e)[:300]}
    db.col("cost_cache").replace_one({"_id": key}, {"_id": key, "ts": now, "data": data}, upsert=True)
    return {**data, "fetched": now}


def fx(now=None):
    """USD exchange rates (European Central Bank, via frankfurter.dev; free, no key), cached 12 hours.
    Falls back to the last good rates, then to USD only."""
    now = now or time.time()
    cached = db.col("cost_cache").find_one({"_id": "fx"})
    if cached and now - cached["ts"] < 12 * 3600:
        return cached["data"]
    try:
        import httpx
        r = httpx.get("https://api.frankfurter.dev/v1/latest", params={"base": "USD"}, timeout=10, follow_redirects=True)
        r.raise_for_status()
        j = r.json()
        data = {"rates": {"USD": 1.0, **{k: float(v) for k, v in j["rates"].items()}}, "date": j.get("date")}
    except Exception as e:
        if cached:
            return cached["data"]
        return {"rates": {"USD": 1.0}, "date": None, "error": str(e)[:200]}
    db.col("cost_cache").replace_one({"_id": "fx"}, {"_id": "fx", "ts": now, "data": data}, upsert=True)
    return data


def credits_left(now=None):
    """Remaining AWS credits. From the Billing API when the account allows IAM access to billing (root user:
    Account > IAM user and role access to Billing information); otherwise from Settings: the credit total
    you were given minus every credit AWS applied since credits_since (Cost Explorer). Cached 6 hours."""
    now = now or time.time()
    cached = db.col("cost_cache").find_one({"_id": "credits_left"})
    if cached and now - cached["ts"] < 6 * 3600:
        return cached["data"]
    import boto3
    data = {"source": None}
    try:
        acct = boto3.client("sts").get_caller_identity()["Account"]
        start = datetime.fromtimestamp(now - 365 * 86400, timezone.utc).strftime("%Y-%m-%d")
        r = boto3.client("billing", region_name="us-east-1").get_credits(accountId=acct, startDate=start)
        items = r.get("credits") or r.get("Credits") or []
        num = lambda c, *ks: next((float(v.get("amount", v) if isinstance(v, dict) else v) for k in ks
                                   for v in [c.get(k)] if v is not None), 0.0)
        left = [{"name": c.get("description") or c.get("name") or c.get("creditName") or "Credit",
                 "left": num(c, "remainingAmount", "RemainingAmount", "amountRemaining", "balance"),
                 "total": num(c, "amount", "Amount", "initialAmount", "totalAmount"),
                 "expires": c.get("expirationDate") or c.get("ExpirationDate") or c.get("expiresAt")} for c in items]
        data = {"source": "billing", "left": round(sum(c["left"] for c in left), 2), "credits": left}
    except Exception as e:
        data = {"source": None, "api_error": str(e)[:200]}
    if data["source"] is None:
        cfg = db.settings()
        total, since = float(cfg.get("credits_total") or 0), str(cfg.get("credits_since") or "")
        if total > 0 and since:
            try:
                end = datetime.fromtimestamp(now + 86400, timezone.utc).strftime("%Y-%m-%d")
                c = boto3.client("ce", region_name="us-east-1").get_cost_and_usage(
                    TimePeriod={"Start": since, "End": end}, Granularity="MONTHLY", Metrics=["UnblendedCost"],
                    Filter={"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Credit"]}})
                used = -sum(float(t["Total"]["UnblendedCost"]["Amount"]) for t in c["ResultsByTime"])
                data.update(source="settings", total=total, used=round(used, 2), left=round(total - used, 2), since=since)
            except Exception as e:
                data["error"] = str(e)[:200]
    db.col("cost_cache").replace_one({"_id": "credits_left"}, {"_id": "credits_left", "ts": now, "data": data}, upsert=True)
    return data


def report():
    now = time.time()
    cfg = db.settings()
    m0 = _month_start(now)
    since = max(m0, float(cfg.get("server_since") or m0))
    hours = (now - since) / 3600
    mh = _month_hours(now)
    run_h = (now - m0) / 3600
    ebs = float(cfg["price_disk_month"])
    s3_gb = _s3_gb()
    server = [
        {"what": "Server (EC2 g6.xlarge, GPU)", "usd": hours * float(cfg["price_server_hour"]),
         "month": mh * float(cfg["price_server_hour"]), "note": f"{hours:.0f} h this month at ${float(cfg['price_server_hour']):.4f}/h"},
        {"what": "Disk (300 GB gp3)", "usd": ebs * run_h / mh, "month": ebs, "note": f"${ebs:.2f}/month"},
        {"what": "Public IPv4 address", "usd": hours * float(cfg["price_ip_hour"]), "month": mh * float(cfg["price_ip_hour"]),
         "note": f"${float(cfg['price_ip_hour']):.3f}/h"},
        {"what": "S3 storage", "usd": s3_gb * float(cfg["price_s3_gb_month"]) * run_h / mh,
         "month": s3_gb * float(cfg["price_s3_gb_month"]), "note": f"{s3_gb:.1f} GB stored"},
    ]
    day0 = _day(m0)
    rows = list(db.col("costs").find({"day": {"$gte": day0}}))
    by_feature = {}
    for r in rows:
        k = (r["kind"], r["feature"])
        f = by_feature.setdefault(k, {"kind": r["kind"], "feature": r["feature"], "usd": 0.0, "calls": 0, "tin": 0, "tout": 0})
        for x in ("usd", "calls", "tin", "tout"):
            f[x] += r.get(x, 0)
    ai_month = sum(f["usd"] for f in by_feature.values())
    days_in = max(1.0, run_h / 24)
    by_day = {}
    for r in db.col("costs").find({"day": {"$gte": _day(now - 13 * 86400)}}):
        by_day[r["day"]] = by_day.get(r["day"], 0) + r["usd"]
    kinds = {"moment": "Short", "dvideo": "Director video", "edit": "Editor edit"}
    items = {}
    for it in db.col("cost_items").find({"ts": {"$gte": m0}}):
        kind, _, iid = it["_id"].partition(":")
        g = items.setdefault(kind, {"label": kinds.get(kind, kind), "count": 0, "usd": 0.0, "recent": []})
        g["count"] += 1
        g["usd"] += it["usd"]
        g["recent"].append({"id": iid, "usd": round(it["usd"], 4), "ts": it["ts"]})
    for g in items.values():
        g["avg"] = g["usd"] / max(1, g["count"])
        g["recent"] = sorted(g["recent"], key=lambda x: -x["ts"])[:8]
    fixed_month = sum(s["month"] for s in server)
    so_far = sum(s["usd"] for s in server) + ai_month
    return {
        "now": now, "month_start": m0, "so_far": round(so_far, 2),
        "projected": round(fixed_month + ai_month / days_in * (mh / 24), 2),
        "today": round(sum(r["usd"] for r in rows if r["day"] == _day()) + fixed_month / (mh / 24), 2),
        "server": [{**s, "usd": round(s["usd"], 2), "month": round(s["month"], 2)} for s in server],
        "ai": sorted(({**f, "usd": round(f["usd"], 4)} for f in by_feature.values()), key=lambda f: -f["usd"]),
        "ai_month": round(ai_month, 2), "ai_per_day": round(ai_month / days_in, 2),
        "days": sorted(({"day": d, "usd": round(u, 2)} for d, u in by_day.items()), key=lambda x: x["day"]),
        "items": items,
        "prices": {k: cfg[k] for k in cfg if k.startswith("price_")}, "fx": fx(now),
    }
