import re
import time
import pandas as pd
from playwright.sync_api import sync_playwright

def scrape_appexchange_consultants():
    base_url = "https://appexchange.salesforce.com/appxSearchKeywordResults?type=consultants&context=consulting&experts=1to5%3B6to10%3B11to50&location=GB"
    
    consultants_data = []
    seen_urls = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1366, "height": 900})
        page = context.new_page()

        print(f"Opening {base_url}...")
        page.goto(base_url, wait_until="domcontentloaded", timeout=60000)

        print("Waiting for <ax-card.with-badge-card> elements to load...")
        page.wait_for_selector("ax-card.with-badge-card", timeout=45000)
        time.sleep(2)

        # Dismiss cookie banner if it blocks clicks
        for btn_text in ["Accept All Cookies", "Accept", "Continue"]:
            try:
                btn = page.locator(f"button:has-text('{btn_text}')").first
                if btn.is_visible(timeout=2000):
                    btn.click()
                    time.sleep(1)
            except Exception:
                pass

        while True:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(2)

            cards = page.locator("ax-card.with-badge-card").all()
            print(f"Scanning {len(cards)} visible cards...")

            for card in cards:
                try:
                    title_el = card.locator("a.with-badge-title").first
                    href = title_el.get_attribute("href") or ""
                    full_url = f"https://salesforce.com{href}" if href.startswith("/") else href

                    if not full_url or full_url in seen_urls:
                        continue
                    seen_urls.add(full_url)

                    title = title_el.inner_text().strip()
                    
                    publisher_el = card.locator("p.with-badge-publisher").first
                    publisher = publisher_el.inner_text().strip() if publisher_el.count() else ""

                    desc_el = card.locator("p.with-badge-description").first
                    description = desc_el.inner_text().strip() if desc_el.count() else ""

                    # Pierces <wds-star-ratings> shadow root automatically
                    rating_el = card.locator("span.average-rating").first
                    rating_text = rating_el.inner_text().strip() if rating_el.count() else ""
                    
                    avg_rating, review_count = "", ""
                    match = re.search(r"([\d.]+)\s*\((\d+)\)", rating_text)
                    if match:
                        avg_rating = match.group(1)
                        review_count = match.group(2)

                    consultants_data.append({
                        "Listing Title": title,
                        "Company / Publisher": publisher,
                        "Average Rating": avg_rating,
                        "Review Count": review_count,
                        "Description": description,
                        "URL": full_url
                    })
                except Exception as e:
                    print(f"Skipped a card due to error: {e}")

            print(f"Unique consultants collected so far: {len(consultants_data)}")

            # Check for "Show More" button (or Next pagination)
            show_more = page.locator("button:has-text('Show More'), ax-button:has-text('Show More'), wds-button:has-text('Show More')").first
            next_btn = page.locator("button[title='Next'], button:has-text('Next')").first

            if show_more.is_visible():
                print("Clicking 'Show More'...")
                show_more.click()
                time.sleep(3)
            elif next_btn.is_visible() and next_btn.is_enabled():
                print("Clicking 'Next'...")
                next_btn.click()
                time.sleep(3)
            else:
                print("No more pages or 'Show More' buttons found.")
                break

        browser.close()

    df = pd.DataFrame(consultants_data)
    df.to_csv("salesforce_gb_consultants.csv", index=False)
    print(f"Done! Saved {len(df)} unique consultants to salesforce_gb_consultants.csv")

if __name__ == "__main__":
    scrape_appexchange_consultants()
