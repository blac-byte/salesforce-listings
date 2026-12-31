import os
import re
import time
import pandas as pd
from playwright.sync_api import sync_playwright

def resume_appexchange_us():
    domain = "https://appexchange." + "salesforce.com"
    path = "/appxSearchKeywordResults?type=consultants&context=consulting&experts=1to5%3B6to10%3B11to50&location=US"
    base_url = domain + path
    output_file = "salesforce_us_consultants.csv"
    
    consultants_data = []
    seen_urls = set()

    # 1. Load your 708 already-scraped records
    if os.path.exists(output_file):
        existing_df = pd.read_csv(output_file)
        consultants_data = existing_df.to_dict("records")
        seen_urls = set(existing_df["URL"].dropna().tolist())
        print(f"Resuming! Loaded {len(consultants_data)} existing records from {output_file}.")
    else:
        print(f"Warning: {output_file} not found in current directory. Starting from 0.")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1366, "height": 900})
        page = context.new_page()

        print(f"Opening {base_url}...")
        page.goto(base_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector("ax-card.with-badge-card", timeout=45000)
        time.sleep(2)

        # Dismiss cookie banner if present
        for btn_text in ["Accept All Cookies", "Accept", "Continue"]:
            try:
                btn = page.locator(f"button:has-text('{btn_text}')").first
                if btn.is_visible(timeout=2000):
                    btn.click(no_wait_after=True)
                    time.sleep(1)
            except Exception:
                pass

        stalled_clicks = 0
        while True:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(1)

            total_in_dom = page.locator("ax-card.with-badge-card").count()
            saved_count = len(consultants_data)

            # Fast-forward mode: skip scanning cards 1..708 until DOM exceeds saved_count
            if total_in_dom <= saved_count:
                print(f"Fast-forwarding past already saved cards... ({total_in_dom}/{saved_count} in DOM)")
            else:
                print(f"Scanning new cards {saved_count + 1} to {total_in_dom}...")
                cards = page.locator("ax-card.with-badge-card").all()
                new_in_batch = 0

                for card in cards[saved_count:]:
                    try:
                        title_el = card.locator("a.with-badge-title").first
                        href = title_el.get_attribute("href") or ""
                        full_url = f"{domain}{href}" if href.startswith("/") else href

                        if not full_url or full_url in seen_urls:
                            continue
                        seen_urls.add(full_url)

                        title = title_el.inner_text().strip()
                        publisher_el = card.locator("p.with-badge-publisher").first
                        publisher = publisher_el.inner_text().strip() if publisher_el.count() else ""

                        desc_el = card.locator("p.with-badge-description").first
                        description = desc_el.inner_text().strip() if desc_el.count() else ""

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
                        new_in_batch += 1
                    except Exception as e:
                        print(f"Skipped a card due to error: {e}")

                if new_in_batch > 0:
                    pd.DataFrame(consultants_data).to_csv(output_file, index=False)
                    print(f"Unique consultants collected so far: {len(consultants_data)} (+{new_in_batch} new)")

            # Click 'Show More'
            show_more = page.locator("wds-button[data-testid='view-more-button'], wds-button.show-more-btn").first
            try:
                if show_more.is_visible(timeout=3000):
                    before_count = total_in_dom
                    show_more.scroll_into_view_if_needed()
                    show_more.click(no_wait_after=True, timeout=15000)
                    # Wait slightly shorter while fast-forwarding, full 3.5s when scraping new rows
                    time.sleep(2.0 if total_in_dom < saved_count else 3.5)

                    after_count = page.locator("ax-card.with-badge-card").count()
                    if after_count == before_count:
                        stalled_clicks += 1
                        print(f"Waiting for network... ({stalled_clicks}/4)")
                        time.sleep(2)
                        if stalled_clicks >= 4:
                            print("Reached the end of the list (no new cards loading). Stopping.")
                            break
                    else:
                        stalled_clicks = 0
                else:
                    print("No more 'Show More' button visible. Extraction complete!")
                    break
            except Exception as e:
                print(f"Pagination finished: {e}")
                break

        browser.close()

    pd.DataFrame(consultants_data).to_csv(output_file, index=False)
    print(f"Done! Saved {len(consultants_data)} total unique consultants to {output_file}")

if __name__ == "__main__":
    resume_appexchange_us()
