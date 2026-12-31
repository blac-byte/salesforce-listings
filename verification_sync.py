import random
import time
import dns.resolver
import httpx
import json

from ddgs import DDGS

with open("inc5k_2024.json", mode="r", encoding="utf-8") as f:
    data = json.load(f)
    TEST_COMPANIES = data["firms"]

# TEST_COMPANIES = [
#     {
#       "name": "Rescale",
#       "domain": "rescale.com",
#       "slug": "rescale"
#     },
#     {
#       "name": "Shoptiques",
#       "domain": "shoptiques.com",
#       "slug": "shoptiques"
#     }]

SF_KEYWORDS = [
    "salesforce", "sales cloud", "service cloud", "marketing cloud",
    "pardot", "apex", "visualforce", "lightning", "sfdc", "cpq"
]

# Checks for salesforce spf in domain server
def check_dns_spf(domain: str) -> list:
    signals = []
    try:
        answers = dns.resolver.resolve(domain, "TXT", lifetime=5.0)
        for rdata in answers:
            txt = "".join(
                p.decode("utf-8", errors="ignore") if isinstance(p, bytes) else str(p)
                for p in rdata.strings
            ).lower()
            if "_salesforce.com" in txt or "salesforce.com" in txt:
                signals.append("_salesforce.com")
            if "exacttarget.com" in txt:
                signals.append("exacttarget.com (Marketing Cloud)")
    except Exception:
        pass
    return signals


def check_tenant_endpoint(slug: str, client: httpx.Client) -> dict:
    url = f"https://{slug}.my.salesforce.com"
    try:
        resp = client.get(url, follow_redirects=True, timeout=6.0)
        body = resp.text.lower()
        # Active Salesforce My Domain pages include aura/lightning/salesforce markers or redirect to SSO
        markers = ["salesforce", "aura", "lightning", "identity", "saml", "sso"]
        is_live = resp.status_code == 200 and any(m in body for m in markers)
        return {"status": resp.status_code, "live": is_live, "final_url": str(resp.url)}
    except Exception as e:
        return {"status": "unreachable", "live": False, "error": type(e).__name__}


def check_ats_jobs(slug: str, client: httpx.Client) -> dict:
    matches = []
    ats_found = None

    # 1. Greenhouse Official Public Board API
    gh_url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    try:
        r = client.get(gh_url, timeout=6.0)
        if r.status_code == 200:
            ats_found = "Greenhouse"
            for job in r.json().get("jobs", []):
                blob = f"{job.get('title', '')} {job.get('content', '')}".lower()
                if any(kw in blob for kw in SF_KEYWORDS):
                    matches.append(job.get("title"))
    except Exception:
        pass

    # 2. Lever Official Public Postings API
    if not ats_found:
        lever_url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
        try:
            r = client.get(lever_url, timeout=6.0)
            if r.status_code == 200 and isinstance(r.json(), list):
                ats_found = "Lever"
                for job in r.json():
                    blob = f"{job.get('text', '')} {job.get('descriptionPlain', '')}".lower()
                    if any(kw in blob for kw in SF_KEYWORDS):
                        matches.append(job.get("text"))
        except Exception:
            pass

    return {"ats": ats_found or "Other/Custom", "sf_job_count": len(matches), "sample_roles": matches[:3]}


def find_decision_maker(company_name: str) -> list:
    # Target /in/ strictly so company pages are excluded
    query = f'("VP of Sales" OR "Head of RevOps" OR "CTO" OR "CIO" OR "CEO") "{company_name}" site:linkedin.com/in/'
    candidates = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=5):
                href = r.get("href", "").split("?")[0]
                raw_title = r.get("title", "")
                if "linkedin.com/in/" not in href:
                    continue

                # Keep only the primary person's headline (before concatenated snippet text)
                headline = raw_title.split("| LinkedIn")[0].strip()
                # Ensure current role matches company (e.g. "at Asana" or "@ Asana" or "- Asana")
                if company_name.lower() in headline.lower():
                    candidates.append({"headline": headline, "url": href})
    except Exception as e:
        return [{"error": str(e)}]
    return candidates[:2]



def run():
    print("=" * 65)
    print("SALESFORCE SIGNAL & ENRICHMENT SMOKE TEST v1")
    print("=" * 65)

    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}) as client:
        for c in TEST_COMPANIES:
            t0 = time.perf_counter()

            spf = check_dns_spf(c["domain"])
            tenant = check_tenant_endpoint(c["slug"], client)
            ats = check_ats_jobs(c["slug"], client)
            people = find_decision_maker(c["name"])

            elapsed = time.perf_counter() - t0

            if spf!=[] or tenant['live']:
                print(f"\n[{c['name']}] ({c['domain']}) — {elapsed:.2f}s")
                print(f"  1. DNS/SPF    : {spf or 'None'}")
                print(f"  2. Tenant URL : live={tenant['live']} (HTTP {tenant['status']} -> {tenant.get('final_url', '')})")
                print(f"  3. ATS Jobs   : ATS={ats['ats']} | SF Roles={ats['sf_job_count']} {ats['sample_roles']}")
                print(f"  4. Decision Makers:")
                for p in people:
                    print(f"       -> {p}")
            time.sleep(random.uniform(1.5, 2.5))


if __name__ == "__main__":
    run()
