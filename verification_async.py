import asyncio
import json
import random
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field

import dns.asyncresolver
import httpx
from ddgs import DDGS

SF_KEYWORDS = [...]  # unchanged

TENANT_MARKERS_URL = ("saml", "microsoftonline.com", "okta.com", "onelogin.com")
ORG_ID_PATTERN = re.compile(r"\b00d[a-z0-9]{12,15}\b")

MAX_CONCURRENCY = 50          # raised: SPF/tenant are lightweight
SERP_DELAY = (1.5, 2.5)
PROBE_SPF_HITS = True         # set False to skip tenant probe for SPF hits


@dataclass
class CompanyResult:
    name: str
    domain: str
    slug: str
    spf_match: bool = False
    spf_signals: list = field(default_factory=list)
    tenant_live: bool = False
    tenant_status: object = None
    tenant_final_url: str = ""
    tenant_org_id: str = ""
    confidence_score: int = 0
    decision_makers: list = field(default_factory=list)


async def check_dns_spf(domain: str, resolver) -> tuple[bool, list]:
    signals = []
    try:
        answers = await resolver.resolve(domain, "TXT", lifetime=5.0)
        for rdata in answers:
            txt = "".join(
                p.decode("utf-8", errors="ignore") if isinstance(p, bytes) else str(p)
                for p in rdata.strings
            ).lower()
            if "salesforce.com" in txt:
                signals.append("_salesforce.com")
            if "exacttarget.com" in txt:
                signals.append("exacttarget.com (Marketing Cloud)")
    except Exception:
        pass
    return (len(signals) > 0), signals


async def check_tenant_endpoint(slug: str, client: httpx.AsyncClient) -> dict:
    url = f"https://{slug}.my.salesforce.com"
    try:
        resp = await client.get(url, follow_redirects=True, timeout=6.0)
        body = resp.text.lower()
        final_url = str(resp.url).lower()
        url_match = any(m in final_url for m in TENANT_MARKERS_URL)
        org_match = ORG_ID_PATTERN.search(body) or ORG_ID_PATTERN.search(final_url)
        brand_match = "/brand-asset/" in body
        org_id = org_match.group(0) if org_match else ""
        is_live = resp.status_code == 200 and (url_match or bool(org_id) or brand_match)
        return {"status": resp.status_code, "live": is_live, "final_url": str(resp.url), "org_id": org_id}
    except Exception as e:
        return {"status": "unreachable", "live": False, "final_url": "", "error": type(e).__name__}


def compute_confidence(res: CompanyResult) -> int:
    score = 0
    if res.tenant_live:
        score += 70
    if res.spf_match:
        score += 30
    return score


async def verify_one(company: dict, client: httpx.AsyncClient, resolver, sem: asyncio.Semaphore) -> CompanyResult:
    async with sem:
        res = CompanyResult(name=company["name"], domain=company["domain"], slug=company["slug"])

        # Step 1: cheap SPF first
        spf_match, spf_signals = await check_dns_spf(company["domain"], resolver)
        res.spf_match = spf_match
        res.spf_signals = spf_signals

        # Step 2: tenant probe — always for SPF misses; optional for SPF hits
        if not spf_match or PROBE_SPF_HITS:
            tenant = await check_tenant_endpoint(company["slug"], client)
            res.tenant_live = tenant["live"]
            res.tenant_status = tenant["status"]
            res.tenant_final_url = tenant.get("final_url", "")
            res.tenant_org_id = tenant.get("org_id", "")

        res.confidence_score = compute_confidence(res)
        return res


async def stage1_verify(companies: list, db_path: str = "results.db") -> list[CompanyResult]:
    resolver = dns.asyncresolver.Resolver()
    sem = asyncio.Semaphore(MAX_CONCURRENCY)
    headers = {"User-Agent": "Mozilla/5.0"}
    results = []
    async with httpx.AsyncClient(headers=headers) as client:
        # Process in chunks so we can persist progress
        CHUNK = 500
        for i in range(0, len(companies), CHUNK):
            chunk = companies[i:i + CHUNK]
            tasks = [verify_one(c, client, resolver, sem) for c in chunk]
            chunk_results = await asyncio.gather(*tasks)
            results.extend(chunk_results)
            persist_to_sqlite(chunk_results, db_path)
            print(f"  verified {i + len(chunk)}/{len(companies)}")
    return results


def persist_to_sqlite(results: list[CompanyResult], db_path: str):
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS companies (
            domain TEXT PRIMARY KEY, name TEXT, slug TEXT,
            spf_match INTEGER, spf_signals TEXT,
            tenant_live INTEGER, tenant_status TEXT, tenant_final_url TEXT, tenant_org_id TEXT,
            confidence_score INTEGER, decision_makers TEXT
        )
    """)
    for r in results:
        conn.execute("""
            INSERT OR REPLACE INTO companies VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (
            r.domain, r.name, r.slug,
            int(r.spf_match), json.dumps(r.spf_signals),
            int(r.tenant_live), str(r.tenant_status), r.tenant_final_url, r.tenant_org_id,
            r.confidence_score, json.dumps(r.decision_makers),
        ))
    conn.commit()
    conn.close()


def find_decision_maker_sync(company_name: str) -> list:
    query = (
        f'("VP of Sales" OR "Head of RevOps" OR "CTO" OR "CIO" OR "CEO") '
        f'"{company_name}" site:linkedin.com/in/'
    )
    candidates = []
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=5))
            if not results:
                fallback = f'"{company_name}" "VP" OR "Director" OR "Chief" site:linkedin.com/in/'
                results = list(ddgs.text(fallback, max_results=5))
            for r in results:
                href = r.get("href", "").split("?")[0]
                raw_title = r.get("title", "")
                if "linkedin.com" not in href:
                    continue
                headline = raw_title.split("| LinkedIn")[0].strip()
                if company_name.lower() in headline.lower():
                    candidates.append({"headline": headline, "url": href})
    except Exception:
        return []
    seen = set()
    deduped = []
    for c in candidates:
        if c["url"] not in seen:
            seen.add(c["url"])
            deduped.append(c)
    return deduped[:2]


async def stage2_enrich(results: list[CompanyResult], db_path: str = "results.db"):
    for res in results:
        if res.confidence_score <= 0:
            continue
        if res.decision_makers:  # already enriched (resume support)
            continue
        res.decision_makers = await asyncio.to_thread(find_decision_maker_sync, res.name)
        persist_to_sqlite([res], db_path)
        # Print immediately as each company is enriched
        print(f"\n[{res.name}] ({res.domain}) — score={res.confidence_score}")
        if res.decision_makers:
            for dm in res.decision_makers:
                print(f"    DM: {dm.get('headline', '')} -> {dm.get('url', '')}")
        else:
            print("    DM: none found")
        await asyncio.sleep(random.uniform(*SERP_DELAY))


async def run():
    with open("ycombinator_seed.json", "r", encoding="utf-8") as f:
        companies = json.load(f)["firms"]

    t0 = time.perf_counter()
    results = await stage1_verify(companies)
    t1 = time.perf_counter()
    print(f"\nStage 1 completed in {t1 - t0:.2f}s — {len(results)} companies")

    confirmed = [r for r in results if r.confidence_score > 0]
    print(f"Confirmed Salesforce users: {len(confirmed)}/{len(results)}")

    await stage2_enrich(confirmed)
    t2 = time.perf_counter()
    print(f"Stage 2 completed in {t2 - t1:.2f}s")

    # Final summary table
    print("\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    for res in results:
        if res.confidence_score <= 0:
            continue
        print(f"\n{res.name} | {res.domain} | score={res.confidence_score}")
        print(f"  SPF: {res.spf_signals or 'None'}")
        print(f"  Tenant: live={res.tenant_live} org_id={res.tenant_org_id or 'N/A'}")
        if res.decision_makers:
            for dm in res.decision_makers:
                print(f"  DM: {dm.get('headline', '')}")
                print(f"      {dm.get('url', '')}")
        else:
            print("  DM: none found")

    with open("results.json", "w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in results], f, indent=2)
    print("\nWrote results.json")


if __name__ == "__main__":
    asyncio.run(run())