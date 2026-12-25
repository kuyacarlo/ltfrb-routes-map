"""Scrapes data(urls) from HTML page

# Why download the page instead of scraping it from source(with scrapy or whatnot)
- Cloudflare bot detection too strong, can't even use [cloudscraper](https://pypi.org/project/cloudscraper/)
"""

from bs4 import BeautifulSoup

with open('ingest/List of Routes with or without Consolidated Entities _ LTFRB.html', 'r') as f:
    soup = BeautifulSoup(f, "html.parser")
def writ(data):
    with open('out.jsonl', 'a') as f:
        f.write(str(data) + "\n")

entries = {}
for table in soup.select("table.tablepress"):
    table_name = table.select_one("thead th.column-1").get_text(strip=True)
    rows = []
    print("-----------------------------------------------------")
    print("Table: ", table_name)
    entries["table_name"] = table_name
    print("#####################################################")
    for row in table.select("tbody tr"):
        name = row.select_one("td.column-1").get_text(strip=True)
        url = row.select_one("td.column-2 a")["href"]
        print(" Entry:", name, url)
        rows.append({
            "name": name,
            "url": url
            })
    entries["entries"] = rows
    rows = []
    writ(entries)
    entries = {}

#print(len(soup.select("table.tablepress")))
