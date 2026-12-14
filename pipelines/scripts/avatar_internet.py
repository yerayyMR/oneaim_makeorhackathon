"""Look up a medical word on trustworthy websites, so that the avatar can explain it and name the source.

Only used to explain words. What the doctor said about the patient never comes from here.
What goes to the internet: only the usual English name of a medical word, such as "heart failure". The model chooses this name, see
prompts/avatar_topic.txt. So the question of the patient, their name and their record never leave this machine.

    1. MedlinePlus, of the US National Library of Medicine: its health topics, then its pages about medicines
    2. Wikipedia, only if MedlinePlus has no page with this name
"""

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request

MEDLINEPLUS = "MedlinePlus (US National Library of Medicine)"
WIKIPEDIA = "Wikipedia"
SECONDS = 8  # for each page, because a patient may be waiting
LONGEST = 2500  # letters of a page that the model gets


def allowed(topic: str) -> str:
    """The name as it may be sent, or an empty text. Short, and only letters and small numbers such as in "type 1 diabetes"."""
    topic = " ".join(topic.split())
    return topic if re.fullmatch(r"[A-Za-z0-9 ,'()/+-]{2,60}", topic) and len(topic.split()) <= 6 and not re.search(r"\d{3}", topic) else ""


def plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def without_tags(text: str) -> str:
    text = re.sub(r"</(p|li|h\d|ul|div)>|<br ?/?>", ". ", text)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())
    return re.sub(r"([.?!:])(\s*\.)+", r"\1", re.sub(r"\s+([.?!,])", r"\1", text))


def get(address: str, values: dict | None = None) -> str:
    """A page, or an empty text if there is none."""
    request = urllib.request.Request(f"{address}?{urllib.parse.urlencode(values)}" if values else address, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=SECONDS) as response:
            return response.read(2_000_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError:
        return ""
    except (OSError, ValueError) as error:
        print(f"[internet: {urllib.parse.urlsplit(address).netloc} can't be reached: {error!r}]", flush=True)
        return ""


def health_topic(topic: str) -> dict | None:
    """The health topic of MedlinePlus with exactly this name or second name."""
    found = get("https://wsearch.nlm.nih.gov/ws/query", {"db": "healthTopics", "term": topic, "retmax": 5})
    for url, document in re.findall(r'<document rank="\d+" url="([^"]+)">(.*?)</document>', found, re.DOTALL):
        parts: dict[str, list[str]] = {}
        for name, text in re.findall(r'<content name="(\w+)">(.*?)</content>', document, re.DOTALL):
            parts.setdefault(name, []).append(without_tags(html.unescape(text)))
        if plain(topic) in {plain(name) for name in parts.get("title", []) + parts.get("altTitle", [])} and parts.get("FullSummary"):
            return {"name": MEDLINEPLUS, "url": url, "title": parts["title"][0], "text": parts["FullSummary"][0][:LONGEST]}
    return None


def medicine_page(topic: str) -> dict | None:
    """The page of MedlinePlus about a medicine: only what it is for and how it works."""
    try:
        number = json.loads(get("https://rxnav.nlm.nih.gov/REST/rxcui.json", {"name": topic, "search": 2}) or "{}")["idGroup"]["rxnormId"][0]
        entries = json.loads(get("https://connect.medlineplus.gov/service", {
            "mainSearchCriteria.v.cs": "2.16.840.1.113883.6.88", "mainSearchCriteria.v.c": number, "knowledgeResponseType": "application/json",
        }) or "{}")["feed"]["entry"]  # fmt: skip
        url = next(link["href"] for entry in entries for link in entry["link"] if "/druginfo/meds/" in link["href"]).split("?")[0]
    except (KeyError, IndexError, TypeError, ValueError, StopIteration):
        return None
    url = re.sub(r"^http:", "https:", url)
    if not url.startswith("https://medlineplus.gov/"):
        return None
    page = get(url)
    title = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.DOTALL)
    part = re.search(r'<div[^>]*id="why"[^>]*>(.*?)<div[^>]*id="how"', page, re.DOTALL)
    if not title or not part:
        return None
    return {"name": MEDLINEPLUS, "url": url, "title": without_tags(title[1]), "text": without_tags(part[1])[:LONGEST]}


def encyclopedia(topic: str) -> dict | None:
    """The beginning of the English Wikipedia article with this name."""
    try:
        page = json.loads(get("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(topic[:1].upper() + topic[1:].replace(" ", "_"), safe="")))
        if page["type"] != "standard" or len(page["extract"]) < 80:
            return None
        return {"name": WIKIPEDIA, "url": page["content_urls"]["desktop"]["page"], "title": page["title"], "text": page["extract"][:LONGEST]}
    except (KeyError, TypeError, ValueError):
        return None


def pages(topics: list[str]):
    """Pages about the first of these names that has one, the best website first. The next one is only opened if it is needed."""
    names = list(dict.fromkeys(filter(None, map(allowed, topics))))
    for find in (health_topic, medicine_page, encyclopedia):
        for name in names:
            if page := find(name):
                yield page
                break
