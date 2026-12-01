import hashlib
import re
from urllib.parse import urlparse

import pandas as pd
import streamlit as st

import audyt_firmy as af
import audyt_b2b as b2b

st.set_page_config(page_title="Audyt linków firm IRBJ", page_icon="🔗", layout="wide")

URL_RE = re.compile(r'https?://[^\s,;"\'<>]+')

# ---------------------------------------------------------------- konfiguracja serwisów
# Nowy serwis = nowy moduł (firm_base_url + audit_firm) i jeden wpis tutaj.
SITES = {
    "budujemydom.pl (IRBJ)": {
        "host": "budujemydom.pl",
        "base": af.firm_base_url,
        "audit": af.audit_firm,
        "placeholder": "https://budujemydom.pl/irbj/.../botament-hydroizolacje",
        "prod_label": "Linki produktowe",
        "art_label": "Linki w artykułach (porady + newsy)",
        "desc": ("Sprawdza **linki produktowe** („Zobacz na stronie producenta”) oraz "
                 "**linki zewnętrzne w artykułach** (porady i newsy) wskazanych firm."),
    },
    "budownictwob2b.pl": {
        "host": "budownictwob2b.pl",
        "base": b2b.firm_base_url,
        "audit": b2b.audit_firm,
        "placeholder": ("https://budownictwob2b.pl/dachy/producenci/"
                        "pokrycia-dachowe/80692-blachy-pruszynski"),
        "prod_label": "Strony produktów (linki zewnętrzne)",
        "art_label": "Publikacje firmy (linki zewnętrzne)",
        "desc": ("Sprawdza **link do strony firmy** z karty producenta oraz "
                 "**linki zewnętrzne na stronach produktów i w publikacjach** firmy."),
    },
}
# domyślny serwis dla wybranych użytkowników (e-mail małymi literami -> klucz z SITES)
DEFAULT_SITE_BY_EMAIL = {
    "sebastian.malinowski@budujemydom.pl": "budownictwob2b.pl",
}

# ---------------------------------------------------------------- logowanie Google

def require_login():
    """Wpuszcza tylko zalogowanych użytkowników z domeny organizacji.
    Domena pochodzi z secrets (ALLOWED_EMAIL_DOMAIN); brak = dostęp zablokowany."""
    try:
        allowed_domain = str(st.secrets["ALLOWED_EMAIL_DOMAIN"]).lower().lstrip("@")
        has_auth = "auth" in st.secrets
    except Exception:
        allowed_domain, has_auth = "", False

    if not allowed_domain or not has_auth:
        st.error("Brak konfiguracji logowania (secrets: [auth] i ALLOWED_EMAIL_DOMAIN).")
        st.stop()

    if not st.user.is_logged_in:
        st.title("🔗 Audyt linków firm (IRBJ)")
        st.info("Zaloguj się kontem Google organizacji.")
        st.button("Zaloguj przez Google", on_click=st.login, type="primary",
                  key="btn_login")
        st.stop()

    email = (st.user.get("email") or "").lower()
    verified = bool(st.user.get("email_verified", False))
    if not (verified and email.endswith("@" + allowed_domain)):
        st.error(f"Brak dostępu dla konta: {email or 'nieznane'}")
        st.button("Wyloguj", on_click=st.logout, key="btn_logout_denied")
        st.stop()

    with st.sidebar:
        st.caption(f"Zalogowano: {email}")
        st.button("Wyloguj", on_click=st.logout, key="btn_logout")


# ---------------------------------------------------------------- pomocnicze

def is_allowed_firm_url(url: str, allowed_host: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and (
        host == allowed_host or host.endswith("." + allowed_host))


def bump_editor_version():
    """Zmiana wersji = nowy klucz edytora (czysty stan, dane z session_state)."""
    st.session_state["audit_chk_version"] = st.session_state.get("audit_chk_version", 0) + 1


# ---------------------------------------------------------------- aplikacja

def main():
    require_login()

    # domyślny serwis dla użytkownika (tylko przy pierwszym wejściu w sesji,
    # potem decyduje ręczny wybór)
    if "audit_site" not in st.session_state:
        user_email = (st.user.get("email") or "").lower()
        st.session_state["audit_site"] = DEFAULT_SITE_BY_EMAIL.get(
            user_email, next(iter(SITES)))

    st.title("🔗 Audyt linków firm (IRBJ)")

    # --- PRZEŁĄCZNIK SERWISU ---
    site_name = st.radio("Serwis", list(SITES), horizontal=True, key="audit_site")
    site = SITES[site_name]
    st.markdown(site["desc"])

    urls_in = st.text_area(
        "Linki do zakładek firm (jeden pod drugim):",
        placeholder=site["placeholder"],
        height=120,
        key=f"audit_urls_{site['host']}")      # osobne pole na każdy serwis

    c1, c2 = st.columns(2)
    inc_products = c1.checkbox(site["prod_label"], value=True,
                               key=f"audit_inc_prod_{site['host']}")
    inc_articles = c2.checkbox(site["art_label"], value=True,
                               key=f"audit_inc_art_{site['host']}")

    if st.button("Uruchom audyt", type="primary", key="btn_audit"):
        raw = list(dict.fromkeys(URL_RE.findall(urls_in)))
        ok = [u for u in raw if is_allowed_firm_url(u, site["host"])]
        valid = list(dict.fromkeys(site["base"](u) for u in ok))
        rejected = [u for u in raw if u not in ok]

        if rejected:
            st.warning(f"Pominięto adresy spoza {site['host']}:\n\n" + "\n".join(rejected))
        if not valid:
            st.error("Podaj przynajmniej jeden poprawny link do firmy.")
        elif not (inc_products or inc_articles):
            st.error("Zaznacz przynajmniej jeden zakres audytu.")
        else:
            af.clear_cache()   # świeże wyniki przy każdym uruchomieniu
            rows = []
            live = st.empty()
            with st.status("Audyt w toku…", expanded=True) as status:
                for i, firm in enumerate(valid, 1):
                    status.update(label=f"Firma {i}/{len(valid)}: {firm}")
                    try:
                        for row in site["audit"](firm,
                                                 include_products=inc_products,
                                                 include_articles=inc_articles):
                            rows.append(row)
                            live.caption(
                                f"Zebrane wiersze: {len(rows)} · "
                                f"ostatnio: {row['Link'] or row['URL']}")
                    except Exception as e:
                        st.error(f"Błąd przy {firm}: {e}")
                status.update(label=f"Gotowe. Wierszy: {len(rows)}", state="complete")
            live.empty()
            st.session_state["audit_rows"] = rows
            st.session_state["audit_site_of_rows"] = site["host"]
            st.session_state["audit_checked"] = set()   # nowy audyt = czyste zaznaczenia
            bump_editor_version()

    rows = st.session_state.get("audit_rows")
    if not rows:
        return

    df = pd.DataFrame(rows).reindex(columns=af.FIELDNAMES).fillna("")
    checked = st.session_state.setdefault("audit_checked", set())
    version = st.session_state.setdefault("audit_chk_version", 0)

    st.subheader("Wyniki")
    st.caption(f"Serwis: {st.session_state.get('audit_site_of_rows', '')}")

    counts = df["Status"].value_counts()
    m = st.columns(4)
    for col, name in zip(m, ["OK", "BLAD", "NIEPEWNE", "BRAK"]):
        col.metric(name, int(counts.get(name, 0)))

    f1, f2, f3 = st.columns(3)
    statuses = sorted(df["Status"].unique())
    types = sorted(df["Typ"].unique())
    sel_status = f1.multiselect("Status", statuses, default=statuses, key="flt_status")
    sel_types = f2.multiselect("Typ", types, default=types, key="flt_typ")
    hide_done = f3.checkbox("Ukryj sprawdzone", value=False, key="flt_hide_done")

    mask = df["Status"].isin(sel_status) & df["Typ"].isin(sel_types)
    if hide_done:
        mask &= ~df.index.isin(list(checked))
    view = df[mask].copy()
    view.insert(0, "Sprawdzone", view.index.isin(list(checked)))
    for col in ("URL", "Link"):
        view[col] = view[col].where(view[col] != "", None)

    columns = ["Sprawdzone", "Typ", "Status", "Opis", "URL", "Link"]
    if df["Firma_URL"].nunique() > 1:
        columns.insert(1, "Firma_URL")

    p1, p2 = st.columns([3, 1])
    p1.caption(f"Sprawdzone: {len(checked)} z {len(df)} · "
               f"widoczne wiersze: {len(view)}")
    if p2.button("Wyczyść zaznaczenia", key="btn_clear_checked"):
        checked.clear()
        bump_editor_version()
        st.rerun()

    # klucz zależy od filtrów i wersji: zmiana widoku = czysty stan edytora,
    # a źródłem prawdy jest zbiór `checked` w session_state
    sig = f"{sorted(sel_status)}|{sorted(sel_types)}|{hide_done}|{version}"
    editor_key = "audit_editor_" + hashlib.md5(sig.encode()).hexdigest()[:10]

    edited = st.data_editor(
        view[columns],
        key=editor_key,
        hide_index=True,
        disabled=[c for c in columns if c != "Sprawdzone"],
        column_config={
            "Sprawdzone": st.column_config.CheckboxColumn("Sprawdzone"),
            "URL": st.column_config.LinkColumn("URL (strona / produkt / artykuł)"),
            "Link": st.column_config.LinkColumn("Link zewnętrzny"),
        },
    )

    # synchronizacja zaznaczeń z edytora do session_state
    changed = False
    for idx, val in edited["Sprawdzone"].items():
        idx = int(idx)
        if val and idx not in checked:
            checked.add(idx)
            changed = True
        elif not val and idx in checked:
            checked.discard(idx)
            changed = True
    if changed:
        bump_editor_version()
        st.rerun()

    st.caption("`NIEPEWNE` (401/403/429/999) – serwer mógł zablokować bota, "
               "sprawdź link ręcznie w przeglądarce.")

    export = df.copy()
    export["Sprawdzone"] = ["TAK" if i in checked else "" for i in export.index]
    csv_bytes = ("\ufeff" + export.to_csv(sep=";", index=False)).encode("utf-8")
    st.download_button("Pobierz pełny raport (CSV)", csv_bytes,
                       "raport_firmy.csv", "text/csv", key="down_audit")


if __name__ == "__main__":
    main()
