import httpx
from bs4 import BeautifulSoup
import json

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
r = httpx.get("https://www.trustpilot.com/review/www.hsbc.co.uk", headers=HEADERS)
soup = BeautifulSoup(r.text, "html.parser")
cards = soup.find_all("article", attrs={"data-service-review-card-paper": True})
for c in cards[:2]:
    print("---")
    p = c.find("p")
    print("P1:", p.get_text() if p else None)
    ptypo = c.find("p", attrs={"data-service-review-text-typography": "true"})
    print("PTYPO:", ptypo.get_text() if ptypo else None)
