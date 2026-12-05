import os
import json
import time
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

# 2. 六大垂直领域 RSS 源（已替换稳定的 PAP 子站源）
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
                            "preset_category": category,
                            "title": entry.get("title", ""),
                            "summary": summary,
                            "link": link
                        })
            except Exception as e:
                print(f"Skipped {url} due to error: {e}", flush=True)
    return new_items

SYSTEM_PROMPT = """你是一名波兰新闻编辑，读者是计划留学波兰、已在波兰学习或生活的华人。

任务：从新闻候选池中筛选最新、可靠、对其有实际价值的新闻，最多5条；无价值或无法确认的信息直接丢弃。

每条新闻归入以下类别之一：
[留学与移民政策] [经济与物价] [社会民生] [政治与欧盟] [物流与基础设施] [文化与日常生活]

严格按以下 HTML 格式输出（适配 Telegram，禁止使用 Markdown）：

📌 <b>【类别】一句话新闻标题</b>
📰 <b>摘要：</b>用2句中文概括时间、主体、核心事实和变化。
🔗 <a href="原文链接">查看原文</a>

--------------------
只陈述已确认事实，不推测。
不要输出新闻背景、影响分析、选题建议、切入角度、推荐标签。
若本批次无高价值新闻，仅回复：NO_NEWS"""


def analyze_with_deepseek(articles):
    if not articles:
        return "NO_NEWS"
    batch = articles[:25]
    user_content = json.dumps(batch, ensure_ascii=False, indent=2)
    print(f"Sending {len(batch)} articles to DeepSeek...", flush=True)
    response = client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"以下是最新波兰新闻候选池，请筛选并输出：\n{user_content}"}
        ],
        temperature=0.7
    )
    return response.choices[0].message.content.strip()

def send_telegram(text):
    if not text or text == "NO_NEWS":
        print("No high-value news in this cycle.", flush=True)
        return
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    chunks = [text[i:i+3800] for i in range(0, len(text), 3800)]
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
