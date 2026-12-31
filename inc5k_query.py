import urllib.request
import json
import csv

year = 2024  # The /rest/i5list/ API stops at 2024
url = f"https://api.inc.com/rest/i5list/{year}"

req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
with urllib.request.urlopen(req) as response:
    data = json.loads(response.read().decode("utf-8"))

with open(f"inc5000_{year}.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow(["Rank", "Company", "Domain", "Growth", "Industry", "State", "City"])
    for i in data["companies"]:
        writer.writerow([
            i.get("rank"),
            i.get("company"),
            i.get("website"),
            i.get("growth"),
            i.get("industry"),
            i.get("state_s"),
            i.get("city")
        ])

print(f"Saved {len(data['companies'])} companies!")
