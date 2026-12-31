### 29-12-2026
- Currently we are using 3 major streams to decide if a company is using salesforce or not
    1. DNS SPF records to check for salesforce TXT records, this is flawed since a lot of companies use third party email services
    2. Checks the domain server for tenant URL, currently considered 100% hit rate
    3. Finds specific salesforce job listings in the company's career page provider(greenhouse, lever), too small to be effective but can be used to boost the confidence indicator of a particular firm
    4. 


- Data pool to parse from:
    We haven't finalized on this but a few worthy mentions are
    1. YCombinator listings (non viable business venture from primary observation, too advanced firms)
    2. UK company listings
    3. Parsing multiple job boards

    YCombinator is finite. Job boards seem to be the most promising along with tech directories like the UK one


### 30-12-2026
- Facing errors in decision_makers, ddg is limiting linkedin exposures.
  SearXNG docker instance as solution