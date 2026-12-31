import csv
import json
from urllib.parse import urlparse


def extract_clean_domain(raw_url: str) -> str:
    if not raw_url:
        return ""
    
    # Normalize whitespace and casing
    url = raw_url.strip().lower()
    
    # urlparse requires a scheme (http:// or https://) to populate .netloc properly
    if "://" not in url:
        url = f"http://{url}"
        
    # Extract the network location (host + optional port)
    domain = urlparse(url).netloc
    
    # Strip any port numbers (e.g., :8080)
    domain = domain.split(":")[0]
    
    # Strip leading 'www.' if present
    if domain.startswith("www."):
        domain = domain[4:]
        
    return domain



records = []

with open("inc5k_2024.csv", mode="r", encoding="utf-8-sig") as f:
    reader = csv.DictReader(f)
    for row in reader:
        # Reshape flat columns into a nested, typed structure
        records.append({
            "name": row["Company"],
            "domain": extract_clean_domain(row["Domain"]),
            "slug": row["Company"].lower()
        })

payload = {
    "version": "1.0",
    "totalCount": len(records),
    "firms": records
}

with open("inc5k_2024.json", mode="w", encoding="utf-8") as out:
    json.dump(payload, out, indent=2)