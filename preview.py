"""Preview the next Lamplighter batch without writing to the feed."""

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
DC_NAMESPACE = 'http://purl.org/dc/elements/1.1/'
DEDICATED_FEEDS = {'Aeon', 'The Guardian Long Read', 'The Quietus'}
CURATED_UNKNOWN_LENGTH = {'Quanta Magazine', "The Books' Journal"}
EDITORIAL_TAGS = {'long read', 'long reads', 'essay', 'essays', 'feature', 'features'}
SELECTION_BASES = ('verified long', 'dedicated feed', 'unknown length')
# Exact body class names observed on these publishers' article pages.
BODY_CLASSES = {
    'Nautilus': 'entry-content',
    'Quanta Magazine': 'post__content__section',
    'The New Yorker': 'article-body__content',
    'Γαστρονόμος': 'entry-content',
}
MIN_MINUTES = 10
MIN_WORDS = 2_000
DEFAULT_DAYS = 7
MAX_BYTES = 5 * 1024 * 1024
MEDIA_PATHS = {'audio', 'podcast', 'podcasts', 'video', 'videos'}
TRACKING_KEYS = {'fbclid', 'gclid'}
SMITHSONIAN_ROUNDUP = re.compile(
    r'^(?:(?:the )?(?:[a-z]+|\d+) best .+ of 20\d{2}\b|from .+?,\s+(?:these|the) .+\bauction records\b)',
    re.I,
)


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    trusted: bool = False


@dataclass(frozen=True)
class Article:
    source: Source
    title: str
    url: str
    published: datetime
    categories: tuple[str, ...] = ()
    media: bool = False
    author: str = ''


@dataclass(frozen=True)
class LengthEvidence:
    basis: str
    minutes: Optional[float] = None
    words: Optional[int] = None

    def verdict(self) -> tuple[bool, str]:
        if self.minutes is not None:
            enough = self.minutes >= MIN_MINUTES
            detail = f'{self.minutes:g} min ({self.basis})'
        elif self.words is not None:
            enough = self.words >= MIN_WORDS
            detail = f'{self.words:,} words ({self.basis})'
        else:
            return False, self.basis
        return enough, detail if enough else f'below threshold: {detail}'


@dataclass(frozen=True)
class Decision:
    article: Article
    reason: str
    basis: Optional[str] = None

    @property
    def publish(self) -> bool:
        return self.basis is not None


def canonical_key(url: str) -> str:
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if not key.lower().startswith('utm_') and key.lower() not in TRACKING_KEYS]
    return urlunsplit(('https', parts.netloc.lower(), parts.path.rstrip('/') or '/', urlencode(sorted(query)), ''))


def parse_feed(source: Source, data: bytes) -> list[Article]:
    root = ET.fromstring(data.lstrip())
    if root.tag != 'rss':
        raise ValueError('not an RSS feed')
    articles = []
    for item in root.findall('./channel/item'):
        title = ' '.join(unescape(item.findtext('title') or '').split())
        url = (item.findtext('link') or '').strip()
        if not title or not url:
            continue
        try:
            parts = urlsplit(url)
            if parts.scheme not in ('http', 'https') or not parts.hostname:
                continue
            published = parsedate_to_datetime(item.findtext('pubDate') or '')
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        categories = tuple((el.text or '').strip() for el in item.findall('category'))
        media = any(el.get('type', '').lower().startswith(('audio/', 'video/'))
                    for el in item.findall('enclosure'))
        author = ' '.join((item.findtext(f'{{{DC_NAMESPACE}}}creator') or '').split())
        articles.append(Article(source, title, url, published, categories, media, author))
    if not articles:
        raise ValueError('no dated articles in RSS feed')
    return articles


def non_text(article: Article) -> bool:
    path = urlsplit(article.url).path.lower().split('/')
    return article.media or bool(MEDIA_PATHS.intersection(path))


def editorial_exclusion(article: Article) -> Optional[str]:
    if article.source.name == 'Outside':
        is_tagged_guide = any(tag.strip().casefold() == 'travel guide' for tag in article.categories)
        is_travel = urlsplit(article.url).path.startswith('/adventure-travel/')
        if is_tagged_guide or (is_travel and re.search(r'\bguide to\b', article.title, re.I)):
            return 'service guide'
    if article.source.name == 'Smithsonian' and SMITHSONIAN_ROUNDUP.search(article.title):
        return 'roundup'
    if (article.source.name == 'LiFO' and urlsplit(article.url).path.startswith('/culture/vivlio/')
            and re.fullmatch(r'\d+ βιβλία που μόλις κυκλοφόρησαν', article.title, re.I)):
        return 'book release catalogue'
    return None


def length_decision(article: Article, evidence: LengthEvidence) -> Decision:
    enough, reason = evidence.verdict()
    if enough:
        return Decision(article, reason, 'verified long')
    if evidence.minutes is not None or evidence.words is not None:
        return Decision(article, reason)
    if article.source.name in CURATED_UNKNOWN_LENGTH:
        return Decision(article, f'{reason}; curated source', 'unknown length')
    tag = next((tag.strip() for tag in article.categories if tag.strip().casefold() in EDITORIAL_TAGS), None)
    if tag is not None:
        return Decision(article, f'{reason}; publisher tag “{tag}”', 'unknown length')
    return Decision(article, reason)


def plan_batch(articles: Iterable[Article], already_published: set[str], now: datetime, since: datetime,
               inspect: Callable[[Article], LengthEvidence]) -> list[Decision]:
    existing = {canonical_key(url) for url in already_published}
    seen: set[str] = set()
    decisions: dict[int, Decision] = {}
    pending = []
    for index, article in enumerate(sorted(articles, key=lambda a: a.published, reverse=True)):
        key = canonical_key(article.url)
        source = article.source.name
        if article.published > now:
            reason = 'future date'
        elif article.published < since:
            reason = 'outside window'
        elif source == 'Γαστρονόμος' and any(tag.strip().casefold() == 'sponsored' for tag in article.categories):
            reason = 'sponsored'
        elif non_text(article):
            reason = 'non-text'
        elif (format_skip := editorial_exclusion(article)) is not None:
            reason = format_skip
        elif key in existing:
            reason = 'already published'
        elif key in seen:
            reason = 'duplicate'
        else:
            seen.add(key)
            if article.source.trusted:
                decisions[index] = Decision(article, 'dedicated feed', 'dedicated feed')
            else:
                pending.append((index, article))
            continue
        decisions[index] = Decision(article, reason)

    with ThreadPoolExecutor(max_workers=8) as pool:
        evidence = pool.map(inspect, (article for _, article in pending))
        for (index, article), measurement in zip(pending, evidence):
            decisions[index] = length_decision(article, measurement)
    return [decisions[index] for index in range(len(decisions))]


VOID_TAGS = set('area base br col embed hr img input link meta param source track wbr'.split())
BLOCKED_TAGS = {'aside', 'button', 'footer', 'form', 'header', 'nav', 'noscript', 'script', 'style', 'template'}
WORD = re.compile(r"[^\W\d_]+(?:[’'-][^\W\d_]+)*")


@dataclass
class TextRegion:
    explicit: bool
    paragraphs: list[list[str]] = field(default_factory=list)

    def words(self) -> int:
        text = ' '.join(''.join(parts) for parts in self.paragraphs)
        return len(WORD.findall(unicodedata.normalize('NFC', text)))


@dataclass
class Frame:
    tag: str
    blocked: bool
    region: Optional[TextRegion] = None
    paragraph: Optional[list[str]] = None
    json_parts: Optional[list[str]] = None


class ArticlePage(HTMLParser):
    def __init__(self, body_class: Optional[str] = None) -> None:
        super().__init__()
        self.body_class = body_class
        self.stack: list[Frame] = []
        self.regions: list[TextRegion] = []
        self.structured: list[object] = []
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta':
            name = attrs.get('property') or attrs.get('name') or attrs.get('itemprop') or ''
            value = attrs.get('content')
            if name and value:
                self.meta.setdefault(name.lower(), value)
        if tag in VOID_TAGS:
            if tag == 'br':
                self.handle_data(' ')
            return
        parent = self.stack[-1] if self.stack else None
        blocked = (bool(parent and parent.blocked) or tag in BLOCKED_TAGS or 'hidden' in attrs
                   or attrs.get('aria-hidden') == 'true')
        region = parent.region if parent else None
        paragraph = parent.paragraph if parent else None
        explicit = ('articleBody' in (attrs.get('itemprop') or '').split()
                    or self.body_class in (attrs.get('class') or '').split())
        if not blocked and (tag == 'article' or explicit):
            region = TextRegion(explicit)
            self.regions.append(region)
            paragraph = None
        if not blocked and tag == 'p' and region is not None:
            paragraph = []
            region.paragraphs.append(paragraph)
        data = [] if tag == 'script' and attrs.get('type') == 'application/ld+json' else None
        self.stack.append(Frame(tag, blocked, region, paragraph, data))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            frame = self.stack[index]
            if frame.tag != tag:
                continue
            del self.stack[index:]
            if frame.json_parts is not None:
                try:
                    self.structured.append(json.loads(''.join(frame.json_parts)))
                except ValueError:
                    pass  # Some sites expose malformed JSON-LD alongside usable HTML.
            return

    def handle_data(self, data):
        if not self.stack:
            return
        frame = self.stack[-1]
        if frame.json_parts is not None:
            frame.json_parts.append(data)
        elif not frame.blocked and frame.paragraph is not None:
            frame.paragraph.append(data)


def article_schema(data):
    if isinstance(data, list):
        for item in data:
            yield from article_schema(item)
    elif isinstance(data, dict):
        kinds = data.get('@type', [])
        if isinstance(kinds, str):
            kinds = [kinds]
        if any(isinstance(kind, str) and (kind.endswith('Article') or kind.endswith('BlogPosting'))
               for kind in (kinds if isinstance(kinds, list) else [])):
            yield data
        for key in ('@graph', 'mainEntity'):
            if key in data:
                yield from article_schema(data[key])


def minutes_value(raw: object) -> Optional[float]:
    if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
        return None
    value = str(raw).strip()
    iso = re.fullmatch(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', value, re.I)
    if iso and any(iso.groups()):
        hours, minutes, seconds = (int(part or 0) for part in iso.groups())
        return (hours * 60 + minutes + seconds / 60) or None
    plain = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(?:min(?:ute)?s?)?', value, re.I)
    return (float(plain[1]) or None) if plain else None


def word_count_value(raw: object) -> Optional[int]:
    if isinstance(raw, (str, int)) and re.fullmatch(r'[0-9]{1,9}', str(raw).strip()):
        return int(raw) or None
    return None


def measure_page(html: str, body_class: Optional[str] = None) -> LengthEvidence:
    page = ArticlePage(body_class)
    page.feed(html)
    page.close()
    schema = list(article_schema(page.structured))
    minute_options = [s.get('timeRequired') for s in schema] + [page.meta.get(k) for k in (
        'article:reading_time', 'reading_time', 'readingtime', 'estimated-reading-time', 'timerequired')]
    for option in minute_options:
        minutes = minutes_value(option)
        if minutes is not None:
            return LengthEvidence('publisher metadata', minutes=minutes)
    word_options = [s.get('wordCount') for s in schema] + [page.meta.get(k) for k in ('wordcount', 'article:word_count')]
    for option in word_options:
        words = word_count_value(option)
        if words is not None:
            return LengthEvidence('publisher metadata', words=words)
    if any(str(s.get('isAccessibleForFree')).lower() == 'false' for s in schema):
        return LengthEvidence('paywall: length unverified')
    regions = [r for r in page.regions if r.explicit] or page.regions
    words = max((r.words() for r in regions), default=0)
    if words >= MIN_WORDS:
        return LengthEvidence('article paragraphs', words=words)
    return LengthEvidence('length unverified')


def fetch(url: str) -> tuple[bytes, str]:
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; Lamplighter RSS preview)'})
    with urlopen(request, timeout=9) as response:
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError('response exceeds 5 MiB limit')
        return data, response.headers.get_content_charset() or 'utf-8'


def load_source(source: Source) -> tuple[list[Article], Optional[str]]:
    try:
        raw, _ = fetch(source.url)
        return parse_feed(source, raw), None
    except (OSError, HTTPException, ValueError, ET.ParseError) as error:
        return [], str(error)


def inspect_page(article: Article) -> LengthEvidence:
    try:
        data, charset = fetch(article.url)
        return measure_page(data.decode(charset, errors='replace'), BODY_CLASSES.get(article.source.name))
    except (OSError, HTTPException, ValueError, LookupError) as error:
        return LengthEvidence(f'page unavailable: {error}')


def trial_sources() -> list[Source]:
    outlines = ET.parse(ROOT / 'longreads-trial.opml').findall('.//outline[@xmlUrl]')
    sources = []
    for outline in outlines:
        name = outline.attrib['text'].split(' — ', 1)[0]
        sources.append(Source(name, outline.attrib['xmlUrl'], name in DEDICATED_FEEDS))
    return sources


def collect_articles(sources: list[Source]) -> tuple[list[Article], dict[str, str]]:
    articles: list[Article] = []
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for source, (entries, error) in zip(sources, pool.map(load_source, sources), strict=True):
            if error is not None:
                errors[source.name] = error
            articles.extend(entries)
    return articles, errors


def existing_links(feed: ET.Element) -> set[str]:
    return {element.text for tag in ('link', 'guid') for element in feed.findall(f'./channel/item/{tag}')
            if element.text and element.text.startswith(('http://', 'https://'))}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--details', action='store_true', help='show the decision for every candidate')
    parser.add_argument('--days', type=int, default=DEFAULT_DAYS, help='lookback window (default: %(default)s)')
    args = parser.parse_args(argv)
    if sys.version_info < (3, 11):
        parser.error('Python 3.11 or newer is required to follow publishers’ HTTP 308 redirects')
    if not 1 <= args.days <= 90:
        parser.error('--days must be between 1 and 90')
    now = datetime.now(timezone.utc)
    published = existing_links(ET.parse(ROOT / 'lamplighter.xml').getroot())
    sources = trial_sources()
    articles, errors = collect_articles(sources)
    for source, error in errors.items():
        print(f'Feed unavailable: {source}: {error}')
    if not articles:
        print('No feeds supplied candidates.')
        return 1
    decisions = plan_batch(articles, published, now, now - timedelta(days=args.days), inspect_page)
    selected = [d for d in decisions if d.publish]
    successes = len(sources) - len(errors)
    print(f'Dry run: {successes}/{len(sources)} feeds loaded, {len(articles)} entries seen. No files written.')
    print(f'Would publish {len(selected)} article(s):')
    for decision in selected:
        a = decision.article
        print(f'  {a.published.date()}  {a.source.name} · {a.title} [{decision.reason}]\n    {a.url}')
    if selected:
        breakdown: dict[str, Counter[str]] = {}
        for decision in selected:
            if decision.basis is not None:
                counts = breakdown.setdefault(decision.article.source.name, Counter())
                counts[decision.basis] += 1
        print('Selected by publication (verified long / dedicated feed / unknown length):')
        for publication, counts in sorted(breakdown.items()):
            print(f'  {publication}: ' + ' / '.join(str(counts[basis]) for basis in SELECTION_BASES))
    skipped = [d for d in decisions if not d.publish]
    totals = Counter(d.reason.partition(':')[0] for d in skipped)
    print('Skipped: ' + ', '.join(f'{reason} ({count})' for reason, count in totals.most_common()))
    if args.details:
        for decision in skipped:
            a = decision.article
            print(f'  {a.published.date()}  {a.source.name} · {a.title} [{decision.reason}]')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
