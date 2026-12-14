import math
import html
from datetime import datetime, timezone
from itertools import product
from zoneinfo import ZoneInfo

# ═════════════════════════════════════════════════════════════
#  DONNY v6.2 — LOGICA
#
#  Fix del problema "sempre gli stessi pick":
#  1) Rating SEPARATI casa/trasferta: att_h, att_a, dfn_h, dfn_a
#     Prima c'era un solo att e un solo dfn -> tutte le lambda simili
#  2) Scelta pick con divergenza KL, non lift
#     lift = (p-base)/(1-base) favoriva i mercati facili (1X, O15)
#     KL = p*log(p/base)+(1-p)*log((1-p)/(1-base)) confronta in modo
#     equo mercati rari e frequenti -> più varietà
#  3) 18 mercati invece di 9, X pickabile, O35/U35/O45/U45, combo
#  4) RHO corretto a +0.13 (Dixon-Coles originale). -0.13 invertiva la correzione
#  5) Meno shrinkage (K_PRIOR 4.0 -> 2.5) e più peso al recente (XI 0.0065 -> 0.008)
# ═════════════════════════════════════════════════════════════

XI = 0.008          # decadimento per giorno (emivita ~87 giorni, prima 107)
K_PRIOR = 2.5       # prima 4.0: meno regressione verso la media = più varianza tra squadre
RHO = 0.13          # prima -0.13: segno invertito, distorceva Over/Under
MAX_G = 10
MIN_GAMES = 8

# ── PRECISIONE v6.2 ──
# Prima: 11/12 pick, 9 forti, Hit 50% vs Prob media 55% = modello troppo ottimista e troppo permissivo.
# Ora: soglie più severe, probabilità calibrate verso la base, e boost per 1+Over 1.5
# che nel backtest è il mercato più stabile.
CALIB_SHRINK = 0.85  # p_cal = base + (p-base)*0.85 : riduce l'overconfidence del 15%
MIN_EDGE = 0.06     # prima 0.05
MIN_KL = 0.028      # prima 0.015 -> taglia i pick deboli, da 11/12 a ~5-6/12 attesi
STRONG_KL = 0.060   # prima 0.045 -> Forte solo se davvero distante dalla media
PRECISE_MIN_KL = 0.045  # in modalità Precisa
PRECISE_MIN_EDGE = 0.09

# chiave: (etichetta, probabilità minima assoluta, edge minimo assoluto)
# (etichetta, prob minima, edge minimo, bonus KL)
# 1_O15 ha bonus +0.012 e soglie più basse perché nel backtest è il più affidabile.
# O45, U15, GG_O25 hanno soglie più alte perché sono i più rumorosi.
MARKETS = {
    "1":      ("1",              0.50, 0.07, 0.0),
    "X":      ("X",              0.28, 0.06, 0.0),
    "2":      ("2",              0.44, 0.07, 0.0),
    "1X":     ("1X",             0.76, 0.08, 0.0),
    "X2":     ("X2",             0.72, 0.08, 0.0),
    "O15":    ("Over 1.5",       0.78, 0.08, 0.0),
    "U15":    ("Under 1.5",      0.28, 0.08, 0.0),
    "O25":    ("Over 2.5",       0.54, 0.07, 0.0),
    "U25":    ("Under 2.5",      0.56, 0.07, 0.0),
    "O35":    ("Over 3.5",       0.34, 0.06, 0.0),
    "U35":    ("Under 3.5",      0.68, 0.08, 0.0),
    "O45":    ("Over 4.5",       0.20, 0.08, 0.0),
    "U45":    ("Under 4.5",      0.82, 0.08, 0.0),
    "GG":     ("Goal",           0.54, 0.07, 0.0),
    "NG":     ("No Goal",        0.56, 0.07, 0.0),
    "GG_O25": ("GG + Over 2.5",  0.36, 0.08, 0.0),
    "1_O15":  ("1 + Over 1.5",   0.34, 0.05, 0.012),
    "2_O15":  ("2 + Over 1.5",   0.30, 0.06, 0.004),
}
ALL_KEYS = list(MARKETS)


def outcome(key, gh, ga):
    """True se il mercato `key` è vinto col risultato gh-ga."""
    if key == "1":      return gh > ga
    if key == "X":      return gh == ga
    if key == "2":      return gh < ga
    if key == "1X":     return gh >= ga
    if key == "X2":     return gh <= ga
    if key == "O15":    return gh + ga >= 2
    if key == "U15":    return gh + ga <= 1
    if key == "O25":    return gh + ga >= 3
    if key == "U25":    return gh + ga <= 2
    if key == "O35":    return gh + ga >= 4
    if key == "U35":    return gh + ga <= 3
    if key == "O45":    return gh + ga >= 5
    if key == "U45":    return gh + ga <= 4
    if key == "GG":     return gh > 0 and ga > 0
    if key == "NG":     return gh == 0 or ga == 0
    if key == "GG_O25": return gh > 0 and ga > 0 and gh + ga >= 3
    if key == "1_O15":  return gh > ga and gh + ga >= 2
    if key == "2_O15":  return gh < ga and gh + ga >= 2
    raise KeyError(key)


def fit_ratings(results, ref_date, iters=40):
    """
    results: lista di (home_id, away_id, gol_casa, gol_trasf, datetime_utc)
    Ora stima 4 rating per squadra: att_h, att_a, dfn_h, dfn_a.
    Esempio: una squadra forte in casa ma debole fuori ora ha lambda
    davvero diverse tra casa e trasferta, prima erano quasi uguali.
    """
    if len(results) < 20:
        return None

    w = [math.exp(-XI * max((ref_date - r[4]).days, 0)) for r in results]
    teams = {t for r in results for t in (r[0], r[1])}
    tw = sum(w)
    mu = sum(wi * r[3] for wi, r in zip(w, results)) / tw
    gamma = 1.2
    att_h = dict.fromkeys(teams, 1.0)
    att_a = dict.fromkeys(teams, 1.0)
    dfn_h = dict.fromkeys(teams, 1.0)
    dfn_a = dict.fromkeys(teams, 1.0)

    for _ in range(iters):
        # ── attacco casa / trasferta ──
        num_h = dict.fromkeys(teams, K_PRIOR)
        den_h = dict.fromkeys(teams, K_PRIOR)
        num_a = dict.fromkeys(teams, K_PRIOR)
        den_a = dict.fromkeys(teams, K_PRIOR)
        for wi, (h, a, gh, ga, _) in zip(w, results):
            num_h[h] += wi * gh
            den_h[h] += wi * mu * gamma * dfn_a[a]
            num_a[a] += wi * ga
            den_a[a] += wi * mu * dfn_h[h]
        att_h = {t: num_h[t] / den_h[t] for t in teams}
        att_a = {t: num_a[t] / den_a[t] for t in teams}

        # ── difesa casa / trasferta ──
        num_h = dict.fromkeys(teams, K_PRIOR)
        den_h = dict.fromkeys(teams, K_PRIOR)
        num_a = dict.fromkeys(teams, K_PRIOR)
        den_a = dict.fromkeys(teams, K_PRIOR)
        for wi, (h, a, gh, ga, _) in zip(w, results):
            num_h[h] += wi * ga
            den_h[h] += wi * mu * att_a[a]
            num_a[a] += wi * gh
            den_a[a] += wi * mu * gamma * att_h[h]
        dfn_h = {t: num_h[t] / den_h[t] for t in teams}
        dfn_a = {t: num_a[t] / den_a[t] for t in teams}

        # ── vantaggio casalingo ──
        g_num = sum(wi * r[2] for wi, r in zip(w, results))
        g_den = sum(wi * mu * att_h[r[0]] * dfn_a[r[1]] for wi, r in zip(w, results))
        gamma = g_num / g_den

        # ── normalizzazione (λ resta invariato) ──
        # media unica per att e per dfn, così mu *= ma*md compensa esattamente
        ma = (sum(att_h.values()) + sum(att_a.values())) / (2 * len(att_h))
        md = (sum(dfn_h.values()) + sum(dfn_a.values())) / (2 * len(dfn_h))
        att_h = {t: v / ma for t, v in att_h.items()}
        att_a = {t: v / ma for t, v in att_a.items()}
        dfn_h = {t: v / md for t, v in dfn_h.items()}
        dfn_a = {t: v / md for t, v in dfn_a.items()}
        mu *= ma * md

    games = {}
    for r in results:
        games[r[0]] = games.get(r[0], 0) + 1
        games[r[1]] = games.get(r[1], 0) + 1

    n = len(results)
    base = {k: sum(outcome(k, r[2], r[3]) for r in results) / n for k in ALL_KEYS}

    return {"att_h": att_h, "att_a": att_a, "dfn_h": dfn_h, "dfn_a": dfn_a,
            "mu": mu, "gamma": gamma, "games": games, "base": base}


def _pmf(lam):
    return [math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1)) for k in range(MAX_G + 1)]


def _tau(gh, ga, lh, la, rho=RHO):
    if gh == 0 and ga == 0: return 1.0 - lh * la * rho
    if gh == 1 and ga == 0: return 1.0 + la * rho
    if gh == 0 and ga == 1: return 1.0 + lh * rho
    if gh == 1 and ga == 1: return 1.0 - rho
    return 1.0


def predict(model, home_id, away_id):
    """Probabilità (0-1) di tutti i mercati + gol attesi."""
    lh = model["mu"] * model["gamma"] * model["att_h"].get(home_id, 1.0) * model["dfn_a"].get(away_id, 1.0)
    la = model["mu"] * model["att_a"].get(away_id, 1.0) * model["dfn_h"].get(home_id, 1.0)
    lh = min(max(lh, 0.25), 4.5)
    la = min(max(la, 0.15), 4.0)

    ph, pa = _pmf(lh), _pmf(la)
    probs = {k: 0.0 for k in ALL_KEYS}
    tot = 0.0
    for gh, ga in product(range(MAX_G + 1), repeat=2):
        p = max(ph[gh] * pa[ga] * _tau(gh, ga, lh, la), 0.0)
        tot += p
        for k in ALL_KEYS:
            if outcome(k, gh, ga):
                probs[k] += p
    for k in probs:
        probs[k] /= tot
    probs["U15"] = 1 - probs["O15"]
    probs["U25"] = 1 - probs["O25"]
    probs["U35"] = 1 - probs["O35"]
    probs["U45"] = 1 - probs["O45"]
    probs["NG"] = 1 - probs["GG"]
    return {"m": probs, "lh": lh, "la": la}


def calibrate(m, base):
    """Avvicina le probabilità alla base del 15% per correggere l'overconfidence
    vista nel backtest (Hit 50% vs Prob 55%)."""
    out = {}
    for k, p in m.items():
        b = base.get(k, 0.5)
        out[k] = b + (p - b) * CALIB_SHRINK
    return out


def _kl(p, b):
    """Divergenza KL Bernoulli(p) || Bernoulli(base). Misura quanta informazione
    il modello aggiunge rispetto alla media del campionato, in modo equo
    tra mercati rari (es. Over 4.5) e frequenti (es. 1X)."""
    p = min(max(p, 1e-6), 1 - 1e-6)
    b = min(max(b, 1e-6), 1 - 1e-6)
    return p * math.log(p / b) + (1 - p) * math.log((1 - p) / (1 - b))


def choose_pick(m, base, precise=False):
    """Sceglie UN solo mercato con KL + bonus. In modalità Precisa soglie più alte."""
    _min_kl = PRECISE_MIN_KL if precise else MIN_KL
    _min_edge = PRECISE_MIN_EDGE if precise else MIN_EDGE
    best = None
    ranked = []
    for key, (label, min_p, min_edge, bonus) in MARKETS.items():
        p = m[key]
        b = base.get(key, 0.5)
        edge = p - b
        if p < min_p:
            continue
        if edge < max(min_edge, _min_edge):
            continue
        score = _kl(p, b) + bonus
        if score < _min_kl:
            continue
        cand = {"key": key, "label": label, "prob": p, "edge": edge,
                "score": score, "fair_odds": 1 / p, "strong": score >= STRONG_KL}
        ranked.append(cand)
        if best is None or score > best["score"]:
            best = cand
    return best, sorted(ranked, key=lambda x: -x["score"])[:3]


def analyze(model, home_id, away_id, precise=False):
    g = model["games"]
    pred = predict(model, home_id, away_id)
    # Calibrazione: le prob mostrate sono quelle calibrate, così Hit% si avvicina a Prob%
    pred["m"] = calibrate(pred["m"], model["base"])
    pred["pick"] = None
    pred["top3"] = []
    pred["note"] = ""
    if min(g.get(home_id, 0), g.get(away_id, 0)) < MIN_GAMES:
        pred["note"] = "dati insufficienti"
    else:
        pred["pick"], pred["top3"] = choose_pick(pred["m"], model["base"], precise=precise)
    return pred


def run_backtest(results, n_test=60):
    """
    Walk-forward: per ogni giornata di test il modello viene stimato SOLO
    con le partite precedenti. Misura quanto i pick hanno beccato davvero.
    """
    results = sorted(results, key=lambda r: r[4])
    if len(results) < n_test + 60:
        return None
    test = results[-n_test:]
    dates = sorted({r[4].date() for r in test})

    picks = {}
    ll_model = ll_base = 0.0
    n_ll = n_top = hit_top = 0

    for d in dates:
        day_matches = [r for r in test if r[4].date() == d]
        cutoff = min(r[4] for r in day_matches)
        train = [r for r in results if r[4] < cutoff]
        model = fit_ratings(train, cutoff, iters=25)
        if model is None:
            continue
        for h, a, gh, ga, _ in day_matches:
            res = analyze(model, h, a, precise=precise)
            m = res["m"]
            real = "1" if gh > ga else ("X" if gh == ga else "2")
            ll_model += -math.log(max(m[real], 1e-6))
            ll_base += -math.log(max(model["base"][real], 1e-6))
            n_ll += 1
            top = max(("1", "X", "2"), key=lambda k: m[k])
            n_top += 1
            hit_top += (top == real)
            pk = res["pick"]
            if pk:
                row = picks.setdefault(pk["label"], [0, 0, 0.0])
                row[0] += 1
                row[1] += outcome(pk["key"], gh, ga)
                row[2] += pk["prob"]

    if n_ll == 0:
        return None
    tot_n = sum(v[0] for v in picks.values())
    tot_w = sum(v[1] for v in picks.values())
    tot_p = sum(v[2] for v in picks.values())
    return {
        "n_matches": n_ll,
        "logloss_model": ll_model / n_ll,
        "logloss_base": ll_base / n_ll,
        "acc_1x2": hit_top / n_top,
        "n_picks": tot_n,
        "hit_rate": (tot_w / tot_n) if tot_n else None,
        "avg_prob": (tot_p / tot_n) if tot_n else None,
        "by_market": [
            {"Mercato": k, "Pick": v[0], "Vinti": v[1],
             "Hit %": round(100 * v[1] / v[0], 1),
             "Prob. media %": round(100 * v[2] / v[0], 1)}
            for k, v in sorted(picks.items(), key=lambda kv: -kv[1][0])
        ],
    }


# ═════════════════════════════════════════════════════════════
#  INTERFACCIA STREAMLIT
# ═════════════════════════════════════════════════════════════
#  INTERFACCIA STREAMLIT — GRAFICA v6.1
# ═════════════════════════════════════════════════════════════
import os
import requests
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

st.set_page_config(page_title="Donny v6.2", page_icon="⚽", layout="wide", initial_sidebar_state="expanded")

API = "https://api.football-data.org/v4"
TZ = ZoneInfo("Europe/Rome")

LEAGUES = {
    "Serie A": "SA",
    "Premier League": "PL",
    "La Liga": "PD",
    "Bundesliga": "BL1",
    "Ligue 1": "FL1",
}
LEAGUE_META = {
    "Serie A": {"flag": "🇮🇹", "color": "#00A8E8"},
    "Premier League": {"flag": "🏴󐁧󐁢󐁥󐁮󐁧󐁿", "color": "#FF2D55"},
    "La Liga": {"flag": "🇪🇸", "color": "#FF6B00"},
    "Bundesliga": {"flag": "🇩🇪", "color": "#E1000F"},
    "Ligue 1": {"flag": "🇫🇷", "color": "#00C389"},
}

def get_key():
    try:
        k = st.secrets.get("FOOTBALL_DATA_KEY", "")
    except Exception:
        k = ""
    return (k or os.environ.get("FOOTBALL_DATA_KEY", "")).strip()

AF_KEY = get_key()

# ── CSS ──
st.html("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&family=JetBrains+Mono:wght@400;700&display=swap');
.stApp { background: radial-gradient(1200px 600px at 20% 0%, #0f1a2e 0%, #050505 55%) fixed; color:#fff; font-family:'Inter',sans-serif; }
.block-container { max-width: 1220px; padding-top: 3.2rem !important; padding-bottom: 2rem; }
header[data-testid="stHeader"] { background: linear-gradient(180deg, rgba(5,5,5,0.95), rgba(5,5,5,0)); }
div[data-testid="stToolbar"] { top: 0; }
h1, h2, h3 { font-family:'Inter',sans-serif; letter-spacing:-0.02em; }

/* Header */
.hero { background: linear-gradient(135deg, #0f2a4a 0%, #0a0f1e 55%, #06231a 100%); border:1px solid #1e2a3a; border-radius:18px; padding:20px 22px; margin-top:14px; margin-bottom:16px; display:flex; justify-content:space-between; align-items:flex-start; gap:14px; flex-wrap:wrap; overflow:visible; position:relative; z-index:1; }
.hero h1 { font-size:clamp(1.6rem, 4vw, 2.1rem); margin:0; line-height:1.15; overflow:visible; white-space:normal; }
.hero p { color:#9fb3c8; margin:8px 0 0 0; font-size:.92rem; line-height:1.4; max-width:640px; }
.hero-badge { background:#00e676; color:#00260f; font-weight:800; padding:8px 12px; border-radius:999px; font-size:.82rem; white-space:normal; flex-shrink:0; margin-top:4px; text-align:center; }
@media (max-width: 760px){ .hero { flex-direction:column; align-items:flex-start; padding:16px; } .hero-badge { width:100%; } }
.hero p { color:#9fb3c8; margin:6px 0 0 0; font-size:.95rem; }
.hero-badge { background:#00e676; color:#00260f; font-weight:800; padding:8px 12px; border-radius:999px; font-size:.82rem; white-space:nowrap; }

/* Filtri */
.pill-row { display:flex; gap:8px; flex-wrap:wrap; margin:10px 0 16px 0; }
.pill { background:#111827; border:1px solid #263244; color:#cbd5e1; padding:6px 12px; border-radius:999px; font-size:.82rem; }

/* Card partita */
.match-grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
@media (max-width: 820px){ .match-grid{ grid-template-columns:1fr; } }
.card { background: linear-gradient(180deg, #12151d 0%, #0e1118 100%); border:1px solid #222b3a; border-radius:16px; padding:16px 16px 14px 16px; position:relative; overflow:hidden; }
.card::before { content:""; position:absolute; left:0; top:0; bottom:0; width:4px; background:#263244; }
.card.strong::before { background:#00e676; }
.card.normal::before { background:#00d1ff; }
.card.nobet::before { background:#333; }
.card-top { display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; }
.date { color:#8b98ad; font-size:.78rem; font-weight:600; letter-spacing:.04em; text-transform:uppercase; }
.league-tag { font-size:.78rem; color:#9fb3c8; background:#1a2233; padding:4px 8px; border-radius:999px; }
.teams { font-size:1.18rem; font-weight:800; margin:2px 0 2px 0; line-height:1.2; }
.teams span.vs { color:#64748b; font-weight:600; font-size:.9rem; margin:0 6px; }
.xg { font-family:'JetBrains Mono',monospace; font-size:.82rem; color:#cbd5e1; margin:6px 0 10px 0; }
.xg b { color:#fff; }

/* Barre xG e prob */
.bar-wrap { background:#1e2635; height:8px; border-radius:999px; overflow:hidden; display:flex; margin:6px 0 10px 0; }
.bar-home { background:#00d1ff; height:100%; }
.bar-away { background:#ff6b6b; height:100%; }
.prob-row { display:flex; gap:6px; margin-top:8px; }
.prob { flex:1; background:#0b0e14; border:1px solid #1f2937; border-radius:10px; padding:8px 8px; text-align:center; }
.prob .k { font-size:.68rem; color:#8b98ad; font-weight:700; letter-spacing:.06em; }
.prob .v { font-size:1.02rem; font-weight:800; margin-top:2px; }
.prob.hot { border-color:#00e676; background:#0a1f14; }

.pick { display:inline-flex; align-items:center; gap:6px; padding:6px 12px; border-radius:999px; font-weight:800; font-size:.92rem; color:#000; }
.pick.strong { background:#00e676; box-shadow:0 0 0 1px #00e67655, 0 6px 18px #00e67633; }
.pick.normal { background:#00d1ff; }
.pick.nobet { background:#262e3d; color:#94a3b8; }
.odds { color:#cbd5e1; font-size:.84rem; margin-left:8px; font-weight:600; }
.edge { color:#00e676; font-weight:700; }
.top3 { font-size:.78rem; color:#8b98ad; margin-top:8px; }
.meta { font-family:'JetBrains Mono',monospace; font-size:.76rem; color:#8b98ad; margin-top:10px; }
.disclaimer { font-size:.68rem; color:#475569; text-align:center; margin-top:28px; line-height:1.5; }
.kpi { background:#0e1420; border:1px solid #1e2a3a; border-radius:14px; padding:12px 14px; }
.kpi .label { font-size:.72rem; color:#8b98ad; font-weight:700; letter-spacing:.06em; text-transform:uppercase; }
.kpi .value { font-size:1.35rem; font-weight:800; margin-top:2px; }
.stButton > button { border-radius:999px !important; font-weight:700 !important; }
</style>
""")

class ApiError(Exception):
    pass

@st.cache_data(ttl=6 * 3600, show_spinner=False)
def api_get(path, params, key):
    r = requests.get(f"{API}{path}", headers={"X-Auth-Token": key}, params=dict(params), timeout=20)
    if r.status_code != 200:
        raise ApiError(r.status_code)
    return r.json()

def parse_dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def parse_results(matches):
    out = []
    for m in matches:
        ft = m.get("score", {}).get("fullTime", {})
        if ft.get("home") is None or ft.get("away") is None:
            continue
        out.append((m["homeTeam"]["id"], m["awayTeam"]["id"], ft["home"], ft["away"], parse_dt(m["utcDate"])))
    return out

@st.cache_data(ttl=6 * 3600, show_spinner=False)
def load_league(code, key):
    now = datetime.now(timezone.utc)
    season = now.year if now.month >= 7 else now.year - 1
    cur = api_get(f"/competitions/{code}/matches", (("status", "FINISHED"), ("season", season)), key)
    results = parse_results(cur.get("matches", []))
    prev_ok = True
    try:
        prev = api_get(f"/competitions/{code}/matches", (("status", "FINISHED"), ("season", season - 1)), key)
        results += parse_results(prev.get("matches", []))
    except ApiError:
        prev_ok = False
    fx = api_get(f"/competitions/{code}/matches", (("status", "SCHEDULED,TIMED"),), key).get("matches", [])
    fixtures = sorted(
        [{"id": m["id"], "dt": parse_dt(m["utcDate"]),
          "hid": m["homeTeam"]["id"], "aid": m["awayTeam"]["id"],
          "home": m["homeTeam"].get("shortName") or m["homeTeam"]["name"],
          "away": m["awayTeam"].get("shortName") or m["awayTeam"]["name"]}
         for m in fx if m["homeTeam"].get("id") and m["awayTeam"].get("id")],
        key=lambda x: x["dt"])
    return results, fixtures, prev_ok

# ── SIDEBAR ──
with st.sidebar:
    st.markdown("### ⚽ Donny")
    st.caption("v6.2 · Dixon-Coles · KL pick")
    league_name = st.selectbox("Campionato", list(LEAGUES))
    code = LEAGUES[league_name]
    only_picks = st.toggle("Mostra solo partite con pick", value=False)
    precise = st.toggle("🎯 Modalità Precisa", value=True, help="Meno pick (circa 5-6 su 12) ma con soglie più alte. Per alzare Hit% da 50% verso 58-60%. Disattivala per vedere più pick.")
    st.caption("Precisa ON = consigliata. Se vuoi più azione, spegnila.")
    if st.button("🔄 Aggiorna dati", use_container_width=True):
        st.cache_data.clear()
        st.rerun()
    st.divider()
    st.markdown("### 🧪 Backtest")
    st.caption("Rigioca le ultime 60 partite usando solo i dati precedenti a ciascuna.")
    run_bt = st.button("Esegui backtest", use_container_width=True)

# ── HERO ──
meta = LEAGUE_META.get(league_name, {"flag": "⚽", "color": "#00d1ff"})
if not AF_KEY:
    st.error("Inserisci FOOTBALL_DATA_KEY nei Secrets (o come variabile d'ambiente).")
    st.stop()

try:
    with st.spinner("Carico i dati del campionato..."):
        results, fixtures, prev_ok = load_league(code, AF_KEY)
except ApiError as e:
    msg = {429: "Limite di richieste raggiunto, riprova tra un minuto.",
           403: "La tua chiave non ha accesso a questo campionato.",
           401: "Chiave API non valida."}.get(e.args[0], "Errore API.")
    st.error(f"{msg} (codice {e.args[0]})")
    st.stop()
except Exception as e:
    st.error(f"Connessione fallita: {e}")
    st.stop()

model = fit_ratings(results, datetime.now(timezone.utc))
if model is None:
    st.warning("Troppe poche partite giocate per stimare il modello.")
    st.stop()

if not prev_ok:
    st.info("Stagione precedente non disponibile col tuo piano: uso solo quella in corso.")

# Backtest output in sidebar
if run_bt:
    with st.sidebar:
        with st.spinner("Walk-forward in corso..."):
            bt = run_backtest(results, 60)
        if bt is None:
            st.warning("Dati insufficienti per il backtest.")
        else:
            st.metric("Log-loss 1X2", f"{bt['logloss_model']:.3f}", f"{bt['logloss_model'] - bt['logloss_base']:+.3f} vs media", delta_color="inverse")
            st.metric("1X2 azzeccato", f"{bt['acc_1x2']*100:.0f}%")
            if bt["n_picks"]:
                st.metric(f"Pick vinti ({bt['n_picks']})", f"{bt['hit_rate']*100:.0f}%", f"prob. media {bt['avg_prob']*100:.0f}%", delta_color="off")
                st.dataframe(bt["by_market"], hide_index=True, use_container_width=True)
                st.caption("Se Hit % è molto sotto Prob. media %, alza MIN_KL o MIN_EDGE.")
            else:
                st.info("Nessun pick nel periodo di test.")

# ── KPI + HERO ──
analyzed = []
for f in fixtures[:12]:
    res = analyze(model, f["hid"], f["aid"], precise=precise)
    analyzed.append((f, res))
n_picks = sum(1 for _, r in analyzed if r["pick"])
n_strong = sum(1 for _, r in analyzed if r["pick"] and r["pick"]["strong"])
avg_xg = (sum(r["lh"] + r["la"] for _, r in analyzed) / max(len(analyzed), 1)) if analyzed else 0

st.html(f"""
<div class="hero">
  <div>
    <h1>⚽ Donny <span style="color:#00e676">v6.2</span></h1>
    <p>{meta['flag']} {html.escape(league_name)} · Rating casa/trasferta separati · Pick con divergenza KL · Probabilità calibrate · Boost 1 + Over 1.5</p>
  </div>
  <div class="hero-badge">✦ {n_picks} PICK · {n_strong} FORTI</div>
</div>
""", unsafe_allow_html=True)

c1, c2, c3, c4 = st.columns(4)
with c1: st.html(f'<div class="kpi"><div class="label">Partite in programma</div><div class="value">{len(fixtures[:12])}</div></div>')
with c2: st.html(f'<div class="kpi"><div class="label">Pick trovati</div><div class="value">{n_picks} / {len(analyzed)}</div></div>')
with c3: st.html(f'<div class="kpi"><div class="label">Gol attesi medi</div><div class="value">{avg_xg:.2f}</div></div>')
with c4: st.html(f'<div class="kpi"><div class="label">Partite usate modello</div><div class="value">{len(results)}</div></div>')

st.html(f'<div class="pill-row"><span class="pill">🎯 18 mercati: 1X2 · Over/Under 1.5 / 2.5 / 3.5 / 4.5 · GG/NG · Combo</span><span class="pill">📊 KL invece di lift</span><span class="pill">🏠 Rating casa / trasferta separati</span></div>')

if not fixtures:
    st.info("Nessuna partita in programma trovata.")
    st.stop()

# Filtro solo pick
if only_picks:
    analyzed = [(f, r) for f, r in analyzed if r["pick"]]
    if not analyzed:
        st.info("Nessun pick in queste 12 partite con i filtri attuali.")
        st.stop()

# ── GRIGLIA PARTITE 2 COLONNE ──
cards_html = ['<div class="match-grid">']
for f, res in analyzed:
    m, pk = res["m"], res["pick"]
    dt = f["dt"].astimezone(TZ)
    # barra xG
    total_xg = max(res["lh"] + res["la"], 0.01)
    home_pct = res["lh"] / total_xg * 100
    # classe card
    cls = "strong" if pk and pk["strong"] else ("normal" if pk else "nobet")
    if pk:
        tag = "🔥 " if pk["strong"] else ""
        badge = f'<span class="pick {cls}">{tag}{html.escape(pk["label"])} · {pk["prob"]*100:.0f}%</span><span class="odds">quota min {pk["fair_odds"]:.2f} <span class="edge">· edge +{pk["edge"]*100:.0f}pt</span></span>'
        top3 = ""
        if len(res["top3"]) > 1:
            others = " · ".join([f"{x['label']} {x['prob']*100:.0f}%" for x in res["top3"][1:3]])
            top3 = f'<div class="top3">Alternative: {html.escape(others)}</div>'
    else:
        why = f" ({res['note']})" if res["note"] else ""
        badge = f'<span class="pick nobet">NO BET{why}</span>'
        top3 = ""
    # evidenzia 1X2 più probabile
    hot1 = "hot" if m["1"] == max(m["1"], m["X"], m["2"]) else ""
    hotx = "hot" if m["X"] == max(m["1"], m["X"], m["2"]) else ""
    hot2 = "hot" if m["2"] == max(m["1"], m["X"], m["2"]) else ""
    cards_html.append(f"""
    <div class="card {cls}">
      <div class="card-top"><span class="date">{dt.strftime("%a %d/%m · %H:%M")}</span><span class="league-tag">{meta['flag']} {html.escape(league_name)}</span></div>
      <div class="teams">{html.escape(f['home'])} <span class="vs">vs</span> {html.escape(f['away'])}</div>
      <div class="xg">xG <b>{res['lh']:.2f} – {res['la']:.2f}</b> · totale {total_xg:.2f}</div>
      <div class="bar-wrap"><div class="bar-home" style="width:{home_pct:.0f}%"></div><div class="bar-away" style="width:{100-home_pct:.0f}%"></div></div>
      <div>{badge}</div>
      {top3}
      <div class="prob-row">
        <div class="prob {hot1}"><div class="k">1</div><div class="v">{m['1']*100:.0f}%</div></div>
        <div class="prob {hotx}"><div class="k">X</div><div class="v">{m['X']*100:.0f}%</div></div>
        <div class="prob {hot2}"><div class="k">2</div><div class="v">{m['2']*100:.0f}%</div></div>
        <div class="prob"><div class="k">O 2.5</div><div class="v">{m['O25']*100:.0f}%</div></div>
        <div class="prob"><div class="k">O 3.5</div><div class="v">{m['O35']*100:.0f}%</div></div>
        <div class="prob"><div class="k">GG</div><div class="v">{m['GG']*100:.0f}%</div></div>
      </div>
    </div>
    """)
cards_html.append('</div>')
# FIX: st.html invece di st.markdown, così l'indentazione non diventa blocco di codice
import textwrap
_cards_html = "\n".join(textwrap.dedent(c).strip() for c in cards_html)
st.html(_cards_html)

with st.expander("Come leggere il suggerimento"):
    st.markdown(
        "- **Percentuale**: probabilità stimata dal modello per quel mercato.\n"
        "- **Quota minima**: 100 / probabilità. Se il bookmaker offre di più c'è valore, se offre meno lascia stare.\n"
        "- **Edge**: quanto il modello stima sopra la media del campionato.\n"
        "- **Barra xG**: blu = gol attesi casa, rosso = gol attesi trasferta.\n"
        "- **Alternative**: gli altri 2 mercati con più valore, per vedere che non è sempre lo stesso pick.\n"
        "- **🔥 Forte**: divergenza KL alta, il modello è molto distante dalla media.\n"
        "- **NO BET**: nessun mercato ha un vantaggio sufficiente (o ci sono pochi dati sulle squadre)."
    )

st.html('<div class="disclaimer">MODELLO STATISTICO. NESSUNA GARANZIA DI VINCITA. Donny è uno strumento di analisi, non un consiglio di gioco.<br>V6.2 · Dixon-Coles · Rating casa/trasferta separati · KL pick</div>')
