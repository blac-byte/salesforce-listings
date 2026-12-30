import csv
import re
from urllib.parse import urlparse
import httpx

YC_API_URL = "https://yc-oss.github.io/api/companies/all.json"

def extract_domain(url: str) -> str:
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    netloc = urlparse(url).netloc.lower()
    return re.sub(r"^www\.", "", netloc).strip()

def build_seed_csv(output_file="seed_companies.csv", limit=3000):
    print("Fetching open US/UK company directory...")
    resp = httpx.get(YC_API_URL, timeout=20.0)
    resp.raise_for_status()
    companies = resp.json()

    rows = []
    seen_domains = set()

    for c in companies:
        # Filter 1: Active companies only
        if c.get("status") != "Active":
            continue

        # Filter 2: US or UK based
        regions = " ".join(c.get("regions", [])).lower()
        location = (c.get("all_locations") or "").lower()
        is_us = "united states" in regions or "usa" in location or ", ca" in location or ", ny" in location
        is_uk = "united kingdom" in regions or "london" in location or "uk" in location
        if not (is_us or is_uk):
            continue

        # Filter 3: Sweet-spot size for a Salesforce Partner (15 to 2,500 employees)
        team_size = c.get("team_size") or 0
        if not (15 <= team_size <= 2500):
            continue

        domain = extract_domain(c.get("website", ""))
        if not domain or "." not in domain or domain in seen_domains:
            continue

        seen_domains.add(domain)
        rows.append({
            "company_name": c.get("name", "").strip(),
            "domain": domain,
            "country": "UK" if is_uk else "US",
            "team_size": team_size,
            "industry": c.get("industry", ""),
        })

        if len(rows) >= limit:
            break

    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["company_name", "domain", "country", "team_size", "industry"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"Saved {len(rows)} qualified US/UK companies to {output_file}")

if __name__ == "__main__":
    build_seed_csv()
