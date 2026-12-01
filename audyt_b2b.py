#!/usr/bin/env python3
"""Audyt linków firmy na budownictwob2b.pl (używa silnika z audyt_firmy.py).

Zakres:
  - Firma   : linki zewnętrzne z karty firmy (www producenta itp.)
  - Produkt : linki zewnętrzne ze stron produktów firmy
  - Artykuł : linki zewnętrzne z publikacji firmy

Linki stałe w szablonach serwisów (af.IGNORED_HOSTS, af.IGNORED_LINK_PATTERNS)
oraz social media są pomijane.

Użycie:
  python3 audyt_b2b.py --diagnose URL_FIRMY     # co skrypt widzi na stronie firmy
  python3 audyt_b2b.py URL_FIRMY [-o raport.csv] # pełny audyt do CSV
  python3 audyt_b2b.py URL_FIRMY --debug         # tylko lista znalezionych linków

Jako moduł (Streamlit): audit_firm(url, include_products=..., include_articles=...)
"""
import argparse
import csv
import re
import time
from urllib.parse import urljoin, urlparse

import audyt_firmy as af

HOST = 'budownictwob2b.pl'

# /dachy/producenci/pokrycia-dachowe/80692-blachy-pruszynski
FIRM_RE = re.compile(r'^(https?://[^/]+/[^/]+/producenci/[^/]+/\d+-[^/?#]+)', re.I)
ID_PATH_RE = re.compile(r'/\d+-[^/]+/?$')          # założenie: .../12345-slug
EXCLUDED_PATHS = ('/producenci/', '/wykonawcy/')    # to nie produkty ani artykuły
PRODUCT_MARK = '/produkty/'                         # założenie: strony produktów
EXTRA_TABS = ('/produkty', '/publikacje')           # próba; brak strony = pomijane
NAV_TAGS = ['nav', 'footer']


# ---------------------------------------------------------------- URL-e

def firm_base_url(url):
    """Adres głównej strony firmy (bez ewentualnych podstron, query, hasha)."""
    url = af.clean_url(url.strip())
    m = FIRM_RE.match(url)
    return m.group(1) if m else url


# ---------------------------------------------------------------- parsowanie

def content_area(soup):
    """Obszar treści; fallback: cały <body> (menu/stopka i tak są odfiltrowane)."""
    for sel in ('[itemprop=articleBody]', 'article', 'main', '.content', '#content'):
        found = soup.select(sel)
        if found:
            return max(found, key=lambda c: len(c.get_text(' ', strip=True)))
    return soup.body or soup


def collect_internal(soup, page_url, kind):
    """kind = 'product' | 'article'. Linki wewnętrzne do stron produktów / publikacji."""
    base_domain = af.normalize_host(urlparse(page_url).netloc)
    out = []
    for a in soup.find_all('a', href=True):
        if a.find_parent(['header', 'nav', 'footer', 'aside']):
            continue
        href = urljoin(page_url, a['href'].strip())
        p = urlparse(href)
        if p.scheme not in ('http', 'https') or af.is_external(href, base_domain):
            continue
        if not ID_PATH_RE.search(p.path) or any(x in p.path for x in EXCLUDED_PATHS):
            continue
        if (kind == 'product') == (PRODUCT_MARK in p.path):
            c = af.clean_url(href)
            if c not in out:
                out.append(c)
    return out


def firm_card_links(soup, page_url):
    """Zewnętrzne linki z karty firmy (bez menu/stopki serwisu, social media
    i linków ignorowanych)."""
    base_domain = af.normalize_host(urlparse(page_url).netloc)
    out = []
    for a in soup.find_all('a', href=True):
        if a.find_parent(NAV_TAGS):
            continue
        href = af._join(page_url, a['href'])
        if urlparse(href).scheme not in ('http', 'https'):
            continue
        host = af.normalize_host(urlparse(href).netloc)
        if any(host == h or host.endswith('.' + h) for h in af.SOCIAL_HOSTS):
            continue
        if af.is_ignored_link(href):
            continue
        if af.is_external(href, base_domain) and href not in out:
            out.append(href)
    return out


def _more_tabs(soup, base):
    """Linki 'Zobacz więcej' prowadzące do podstron tej firmy."""
    tabs = []
    for a in soup.find_all('a', href=True):
        if a.get_text(' ', strip=True).lower().startswith('zobacz więcej'):
            full = af.clean_url(urljoin(base + '/', a['href'].strip()))
            if full.startswith(base) and full != base and full not in tabs:
                tabs.append(full)
    return tabs


# ---------------------------------------------------------------- wiersze raportu

def _page_rows(firm, typ, page_url):
    """Wiersze dla jednej strony (produkt / publikacja): jej linki zewnętrzne."""
    soup = af.fetch_soup(page_url)
    time.sleep(af.DELAY)
    if soup is None:
        yield af._row(firm, typ, page_url, '', 'BLAD', 'Błąd pobierania strony')
        return
    links = af.extract_article_external_links(content_area(soup), page_url)
    if not links:
        yield af._row(firm, typ, page_url, '', 'BRAK',
                      'Brak linków zewnętrznych na stronie')
        return
    for link, (status, desc) in zip(links, af.check_many(links)):
        yield af._row(firm, typ, page_url, link, status, af._with_note(link, desc))


# ---------------------------------------------------------------- audyt

def audit_firm(firm_url, debug=False, include_products=True, include_articles=True):
    """Generator wierszy raportu dla jednej firmy z budownictwob2b.pl.
    Nie drukuje wyników (poza debug) - nadaje się do użycia w Streamlit."""
    base = firm_base_url(firm_url)

    # 1) karta firmy (zawsze) + odkrycie podstron
    home = af.fetch_soup(base)
    if home is None:
        yield af._row(base, 'Firma', base, '', 'BLAD',
                      'Nie udało się pobrać strony firmy')
        return

    card = firm_card_links(home, base)
    if debug:
        for l in card:
            print(f'[FIRMA] {l}')
    else:
        for link, (status, desc) in zip(card, af.check_many(card)):
            yield af._row(base, 'Firma', base, link, status, af._with_note(link, desc))
        if not card:
            yield af._row(base, 'Firma', base, '', 'BRAK',
                          'Nie znaleziono linków na karcie firmy')

    if not (include_products or include_articles):
        return

    # 2) zbieranie adresów produktów i publikacji ze wszystkich podstron
    tabs = list(dict.fromkeys([base] + [base + t for t in EXTRA_TABS]
                              + _more_tabs(home, base)))
    products, articles = [], []
    for tab in tabs:
        for page_url, soup in af.crawl_listing(tab):    # paginacja /s/N, jeśli jest
            if include_products:
                products += [u for u in collect_internal(soup, page_url, 'product')
                             if u not in products]
            if include_articles:
                articles += [u for u in collect_internal(soup, page_url, 'article')
                             if u not in articles]

    # 3) produkty
    if include_products:
        if not products and not debug:
            yield af._row(base, 'Produkt', base, '', 'BRAK', 'Nie znaleziono produktów')
        for u in products:
            if debug:
                print(f'[PRODUKT] {u}')
            else:
                yield from _page_rows(base, 'Produkt', u)

    # 4) publikacje
    if include_articles:
        if not articles and not debug:
            yield af._row(base, 'Artykuł', base, '', 'BRAK', 'Nie znaleziono publikacji')
        for u in articles:
            if debug:
                print(f'[ARTYKUŁ] {u}')
            else:
                yield from _page_rows(base, 'Artykuł', u)


# ---------------------------------------------------------------- diagnostyka

def diagnose(url):
    """Co skrypt widzi na stronie firmy: karta, produkty, publikacje, 'Zobacz więcej'."""
    base = firm_base_url(url)
    soup = af.fetch_soup(base)
    if soup is None:
        print('Nie udało się pobrać strony.')
        return
    print('Baza firmy:', base)
    print('\nLinki zewnętrzne (karta firmy):')
    for l in firm_card_links(soup, base):
        print('  ', l)
    print('\nProdukty:')
    for u in collect_internal(soup, base, 'product'):
        print('  ', u)
    print('\nPublikacje:')
    for u in collect_internal(soup, base, 'article'):
        print('  ', u)
    print('\n"Zobacz więcej":', _more_tabs(soup, base))
    print('\nWszystkie linki wewnętrzne z ID (do korekty ID_PATH_RE):')
    seen = set()
    for a in soup.find_all('a', href=True):
        p = urlparse(urljoin(base, a['href']))
        if ID_PATH_RE.search(p.path) and p.path not in seen:
            seen.add(p.path)
            print('  ', p.path)


# ---------------------------------------------------------------- CLI

def main():
    parser = argparse.ArgumentParser(description='Audyt linków firm z budownictwob2b.pl')
    parser.add_argument('urls', nargs='*', help='adresy firm')
    parser.add_argument('-i', '--input', help='plik z adresami firm (jeden na linię)')
    parser.add_argument('-o', '--output', default='raport_b2b.csv')
    parser.add_argument('--debug', action='store_true',
                        help='tylko wypisz znalezione linki (bez sprawdzania i CSV)')
    parser.add_argument('--diagnose', metavar='URL',
                        help='pokaż, co skrypt widzi na stronie firmy')
    args = parser.parse_args()

    if args.diagnose:
        diagnose(args.diagnose)
        return

    urls = list(args.urls)
    if args.input:
        with open(args.input, encoding='utf-8') as f:
            urls += [l.strip() for l in f if l.strip()]
    urls = list(dict.fromkeys(firm_base_url(u) for u in urls))
    if not urls:
        parser.error('Podaj adres firmy, plik -i albo --diagnose URL.')

    if args.debug:
        for u in urls:
            for _ in audit_firm(u, debug=True):
                pass
        return

    counts = {}
    with open(args.output, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=af.FIELDNAMES, delimiter=';')
        writer.writeheader()
        for u in urls:
            for row in audit_firm(u):
                writer.writerow(row)
                f.flush()
                print(row['Typ'], row['Status'], row['Link'] or row['URL'])
                key = (row['Typ'], row['Status'])
                counts[key] = counts.get(key, 0) + 1

    print(f'\nGotowe. Zapisano: {args.output}')
    for (typ, status), n in sorted(counts.items()):
        print(f'  {typ} / {status}: {n}')


if __name__ == '__main__':
    main()
