import os
import json
import time
import html
import feedparser
import requests
from openai import OpenAI

# 1. 读取环境变量
DEEPSEEK_API_KEY = os.environ["DEEPSEEK_API_KEY"]
TG_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TG_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

client = OpenAI(
    api_key=DEEPSEEK_API_KEY,
    base_url="https://api.deepseek.com",
    timeout=60.0
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8"
}

# 2. 六大垂直领域 RSS 源
RSS_FEEDS = {
    "留学与移民政策": [
        "https://naukawpolsce.pl/rss.xml",
        "https://news.google.com/rss/search?q=karta+pobytu+OR+wiza+OR+cudzoziemcy+Polska&hl=pl&gl=PL&ceid=PL:pl"
    ],
    "经济与物价": [
        "https://www.bankier.pl/rss/wiadomosci.xml",
        "https://www.polsatnews.pl/rss/biznes.xml"
    ],
    "社会民生": [
        "https://www.polsatnews.pl/rss/polska.xml",
        "https://www.rmf24.pl/feed"
    ],
    "政治与欧盟": [
        "https://notesfrompoland.com/feed/",
        "https://samorzad.pap.pl/rss.xml"
    ],
    "物流与基础设施": [
        "https://news.google.com/rss/search?q=CPK+OR+PKP+OR+infrastruktura+OR+logistyka+Polska&hl=pl&gl=PL&ceid=PL:pl"
    ],
    "文化与日常生活": [
        "https://warsawinsider.pl/feed",
        "https://www.polsatnews.pl/rss/kultura.xml"
    ]
}

SEEN_FILE = "seen_links.json"


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_seen(seen_set):
    recent = list(seen_set)[-1000:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(recent, f, ensure_ascii=False, indent=2)


def fetch_new_articles(seen_set):
    new_items = []

    for category, urls in RSS_FEEDS.items():
        for url in urls:
            print(f"Fetching [{category}]: {url}", flush=True)

            try:
                resp = requests.get(url, headers=HEADERS, timeout=10)
                resp.raise_for_status()
                feed = feedparser.parse(resp.content)

                for entry in feed.entries[:4]:
                    link = entry.get("link", "")

                    if link and link not in seen_set:
                        seen_set.add(link)
                        summary = entry.get("summary", "")[:350]

                        new_items.append({
                            "id": len(new_items),
                            "preset_category": category,
                            "title": entry.get("title", ""),
                            "summary": summary,
                            "link": link
                        })

            except Exception as e:
                print(f"Skipped {url} due to error: {e}", flush=True)

    return new_items


ALLOWED_CATEGORIES = {
    "留学与移民政策",
    "经济与物价",
    "社会民生",
    "政治与欧盟",
    "物流与基础设施",
    "文化与日常生活"
}

SYSTEM_PROMPT = """你是一名波兰新闻编辑，读者是计划留学波兰、已在波兰学习或生活的华人。

任务：从候选新闻中筛选最新、可靠、有实际价值的新闻，最多5条；无价值或无法确认的信息直接丢弃。

每条新闻归入以下类别之一：
[留学与移民政策] [经济与物价] [社会民生] [政治与欧盟] [物流与基础设施] [文化与日常生活]

只输出一个 JSON 对象，不要输出 Markdown、HTML 或 URL：
{
  "items": [
    {
      "id": 3,
      "category": "经济与物价",
      "title": "一句话中文新闻标题",
      "summary": "用2句中文概括时间、主体、核心事实和变化"
    }
  ]
}

规则：
- id 必须原样取自候选新闻，不得猜测或改写。
- 不得输出链接；链接由程序根据 id 回填。
- 只陈述候选材料中已确认的事实，不推测。
- 无合格新闻时输出：{"items": []}
"""


def build_digest(data, articles):
    if not isinstance(data, dict):
        return "NO_NEWS"

    items = data.get("items", [])
    if not isinstance(items, list):
        return "NO_NEWS"

    by_id = {str(article["id"]): article for article in articles}
    blocks = []

    for item in items:
        if not isinstance(item, dict):
            continue

        source = by_id.get(str(item.get("id")))
        if not source:
            continue

        category = str(item.get("category", "")).strip()
        if category not in ALLOWED_CATEGORIES:
            category = source["preset_category"]

        title = html.escape(str(item.get("title", "")).strip(), quote=False)
        summary = html.escape(str(item.get("summary", "")).strip(), quote=False)
        link = html.escape(source["link"], quote=True)

        if not title or not summary:
            continue

        print(
            f"Linked: id={source['id']} {source['title']} -> {source['link']}",
            flush=True
        )

        blocks.append(
            f'📌 <b>【{category}】{title}</b>\n'
            f'📰 <b>摘要：</b>{summary}\n'
            f'🔗 <a href="{link}">查看原文</a>'
        )

    return "\n\n--------------------\n\n".join(blocks) or "NO_NEWS"


def analyze_with_deepseek(articles):
    if not articles:
        return "NO_NEWS"

    batch = articles[:25]

    # 不把链接发给模型，彻底避免链接错配或编造
    payload = [
        {
            "id": article["id"],
            "preset_category": article["preset_category"],
            "title": article["title"],
            "summary": article["summary"]
        }
        for article in batch
    ]

    print(f"Sending {len(batch)} articles to DeepSeek...", flush=True)

    response = client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "以下为候选新闻 JSON，请筛选并输出 JSON：\n"
                           + json.dumps(payload, ensure_ascii=False)
            }
        ],
        temperature=0.3,
        response_format={"type": "json_object"}
    )

    raw = response.choices[0].message.content.strip()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        print("Invalid JSON from DeepSeek:", raw, flush=True)
        return "NO_NEWS"

    return build_digest(data, batch)


def send_telegram(text):
    if not text or text == "NO_NEWS":
        print("No high-value news in this cycle.", flush=True)
        return

    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    chunks = [text[i:i + 3800] for i in range(0, len(text), 3800)]

    for chunk in chunks:
        payload = {
            "chat_id": TG_CHAT_ID,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        }

        res = requests.post(url, json=payload, timeout=15)
        print("Telegram status:", res.status_code, flush=True)

        if res.status_code != 200:
            print("Telegram response:", res.text, flush=True)

        time.sleep(1)


if __name__ == "__main__":
    seen = load_seen()
    articles = fetch_new_articles(seen)
    print(f"Fetched {len(articles)} new articles.", flush=True)

    if articles:
        digest = analyze_with_deepseek(articles)
        send_telegram(digest)

    save_seen(seen)
    print("Done!", flush=True)
