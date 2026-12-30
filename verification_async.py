import asyncio
import json
import random
import re
import time
from dataclasses import asdict, dataclass, field

import dns.asyncresolver
import httpx
from ddgs import DDGS


with open("ycombinator_seed.json", mode="r", encoding="utf-8") as f:
    data = json.load(f)
    TEST_COMPANIES = data["firms"]

SF_KEYWORDS = [
    "salesforce", "sales cloud", "service cloud", "marketing cloud",
    "pardot", "apex", "visualforce", "lightning", "sfdc", "cpq",
    "revops", "revenue operations", "crm administrator",
]

TENANT_MARKERS_URL = ("saml", "microsoftonline.com", "okta.com", "onelogin.com")
ORG_ID_PATTERN = re.compile(r"\b00d[a-z0-9]{12,15}\b")

MAX_CONCURRENCY = 20
SERP_DELAY = (1.5, 2.5)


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
    ats_platform: str = ""
    sf_job_count: int = 0
    sf_job_titles: list = field(default_factory=list)
    confidence_score: int = 0
    decision_makers: list = field(default_factory=list)


# ---------- Signal checks ----------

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

        # Strict guardrail: reject generic fallback login pages
        url_match = any(m in final_url for m in TENANT_MARKERS_URL)
        org_match = ORG_ID_PATTERN.search(body) or ORG_ID_PATTERN.search(final_url)
        brand_match = "/brand-asset/" in body

        org_id = org_match.group(0) if org_match else ""
        is_live = resp.status_code == 200 and (url_match or bool(org_id) or brand_match)

        return {
            "status": resp.status_code,
            "live": is_live,
            "final_url": str(resp.url),
            "org_id": org_id,
        }
    except Exception as e:
        return {"status": "unreachable", "live": False, "final_url": "", "error": type(e).__name__}


async def check_ats_jobs(slug: str, client: httpx.AsyncClient) -> dict:
    matches = []
    ats_found = None

    # Greenhouse public board API
    gh_url = f"https://greenhouse.io{slug}/jobs?content=true"
    try:
        r = await client.get(gh_url, timeout=6.0)
        if r.status_code == 200:
            payload = r.json()
            if isinstance(payload, dict) and "jobs" in payload:
                ats_found = "Greenhouse"
                for job in payload["jobs"]:
                    blob = f"{job.get('title', '')} {job.get('content', '')}".lower()
                    if any(kw in blob for kw in SF_KEYWORDS):
                        matches.append(job.get("title"))
    except Exception:
        pass

    # Lever public postings API
    if not ats_found:
        lever_url = f"https://lever.co{slug}?mode=json"
        try:
            r = await client.get(lever_url, timeout=6.0)
            if r.status_code == 200 and isinstance(r.json(), list):
                ats_found = "Lever"
                for job in r.json():
                    blob = f"{job.get('text', '')} {job.get('descriptionPlain', '')}".lower()
                    if any(kw in blob for kw in SF_KEYWORDS):
                        matches.append(job.get("text"))
        except Exception:
            pass

    return {
        "ats": ats_found or "Other/Custom",
        "sf_job_count": len(matches),
        "sample_roles": matches[:3],
    }


def find_decision_maker_sync(company_name: str) -> list:
    query = (
        f'("VP of Sales" OR "Head of RevOps" OR "CTO" OR "CIO" OR "CEO") '
        f'"{company_name}" site:linkedin.com'
    )
    candidates = []
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=5))
            if not results:
                fallback = f'"{company_name}" "VP" OR "Director" OR "Chief" site:linkedin.com'
                results = list(ddgs.text(fallback, max_results=5))
            for r in results:
                href = r.get("href", "").split("?")[0]
                raw_title = r.get("title", "")
                if "linkedin.com" not in href:
                    continue
                headline = raw_title.split("| LinkedIn")[0].strip()
                if company_name.lower() in headline.lower():
                    candidates.append({"headline": headline, "url": href})
    except Exception as e:
        return [{"error": str(e)}]

    seen = set()
    deduped = []
    for c in candidates:
        if c["url"] not in seen:
            seen.add(c["url"])
            deduped.append(c)
    return deduped[:2]


async def find_decision_maker(company_name: str) -> list:
    return await asyncio.to_thread(find_decision_maker_sync, company_name)


# ---------- Scoring ----------

def compute_confidence(res: CompanyResult) -> int:
    score = 0
    if res.tenant_live:
        score += 70
    if res.spf_match:
        score += 30
    if res.sf_job_count > 0:
        score += 25
    return score


# ---------- Stage 1: concurrent verification ----------

async def discover_one(company: dict, client: httpx.AsyncClient, resolver, sem: asyncio.Semaphore) -> CompanyResult:
    async with sem:
        res = CompanyResult(name=company["name"], domain=company["domain"], slug=company["slug"])

        (spf_match, spf_signals), tenant, ats = await asyncio.gather(
            check_dns_spf(company["domain"], resolver),
            check_tenant_endpoint(company["slug"], client),
            check_ats_jobs(company["slug"], client),
        )

        res.spf_match = spf_match
        res.spf_signals = spf_signals
        res.tenant_live = tenant["live"]
        res.tenant_status = tenant["status"]
        res.tenant_final_url = tenant.get("final_url", "")
        res.tenant_org_id = tenant.get("org_id", "")
        res.ats_platform = ats["ats"]
        res.sf_job_count = ats["sf_job_count"]
        res.sf_job_titles = ats["sample_roles"]
        res.confidence_score = compute_confidence(res)
        return res


async def stage1_discover(companies: list) -> list[CompanyResult]:
    resolver = dns.asyncresolver.Resolver()
    sem = asyncio.Semaphore(MAX_CONCURRENCY)
    headers = {"User-Agent": "Mozilla/5.0"}
    async with httpx.AsyncClient(headers=headers) as client:
        tasks = [discover_one(c, client, resolver, sem) for c in companies]
        return await asyncio.gather(*tasks)


# ---------- Stage 2: throttled SERP enrichment ----------

async def stage2_enrich(results: list[CompanyResult], min_score: int = 25) -> list[CompanyResult]:
    for res in results:
        if res.confidence_score < min_score:
            continue
        res.decision_makers = await find_decision_maker(res.name)
        await asyncio.sleep(random.uniform(*SERP_DELAY))
    return results


# ---------- Main ----------

async def run():
    print("=" * 65)
    print("SALESFORCE SIGNAL & ENRICHMENT (ASYNC)")
    print("=" * 65)

    t0 = time.perf_counter()
    results = await stage1_discover(TEST_COMPANIES)
    t1 = time.perf_counter()
    print(f"\nStage 1 (discovery) completed in {t1 - t0:.2f}s")



    results = await stage2_enrich(results)
    t2 = time.perf_counter()
    print(f"Stage 2 (SERP) completed in {t2 - t1:.2f}s")

    for res in results:
        print(f"\n[{res.name}] ({res.domain}) — score={res.confidence_score}")
        print(f"  SPF        : {res.spf_signals or 'None'}")
        print(f"  Tenant     : live={res.tenant_live} (HTTP {res.tenant_status} -> {res.tenant_final_url})")
        print(f"  ATS        : {res.ats_platform} | SF Roles={res.sf_job_count} {res.sf_job_titles}")
        for dm in res.decision_makers:
            print(f"  DM         : {dm}")

    with open("results.json", "w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in results], f, indent=2)
    print("\nWrote results.json")


if __name__ == "__main__":
    asyncio.run(run())
