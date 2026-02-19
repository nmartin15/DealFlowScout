# API Quick Reference

Fast lookup for external APIs used by scrapers. Full documentation links included.

---

## Product Hunt GraphQL API

**Endpoint:** `https://api.producthunt.com/v2/api/graphql`

**Authentication:**
- Method: Bearer token
- Header: `Authorization: Bearer YOUR_API_KEY`
- Get API key: https://www.producthunt.com/v2/oauth/applications

**Rate Limits:**
- Free tier: 1000 requests/day
- No per-minute limit documented

**Query: Get Recent Posts**
```graphql
query GetRecentPosts($postedAfter: DateTime!) {
  posts(order: NEWEST, postedAfter: $postedAfter) {
    edges {
      node {
        id
        name
        tagline
        description
        website
        votesCount
        commentsCount
        createdAt
        url
        topics {
          edges {
            node {
              name
            }
          }
        }
        makers {
          edges {
            node {
              id
              name
              username
            }
          }
        }
      }
    }
  }
}
```

**Variables:**
```json
{
  "postedAfter": "2026-02-02T00:00:00Z"
}
```

**Python Example:**
```python
import requests
import os

API_KEY = os.getenv('PRODUCTHUNT_API_KEY')
ENDPOINT = 'https://api.producthunt.com/v2/api/graphql'

query = """
query GetRecentPosts($postedAfter: DateTime!) {
  posts(order: NEWEST, postedAfter: $postedAfter) {
    edges {
      node {
        name
        tagline
        website
        votesCount
        createdAt
        topics { edges { node { name }}}
        makers { edges { node { name }}}
      }
    }
  }
}
"""

variables = {"postedAfter": "2026-02-02T00:00:00Z"}

headers = {
    'Authorization': f'Bearer {API_KEY}',
    'Content-Type': 'application/json'
}

response = requests.post(
    ENDPOINT,
    json={'query': query, 'variables': variables},
    headers=headers,
    timeout=15
)

data = response.json()
posts = data['data']['posts']['edges']
```

**Response Format:**
```json
{
  "data": {
    "posts": {
      "edges": [
        {
          "node": {
            "id": "12345",
            "name": "Acme Corp",
            "tagline": "AI-powered fintech for SMBs",
            "website": "https://acme.com",
            "votesCount": 342,
            "createdAt": "2026-02-08T10:00:00Z",
            "topics": {
              "edges": [
                {"node": {"name": "Fintech"}},
                {"node": {"name": "SaaS"}}
              ]
            },
            "makers": {
              "edges": [
                {"node": {"name": "Jane Doe"}}
              ]
            }
          }
        }
      ]
    }
  }
}
```

**Error Codes:**
- `401` - Invalid or missing API key
- `429` - Rate limit exceeded
- `500` - Server error (retry with backoff)

**Full Documentation:** https://api.producthunt.com/v2/docs

---

## HackerNews Firebase API

**Base URL:** `https://hacker-news.firebaseio.com/v0`

**Authentication:** None required

**Rate Limits:** None documented (but be respectful, don't hammer)

**Endpoints:**

### Get Show HN Stories
`GET /showstories.json`

Returns array of Show HN story IDs (up to ~200, most recent first).
This is the endpoint used by our scraper — it targets "Show HN" posts
directly instead of sampling from all new stories.
```python
import requests

response = requests.get('https://hacker-news.firebaseio.com/v0/showstories.json', timeout=10)
story_ids = response.json()  # [39876543, 39876542, ...]
```

### Get New Stories (all)
`GET /newstories.json`

Returns array of the 500 most recent story IDs across all of HN (not just Show HN).
```python
response = requests.get('https://hacker-news.firebaseio.com/v0/newstories.json', timeout=10)
story_ids = response.json()
```

### Get Item Details
`GET /item/{id}.json`

Returns story/comment/poll details
```python
story_id = 39876543
response = requests.get(f'https://hacker-news.firebaseio.com/v0/item/{story_id}.json', timeout=10)
item = response.json()
```

**Item Response Format:**
```json
{
  "by": "username",
  "descendants": 42,
  "id": 123456,
  "kids": [123457, 123458],
  "score": 156,
  "time": 1707444000,
  "title": "Show HN: Acme Corp – AI-powered fintech for SMBs",
  "type": "story",
  "url": "https://acme.com"
}
```

**Field Definitions:**
- `by` - HN username of poster (founder)
- `descendants` - Total comment count
- `id` - Unique item ID
- `score` - Upvote count
- `time` - Unix timestamp
- `title` - Post title (parse for company name)
- `type` - "story", "comment", "poll", "job"
- `url` - External link (company website)

**Filtering for "Show HN" posts:**
```python
import re

def is_show_hn(item: dict) -> bool:
    title = item.get('title', '').lower()
    return 'show hn' in title or 'launch hn' in title

def extract_url(item: dict) -> str | None:
    """Return item URL, falling back to the first URL in the text body (self-posts)."""
    if item.get('url'):
        return item['url']
    text = item.get('text') or ''
    match = re.search(r'https?://[^\s<>"\'`,)}\]]+', text)
    return match.group(0).rstrip('.,;:') if match else None

# Use /showstories.json for a targeted feed of Show HN posts
story_ids = requests.get('https://hacker-news.firebaseio.com/v0/showstories.json').json()

show_hn_posts = []
for story_id in story_ids[:100]:
    item = requests.get(f'https://hacker-news.firebaseio.com/v0/item/{story_id}.json').json()
    url = extract_url(item)
    if is_show_hn(item) and url:
        item['url'] = url  # normalize self-post URLs into the url field
        show_hn_posts.append(item)
```

**Error Handling:**
- Missing items return `null`
- Deleted items return `{"deleted": true}`
- Rate limiting: Not documented, but add delays if scraping many items

**Full Documentation:** https://github.com/HackerNews/API

---

## Google Sheets API (via gspread)

**Library:** `gspread` (Python wrapper around Google Sheets API)

**Authentication:** Service Account

**Setup:**
1. Create Google Cloud project
2. Enable Google Sheets API
3. Create service account
4. Download `credentials.json`
5. Share sheet with service account email (editor access)

**Python Example:**
```python
import gspread
from google.oauth2.service_account import Credentials

# Authenticate
gc = gspread.service_account(filename='config/credentials.json')

# Open spreadsheet
spreadsheet = gc.open('Deal Flow Pipeline')
sheet = spreadsheet.worksheet('Scraped Companies')

# Read all data
all_records = sheet.get_all_records()  # Returns list of dicts

# Append rows (batch write - MUCH faster than individual appends)
new_rows = [
    ['id1', '2026-02-09', 'YC', 'Company 1', 'https://co1.com', '...'],
    ['id2', '2026-02-09', 'PH', 'Company 2', 'https://co2.com', '...'],
]
sheet.append_rows(new_rows, value_input_option='RAW')

# Get cell value
cell_value = sheet.acell('A1').value

# Update cell
sheet.update_acell('A1', 'New Value')

# Get all values (no header conversion)
all_values = sheet.get_all_values()  # Returns list of lists

# Clear sheet (dangerous!)
# sheet.clear()
```

**Rate Limits:**
- **Read requests:** 100 requests per 100 seconds per user
- **Write requests:** 60 requests per 60 seconds per user
- Our usage: ~1-2 writes per day (batch append), well under limits

**Best Practices:**
- Use `append_rows()` for batch writes (not `append_row()` in loop)
- Cache sheet data in memory if reading multiple times
- Use `value_input_option='RAW'` to prevent Google from auto-formatting

**Error Handling:**
```python
from gspread.exceptions import APIError, SpreadsheetNotFound

try:
    sheet.append_rows(rows)
except APIError as e:
    if e.response.status_code == 429:
        # Rate limit hit - wait and retry
        time.sleep(60)
        sheet.append_rows(rows)
    else:
        # Other API error
        logger.error(f"Google Sheets API error: {e}")
        raise
except SpreadsheetNotFound:
    logger.error("Spreadsheet not found - check name and permissions")
    raise
```

**Common gspread Methods:**

| Method | Description | Example |
|--------|-------------|---------|
| `gc.open('Name')` | Open spreadsheet by name | `gc.open('Deal Flow')` |
| `gc.open_by_key('id')` | Open by spreadsheet ID | `gc.open_by_key('1abc...')` |
| `spreadsheet.worksheet('Tab')` | Get worksheet by name | `ws = ss.worksheet('Companies')` |
| `sheet.get_all_records()` | Get all rows as dicts | `[{col1: val1, ...}, ...]` |
| `sheet.append_rows(rows)` | Batch append rows | `sheet.append_rows([[r1], [r2]])` |
| `sheet.row_values(row_num)` | Get specific row | `sheet.row_values(5)` |
| `sheet.col_values(col_num)` | Get specific column | `sheet.col_values(2)` |

**Full Documentation:**
- gspread: https://docs.gspread.org/
- Google Sheets API: https://developers.google.com/sheets/api

---

## Y Combinator Companies Directory

**URL:** `https://www.ycombinator.com/companies`

**Method:** HTTP GET + HTML parsing (BeautifulSoup)

**Authentication:** None required

**Rate Limits:** None documented - be respectful (don't hammer)

**HTML Structure (as of February 2026):**
```html
<div class="_company_86jzd_338">
  <a href="/companies/{company-slug}">
    <div class="_coName_86jzd_453">Company Name</div>
    <div class="_coDescription_86jzd_478">Company description...</div>
  </a>

  <div class="_pill_86jzd_33">W24</div>  <!-- Batch -->

  <div class="_tagsList_86jzd_525">
    <a class="_tag_86jzd_525">Fintech</a>
    <a class="_tag_86jzd_525">B2B</a>
  </div>

  <div class="_coLocation_86jzd_502">San Francisco, CA, USA</div>
  <div class="_teamSize_86jzd_510">5</div>
</div>
```

**Python Scraping Example:**
```python
import requests
from bs4 import BeautifulSoup

url = 'https://www.ycombinator.com/companies'
response = requests.get(url, timeout=30)
soup = BeautifulSoup(response.text, 'lxml')

companies = []

for company_div in soup.find_all('div', class_='_company_86jzd_338'):
    # Extract company name
    name_div = company_div.find('div', class_='_coName_86jzd_453')
    company_name = name_div.text.strip() if name_div else None

    # Extract description
    desc_div = company_div.find('div', class_='_coDescription_86jzd_478')
    description = desc_div.text.strip() if desc_div else None

    # Extract URL (from parent <a> tag)
    link = company_div.find('a', href=True)
    company_url = f"https://www.ycombinator.com{link['href']}" if link else None

    # Extract batch
    batch_div = company_div.find('div', class_='_pill_86jzd_33')
    batch = batch_div.text.strip() if batch_div else None

    # Extract tags (industries)
    tags_div = company_div.find('div', class_='_tagsList_86jzd_525')
    tags = [tag.text.strip() for tag in tags_div.find_all('a')] if tags_div else []

    # Extract location
    loc_div = company_div.find('div', class_='_coLocation_86jzd_502')
    location = loc_div.text.strip() if loc_div else None

    # Extract team size
    team_div = company_div.find('div', class_='_teamSize_86jzd_510')
    team_size = team_div.text.strip() if team_div else None

    companies.append({
        'name': company_name,
        'description': description,
        'url': company_url,
        'batch': batch,
        'tags': tags,
        'location': location,
        'team_size': team_size
    })
```

**Important Notes:**
- **Class names may change** - YC updates their site regularly
- Use flexible selectors (e.g., find by text content as fallback)
- **No pagination** - all companies load on single page (may be slow)
- Consider caching - don't scrape on every run (monthly is enough)

**Resilient Scraping:**
```python
def find_company_name(company_div):
    # Try primary selector
    name_div = company_div.find('div', class_='_coName_86jzd_453')
    if name_div:
        return name_div.text.strip()

    # Fallback: find first div inside <a> tag
    link = company_div.find('a')
    if link:
        first_div = link.find('div')
        if first_div:
            return first_div.text.strip()

    # Last resort: None
    return None
```

**Getting Company Website:**

YC directory doesn't directly show website URLs. Two options:

1. **Visit individual company page:** `/companies/{slug}` and scrape website link
2. **Pattern matching:** Many YC companies use `{company-name}.com`

**Batch Age Calculation:**
```python
from datetime import datetime

def get_batch_age_months(batch: str) -> int:
    """Calculate how many months ago batch was"""
    if not batch or len(batch) < 3:
        return 999  # Unknown = very old

    season = batch[0]  # W or S
    year = int('20' + batch[1:3])  # W24 → 2024

    # Winter = January, Summer = June
    batch_month = 1 if season == 'W' else 6
    batch_date = datetime(year, batch_month, 1)

    now = datetime.now()
    delta = now - batch_date
    return int(delta.days / 30)

# Filter: Only batches from last 24 months
if get_batch_age_months(batch) <= 24:
    # Include
```

**Error Handling:**
- If page structure changed, parser will fail gracefully (return None values)
- Log warnings for missing fields
- Don't fail entire scrape if one company parse fails

---

## Common HTTP Request Patterns

**Retry with Exponential Backoff:**
```python
import time
import requests

def fetch_with_retry(url, max_retries=3, backoff_factor=2, timeout=15):
    for attempt in range(max_retries):
        try:
            response = requests.get(url, timeout=timeout)
            response.raise_for_status()
            return response
        except requests.exceptions.RequestException as e:
            if attempt == max_retries - 1:
                raise  # Last attempt, give up

            wait_time = backoff_factor ** attempt
            print(f"Request failed, retrying in {wait_time}s...")
            time.sleep(wait_time)
```

**User-Agent Header (Look Like Browser):**
```python
headers = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
}
response = requests.get(url, headers=headers)
```

**Handle Different Response Types:**
```python
response = requests.get(url)

# JSON API
if 'application/json' in response.headers.get('Content-Type', ''):
    data = response.json()

# HTML page
elif 'text/html' in response.headers.get('Content-Type', ''):
    soup = BeautifulSoup(response.text, 'lxml')

# Unknown
else:
    print(f"Unexpected content type: {response.headers.get('Content-Type')}")
```

---

**End of API Reference**
