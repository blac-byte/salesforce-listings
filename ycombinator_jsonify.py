import csv
import json

records = []

with open("ycombinator_seeds.csv", mode="r", encoding="utf-8-sig") as f:
    reader = csv.DictReader(f)
    for row in reader:
        # Reshape flat columns into a nested, typed structure
        records.append({
            "name": row["company_name"],
            "domain": row["domain"],
            "slug": row["company_name"].lower()
        })

payload = {
    "version": "1.0",
    "totalCount": len(records),
    "firms": records
}

with open("test_companies.json", mode="w", encoding="utf-8") as out:
    json.dump(payload, out, indent=2)
