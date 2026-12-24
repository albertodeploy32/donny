import math
import html
import csv
import io
from datetime import datetime, timezone
from itertools import product
from zoneinfo import ZoneInfo

# ═════════════════════════════════════════════════════════════
#  DONNY v7.5 — LOGICA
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

# ── PRECISIONE v7.5 ──
# Prima: 11/12 pick, 9 forti, Hit 50% vs Prob media 55% = modello troppo ottimista e troppo permissivo.
# Ora: soglie più severe, probabilità calibrate verso la base, e boost per 1+Over 1.5
# che nel backtest è il mercato più stabile.
CALIB_SHRINK = 0.85  # p_cal = base + (p-base)*0.85 : riduce l'overconfidence del 15%
MIN_EDGE = 0.06     # prima 0.05
MIN_KL = 0.028      # prima 0.015 -> taglia i pick deboli, da 11/12 a ~5-6/12 attesi
STRONG_KL = 0.060   # prima 0.045 -> Forte solo se davvero distante dalla media
PRECISE_MIN_KL = 0.045  # in modalità Precisa
PRECISE_MIN_EDGE = 0.09

# ── v7.5 ──
STAKE_DEFAULT = 10.0
# football-data.co.uk: CSV gratuiti, senza chiave. Codici per lega.
ODDS_CSV_CODE = {"Serie A": "I1", "Premier League": "E0", "La Liga": "SP1", "Bundesliga": "D1", "Ligue 1": "F1"}
# Feature modello v7 - di default solo decadimento (già in v6.2). Riposo/forma OFF finché il confronto backtest non li promuove.
USE_REST_DEFAULT = False
USE_FORM_DEFAULT = False
# Nomi squadre per matching quote (popolato in load_league)
TEAM_NAMES = {}

STATIC_TEAM_NAMES_BY_ID = {
    # Fallback ultima risorsa se /teams fallisce. Primario resta /teams + payload partite.
    # ID verificati dall'esempio diagnostica v7.2: 115 = Udinese (udinese vs como), 7397 = Como.
    115: "Udinese Calcio", 7397: "Como 1907",
    108: "FC Internazionale Milano", 98: "AC Milan", 109: "Juventus FC", 113: "SSC Napoli",
    100: "AS Roma", 110: "SS Lazio", 102: "Atalanta BC", 99: "ACF Fiorentina",
    103: "Bologna FC 1909", 107: "Genoa CFC", 104: "Cagliari Calcio", 112: "Parma Calcio 1913",
    101: "US Sassuolo Calcio", 105: "US Lecce", 106: "Hellas Verona FC", 111: "Empoli FC",
    114: "AC Monza", 116: "Venezia FC", 117: "Pisa SC", 118: "US Cremonese",
    # Premier League (football-data.org)
    65: "Manchester City FC", 66: "Manchester United FC", 73: "Tottenham Hotspur FC",
    61: "Chelsea FC", 64: "Liverpool FC", 57: "Arsenal FC", 62: "Everton FC",
    63: "Fulham FC", 67: "Newcastle United FC", 68: "Norwich City FC",
    70: "Southampton FC", 71: "Leicester City FC", 72: "Sunderland AFC",
    74: "West Bromwich Albion FC", 76: "Wolverhampton Wanderers FC",
    77: "Crystal Palace FC", 78: "Brighton & Hove Albion FC", 79: "Brentford FC",
    80: "AFC Bournemouth", 81: "Nottingham Forest FC", 82: "Aston Villa FC",
    83: "Leeds United FC", 84: "Burnley FC",
    # La Liga
    86: "Real Madrid CF", 81: "FC Barcelona", 92: "Real Sociedad de Fútbol",
    94: "Sevilla FC", 95: "Valencia CF", 96: "Villarreal CF", 97: "Athletic Club",
    90: "Real Betis Balompié", 91: "Getafe CF", 93: "RC Celta de Vigo",
    89: "RCD Espanyol de Barcelona", 88: "CA Osasuna", 87: "RCD Mallorca",
    # Bundesliga
    5: "FC Bayern München", 4: "Borussia Dortmund", 6: "RB Leipzig",
    7: "Bayer 04 Leverkusen", 9: "VfB Stuttgart", 10: "Eintracht Frankfurt",
    11: "Borussia Mönchengladbach", 12: "SC Freiburg", 13: "VfL Wolfsburg",
    14: "TSG 1899 Hoffenheim", 15: "SV Werder Bremen", 16: "FC Augsburg",
    17: "1. FC Köln", 18: "1. FC Union Berlin", 19: "VfL Bochum 1848",
    # Ligue 1
    524: "Paris Saint-Germain", 525: "Olympique de Marseille", 526: "Olympique Lyonnais",
    527: "AS Monaco FC", 528: "LOSC Lille", 529: "Stade Rennais FC",
    530: "OGC Nice", 531: "RC Lens", 532: "Stade de Reims",
}


def _resolve_team_name(tid):
    # MAI restituire "id:NNN" — se non risolto, stringa vuota, conteggiato come non risolto in diagnostica
    if tid is None:
        return ""
    v = TEAM_NAMES.get(tid, "")
    if v and not str(v).strip().lower().startswith("id:"):
        return str(v)
    # fallback statico ID -> nome (solo se endpoint squadre non ha popolato)
    v2 = STATIC_TEAM_NAMES_BY_ID.get(tid, "")
    if v2:
        return v2
    return ""

def _extract_team_names(matches):
    # Conserva sempre sia ID sia nome da ogni payload partite. Preferisce name, fallback shortName.
    out = {}
    for m in matches or []:
        for side in ("homeTeam", "awayTeam"):
            try:
                tm = m.get(side) or {}
                tid = tm.get("id")
                if tid is None:
                    continue
                nm = (tm.get("name") or "").strip() or (tm.get("shortName") or "").strip()
                if nm:
                    out[tid] = nm
            except Exception:
                continue
    return out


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


def probs_from_lambda(lh, la):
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
    return probs


def _rest_days(results, team_id, ref_date):
    last = None
    for r in results:
        if r[4] < ref_date and (r[0] == team_id or r[1] == team_id):
            if last is None or r[4] > last:
                last = r[4]
    if last is None:
        return None
    return (ref_date - last).days


def _form_factor(results, team_id, ref_date):
    # Ultime 5 partite: gol fatti vs media lega (circa 1.35). Fattore in [0.92, 1.08].
    past = [r for r in results if r[4] < ref_date and (r[0] == team_id or r[1] == team_id)]
    past = sorted(past, key=lambda x: x[4])[-5:]
    if len(past) < 3:
        return 1.0
    gf = sum(r[2] if r[0] == team_id else r[3] for r in past) / len(past)
    # 1.35 = media gol circa. Deviazione pesata 0.06 per gol di scarto, capped.
    f = 1.0 + max(min((gf - 1.35) * 0.06, 0.08), -0.08)
    return f


def predict(model, home_id, away_id, results_hist=None, ref_date=None, use_rest=False, use_form=False):
    lh = model["mu"] * model["gamma"] * model["att_h"].get(home_id, 1.0) * model["dfn_a"].get(away_id, 1.0)
    la = model["mu"] * model["att_a"].get(away_id, 1.0) * model["dfn_h"].get(home_id, 1.0)
    # v7: riposo e forma come aggiustamento ai gol attesi, solo se attivi.
    if results_hist is not None and ref_date is not None:
        if use_rest:
            rh = _rest_days(results_hist, home_id, ref_date)
            ra = _rest_days(results_hist, away_id, ref_date)
            def _rest_f(d):
                if d is None: return 1.0
                if d < 3: return 0.97
                if d > 7: return 1.02
                return 1.0
            lh *= _rest_f(rh)
            la *= _rest_f(ra)
        if use_form:
            lh *= _form_factor(results_hist, home_id, ref_date)
            la *= _form_factor(results_hist, away_id, ref_date)
    lh = min(max(lh, 0.25), 4.5)
    la = min(max(la, 0.15), 4.0)
    return {"m": probs_from_lambda(lh, la), "lh": lh, "la": la}


def calibrate(m, base):
    out = {}
    for k, p in m.items():
        b = base.get(k, 0.5)
        out[k] = b + (p - b) * CALIB_SHRINK
    return out


def _logit(p):
    p = min(max(p, 1e-6), 1-1e-6)
    return math.log(p/(1-p))

def _sigmoid(x):
    if x >= 0:
        return 1/(1+math.exp(-x))
    e = math.exp(x)
    return e/(1+e)


def fit_temperatures(samples, bases=None):
    # v7.5 FIX: calibrazione verso la BASE, non verso 0.5.
    # Vecchio bug v7.1: p_cal = sigmoid(logit(p)/T) spinge verso 0.5.
    # Per Over 4.5 base ~0.20, p=0.27, T=2 -> 0.38 (gonfia invece di ridurre).
    # Nuovo: logit(p_cal) = logit(base) + alpha*(logit(p)-logit(base))
    # alpha<1 = verso base (corregge overconfidence), alpha>1 = lontano da base (corregge sottostima).
    # samples: lista di (m_raw_dict, gh, ga, base_dict) oppure (m, gh, ga). Se base non data, usa 0.5 ma con shrink verso base stimata.
    grid = [0.4, 0.6, 0.8, 1.0, 1.2]
    temps = {}
    for key in ALL_KEYS:
        best_a, best_ll = 1.0, float("inf")
        # base media per questo mercato dai campioni (se disponibile)
        for alpha in grid:
            ll = 0.0; n = 0
            for tup in samples:
                if len(tup) == 4:
                    m, gh, ga, base = tup
                    b = base.get(key, 0.5)
                else:
                    m, gh, ga = tup
                    b = 0.5
                    # per compatibilità: se bases fornito, usalo
                    if bases is not None:
                        b = bases.get(key, 0.5)
                y = 1.0 if outcome(key, gh, ga) else 0.0
                # logit verso base
                lc = _logit(b) + alpha * (_logit(m[key]) - _logit(b))
                pc = _sigmoid(lc)
                ll += -(y*math.log(max(pc,1e-6)) + (1-y)*math.log(max(1-pc,1e-6)))
                n += 1
            if n and ll/n < best_ll:
                best_ll, best_a = ll/n, alpha
        temps[key] = best_a
    return temps

def apply_temperatures(m, temps, base=None):
    # v7.5: se base non data, usa 0.5 solo come fallback, ma in analyze passiamo sempre base reale.
    if not temps:
        return dict(m)
    if base is None:
        base = {}
    out = {}
    for k, p in m.items():
        alpha = temps.get(k, 1.0)
        b = base.get(k, 0.5) if isinstance(base, dict) else 0.5
        lc = _logit(b) + alpha * (_logit(p) - _logit(b))
        out[k] = _sigmoid(lc)
    out["U15"] = 1 - out["O15"]
    out["U25"] = 1 - out["O25"]
    out["U35"] = 1 - out["O35"]
    out["U45"] = 1 - out["O45"]
    out["NG"] = 1 - out["GG"]
    s = out["1"] + out["X"] + out["2"]
    if s > 0:
        for k in ("1","X","2"):
            out[k] /= s
    for k in out:
        out[k] = min(max(out[k], 0.01), 0.99)
    return out


def mixed_prob(p_donny, p_market, trust):
    # p_mista = trust * p_Donny + (1-trust) * p_mercato. trust da log-loss: se Donny batte la base, trust sale.
    return trust * p_donny + (1-trust) * p_market


def diagnose_odds_join_v73(results, odds_map, fixtures=None):
    # v7.5: separa storiche da future. results = storiche con risultato. fixtures = future senza risultato (non contano nel tasso).
    # Ritorna: storiche totali, abbinate, tasso sulle storiche, ID risolti/non risolti,
    # 5 esempi join riusciti con quote, nomi non abbinati da entrambi i lati, conteggio fallback.
    from datetime import timedelta
    import difflib
    total_hist = len(results)
    matched = 0
    id_resolved = 0
    id_unresolved = 0
    seen_ids = set()
    matched_examples = []
    unmatched_names_model = set()
    unmatched_names_csv = set()
    unmatched_rows = []
    unmatched_total = 0
    csv_keys = set(odds_map.keys()) if odds_map else set()
    csv_by_date = {}
    csv_names_all = set()
    if odds_map:
        for (dd, hh, aa) in odds_map.keys():
            csv_by_date.setdefault(dd, []).append((hh, aa))
            csv_names_all.add(hh); csv_names_all.add(aa)
    model_names_all = set()
    fuzzy_count = 0
    home_only_count = 0
    for (hid, aid, gh, ga, dt) in results:
        for tid in (hid, aid):
            if tid not in seen_ids:
                seen_ids.add(tid)
                if _resolve_team_name(tid):
                    id_resolved += 1
                else:
                    id_unresolved += 1
        hn_api = _resolve_team_name(hid)
        an_api = _resolve_team_name(aid)
        hn_can = _canonical_team(hn_api) if hn_api else ""
        an_can = _canonical_team(an_api) if an_api else ""
        if hn_can:
            model_names_all.add(hn_can)
        if an_can:
            model_names_all.add(an_can)
        d = dt.date() if hasattr(dt, "date") else dt
        found = None
        method = ""
        # 1) esatto data +-3 giorni + coppia
        for delta in (0, 1, -1, 2, -2, 3, -3):
            k = (d + timedelta(days=delta), hn_can, an_can)
            if odds_map and hn_can and an_can and k in odds_map:
                found = k; method = "esatto" if delta == 0 else f"data{delta:+d}"
                break
        # 2) fallback univoco stessa data + sola casa — v7.5 stringente: vale solo se anche la trasferta NON ha partite nel CSV in ±1 giorno
        # (altrimenti Parma-Inter del 14/12 verrebbe abbinata a Parma-Como del 13/12 solo perché la casa coincide)
        if not found and hn_can and an_can and odds_map:
            _away_has_match = any(abs((dd2 - d).days) <= 1 and (hh == an_can or aa == an_can) for (dd2, hh, aa) in csv_keys)
            if not _away_has_match:
                cands = []
                for delta in (0, 1, -1):
                    dd = d + timedelta(days=delta)
                    for (dd2, hh, aa) in csv_keys:
                        if dd2 == dd and hh == hn_can:
                            cands.append((dd2, hh, aa))
                uniq = list(set(cands))
                if len(uniq) == 1:
                    found = uniq[0]; method = "solo-casa-univoco"; home_only_count += 1
        # 3) fuzzy alta soglia >=0.90, solo se univoco, conteggiato
        if not found and hn_can and an_can and odds_map:
            best = None; best_score = 0
            for (dd, hh, aa) in csv_keys:
                if abs((dd - d).days) <= 1:
                    s1 = difflib.SequenceMatcher(None, hn_can, hh).ratio()
                    s2 = difflib.SequenceMatcher(None, an_can, aa).ratio()
                    sc = (s1 + s2) / 2
                    if sc > best_score:
                        best_score = sc; best = (dd, hh, aa)
            if best and best_score >= 0.90:
                # verifica unicità: nessun altro sopra 0.90
                count90 = 0
                for (dd, hh, aa) in csv_keys:
                    if abs((dd - d).days) <= 1:
                        sc = (difflib.SequenceMatcher(None, hn_can, hh).ratio() + difflib.SequenceMatcher(None, an_can, aa).ratio()) / 2
                        if sc >= 0.90:
                            count90 += 1
                if count90 == 1:
                    found = best; method = f"fuzzy{best_score:.2f}"; fuzzy_count += 1
        if found:
            matched += 1
            if len(matched_examples) < 5:
                _odds = odds_map.get(found, {}) if odds_map else {}
                matched_examples.append({
                    "Data": found[0].isoformat(),
                    "Casa (API)": hn_api or f"ID {hid} non risolto",
                    "Trasferta (API)": an_api or f"ID {aid} non risolto",
                    "Casa canonical": hn_can,
                    "Trasferta canonical": an_can,
                    "Metodo": method,
                    "Quota 1": _odds.get("1"), "Quota X": _odds.get("X"), "Quota 2": _odds.get("2"),
                    "Quota O2.5": _odds.get("O25"), "Quota U2.5": _odds.get("U25"),
                    "Risultato": f"{gh}-{ga}",
                })
        else:
            if hn_can:
                unmatched_names_model.add(hn_can)
            if an_can:
                unmatched_names_model.add(an_can)
            unmatched_total += 1
            if len(unmatched_rows) < 10:
                cands = csv_by_date.get(d, [])[:3]
                cand_str = "; ".join([f"{h} vs {a}" for h, a in cands]) if cands else "nessuna partita CSV in quella data"
                unmatched_rows.append({
                    "Data modello": d.isoformat(),
                    "Casa API (esatto)": hn_api if hn_api else f"ID {hid} NON RISOLTO",
                    "Trasferta API (esatto)": an_api if an_api else f"ID {aid} NON RISOLTO",
                    "Casa canonical": hn_can or "(vuoto)",
                    "Trasferta canonical": an_can or "(vuoto)",
                    "Esempi CSV stessa data (canonical)": cand_str,
                    "Risultato": f"{gh}-{ga}",
                })
    # nomi CSV mai visti nel modello (per alias mancanti)
    unmatched_csv = sorted(list(csv_names_all - model_names_all))[:20]
    rate = 100 * matched / total_hist if total_hist else 0
    return {
        "total_storiche": total_hist,
        "matched": matched,
        "match_rate_pct": round(rate, 1),
        "id_resolved": id_resolved,
        "id_unresolved": id_unresolved,
        "n_fixtures_future_escluse": len(fixtures) if fixtures else 0,
        "matched_examples": matched_examples,
        "unmatched_examples": unmatched_rows,
        "unmatched_total": unmatched_total,
        "unmatched_model_names": sorted(list(unmatched_names_model)),
        "unmatched_csv_names": unmatched_csv,
        "fuzzy_count": fuzzy_count,
        "home_only_count": home_only_count,
    }


def diagnose_odds_join(results, odds_map, fixtures=None):
    # wrapper compatibilità: usa v73
    return diagnose_odds_join_v73(results, odds_map, fixtures=fixtures)

def choose_pick_quoted_only(m, base, precise=False, min_kl_override=None, min_edge_override=None):
    # Limita a mercati con quota reale: 1, X, 2, O25, U25
    # Riutilizza choose_pick ma filtrando MARKETS
    _min_kl = min_kl_override if min_kl_override is not None else (PRECISE_MIN_KL if precise else MIN_KL)
    _min_edge = min_edge_override if min_edge_override is not None else (PRECISE_MIN_EDGE if precise else MIN_EDGE)
    best = None
    ranked = []
    for key in ["1", "X", "2", "O25", "U25"]:
        label, min_p, min_edge, bonus = MARKETS[key]
        p = m[key]
        b = base.get(key, 0.5)
        edge = p - b
        if precise and p < 0.35:
            continue
        if p < min_p:
            continue
        if edge < max(min_edge, _min_edge):
            continue
        score = _kl(p, b) + bonus
        # v7.5: penalità per mercati estremi mal calibrati (O45, U15) in Precisa: servono più evidenza
        if precise and key in ("O45", "U15"):
            score -= 0.015
        if score < _min_kl:
            continue
        cand = {"key": key, "label": label, "prob": p, "edge": edge, "score": score, "fair_odds": 1/p, "strong": score >= STRONG_KL}
        ranked.append(cand)
        if best is None or score > best["score"]:
            best = cand
    return best, sorted(ranked, key=lambda x: -x["score"])[:3]


def _kl(p, b):
    """Divergenza KL Bernoulli(p) || Bernoulli(base). Misura quanta informazione
    il modello aggiunge rispetto alla media del campionato, in modo equo
    tra mercati rari (es. Over 4.5) e frequenti (es. 1X)."""
    p = min(max(p, 1e-6), 1 - 1e-6)
    b = min(max(b, 1e-6), 1 - 1e-6)
    return p * math.log(p / b) + (1 - p) * math.log((1 - p) / (1 - b))


def choose_pick(m, base, precise=False, min_kl_override=None, min_edge_override=None):
    _min_kl = min_kl_override if min_kl_override is not None else (PRECISE_MIN_KL if precise else MIN_KL)
    _min_edge = min_edge_override if min_edge_override is not None else (PRECISE_MIN_EDGE if precise else MIN_EDGE)
    best = None
    ranked = []
    for key, (label, min_p, min_edge, bonus) in MARKETS.items():
        # v7.5: Under 1.5 escluso da Modalità Precisa — sovrastimato in Tutto v7.2 (34.6% vs 49.8%, scarto -15pt).
        # In modalità Normale resta disponibile. Vedi avviso in app.
        if precise and key == "U15":
            continue
        p = m[key]
        b = base.get(key, 0.5)
        edge = p - b
        # v7.5 FIX: in Precisa niente pick sotto 35% — un Over 4.5 al 27% non deve battere un 1 al 58% solo per KL
        if precise and p < 0.35:
            continue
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


def analyze(model, home_id, away_id, precise=False, temps=None, min_kl_override=None, min_edge_override=None, results_hist=None, ref_date=None, use_rest=False, use_form=False, quoted_only=False):
    g = model["games"]
    pred = predict(model, home_id, away_id, results_hist=results_hist, ref_date=ref_date, use_rest=use_rest, use_form=use_form)
    m_raw = dict(pred["m"])
    # 1) shrink base (v6.2)  2) se ci sono temperature per mercato, applica Platt
    m_shrunk = calibrate(m_raw, model["base"])
    m_cal = apply_temperatures(m_shrunk, temps, base=model["base"]) if temps else m_shrunk
    pred["m_raw"] = m_raw
    pred["m"] = m_cal
    pred["pick"] = None
    pred["top3"] = []
    pred["note"] = ""
    if min(g.get(home_id, 0), g.get(away_id, 0)) < MIN_GAMES:
        pred["note"] = "dati insufficienti"
    else:
        if quoted_only:
            pred["pick"], pred["top3"] = choose_pick_quoted_only(pred["m"], model["base"], precise=precise, min_kl_override=min_kl_override, min_edge_override=min_edge_override)
        else:
            pred["pick"], pred["top3"] = choose_pick(pred["m"], model["base"], precise=precise, min_kl_override=min_kl_override, min_edge_override=min_edge_override)
        # arricchisci pick con prob grezza
        if pred["pick"]:
            k = pred["pick"]["key"]
            pred["pick"]["prob_raw"] = m_raw.get(k, pred["pick"]["prob"])
            pred["pick"]["prob_cal"] = pred["pick"]["prob"]
    return pred


def _normalize_name(s):
    if not s:
        return ""
    s = s.lower().strip()
    for a,b in [("á","a"),("é","e"),("í","i"),("ó","o"),("ú","u"),("ñ","n"),("ç","c"),("ü","u"),("ö","o"),("ä","a")]:
        s = s.replace(a,b)
    s = "".join(c if c.isalnum() or c==" " else " " for c in s)
    s = " ".join(s.split())
    return s

_TEAM_ALIASES = {
    "internazionale": "inter", "internazionale milano": "inter", "fc internazionale milano": "inter", "inter": "inter",
    "ac milan": "milan", "milan": "milan",
    "juventus fc": "juventus", "juventus": "juventus",
    "ssc napoli": "napoli", "napoli": "napoli",
    "as roma": "roma", "roma": "roma",
    "atalanta bc": "atalanta", "atalanta": "atalanta",
    "ss lazio": "lazio", "lazio": "lazio",
    "acf fiorentina": "fiorentina", "fiorentina": "fiorentina",
    "bologna fc": "bologna",
    "parma calcio 1913": "parma", "parma 1913": "parma", "parma": "parma",
    "como 1907": "como", "como": "como",
    "bologna fc": "bologna", "bologna": "bologna",
    "torino fc": "torino", "torino": "torino",
    "udinese calcio": "udinese", "udinese": "udinese",
    "genoa cfc": "genoa", "genoa": "genoa",
    "us lecce": "lecce", "lecce": "lecce",
    "empoli fc": "empoli", "empoli": "empoli",
    "como 1907": "como", "como": "como",
    "us sassuolo calcio": "sassuolo", "sassuolo": "sassuolo",
    "parma calcio": "parma", "parma": "parma",
    "cagliari calcio": "cagliari", "cagliari": "cagliari",
    "hellas verona": "verona", "hellas verona fc": "verona", "verona": "verona",
    "ac pisa 1909": "pisa", "pisa": "pisa",
    "us cremonese": "cremonese", "cremonese": "cremonese",
    "venezia fc": "venezia", "venezia": "venezia",
    "ac monza": "monza", "monza": "monza",
    "frosinone calcio": "frosinone", "frosinone": "frosinone",
    "salernitana": "salernitana", "us salernitana": "salernitana",
    "spezia calcio": "spezia", "spezia": "spezia",
    "sampdoria": "sampdoria", "uc sampdoria": "sampdoria",
    "manchester city": "man city", "man city": "man city",
    "manchester united": "man united", "man united": "man united", "man utd": "man united",
    "tottenham hotspur": "tottenham", "tottenham": "tottenham", "spurs": "tottenham",
    "newcastle united": "newcastle", "newcastle": "newcastle", "newcastle utd": "newcastle",
    "brighton hove albion": "brighton", "brighton": "brighton",
    "wolverhampton wanderers": "wolves", "wolves": "wolves",
    "west ham united": "west ham", "west ham": "west ham",
    "nottingham forest": "nottingham", "nottingham": "nottingham",
    "leicester city": "leicester", "leicester": "leicester",
    "leeds united": "leeds", "leeds": "leeds",
    "crystal palace": "crystal palace",
    "brentford": "brentford", "fulham": "fulham", "everton": "everton", "arsenal": "arsenal", "chelsea": "chelsea", "liverpool": "liverpool",
    "aston villa": "aston villa", "bournemouth": "bournemouth", "sunderland": "sunderland", "burnley": "burnley",
    "real madrid": "real madrid", "fc barcelona": "barcelona", "barcelona": "barcelona",
    "atletico de madrid": "atletico madrid", "atletico madrid": "atletico madrid",
    "real sociedad": "real sociedad", "athletic bilbao": "athletic bilbao", "athletic club": "athletic bilbao",
    "real betis": "real betis", "sevilla fc": "sevilla", "sevilla": "sevilla", "valencia cf": "valencia", "valencia": "valencia",
    "villarreal cf": "villarreal", "villarreal": "villarreal", "getafe cf": "getafe", "getafe": "getafe",
    "celta vigo": "celta", "celta": "celta", "rcd espanyol": "espanyol", "espanyol": "espanyol",
    "bayern munich": "bayern", "fc bayern munchen": "bayern", "bayern": "bayern",
    "borussia dortmund": "dortmund", "dortmund": "dortmund", "rb leipzig": "leipzig", "leipzig": "leipzig",
    "bayer leverkusen": "leverkusen", "leverkusen": "leverkusen", "vfb stuttgart": "stuttgart", "stuttgart": "stuttgart",
    "eintracht frankfurt": "frankfurt", "frankfurt": "frankfurt", "borussia monchengladbach": "gladbach", "gladbach": "gladbach",
    "sc freiburg": "freiburg", "freiburg": "freiburg", "vfl wolfsburg": "wolfsburg", "wolfsburg": "wolfsburg",
    "tsg hoffenheim": "hoffenheim", "hoffenheim": "hoffenheim", "werder bremen": "werder bremen",
    "fc augsburg": "augsburg", "augsburg": "augsburg", "fc koln": "koln", "koln": "koln", "union berlin": "union berlin",
    "paris saint germain": "psg", "paris sg": "psg", "psg": "psg",
    "olympique marseille": "marseille", "marseille": "marseille", "olympique lyon": "lyon", "lyon": "lyon",
    "as monaco": "monaco", "monaco": "monaco", "losc lille": "lille", "lille": "lille",
    "stade rennais": "rennes", "rennes": "rennes", "ogc nice": "nice", "nice": "nice",
}
_STOP_TOKENS = {"fc","ac","as","ssc","bc","calcio","cfc","cf","us","ss","1907","1909","1908","1910","1898","1899","1900"}

def _canonical_team(s):
    # v7.5: mai far arrivare 'id:NNN' al join — ritorna vuoto, conteggiato come non risolto
    if s is None:
        return ""
    _ss = str(s).strip().lower()
    if _ss.startswith("id:") or _ss.startswith("id "):
        return ""
    n = _normalize_name(s)
    # v7.5: rimuovi suffissi numerici di anno (1913, 1907, 1898...) dai nomi canonical: "parma 1913" -> "parma", "como 1907" -> "como"
    import re as _re
    n = _re.sub(r"\b(18|19|20)\d{2}\b", "", n)
    n = " ".join(n.split())
    if not n:
        return ""
    if n in _TEAM_ALIASES:
        return _TEAM_ALIASES[n]
    toks = [t for t in n.split() if t not in _STOP_TOKENS]
    cleaned = " ".join(toks)
    if cleaned in _TEAM_ALIASES:
        return _TEAM_ALIASES[cleaned]
    if len(toks) == 1:
        return toks[0]
    return cleaned or n

def _parse_csv_date(s):
    from datetime import datetime as _dt
    s = (s or "").strip()
    for fmt in ("%d/%m/%Y","%d/%m/%y","%Y-%m-%d"):
        try:
            return _dt.strptime(s, fmt).date()
        except Exception:
            continue
    return None


def _season_code_for_csv(dt):
    # football-data.co.uk: stagione 2526 = 2025/26. Se mese >=7, stagione = anno_corrente/anno+1
    y = dt.year if dt.month >= 7 else dt.year - 1
    yy = y % 100
    return f"{yy:02d}{(yy+1)%100:02d}"


def load_odds_csv_for_league(league_name):
    """Scarica CSV football-data.co.uk per stagione corrente + precedente. Ritorna dict {(data, casa_norm, trasf_norm): {odds}} o None se fallisce.
    Quote B365 = riferimento, non Pinnacle closing. CLV vera non disponibile con questa fonte."""
    import requests as _rq
    code = ODDS_CSV_CODE.get(league_name)
    if not code:
        return None, "Lega non mappata per football-data.co.uk"
    out = {}
    from datetime import datetime as _dt
    now = _dt.now()
    seasons = sorted({_season_code_for_csv(now), _season_code_for_csv(_dt(now.year-1, 8, 1))})
    for season in seasons:
        url = f"https://www.football-data.co.uk/mmz4281/{season}/{code}.csv"
        try:
            r = _rq.get(url, timeout=20)
            if r.status_code != 200:
                continue
            reader = __import__("csv").DictReader(__import__("io").StringIO(r.text))
            for row in reader:
                try:
                    d = row.get("Date","").strip()
                    # Date formato DD/MM/YYYY o DD/MM/YY
                    for fmt in ("%d/%m/%Y","%d/%m/%y"):
                        try:
                            dd = _dt.strptime(d, fmt).date()
                            break
                        except Exception:
                            continue
                    else:
                        continue
                    hn = _canonical_team(row.get("HomeTeam",""))
                    an = _canonical_team(row.get("AwayTeam",""))
                    def _f(x):
                        try: return float(x) if x not in ("", None) else None
                        except Exception: return None
                    out[(dd, hn, an)] = {
                        "1": _f(row.get("B365H") or row.get("AvgH")), "X": _f(row.get("B365D") or row.get("AvgD")), "2": _f(row.get("B365A") or row.get("AvgA")),
                        "O25": _f(row.get("B365>2.5") or row.get("Avg>2.5")), "U25": _f(row.get("B365<2.5") or row.get("Avg<2.5")),
                        "1_avg": _f(row.get("AvgH")), "X_avg": _f(row.get("AvgD")), "2_avg": _f(row.get("AvgA")),
                    }
                except Exception:
                    continue
        except Exception:
            continue
    if not out:
        return None, "Download CSV quote fallito (nessun dato). Controlla connessione o riprova più tardi."
    return out, f"{len(out)} partite con quote caricate da football-data.co.uk"


ODDS_AVAILABLE_MARKETS = {"1","X","2","O25","U25"}

def find_odds_for_match(odds_map, dt, hid, aid):
    if not odds_map:
        return None
    hn = _canonical_team(_resolve_team_name(hid))
    an = _canonical_team(_resolve_team_name(aid))
    if not hn or not an:
        return None
    d = dt.date() if hasattr(dt, "date") else dt
    # prova data esatta, poi ±1 giorno (fuso orario / date CSV)
    from datetime import timedelta
    for delta in (0, 1, -1, 2, -2, 3, -3):
        k = (d + timedelta(days=delta), hn, an)
        if k in odds_map:
            return odds_map[k]
    # fallback coppia squadre senza data, entro 10 giorni
    best = None; best_dist = 999
    for (dd, hh, aa), v in odds_map.items():
        if hh == hn and aa == an:
            dist = abs((dd - d).days)
            if dist < best_dist:
                best_dist = dist; best = v
    if best is not None and best_dist <= 10:
        return best
    return None


def collect_predictions(results, n_test, temps=None, min_kl=None, min_edge=None, precise=False, use_rest=False, use_form=False, quoted_only=False):
    """Walk-forward una sola volta: ritorna lista di predizioni con esito, per riuso in backtest / taratura / calibrazione."""
    results = sorted(results, key=lambda r: r[4])
    if len(results) < n_test + 20:
        return []
    test = results[-n_test:]
    dates = sorted({r[4].date() for r in test})
    out = []
    for d in dates:
        day = [r for r in test if r[4].date() == d]
        cutoff = min(r[4] for r in day)
        train = [r for r in results if r[4] < cutoff]
        model = fit_ratings(train, cutoff, iters=25)
        if model is None:
            continue
        for h, a, gh, ga, dt in day:
            res = analyze(model, h, a, precise=precise, temps=temps, min_kl_override=min_kl, min_edge_override=min_edge, results_hist=train, ref_date=cutoff, use_rest=use_rest, use_form=use_form, quoted_only=quoted_only)
            # ROI parallelo: anche se il pick è combo/O45, calcola in parallelo cosa succede sui mercati con quota (1X2, O/U 2.5) se Donny li segnala come alternativa forte
            _quoted_pick = None
            _quoted_top = []
            try:
                _qp, _qt = choose_pick_quoted_only(res["m"], model["base"], precise=precise, min_kl_override=min_kl, min_edge_override=min_edge)
                _quoted_pick = _qp
                _quoted_top = _qt
            except Exception:
                _quoted_pick = None
            out.append({"date": dt, "hid": h, "aid": a, "gh": gh, "ga": ga, "m": res["m"], "m_raw": res.get("m_raw", res["m"]), "pick": res["pick"], "quoted_pick": _quoted_pick, "base": model["base"], "model": model})
    return out



# ── v7.5 FILTRO VALORE CONTRO QUOTE REALI ──
def devig_probs(odds_list):
    """Probabilità implicite de-vig: normalizza 1/quota a somma 1. odds_list: lista quote."""
    inv = [1.0/o for o in odds_list if o and o > 1.0]
    if len(inv) != len(odds_list) or not inv:
        return None
    s = sum(inv)
    if s <= 0:
        return None
    return [x/s for x in inv]

def value_edge_for_pick(p_cal, odds_dict, pick_key):
    """Ritorna (implied_devig, edge_valore, EV) per un pick con quota, oppure (None,None,None).
    1X2: normalizza 1/quota dei tre segni. O/U 2.5: normalizza la coppia Over/Under."""
    if not odds_dict:
        return (None, None, None)
    if pick_key in ("1","X","2"):
        o1, ox, o2 = odds_dict.get("1"), odds_dict.get("X"), odds_dict.get("2")
        if not o1 or not ox or not o2:
            return (None, None, None)
        dev = devig_probs([o1, ox, o2])
        if dev is None:
            return (None, None, None)
        imp = {"1": dev[0], "X": dev[1], "2": dev[2]}[pick_key]
        q = {"1": o1, "X": ox, "2": o2}[pick_key]
    elif pick_key in ("O25","U25"):
        oo, uu = odds_dict.get("O25"), odds_dict.get("U25")
        if not oo or not uu:
            return (None, None, None)
        dev = devig_probs([oo, uu])
        if dev is None:
            return (None, None, None)
        imp = dev[0] if pick_key == "O25" else dev[1]
        q = oo if pick_key == "O25" else uu
    else:
        return (None, None, None)
    edge = p_cal - imp
    ev = p_cal * q - 1.0
    return (imp, edge, ev)

def min_odds_with_margin(p_cal, margin=1.05):
    """Quota minima con margine per combo senza quota: quota >= 1.05 / p."""
    if not p_cal or p_cal <= 0:
        return None
    return margin / p_cal

def _value_stats_for_preds(preds, odds_map, stake, edge_threshold=None, p_min=None):
    """Statistiche per simulazione parallela filtrata per valore. preds: lista da collect_predictions.
    Se edge_threshold è None: nessun filtro valore. Altrimenti solo pick con edge_valore >= soglia (e p_cal >= p_min se dato)."""
    n = 0; w = 0; profit = 0.0; equity = []; cum = 0.0; peak = 0.0; max_dd = 0.0
    for pr in preds:
        qp = pr.get("quoted_pick")
        if not qp:
            continue
        if odds_map is None:
            continue
        om = find_odds_for_match(odds_map, pr["date"], pr["hid"], pr["aid"])
        if not om:
            continue
        odds = om.get(qp["key"])
        if not odds or odds <= 1.0:
            continue
        imp, edge, ev = value_edge_for_pick(qp["prob"], om, qp["key"])
        if edge_threshold is not None:
            if edge is None or edge < edge_threshold:
                continue
            if p_min is not None and qp["prob"] < p_min:
                continue
        won = outcome(qp["key"], pr["gh"], pr["ga"])
        n += 1; w += 1 if won else 0
        pf = stake*(odds-1) if won else -stake
        profit += pf; cum += pf
        equity.append({"date": pr["date"], "cum_profit": cum, "pick": qp["label"], "won": won})
        if cum > peak:
            peak = cum
        dd = peak - cum
        if dd > max_dd:
            max_dd = dd
    roi = (100*profit/(n*stake)) if n else None
    hit = (100*w/n) if n else None
    return {"n": n, "w": w, "hit_pct": round(hit,1) if hit is not None else None,
            "profit": round(profit,2), "roi_pct": round(roi,1) if roi is not None else None,
            "drawdown": round(max_dd,2), "equity": equity}


def stats_2_by_size(results, odds_map, stake, precise, use_calibration, min_kl, min_edge, use_rest, use_form, quoted_only):
    """Statistiche mercato '2' per dimensione backtest. Ogni dimensione è un backtest walk-forward separato con stessa calibrazione."""
    out = []
    sizes = [("60", 60), ("120", 120), ("240", 240), ("Tutto", max(60, len(results)-60))]
    for label, n in sizes:
        try:
            _bt = run_backtest(results, n_test=n, stake=stake, odds_map=odds_map, min_kl=min_kl, min_edge=min_edge,
                               precise=precise, use_rest=use_rest, use_form=use_form, use_calibration=use_calibration, quoted_only=quoted_only)
            if _bt is None:
                out.append({"Backtest": label, "Partite analizzate": n, "Pick 2 (n)": 0, "Hit 2 %": None, "Prob. media 2 % (calibrata)": None, "Scarto Hit-Prob (pt)": None})
                continue
            _row2 = None
            for _r in _bt.get("by_market", []):
                if _r.get("Mercato") == "2":
                    _row2 = _r; break
            if _row2:
                _hit = _row2.get("Hit %"); _prob = _row2.get("Prob. media % (calibrata)", _row2.get("Prob. media %"))
                _scarto = round(_hit - _prob, 1) if _hit is not None and _prob is not None else None
                out.append({"Backtest": label, "Partite analizzate": _bt.get("n_analyzed", n), "Pick 2 (n)": _row2.get("Pick"), "Hit 2 %": _hit, "Prob. media 2 % (calibrata)": _prob, "Scarto Hit-Prob (pt)": _scarto})
            else:
                out.append({"Backtest": label, "Partite analizzate": _bt.get("n_analyzed", n), "Pick 2 (n)": 0, "Hit 2 %": None, "Prob. media 2 % (calibrata)": None, "Scarto Hit-Prob (pt)": None})
        except Exception as e:
            out.append({"Backtest": label, "Partite analizzate": n, "Pick 2 (n)": None, "Hit 2 %": None, "Prob. media 2 % (calibrata)": None, "Scarto Hit-Prob (pt)": f"Errore: {e}"})
    return out

def evaluate_value_filter(preds, odds_map, stake=10.0):
    """Tabella sensibilità + split-half. preds già in ordine cronologico (collect_predictions lo garantisce)."""
    thresholds = [None, 0.03, 0.05, 0.08]
    labels = ["Senza filtro", "Edge >= 0.03", "Edge >= 0.05", "Edge >= 0.08"]
    sens = []
    for lab, th in zip(labels, thresholds):
        s = _value_stats_for_preds(preds, odds_map, stake, edge_threshold=th)
        sens.append({"Filtro": lab, "Pick (n)": s["n"], "Hit %": s["hit_pct"], "Profitto €": s["profit"], "ROI %": s["roi_pct"], "Drawdown €": s["drawdown"]})
    # Split-half: prima metà cronologica per scelta soglia (miglior ROI con n>=5), seconda metà per valutazione
    n = len(preds)
    half = n // 2
    first, second = preds[:half], preds[half:]
    # Scelta su prima metà tra soglie con valore (escluso senza filtro)
    best_th, best_roi, best_lab = None, -1e9, None
    in_sample_rows = []
    for lab, th in zip(labels[1:], thresholds[1:]):
        s = _value_stats_for_preds(first, odds_map, stake, edge_threshold=th)
        in_sample_rows.append({"Filtro": lab, "Pick in-sample (n)": s["n"], "ROI in-sample %": s["roi_pct"], "Profitto in-sample €": s["profit"]})
        if s["n"] >= 5 and s["roi_pct"] is not None and s["roi_pct"] > best_roi:
            best_roi, best_th, best_lab = s["roi_pct"], th, lab
    # Se nessuna soglia ha n>=5, default 0.05 dichiarato
    if best_th is None:
        best_th, best_lab, best_roi = 0.05, "Edge >= 0.05 (default, in-sample insufficiente)", None
    oos = _value_stats_for_preds(second, odds_map, stake, edge_threshold=best_th)
    # OOS per tutte le soglie (trasparenza)
    oos_all = []
    for lab, th in zip(labels, thresholds):
        s = _value_stats_for_preds(second, odds_map, stake, edge_threshold=th)
        oos_all.append({"Filtro": lab, "Pick OOS (n)": s["n"], "Hit OOS %": s["hit_pct"], "ROI OOS %": s["roi_pct"], "Profitto OOS €": s["profit"]})
    split = {"half_n": half, "second_n": n-half,
             "chosen_threshold": best_th, "chosen_label": best_lab, "chosen_in_sample_roi": best_roi,
             "in_sample_rows": in_sample_rows, "oos_chosen": oos, "oos_all": oos_all}
    return {"sensitivity": sens, "split_half": split}

def run_backtest(results, n_test=60, stake=10.0, odds_map=None, temps=None, min_kl=None, min_edge=None, precise=False, use_rest=False, use_form=False, use_calibration=True, quoted_only=False):
    """Walk-forward + soldi. ROI solo sui pick dove la quota reale esiste in CSV (1X2 e O/U 2.5). Altri mercati: ROI n/d, non inventata."""
    # Calibrazione di default: stima temperature su 120 partite PRIMA del test, applica al test. Mai sugli stessi dati.
    if use_calibration and temps is None:
        try:
            _all_sorted = sorted(results, key=lambda r: r[4])
            _cal_block = _all_sorted[-(n_test+120):-n_test] if len(_all_sorted) >= n_test+120 else _all_sorted[:-n_test]
            _samples = []
            _dates_cal = sorted({r[4].date() for r in _cal_block})
            for _d in _dates_cal:
                _day = [r for r in _cal_block if r[4].date() == _d]
                _cut = min(r[4] for r in _day)
                _train = [r for r in _all_sorted if r[4] < _cut]
                _m = fit_ratings(_train, _cut, iters=25)
                if _m is None:
                    continue
                for _h,_a,_gh,_ga,_dt in _day:
                    _pr = predict(_m, _h, _a)
                    _samples.append((_pr["m"], _gh, _ga, _m["base"]))
            if len(_samples) >= 30:
                temps = fit_temperatures(_samples)
        except Exception:
            temps = None
    preds = collect_predictions(results, n_test, temps=temps, min_kl=min_kl, min_edge=min_edge, precise=precise, use_rest=use_rest, use_form=use_form, quoted_only=quoted_only)
    if not preds:
        return None
    ll_model = ll_base = 0.0
    n_ll = n_top = hit_top = 0
    picks_by_market = {}
    equity = []
    cum_profit = 0.0
    peak = 0.0
    max_dd = 0.0
    _quoted_total = 0
    _quoted_with_odds = 0
    n_with_odds = 0
    profit_with_odds = 0.0
    for pr in preds:
        gh, ga, m = pr["gh"], pr["ga"], pr["m"]
        base = pr["base"]
        real = "1" if gh > ga else ("X" if gh == ga else "2")
        ll_model += -math.log(max(m[real], 1e-6))
        ll_base += -math.log(max(base[real], 1e-6))
        n_ll += 1
        top = max(("1","X","2"), key=lambda k: m[k])
        n_top += 1
        hit_top += (top == real)
        pk = pr["pick"]
        if pk:
            if pk["key"] in ("1","X","2","O25","U25"):
                _quoted_total += 1
            row = picks_by_market.setdefault(pk["label"], {"n":0,"w":0,"prob_sum":0.0,"profit":0.0,"n_odds":0,"stake_odds":0.0})
            row["n"] += 1
            won = outcome(pk["key"], gh, ga)
            row["w"] += 1 if won else 0
            row["prob_sum"] += pk["prob"]
            # Quote reali
            odds = None
            if odds_map is not None:
                om = find_odds_for_match(odds_map, pr["date"], pr["hid"], pr["aid"])
                if om:
                    # Solo mercati con quota in CSV
                    odds = om.get(pk["key"])
            if odds and odds > 1.0:
                profit = stake*(odds-1) if won else -stake
                row["profit"] += profit
                row["n_odds"] += 1
                row["stake_odds"] += stake
                cum_profit += profit
                n_with_odds += 1
                profit_with_odds += profit
                if pk["key"] in ("1","X","2","O25","U25"):
                    _quoted_with_odds += 1
                # v7.5: curva cronologica solo sui pick con quota (niente punti piatti)
                equity.append({"date": pr["date"], "cum_profit": cum_profit, "pick": pk["label"], "won": won})
                if cum_profit > peak:
                    peak = cum_profit
                dd = peak - cum_profit
                if dd > max_dd:
                    max_dd = dd
            else:
                # Senza quota reale: non contare in ROI, né in curva, né in streak
                pass
    # Drawdown % su capitale simulato 1000 + streak sconfitte
    _cap0 = 1000.0
    _peak_cap = _cap0
    _max_dd_pct = 0.0
    _cur_streak = 0
    _max_streak = 0
    _run_cap = _cap0
    for _e in equity:
        # equity ha cum_profit, ma ricalcoliamo da profitto per streak: usiamo won
        _run_cap = _cap0 + _e["cum_profit"]
        if _run_cap > _peak_cap:
            _peak_cap = _run_cap
        _dd_pct = 100*(_peak_cap - _run_cap)/_peak_cap if _peak_cap else 0
        if _dd_pct > _max_dd_pct:
            _max_dd_pct = _dd_pct
        if not _e["won"]:
            _cur_streak += 1
            if _cur_streak > _max_streak:
                _max_streak = _cur_streak
        else:
            _cur_streak = 0
    # ROI parallelo sui mercati con quota: per ogni partita, se c'è un quoted_pick (1X2 / O/U 2.5) con quota, calcola profitto parallelo
    _q_profit = 0.0; _q_n = 0; _q_w = 0; _q_stake = 0.0; _q_equity = []; _q_cum = 0.0
    for pr in preds:
        _qp = pr.get("quoted_pick")
        if not _qp:
            continue
        _won_q = outcome(_qp["key"], pr["gh"], pr["ga"])
        _odds_q = None
        if odds_map is not None:
            _om_q = find_odds_for_match(odds_map, pr["date"], pr["hid"], pr["aid"])
            if _om_q:
                _odds_q = _om_q.get(_qp["key"])
        if _odds_q and _odds_q > 1.0:
            _prof_q = stake*(_odds_q-1) if _won_q else -stake
            _q_profit += _prof_q; _q_cum += _prof_q; _q_n += 1; _q_w += 1 if _won_q else 0; _q_stake += stake
            _q_equity.append({"date": pr["date"], "cum_profit": _q_cum, "pick": _qp["label"], "won": _won_q})
    _q_roi = (100*_q_profit/_q_stake) if _q_stake else None
    tot_n = sum(v["n"] for v in picks_by_market.values())
    tot_w = sum(v["w"] for v in picks_by_market.values())
    tot_p = sum(v["prob_sum"] for v in picks_by_market.values())
    tot_stake_odds = sum(v["stake_odds"] for v in picks_by_market.values())
    by_market = []
    for k, v in sorted(picks_by_market.items(), key=lambda kv: -kv[1]["n"]):
        by_market.append({
            "Mercato": k, "Pick": v["n"], "Vinti": v["w"],
            "Hit %": round(100*v["w"]/v["n"],1) if v["n"] else 0,
            "Prob. media % (calibrata)": round(100*v["prob_sum"]/v["n"],1) if v["n"] else 0,
            "Profitto €": round(v["profit"],2),
            "ROI %": round(100*v["profit"]/v["stake_odds"],1) if v["stake_odds"] else None,
            "Quota": "Disponibile (B365/Avg)" if k in ("1","X","2","Over 2.5","Under 2.5") else "Valore non verificabile (nessuna quota CSV)",
            "Quota minima con margine (1.05/p)": round(1.05/(v["prob_sum"]/v["n"]),2) if v["n"] and v["prob_sum"]>0 and k not in ("1","X","2","Over 2.5","Under 2.5") else None,
            "n con quota": v["n_odds"],
        })
    roi = (100*profit_with_odds/tot_stake_odds) if tot_stake_odds else None
    yld = roi  # yield = profitto / stake, stesso di ROI qui a puntata fissa
    # v7.5: filtro valore + split-half sulla simulazione parallela (preds cronologici)
    try:
        _val_eval = evaluate_value_filter(preds, odds_map, stake=stake) if odds_map is not None else {"sensitivity": [], "split_half": {}}
        _value_sens = _val_eval.get("sensitivity", [])
        _value_split = _val_eval.get("split_half", {})
    except Exception:
        _value_sens, _value_split = [], {}
    return {
        "n_matches": n_ll,
        "logloss_model": ll_model/n_ll if n_ll else None,
        "logloss_base": ll_base/n_ll if n_ll else None,
        "acc_1x2": hit_top/n_top if n_top else None,
        "n_picks": tot_n,
        "hit_rate": (tot_w/tot_n) if tot_n else None,
        "avg_prob": (tot_p/tot_n) if tot_n else None,
        "by_market": by_market,
        "stake": stake,
        "profit": round(profit_with_odds,2),
        "roi": roi,
        "yield": yld,
        "max_drawdown": round(max_dd,2),
        "max_drawdown_pct": round(_max_dd_pct,2),
        "max_losing_streak": _max_streak,
        "starting_capital": _cap0,
        "equity": equity,
        "n_with_odds": n_with_odds,
        "odds_coverage": round(100*n_with_odds/tot_n,1) if tot_n else 0,
        "coverage_quoted_markets": round(100*_quoted_with_odds/_quoted_total,1) if _quoted_total else 0,
        "quoted_total_picks": _quoted_total, "quoted_with_odds": _quoted_with_odds,
        "n_analyzed": len(preds), "date_min": min([pr["date"] for pr in preds]).date().isoformat() if preds else None,
        "date_max": max([pr["date"] for pr in preds]).date().isoformat() if preds else None,
        "prob_label": "calibrata (walk-forward, base reale)",
        "value_sensitivity": _value_sens, "value_split_half": _value_split,
        "tot_stake_odds": tot_stake_odds,
        "quoted_n": _q_n, "quoted_w": _q_w, "quoted_profit": round(_q_profit,2), "quoted_roi": _q_roi, "quoted_equity": _q_equity, "quoted_hit_rate": (_q_w/_q_n) if _q_n else None,
    }


def tune_thresholds(results, n_train=120, n_test=60, stake=10.0, odds_map=None):
    """Prova griglia su periodo train, verifica su periodo test separato (out-of-sample). Non applica nulla da solo."""
    # Raccogli predizioni una sola volta sul periodo totale train+test, poi filtra per soglie senza rifittare.
    total_n = n_train + n_test
    if len(results) < total_n + 20:
        return None
    # Periodo train: prime n_train del blocco, test: ultime n_test
    all_sorted = sorted(results, key=lambda r: r[4])
    block = all_sorted[-total_n:]
    train_block = block[:n_train]
    test_block = block[n_train:]
    # Per taratura efficiente: colleziona predizioni grezze (senza soglie) su train e test separatamente usando collect_predictions con soglie minime
    def _collect(block_results, full_results):
        # Usa full_results come storico per walk-forward interno: semplifichiamo usando collect_predictions su full_results tagliato
        return collect_predictions(full_results, len(block_results), temps=None, min_kl=0.001, min_edge=0.01, precise=False)
    # Approccio semplice e onesto: per ogni combo, fai run_backtest su train e su test (costoso ma chiaro, con iters ridotti già in collect)
    grid_kl = [0.015, 0.028, 0.045]
    grid_edge = [0.05, 0.07, 0.09]
    rows = []
    # Per velocità, usiamo i risultati già disponibili: train = all_sorted[:-n_test], test = all_sorted[-n_test:]
    train_res = all_sorted[:-n_test]
    test_res = all_sorted  # run_backtest prende ultime n_test
    for kl in grid_kl:
        for ed in grid_edge:
            bt_train = run_backtest(train_res, n_test=n_train, stake=stake, odds_map=odds_map, min_kl=kl, min_edge=ed, precise=False, use_calibration=False)
            bt_test = run_backtest(test_res, n_test=n_test, stake=stake, odds_map=odds_map, min_kl=kl, min_edge=ed, precise=False, use_calibration=False)
            if not bt_train or not bt_test:
                continue
            rows.append({
                "MIN_KL": kl, "MIN_EDGE": ed,
                "Pick train": bt_train["n_picks"], "Hit% train": round(100*bt_train["hit_rate"],1) if bt_train["hit_rate"] is not None else None,
                "Pick test (OOS)": bt_test["n_picks"], "Hit% test": round(100*bt_test["hit_rate"],1) if bt_test["hit_rate"] is not None else None,
                "Prob% test": round(100*bt_test["avg_prob"],1) if bt_test["avg_prob"] is not None else None,
                "ROI% test": bt_test["roi"],
                "Profitto test €": bt_test["profit"],
            })
    return rows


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

st.set_page_config(page_title="Donny v7.8", page_icon="⚽", layout="wide", initial_sidebar_state="expanded")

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
    # v7.5 FIX: TEAM_NAMES non più via side-effect in funzione cached (su cache hit restava vuoto -> id:NNN).
    # Ora ritorna team_map e il chiamante fa TEAM_NAMES.update(team_map) a ogni run.
    now = datetime.now(timezone.utc)
    season = now.year if now.month >= 7 else now.year - 1
    cur = api_get(f"/competitions/{code}/matches", (("status", "FINISHED"), ("season", season)), key)
    team_map = {}
    team_map.update(_extract_team_names(cur.get("matches", [])))
    results = parse_results(cur.get("matches", []))
    prev_ok = True
    try:
        prev = api_get(f"/competitions/{code}/matches", (("status", "FINISHED"), ("season", season - 1)), key)
        team_map.update(_extract_team_names(prev.get("matches", [])))
        results += parse_results(prev.get("matches", []))
    except ApiError:
        prev_ok = False
    # Endpoint squadre competizione: mappa ID->nome completa, anche per retrocesse/promosse
    try:
        _teams_payload = api_get(f"/competitions/{code}/teams", (), key)
        for _tm in _teams_payload.get("teams", []):
            try:
                _tid = _tm.get("id")
                _nm = (_tm.get("name") or "").strip() or (_tm.get("shortName") or "").strip()
                if _tid is not None and _nm:
                    team_map[_tid] = _nm
            except Exception:
                continue
    except Exception:
        pass
    # Fallback statico solo per ID ancora mancanti
    for _tid, _nm in STATIC_TEAM_NAMES_BY_ID.items():
        if _tid not in team_map:
            team_map[_tid] = _nm
    fx = api_get(f"/competitions/{code}/matches", (("status", "SCHEDULED,TIMED"),), key).get("matches", [])
    team_map.update(_extract_team_names(fx))
    # v7.6: mai partite con inizio già passato tra le partite in programma (status API/cache possono restare TIMED dopo il fischio).
    fixtures = sorted(
        [{"id": m["id"], "dt": parse_dt(m["utcDate"]),
          "hid": m["homeTeam"]["id"], "aid": m["awayTeam"]["id"],
          "home": m["homeTeam"].get("shortName") or m["homeTeam"]["name"],
          "away": m["awayTeam"].get("shortName") or m["awayTeam"]["name"]}
         for m in fx if m["homeTeam"].get("id") and m["awayTeam"].get("id")
         and m.get("status", "SCHEDULED") in ("SCHEDULED", "TIMED")
         and parse_dt(m["utcDate"]) > now],
        key=lambda x: x["dt"])
    return results, fixtures, prev_ok, team_map


# ── v7.5 TEST DAL VIVO (forward test) — MODELLO CONGELATO, solo registrazione ──
LIVE_TEST_VERSION = "v7.8"
LIVE_STAKE = 10.0
LIVE_FIELDS = ["key","match_id","match_datetime","league","home","away","market_key","market_label","market_group","prob_raw","prob_cal","edge_kl","fair_odds","fair_odds_margin","generated_at","app_version","settings","played","played_reason","bookmaker","odds_real","odds_inserted_at","odds_late","odds_history","closing_odds","closing_inserted_at","closing_late","full_odds_1","full_odds_X","full_odds_2","full_odds_O25","full_odds_U25","implied_prob","implied_devig","edge_market","ev","beats_margin","result","score","resolved_at","manual_correction","manual_note","odds_source","odds_bookmaker","odds_fetched_at","closing_source","closing_bookmaker","closing_fetched_at"]

def market_group_for_key(k):
    if k in ("1","X","2"):
        return "1X2"
    if k in ("O15","U15","O25","U25","O35","U35","O45","U45"):
        return "Over/Under"
    if k in ("GG","NG"):
        return "GG/NG"
    return "Combo"

def _supabase_cfg():
    try:
        s = st.secrets
        url = s.get("SUPABASE_URL", "") if hasattr(s, "get") else ""
        key = s.get("SUPABASE_KEY", "") if hasattr(s, "get") else ""
        if url and key:
            return (str(url).rstrip("/"), str(key))
    except Exception:
        pass
    return (None, None)

def supabase_configured():
    u, k = _supabase_cfg()
    return bool(u and k) and not str(k).startswith("sb_secret_")

def _supabase_headers(key, extra=None):
    """v7.6: chiave publishable (sb_publishable_...) solo in apikey, NON in Authorization (non è un JWT).
    Chiave anon legacy (eyJ...) : apikey + Authorization Bearer, come in v7.5. Mai secret/service_role."""
    k = str(key or "")
    if k.startswith("sb_secret_"):
        return None
    h = {"apikey": k}
    if not k.startswith("sb_publishable_"):
        h["Authorization"] = f"Bearer {k}"
    if extra:
        h.update(extra)
    return h

def _fmt_pct(v):
    """v7.6: niente None% a campione vuoto."""
    return "n/d" if v is None else f"{v}%"

def validate_odds_input(odds_real, closing_odds=None, full=None):
    """v7.6: ritorna messaggio di errore o None. Quota reale obbligatoria > 1,00;
    chiusura e quote complete, se inserite, devono essere > 1,00 (vuote = non inserite)."""
    if odds_real is None or odds_real == "" or float(odds_real) <= 1.00:
        return "Salvataggio bloccato: inserisci la quota reale trovata (deve essere maggiore di 1,00). Il campo parte vuoto apposta, per non salvare un valore fittizio."
    if closing_odds is not None and closing_odds != "" and float(closing_odds) <= 1.00:
        return "Salvataggio bloccato: la quota di chiusura, se inserita, deve essere maggiore di 1,00 (oppure lasciala vuota)."
    for _lab, _v in (full or {}).items():
        if _v is not None and _v != "" and float(_v) <= 1.00:
            return f"Salvataggio bloccato: la quota completa {_lab}, se inserita, deve essere maggiore di 1,00 (oppure lasciala vuota)."
    return None

def _parse_iso(x):
    import datetime as _dt
    try:
        return _dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except Exception:
        return None

def filter_future_fixtures(fixtures, results, now):
    """v7.6: escludi partite con inizio già passato o con risultato già noto nel dataset.
    Difesa in profondità oltre al filtro in load_league (cache di 6h)."""
    import datetime as _dt
    known = []
    for r in results or []:
        try:
            known.append((r[0], r[1], r[4]))
        except Exception:
            continue
    out = []
    for f in fixtures or []:
        if not f.get("dt") or f["dt"] <= now:
            continue
        already = False
        for hid, aid, rdt in known:
            if hid == f.get("hid") and aid == f.get("aid") and rdt is not None:
                try:
                    if abs((rdt - f["dt"]).total_seconds()) <= 36 * 3600:
                        already = True
                        break
                except Exception:
                    continue
        if not already:
            out.append(f)
    return out

EXCLUDED_RESULT = "Escluso — partita già giocata"

def live_mark_excluded_past(recs, results=None):
    """v7.6: marca Escluso i pick registrati quando la partita era già iniziata/giocata
    (generated_at >= match_datetime, oppure risultato già noto alla registrazione).
    NON tocca i pick legittimi registrati prima del calcio d'inizio e poi giocati:
    quelli restano In attesa finché non vengono risolti. Idempotente, reversibile
    (cambia solo result + nota dichiarata, nessun record cancellato).
    Ritorna la lista dei record modificati ora."""
    changed = []
    # Risultati noti: (casa canonical, trasferta canonical, data)
    known = []
    for r in results or []:
        try:
            known.append((_canonical_team(_resolve_team_name(r[0])), _canonical_team(_resolve_team_name(r[1])), r[4]))
        except Exception:
            continue
    for rec in recs or []:
        if rec.get("result") in (EXCLUDED_RESULT, "Vinto", "Perso"):
            continue
        kick = _parse_iso(rec.get("match_datetime"))
        gen = _parse_iso(rec.get("generated_at"))
        reason = None
        if kick is not None and gen is not None and gen >= kick:
            reason = "registrato dopo il calcio d'inizio"
        elif kick is not None and gen is not None:
            hn = _canonical_team(rec.get("home", "")); an = _canonical_team(rec.get("away", ""))
            for kh, ka, rdt in known:
                if kh == hn and ka == an and rdt is not None:
                    try:
                        if abs((rdt - kick).total_seconds()) <= 36 * 3600 and rdt <= gen:
                            reason = "risultato già noto alla registrazione"
                            break
                    except Exception:
                        continue
        if reason:
            rec["result"] = EXCLUDED_RESULT
            _note = f"v7.6: escluso dal test ({reason}); fuori da ROI, CLV e conteggio verso i 100 pick. Record conservato, correzione reversibile."
            _old = str(rec.get("manual_note") or "")
            rec["manual_note"] = (_old + " " + _note).strip() if _note not in _old else _old
            changed.append(rec)
    return changed

def supabase_load():
    """Carica tutti i record live da Supabase. Ritorna (lista, errore_oppure_None)."""
    url, key = _supabase_cfg()
    if not url:
        return ([], "non configurato")
    try:
        import requests as _rq
        _h = _supabase_headers(key)
        if _h is None:
            return ([], "chiave secret/service_role non ammessa: usa anon public legacy (eyJ...), mai service_role/secret")
        r = _rq.get(f"{url}/rest/v1/live_picks?select=*&order=generated_at.asc", headers=_h, timeout=15)
        if r.status_code == 200:
            rows = r.json()
            out = []
            for row in rows:
                rec = {}
                for f in LIVE_FIELDS:
                    rec[f] = row.get(f)
                # odds_history e settings possono arrivare come stringa JSON
                import json as _js
                for jf in ("odds_history","settings"):
                    v = rec.get(jf)
                    if isinstance(v, str):
                        try:
                            rec[jf] = _js.loads(v)
                        except Exception:
                            rec[jf] = v
                out.append(rec)
            return (out, None)
        return ([], f"Supabase {r.status_code}: {r.text[:200]}")
    except Exception as e:
        return ([], str(e))

AUTO_ODDS_COLUMNS = ["odds_source","odds_bookmaker","odds_fetched_at","closing_source","closing_bookmaker","closing_fetched_at"]
AUTO_ODDS_SQL = """alter table public.live_picks add column if not exists odds_source text;
alter table public.live_picks add column if not exists odds_bookmaker text;
alter table public.live_picks add column if not exists odds_fetched_at text;
alter table public.live_picks add column if not exists closing_source text;
alter table public.live_picks add column if not exists closing_bookmaker text;
alter table public.live_picks add column if not exists closing_fetched_at text;"""

def supabase_auto_columns_ready():
    """v7.7: True/False se le colonne provenienza esistono, None se non verificabile/non configurato.
    Solo lettura leggera, nessuna scrittura."""
    url, key = _supabase_cfg()
    if not url:
        return None
    try:
        import requests as _rq
        _h = _supabase_headers(key)
        if _h is None:
            return None
        r = _rq.get(f"{url}/rest/v1/live_picks", headers=_h,
                    params={"select": ",".join(AUTO_ODDS_COLUMNS), "limit": "1"}, timeout=15)
        if r.status_code == 200:
            return True
        if r.status_code in (400, 404):
            return False
        return None
    except Exception:
        return None

SUPABASE_RLS_SQL = """grant usage on schema public to anon, authenticated;
grant select, insert, update on table public.live_picks to anon, authenticated;
alter table public.live_picks enable row level security;
drop policy if exists "anon read live_picks" on public.live_picks;
drop policy if exists "anon write live_picks" on public.live_picks;
drop policy if exists "live_picks select anon authenticated" on public.live_picks;
drop policy if exists "live_picks insert anon authenticated" on public.live_picks;
drop policy if exists "live_picks update anon authenticated" on public.live_picks;
create policy "live_picks select anon authenticated" on public.live_picks for select to anon, authenticated using (true);
create policy "live_picks insert anon authenticated" on public.live_picks for insert to anon, authenticated with check (true);
create policy "live_picks update anon authenticated" on public.live_picks for update to anon, authenticated using (true) with check (true);"""

REAL_ODDS_FIELDS = ["bookmaker","odds_real","odds_inserted_at","odds_late","odds_source","odds_bookmaker","odds_fetched_at","full_odds_1","full_odds_X","full_odds_2","full_odds_O25","full_odds_U25","implied_prob","implied_devig","edge_market","ev","beats_margin"]
CLOSING_ODDS_FIELDS = ["closing_odds","closing_inserted_at","closing_late","closing_source","closing_bookmaker","closing_fetched_at"]

def _supabase_payload(rec, fields=None):
    """Payload solo con colonne note. jsonb come oggetti nativi, non stringhe JSON."""
    import copy as _cp, json as _js
    src = rec or {}
    keys = fields if fields is not None else [f for f in LIVE_FIELDS if f in src]
    payload = {}
    for k in keys:
        if k not in LIVE_FIELDS:
            continue
        v = _cp.deepcopy(src.get(k))
        if k in ("odds_history", "settings") and isinstance(v, str):
            try:
                v = _js.loads(v)
            except Exception:
                v = [] if k == "odds_history" else {}
        if k == "odds_history" and v is None:
            v = []
        if k == "settings" and v is None:
            v = {}
        payload[k] = v
    return payload

def _supabase_error_text(r):
    try:
        return f"Supabase {r.status_code}: {str(r.text)[:300]}"
    except Exception:
        return "Supabase: errore senza dettaglio"

def supabase_patch_fields(rec_key, fields):
    """v7.7.1: PATCH solo campi indicati, con return=representation.
    Ritorna (riga_aggiornata_o_None, errore_o_None). Risposta [] = nessuna riga
    aggiornata (policy UPDATE RLS mancante o chiave assente): e' un errore, mai successo."""
    url, key = _supabase_cfg()
    if not url:
        return (None, "non configurato")
    if not rec_key:
        return (None, "chiave record mancante")
    try:
        import requests as _rq
        payload = _supabase_payload(fields, fields=[f for f in (fields or {}) if f != "key"])
        if not payload:
            return (None, "nessun campo da aggiornare")
        _h = _supabase_headers(key, {"Content-Type": "application/json", "Prefer": "return=representation"})
        if _h is None:
            return (None, "chiave secret/service_role non ammessa: usa anon public legacy (eyJ...)")
        r = _rq.patch(f"{url}/rest/v1/live_picks", headers=_h,
                      params={"key": f"eq.{rec_key}", "select": "*"}, json=payload, timeout=15)
        if r.status_code in (200, 201):
            rows = r.json() if r.text else []
            if isinstance(rows, list) and rows:
                return (rows[0], None)
            return (None, "Supabase ha risposto senza restituire la riga aggiornata: policy UPDATE RLS probabilmente mancante per anon, oppure record assente. Esegui lo SQL policy nella GUIDA.")
        return (None, _supabase_error_text(r))
    except Exception as e:
        return (None, f"Supabase PATCH fallita: {type(e).__name__}")

def supabase_insert_ignore(rec):
    """v7.7.1 auto-registrazione: inserisce solo se la chiave non esiste.
    Ritorna (inserito_bool, errore_o_None). Se esiste gia', non tocca nulla:
    mai azzerare quota/bookmaker/provenienza gia' salvati."""
    url, key = _supabase_cfg()
    if not url:
        return (False, "non configurato")
    try:
        import requests as _rq
        payload = _supabase_payload(rec)
        _h = _supabase_headers(key, {"Content-Type": "application/json", "Prefer": "resolution=ignore-duplicates,return=representation"})
        if _h is None:
            return (False, "chiave secret/service_role non ammessa: usa anon public legacy (eyJ...)")
        r = _rq.post(f"{url}/rest/v1/live_picks", headers=_h, params={"on_conflict": "key", "select": "*"}, json=payload, timeout=15)
        if r.status_code in (200, 201):
            rows = r.json() if r.text else []
            return (bool(isinstance(rows, list) and rows), None)
        return (False, _supabase_error_text(r))
    except Exception as e:
        return (False, f"Supabase insert fallita: {type(e).__name__}")

def supabase_upsert_detailed(rec):
    """Upsert verificato: successo solo se PostgREST restituisce la riga.
    Se mancano le colonne provenienza, riprova senza e segnala."""
    url, key = _supabase_cfg()
    if not url:
        return (False, "non configurato")
    try:
        import requests as _rq
        payload = _supabase_payload(rec)
        _h = _supabase_headers(key, {"Content-Type": "application/json", "Prefer": "resolution=merge-duplicates,return=representation"})
        if _h is None:
            return (False, "chiave secret/service_role non ammessa: usa anon public legacy (eyJ...)")
        r = _rq.post(f"{url}/rest/v1/live_picks", headers=_h, params={"on_conflict": "key", "select": "*"}, json=payload, timeout=15)
        if r.status_code in (200, 201):
            rows = r.json() if r.text else []
            if isinstance(rows, list) and rows:
                return (True, None)
            return (False, "Supabase ha risposto senza restituire la riga salvata: policy UPDATE RLS probabilmente mancante per anon. Esegui lo SQL policy nella GUIDA.")
        _err = _supabase_error_text(r)
        if any(c in _err for c in AUTO_ODDS_COLUMNS) or "PGRST204" in _err:
            payload2 = {k: v for k, v in payload.items() if k not in AUTO_ODDS_COLUMNS}
            r2 = _rq.post(f"{url}/rest/v1/live_picks", headers=_h, params={"on_conflict": "key", "select": "*"}, json=payload2, timeout=15)
            if r2.status_code in (200, 201):
                rows2 = r2.json() if r2.text else []
                if isinstance(rows2, list) and rows2:
                    return (True, "colonne provenienza mancanti: salvato senza provenienza, esegui lo SQL nella GUIDA")
                return (False, "Supabase ha risposto senza restituire la riga salvata: policy UPDATE RLS probabilmente mancante per anon. Esegui lo SQL policy nella GUIDA.")
            return (False, _supabase_error_text(r2))
        return (False, _err)
    except Exception as e:
        return (False, f"Supabase upsert fallita: {type(e).__name__}")

def supabase_upsert(rec):
    ok, _err = supabase_upsert_detailed(rec)
    return ok

def supabase_upsert_many(recs):
    ok = True
    for r in recs:
        if not supabase_upsert(r):
            ok = False
    return ok

def supabase_fetch_by_keys(keys):
    """Rilettura mirata da Supabase. Ritorna (dict chiave->riga, errore_o_None)."""
    url, key = _supabase_cfg()
    if not url:
        return ({}, "non configurato")
    keys = [str(k) for k in (keys or []) if k]
    if not keys:
        return ({}, None)
    try:
        import requests as _rq
        _h = _supabase_headers(key)
        if _h is None:
            return ({}, "chiave secret/service_role non ammessa: usa anon public legacy (eyJ...)")
        quoted = ",".join('"' + k.replace('"', '') + '"' for k in keys)
        r = _rq.get(f"{url}/rest/v1/live_picks", headers=_h,
                    params={"select": "*", "key": f"in.({quoted})"}, timeout=15)
        if r.status_code == 200:
            return ({row.get("key"): row for row in (r.json() or [])}, None)
        return ({}, _supabase_error_text(r))
    except Exception as e:
        return ({}, f"Supabase rilettura fallita: {type(e).__name__}")

def _values_match(expected, actual):
    if expected is None or expected == "":
        return actual is None or actual == ""
    if isinstance(expected, bool):
        return actual is expected
    if isinstance(expected, (int, float)):
        try:
            return actual is not None and abs(float(actual) - float(expected)) < 1e-9
        except Exception:
            return False
    return str(actual) == str(expected)

def verify_written_records(recs, fields):
    """Confronta i campi scritti con la rilettura Supabase.
    Ritorna (chiavi_confermate_set, errori_lista)."""
    recs = list(recs or [])
    if not recs:
        return (set(), [])
    rows, err = supabase_fetch_by_keys([r.get("key") for r in recs])
    if err:
        return (set(), [f"Rilettura di verifica fallita: {err}"])
    confirmed = set(); errors = []
    for rec in recs:
        row = rows.get(rec.get("key"))
        label = f"{rec.get('home')} vs {rec.get('away')} · {rec.get('market_label')}"
        if row is None:
            errors.append(f"{label}: riga non trovata nella rilettura Supabase")
            continue
        bad = [f for f in fields if not _values_match(rec.get(f), row.get(f))]
        if bad:
            errors.append(f"{label}: rilettura diversa per {', '.join(bad)} (atteso quota {rec.get('odds_real') or rec.get('closing_odds')}, letto quota {row.get('odds_real') if 'odds_real' in fields else row.get('closing_odds')})")
        else:
            confirmed.add(rec.get("key"))
    return (confirmed, errors)

def supabase_writable_preflight(sample_rec, mode="real"):
    """Controllo preventivo scrivibilita' PRIMA di consumare crediti API:
    PATCH no-op (stesso valore attuale) su una riga esistente, con verifica riga restituita.
    Ritorna (ok, errore_o_None)."""
    if sample_rec is None:
        return (True, None)
    field = "odds_source" if mode == "real" else "closing_source"
    row, err = supabase_patch_fields(sample_rec.get("key"), {field: sample_rec.get(field)})
    if err:
        return (False, err)
    if row is None:
        return (False, "preflight Supabase senza riga restituita")
    return (True, None)

def persist_records_verified(recs, fields, verify_fields=None):
    """PATCH campi + rilettura di verifica. Ritorna (chiavi_confermate, errori).
    verify_fields: sottoinsieme da confrontare (default: tutti i campi scritti)."""
    errors = []
    for rec in recs or []:
        _row, err = supabase_patch_fields(rec.get("key"), {f: rec.get(f) for f in fields})
        if err:
            errors.append(f"{rec.get('home')} vs {rec.get('away')} · {rec.get('market_label')}: {err}")
    _vf = verify_fields if verify_fields is not None else fields
    confirmed, verr = verify_written_records(recs, _vf)
    return (confirmed, errors + verr)

def live_record_from_pick(f, pk, league_name, precise, min_kl, min_edge):
    import datetime as _dt
    _now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    _p = float(pk.get("prob", 0) or 0)
    return {"key": f"{f['id']}_{pk['key']}", "match_id": int(f["id"]), "match_datetime": f["dt"].astimezone(_dt.timezone.utc).isoformat(),
        "league": league_name, "home": f["home"], "away": f["away"], "market_key": pk["key"], "market_label": pk["label"],
        "market_group": market_group_for_key(pk["key"]), "prob_raw": float(pk.get("prob_raw", _p) or 0), "prob_cal": _p,
        "edge_kl": float(pk.get("edge", 0) or 0), "fair_odds": round(1/_p, 2) if _p > 0 else None,
        "fair_odds_margin": round(1.05/_p, 2) if _p > 0 else None, "generated_at": _now, "app_version": LIVE_TEST_VERSION,
        "settings": {"precisa": bool(precise), "min_kl": float(min_kl), "min_edge": float(min_edge)},
        "played": None, "played_reason": "", "bookmaker": "", "odds_real": None, "odds_inserted_at": None, "odds_late": False,
        "odds_history": [], "closing_odds": None, "closing_inserted_at": None, "closing_late": False,
        "full_odds_1": None, "full_odds_X": None, "full_odds_2": None, "full_odds_O25": None, "full_odds_U25": None,
        "implied_prob": None, "implied_devig": None, "edge_market": None, "ev": None, "beats_margin": None,
        "result": "In attesa", "score": "", "resolved_at": None, "manual_correction": False, "manual_note": "", "odds_source": None, "odds_bookmaker": None, "odds_fetched_at": None, "closing_source": None, "closing_bookmaker": None, "closing_fetched_at": None}

def live_upsert_record(recs, new_rec):
    """Dedup per chiave: stessa chiave = stesso record, aggiornato. Preserva quote, giocato, risultato, storia quote."""
    for i, old in enumerate(recs):
        if old.get("key") == new_rec.get("key"):
            preserved = {k: old.get(k) for k in ("app_version","settings","played","played_reason","bookmaker","odds_real","odds_inserted_at","odds_late","odds_history","closing_odds","closing_inserted_at","closing_late","full_odds_1","full_odds_X","full_odds_2","full_odds_O25","full_odds_U25","implied_prob","implied_devig","edge_market","ev","beats_margin","result","score","resolved_at","manual_correction","manual_note","odds_source","odds_bookmaker","odds_fetched_at","closing_source","closing_bookmaker","closing_fetched_at")}
            # Se il risultato era già risolto, non sovrascrivere; se era In attesa, aggiorna i campi modello ma tieni le quote
            merged = dict(new_rec)
            merged.update(preserved)
            # generated_at originale: tieni il primo (il test parte dalla prima generazione)
            merged["generated_at"] = old.get("generated_at") or new_rec.get("generated_at")
            if not merged.get("app_version"):
                merged["app_version"] = new_rec.get("app_version")
            if not merged.get("settings"):
                merged["settings"] = new_rec.get("settings")
            # Se il record era già risolto, ricalcola edge/EV solo se quote presenti (già in preserved)
            recs[i] = merged
            return (merged, False)
    recs.append(new_rec)
    return (new_rec, True)

def live_compute_odds_fields(rec, bookmaker, odds_real, closing_odds, full, now_iso, kickoff_iso):
    """Calcola tardività, implicita, edge, EV, beats_margin. Non modifica quote già inserite senza traccia: chi chiama deve aver già salvato la storia."""
    import datetime as _dt
    def _parse(x):
        try:
            return _dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        except Exception:
            return None
    _now = _parse(now_iso); _kick = _parse(kickoff_iso)
    _late = bool(_now and _kick and _now > _kick)
    rec["bookmaker"] = bookmaker or ""
    rec["odds_real"] = float(odds_real) if odds_real else None
    rec["odds_inserted_at"] = now_iso
    rec["odds_late"] = _late
    if closing_odds:
        rec["closing_odds"] = float(closing_odds)
        rec["closing_inserted_at"] = now_iso
        rec["closing_late"] = _late
    # Full odds
    for k, fld in (("1","full_odds_1"),("X","full_odds_X"),("2","full_odds_2"),("O25","full_odds_O25"),("U25","full_odds_U25")):
        v = (full or {}).get(k)
        rec[fld] = float(v) if v else None
    p = float(rec.get("prob_cal") or 0)
    q = rec["odds_real"]
    if p and q:
        imp = None; is_devig = False
        mk = rec.get("market_key")
        if mk in ("1","X","2") and rec.get("full_odds_1") and rec.get("full_odds_X") and rec.get("full_odds_2"):
            d = devig_probs([rec["full_odds_1"], rec["full_odds_X"], rec["full_odds_2"]])
            if d:
                imp = {"1": d[0], "X": d[1], "2": d[2]}[mk]; is_devig = True
        elif mk in ("O25","U25") and rec.get("full_odds_O25") and rec.get("full_odds_U25"):
            d = devig_probs([rec["full_odds_O25"], rec["full_odds_U25"]])
            if d:
                imp = d[0] if mk == "O25" else d[1]; is_devig = True
        if imp is None:
            imp = 1.0 / q; is_devig = False
        rec["implied_prob"] = round(float(imp), 4)
        rec["implied_devig"] = bool(is_devig)
        rec["edge_market"] = round(float(p - imp), 4)
        rec["ev"] = round(float(p * q - 1.0), 4)
        rec["beats_margin"] = bool(q >= (1.05 / p)) if p > 0 else None
    return rec


# ── v7.7 QUOTE AUTOMATICHE THE ODDS API (solo lettura quote, modello congelato) ──
ODDS_API_BASE = "https://api.the-odds-api.com/v4"
# v7.8: mappatura dichiarata campionato Donny -> sport key The Odds API.
ODDS_SPORT_KEYS = {
    "Serie A": "soccer_italy_serie_a",
    "Premier League": "soccer_epl",
    "La Liga": "soccer_spain_la_liga",
    "Bundesliga": "soccer_germany_bundesliga",
    "Ligue 1": "soccer_france_ligue_one",
}
ODDS_SPORT_KEY = ODDS_SPORT_KEYS["Serie A"]  # compat: non usare per nuovi campionati

def odds_sport_key_for_league(league):
    """Sport key per il campionato del record, o None se non mappato (mai indovinare)."""
    s = str(league or "").strip()
    if s in ODDS_SPORT_KEYS:
        return ODDS_SPORT_KEYS[s]
    for name, key in ODDS_SPORT_KEYS.items():
        if name.lower() in s.lower():
            return key
    return None

def odds_league_name(league):
    s = str(league or "").strip()
    for name in ODDS_SPORT_KEYS:
        if name.lower() in s.lower():
            return name
    return s or "campionato non indicato"
ODDS_REGIONS = "eu"
ODDS_BOOKMAKER_PRIORITY = ["pinnacle", "bet365", "betfair_ex_eu"]
ODDS_MAX_EVENT_CALLS_PER_CLICK = 30  # v7.8: tetto globale per clic su 5 campionati
ODDS_CLOSING_WINDOW_HOURS = 6
_ODDS_TEAM_ALIASES = {
    "inter milan": "inter", "internazionale": "inter", "inter": "inter",
    "ac milan": "milan", "milan": "milan",
    "juventus": "juventus", "napoli": "napoli", "as roma": "roma", "roma": "roma",
    "atalanta": "atalanta", "ss lazio": "lazio", "lazio": "lazio",
    "acf fiorentina": "fiorentina", "fiorentina": "fiorentina",
    "bologna": "bologna", "torino": "torino", "udinese": "udinese", "genoa": "genoa",
    "lecce": "lecce", "us lecce": "lecce", "cagliari": "cagliari",
    "sassuolo": "sassuolo", "parma": "parma", "como": "como", "como 1907": "como",
    "hellas verona": "verona", "verona": "verona",
    "cremonese": "cremonese", "pisa": "pisa", "empoli": "empoli",
    "monza": "monza", "ac monza": "monza", "venezia": "venezia", "venezia fc": "venezia",
    "frosinone": "frosinone", "salernitana": "salernitana",
    "sampdoria": "sampdoria", "spezia": "spezia",
    # Premier League (nomi Donny football-data.org <-> The Odds API)
    "arsenal": "arsenal", "aston villa": "aston villa", "afc bournemouth": "bournemouth", "bournemouth": "bournemouth",
    "brentford": "brentford", "brighton hove": "brighton", "brighton and hove albion": "brighton",
    "brighton hove albion": "brighton", "brighton": "brighton", "burnley": "burnley", "chelsea": "chelsea",
    "crystal palace": "crystal palace", "everton": "everton", "fulham": "fulham",
    "leeds united": "leeds", "leeds": "leeds", "liverpool": "liverpool",
    "manchester city": "man city", "man city": "man city",
    "manchester united": "man united", "man united": "man united", "man utd": "man united",
    "newcastle united": "newcastle", "newcastle": "newcastle",
    "nottingham forest": "nottingham", "nottm forest": "nottingham", "nottingham": "nottingham",
    "sunderland": "sunderland", "tottenham hotspur": "tottenham", "tottenham": "tottenham",
    "west ham united": "west ham", "west ham": "west ham",
    "wolverhampton wanderers": "wolves", "wolverhampton": "wolves", "wolves": "wolves",
    "leicester city": "leicester", "leicester": "leicester", "ipswich town": "ipswich", "ipswich": "ipswich",
    "southampton": "southampton",
    # La Liga
    "deportivo alaves": "alaves", "alaves": "alaves",
    "athletic club": "athletic bilbao", "athletic bilbao": "athletic bilbao",
    "atletico de madrid": "atletico madrid", "atletico madrid": "atletico madrid",
    "fc barcelona": "barcelona", "barcelona": "barcelona",
    "rc celta de vigo": "celta", "celta vigo": "celta", "celta": "celta",
    "elche cf": "elche", "elche": "elche",
    "rcd espanyol": "espanyol", "espanyol": "espanyol", "espanol": "espanyol",
    "getafe cf": "getafe", "getafe": "getafe", "girona fc": "girona", "girona": "girona",
    "levante ud": "levante", "levante": "levante",
    "rcd mallorca": "mallorca", "mallorca": "mallorca",
    "ca osasuna": "osasuna", "osasuna": "osasuna",
    "real oviedo": "oviedo", "oviedo": "oviedo",
    "rayo vallecano": "rayo vallecano", "rayo": "rayo vallecano",
    "real betis": "real betis", "betis": "real betis",
    "real madrid": "real madrid", "real sociedad": "real sociedad",
    "sevilla fc": "sevilla", "sevilla": "sevilla",
    "valencia cf": "valencia", "valencia": "valencia",
    "villarreal cf": "villarreal", "villarreal": "villarreal",
    "ud las palmas": "las palmas", "las palmas": "las palmas",
    "cd leganes": "leganes", "leganes": "leganes",
    "real valladolid": "valladolid", "valladolid": "valladolid",
    # Bundesliga
    "fc augsburg": "augsburg", "augsburg": "augsburg",
    "fc bayern munchen": "bayern", "bayern munich": "bayern", "bayern munchen": "bayern", "bayern": "bayern",
    "borussia dortmund": "dortmund", "dortmund": "dortmund",
    "eintracht frankfurt": "frankfurt", "frankfurt": "frankfurt",
    "sc freiburg": "freiburg", "freiburg": "freiburg",
    "hamburger sv": "hamburg", "hamburg": "hamburg",
    "fc heidenheim": "heidenheim", "heidenheim": "heidenheim",
    "tsg hoffenheim": "hoffenheim", "hoffenheim": "hoffenheim",
    "fc koln": "koln", "koln": "koln", "cologne": "koln",
    "rb leipzig": "leipzig", "leipzig": "leipzig",
    "bayer leverkusen": "leverkusen", "bayer 04 leverkusen": "leverkusen", "leverkusen": "leverkusen",
    "fsv mainz": "mainz", "mainz": "mainz",
    "borussia m gladbach": "gladbach", "borussia monchengladbach": "gladbach",
    "monchengladbach": "gladbach", "gladbach": "gladbach",
    "fc st pauli": "st pauli", "st pauli": "st pauli",
    "vfb stuttgart": "stuttgart", "stuttgart": "stuttgart",
    "union berlin": "union berlin", "fc union berlin": "union berlin",
    "werder bremen": "werder bremen", "sv werder bremen": "werder bremen",
    "vfl wolfsburg": "wolfsburg", "wolfsburg": "wolfsburg",
    "vfl bochum": "bochum", "bochum": "bochum",
    "holstein kiel": "kiel", "kiel": "kiel",
    # Ligue 1
    "angers sco": "angers", "angers": "angers",
    "aj auxerre": "auxerre", "auxerre": "auxerre",
    "stade brestois": "brest", "brest": "brest",
    "le havre ac": "le havre", "le havre": "le havre",
    "rc lens": "lens", "lens": "lens",
    "losc lille": "lille", "lille": "lille",
    "fc lorient": "lorient", "lorient": "lorient",
    "olympique lyon": "lyon", "olympique lyonnais": "lyon", "lyon": "lyon",
    "olympique marseille": "marseille", "marseille": "marseille",
    "fc metz": "metz", "metz": "metz",
    "as monaco": "monaco", "monaco": "monaco",
    "fc nantes": "nantes", "nantes": "nantes",
    "ogc nice": "nice", "nice": "nice",
    "paris fc": "paris fc",
    "paris saint germain": "psg", "paris saint germain fc": "psg", "paris sg": "psg", "psg": "psg",
    "stade rennais": "rennes", "rennes": "rennes",
    "rc strasbourg alsace": "strasbourg", "strasbourg": "strasbourg",
    "toulouse fc": "toulouse", "toulouse": "toulouse",
    "stade de reims": "reims", "reims": "reims",
    "montpellier hsc": "montpellier", "montpellier": "montpellier",
    "as saint etienne": "saint etienne", "saint etienne": "saint etienne",
}

def odds_api_key():
    """Chiave solo da st.secrets ODDS_API_KEY. Mai mostrata."""
    try:
        s = st.secrets
        v = s.get("ODDS_API_KEY", "") if hasattr(s, "get") else ""
        return str(v).strip() or None
    except Exception:
        return None

def _odds_canonical(name):
    n = _canonical_team(name)
    if n in _ODDS_TEAM_ALIASES:
        return _ODDS_TEAM_ALIASES[n]
    raw = _normalize_name(name)
    if raw in _ODDS_TEAM_ALIASES:
        return _ODDS_TEAM_ALIASES[raw]
    # Varianti senza numeri/sigle: "1 fc koln" -> "koln", "fsv mainz 05" -> "mainz"
    for base in (raw, n):
        toks = [x for x in base.split() if not x.isdigit() and x not in ("fc", "afc", "cf", "sc", "sv", "vfb", "vfl", "tsg", "fsv", "rc", "rcd", "ca", "ud", "cd", "aj", "as", "ogc", "losc", "sco", "hsc", "ac", "ss", "us", "ssc", "acf")]
        for cand in (" ".join(toks), toks[-1] if toks else ""):
            if cand in _ODDS_TEAM_ALIASES:
                return _ODDS_TEAM_ALIASES[cand]
    return n

def _odds_is_combo(rec):
    k = str(rec.get("market_key") or "")
    return rec.get("market_group") == "Combo" or "_" in k or "+" in str(rec.get("market_label") or "")

def _odds_needed_api_market(market_key):
    """Mercato API necessario per una chiave Donny, o None se combo/non supportato."""
    if market_key in ("1", "X", "2"):
        return "h2h"
    if market_key in ("O25", "U25"):
        return "totals"
    if market_key in ("O15", "U15", "O35", "U35", "O45", "U45"):
        return "alternate_totals"
    if market_key in ("1X", "X2", "12"):
        return "double_chance"
    if market_key in ("GG", "NG"):
        return "btts"
    return None

def odds_api_get(path, params, api_key):
    """GET The Odds API. Ritorna (data, crediti_dict, errore). La chiave non finisce mai in errori/log."""
    try:
        import requests as _rq
        q = dict(params or {})
        q["apiKey"] = api_key
        r = _rq.get(f"{ODDS_API_BASE}{path}", params=q, timeout=20)
        credits = {}
        for hname, out in (("x-requests-remaining", "remaining"), ("x-requests-used", "used"), ("x-requests-last", "last")):
            v = r.headers.get(hname)
            if v is not None:
                credits[out] = v
        if r.status_code == 200:
            return (r.json(), credits, None)
        if r.status_code in (401, 403):
            return (None, credits, "The Odds API: chiave non valida o non autorizzata (controlla ODDS_API_KEY nei Secrets, senza incollarla in chat o nel codice).")
        if r.status_code == 429:
            return (None, credits, "The Odds API: crediti esauriti o limite raggiunto (429). Riprova il mese prossimo o usa inserimento manuale.")
        return (None, credits, f"The Odds API: errore HTTP {r.status_code}. Nessuna quota scritta per questa chiamata.")
    except Exception:
        return (None, {}, "The Odds API: connessione fallita. Nessuna quota scritta, inserimento manuale disponibile.")

def _odds_match_event(rec, events):
    """Abbina per squadre normalizzate + orario inizio (entro 12h). Ritorna (evento, motivo_se_none)."""
    hn = _odds_canonical(rec.get("home", "")); an = _odds_canonical(rec.get("away", ""))
    kick = _parse_iso(rec.get("match_datetime"))
    best = None; best_diff = None; teams_seen = False
    for ev in events or []:
        if _odds_canonical(ev.get("home_team", "")) != hn or _odds_canonical(ev.get("away_team", "")) != an:
            continue
        teams_seen = True
        start = _parse_iso(ev.get("commence_time"))
        if kick is None or start is None:
            continue
        diff = abs((start - kick).total_seconds())
        if diff <= 12 * 3600 and (best_diff is None or diff < best_diff):
            best = ev; best_diff = diff
    if best is not None:
        return (best, None)
    if teams_seen:
        return (None, "partita trovata ma data/orario diverso oltre 12 ore")
    return (None, "partita non trovata in The Odds API")

def _odds_extract_price(rec, event, api_market, outcomes):
    """Prezzo dell'esito cercato in questi outcomes, o None. Nessuna scelta bookmaker qui."""
    mk_key = rec.get("market_key")
    home = event.get("home_team", ""); away = event.get("away_team", "")
    price = None
    if api_market == "h2h":
        want = {"1": _odds_canonical(home), "2": _odds_canonical(away), "X": "draw"}[mk_key]
        for o in outcomes:
            on = _odds_canonical(o.get("name", "")) if str(o.get("name", "")).lower() != "draw" else "draw"
            if on == want:
                price = o.get("price"); break
    elif api_market in ("totals", "alternate_totals"):
        line = {"O15": 1.5, "U15": 1.5, "O25": 2.5, "U25": 2.5, "O35": 3.5, "U35": 3.5, "O45": 4.5, "U45": 4.5}[mk_key]
        want_name = "over" if mk_key.startswith("O") else "under"
        for o in outcomes:
            try:
                if str(o.get("name", "")).lower() == want_name and abs(float(o.get("point")) - line) < 0.001:
                    price = o.get("price"); break
            except Exception:
                continue
    elif api_market == "double_chance":
        hn = _odds_canonical(home); an = _odds_canonical(away)
        for o in outcomes:
            raw = str(o.get("name", "")).strip()
            low = raw.lower()
            if raw in ("1X", "X2", "12"):
                code = raw
            else:
                parts = [pp.strip() for pp in raw.split("/")]
                if len(parts) == 2:
                    pc = [_odds_canonical(pp) if pp.lower() not in ("draw", "home", "away") else pp.lower() for pp in parts]
                    has_home = ("home" in pc) or (hn in pc)
                    has_away = ("away" in pc) or (an in pc)
                    has_draw = "draw" in pc
                else:
                    has_home = ("home" in low) or (home and home.lower() in low)
                    has_away = ("away" in low) or (away and away.lower() in low)
                    has_draw = "draw" in low
                code = "1X" if (has_home and has_draw) else ("X2" if (has_draw and has_away) else ("12" if (has_home and has_away) else None))
            if code == mk_key:
                price = o.get("price"); break
    elif api_market == "btts":
        want = "yes" if mk_key == "GG" else "no"
        for o in outcomes:
            if str(o.get("name", "")).lower() == want:
                price = o.get("price"); break
    try:
        return float(price) if price is not None and float(price) > 1.00 else None
    except Exception:
        return None

def _odds_full_from_outcomes(event, api_market, outcomes):
    home = event.get("home_team", ""); away = event.get("away_team", "")
    full = {}
    if api_market == "h2h":
        for o in outcomes:
            if str(o.get("name", "")).lower() == "draw":
                full["X"] = o.get("price")
            elif _odds_canonical(o.get("name", "")) == _odds_canonical(home):
                full["1"] = o.get("price")
            elif _odds_canonical(o.get("name", "")) == _odds_canonical(away):
                full["2"] = o.get("price")
    elif api_market == "totals":
        for o in outcomes:
            try:
                if abs(float(o.get("point")) - 2.5) < 0.001:
                    if str(o.get("name", "")).lower() == "over":
                        full["O25"] = o.get("price")
                    elif str(o.get("name", "")).lower() == "under":
                        full["U25"] = o.get("price")
            except Exception:
                continue
    return {k: float(v) for k, v in full.items() if v and float(v) > 1.00}

def _odds_price_for_pick(rec, event):
    """v7.7.1 fallback per esito: prova pinnacle, bet365, betfair_ex_eu in ordine
    finche' uno offre l'esito cercato. Mai quota migliore tra tutti.
    Ritorna (quota, bookmaker, full_odds_dict, motivo_se_none)."""
    mk_key = rec.get("market_key")
    api_market = _odds_needed_api_market(mk_key)
    if api_market is None:
        return (None, None, {}, "mercato non supportato da The Odds API")
    bks = {b.get("key"): b for b in (event.get("bookmakers") or [])}
    tried = []
    for bk_key in ODDS_BOOKMAKER_PRIORITY:
        bk = bks.get(bk_key)
        market = None
        if bk:
            for mk in bk.get("markets") or []:
                if mk.get("key") == api_market and mk.get("outcomes"):
                    market = mk; break
        if market is None:
            tried.append(f"{bk_key} (mercato {api_market} non offerto)")
            continue
        outcomes = market.get("outcomes") or []
        price = _odds_extract_price(rec, event, api_market, outcomes)
        if price is None:
            tried.append(f"{bk_key} (esito {rec.get('market_label')} non offerto nel mercato {api_market})")
            continue
        return (price, bk_key, _odds_full_from_outcomes(event, api_market, outcomes), None)
    return (None, None, {}, f"esito {rec.get('market_label')} non offerto da nessun bookmaker della priorita'; provati: {'; '.join(tried)}")

def _recompute_market_fields(rec):
    p = float(rec.get("prob_cal") or 0); q = float(rec.get("odds_real") or 0)
    if not (p and q):
        return rec
    imp = None; is_devig = False; mk = rec.get("market_key")
    if mk in ("1", "X", "2") and rec.get("full_odds_1") and rec.get("full_odds_X") and rec.get("full_odds_2"):
        d = devig_probs([rec["full_odds_1"], rec["full_odds_X"], rec["full_odds_2"]])
        if d:
            imp = {"1": d[0], "X": d[1], "2": d[2]}[mk]; is_devig = True
    elif mk in ("O25", "U25") and rec.get("full_odds_O25") and rec.get("full_odds_U25"):
        d = devig_probs([rec["full_odds_O25"], rec["full_odds_U25"]])
        if d:
            imp = d[0] if mk == "O25" else d[1]; is_devig = True
    if imp is None:
        imp = 1.0 / q; is_devig = False
    rec["implied_prob"] = round(float(imp), 4)
    rec["implied_devig"] = bool(is_devig)
    rec["edge_market"] = round(float(p - imp), 4)
    rec["ev"] = round(float(p * q - 1.0), 4)
    rec["beats_margin"] = bool(q >= (1.05 / p)) if p > 0 else None
    return rec

def apply_auto_odds(rec, price, bookmaker, fetched_iso, full=None):
    """Scrive quota reale automatica SOLO se campo vuoto. Ritorna True se scritto."""
    if rec.get("odds_real"):
        return False
    rec["odds_real"] = float(price)
    rec["odds_inserted_at"] = fetched_iso
    rec["odds_late"] = False
    rec["odds_source"] = "the-odds-api"
    rec["odds_bookmaker"] = bookmaker
    rec["odds_fetched_at"] = fetched_iso
    if not rec.get("bookmaker"):
        rec["bookmaker"] = bookmaker
    for k, fld in (("1", "full_odds_1"), ("X", "full_odds_X"), ("2", "full_odds_2"), ("O25", "full_odds_O25"), ("U25", "full_odds_U25")):
        v = (full or {}).get(k)
        if v and not rec.get(fld):
            rec[fld] = float(v)
    _recompute_market_fields(rec)
    return True

def apply_auto_closing(rec, price, bookmaker, fetched_iso):
    """Scrive chiusura automatica SOLO se campo vuoto. Ritorna True se scritto."""
    if rec.get("closing_odds"):
        return False
    rec["closing_odds"] = float(price)
    rec["closing_inserted_at"] = fetched_iso
    rec["closing_late"] = False
    rec["closing_source"] = "the-odds-api"
    rec["closing_bookmaker"] = bookmaker
    rec["closing_fetched_at"] = fetched_iso
    return True

def update_auto_odds(recs, mode="real", now=None, api_key=None, fetcher=None):
    """v7.8: quote automatiche per tutti i campionati mappati (ODDS_SPORT_KEYS).
    mode='real' oppure 'closing' (finestra 6h prima del fischio).
    fetcher(path, params) iniettabile per test; default odds_api_get con chiave da secrets.
    Una chiamata bulk per campionato con pick da compilare (solo mercati h2h/totals
    effettivamente necessari; se servono solo mercati aggiuntivi, elenco eventi),
    chiamate per-evento solo dove servono alternate_totals/double_chance/btts,
    tetto globale ODDS_MAX_EVENT_CALLS_PER_CLICK per clic.
    Non chiama campionati senza pick vuoti da compilare. Non sovrascrive mai campi
    compilati, non scrive quote reali dopo il fischio, combo escluse.
    Ritorna report dict con filled/unmatched/combo_manual/credits/calls/errors/changed."""
    import datetime as _dt
    now = now or _dt.datetime.now(_dt.timezone.utc)
    fetched_iso = now.astimezone(_dt.timezone.utc).isoformat()
    report = {"mode": mode, "filled": [], "unmatched": [], "combo_manual": [], "skipped": [],
              "credits": {}, "calls": 0, "errors": [], "changed": []}
    def _label(r):
        return f"{str(r.get('match_datetime',''))[:16]} · {odds_league_name(r.get('league'))} · {r.get('home')} vs {r.get('away')} · {r.get('market_label')}"
    candidates = []
    for rec in recs or []:
        if rec.get("result") != "In attesa":
            continue
        kick = _parse_iso(rec.get("match_datetime"))
        if mode == "real":
            if rec.get("odds_real"):
                continue
            if kick is None or kick <= now:
                report["skipped"].append((_label(rec), "partita già iniziata: nessuna quota reale automatica dopo il calcio d'inizio"))
                continue
        else:
            if rec.get("closing_odds"):
                continue
            if kick is None or not (now < kick <= now + _dt.timedelta(hours=ODDS_CLOSING_WINDOW_HOURS)):
                continue
        if _odds_is_combo(rec) or _odds_needed_api_market(rec.get("market_key")) is None:
            report["combo_manual"].append((_label(rec), "combo: quota da inserire a mano (non stimata, non moltiplicata)"))
            continue
        if odds_sport_key_for_league(rec.get("league")) is None:
            report["unmatched"].append((_label(rec), f"campionato senza mappatura sport key The Odds API ({rec.get('league')}): nessuna chiamata fatta per questo pick"))
            continue
        candidates.append(rec)
    if not candidates:
        return report
    if fetcher is None:
        key = api_key or odds_api_key()
        if not key:
            report["errors"].append("Quote automatiche non configurate: aggiungi ODDS_API_KEY nei Secrets di Streamlit Cloud per attivarle. L'inserimento manuale resta disponibile.")
            return report
        def fetcher(path, params):
            return odds_api_get(path, params, key)
    candidates.sort(key=lambda r: (odds_league_name(r.get("league")), str(r.get("match_datetime") or "")))
    by_league = {}
    for rec in candidates:
        by_league.setdefault(odds_league_name(rec.get("league")), []).append(rec)
    event_calls_used = 0
    # Ordine deterministico: quello dichiarato in ODDS_SPORT_KEYS
    for league in [lg for lg in ODDS_SPORT_KEYS if lg in by_league]:
        sport_key = ODDS_SPORT_KEYS[league]
        league_candidates = by_league[league]
        needed = {_odds_needed_api_market(r.get("market_key")) for r in league_candidates}
        events = []
        if needed & {"h2h", "totals"}:
            bulk_markets = ",".join(sorted(needed & {"h2h", "totals"}))
            data, credits, err = fetcher(f"/sports/{sport_key}/odds",
                {"regions": ODDS_REGIONS, "markets": bulk_markets, "oddsFormat": "decimal", "dateFormat": "iso"})
            report["calls"] += 1; report["credits"].update(credits or {})
            if err:
                report["errors"].append(f"{league} ({sport_key}): {err}")
                for rec in league_candidates:
                    report["unmatched"].append((_label(rec), f"chiamata bulk {league} fallita: campo lasciato vuoto"))
                continue
            events = data or []
        else:
            data, credits, err = fetcher(f"/sports/{sport_key}/events", {"dateFormat": "iso"})
            report["calls"] += 1; report["credits"].update(credits or {})
            if err:
                report["errors"].append(f"{league} ({sport_key}): {err}")
                for rec in league_candidates:
                    report["unmatched"].append((_label(rec), f"elenco eventi {league} fallito: campo lasciato vuoto"))
                continue
            events = data or []
        extra_needed = needed - {"h2h", "totals"}
        event_by_id = {ev.get("id"): ev for ev in events if ev.get("id")}
        if extra_needed:
            wanted = {}
            for rec in league_candidates:
                if _odds_needed_api_market(rec.get("market_key")) in extra_needed:
                    ev, _why = _odds_match_event(rec, events)
                    if ev is not None and ev.get("id"):
                        wanted.setdefault(ev["id"], set()).add(_odds_needed_api_market(rec.get("market_key")))
            for event_id, mkts in sorted(wanted.items(), key=lambda kv: str(kv[0])):
                if event_calls_used >= ODDS_MAX_EVENT_CALLS_PER_CLICK:
                    report["errors"].append(f"Limite di sicurezza raggiunto: massimo {ODDS_MAX_EVENT_CALLS_PER_CLICK} chiamate per-evento per clic; alcuni mercati aggiuntivi ({league}) non richiesti in questo clic, riprova con un altro clic.")
                    break
                data, credits, err = fetcher(f"/sports/{sport_key}/events/{event_id}/odds",
                    {"regions": ODDS_REGIONS, "markets": ",".join(sorted(mkts)), "oddsFormat": "decimal", "dateFormat": "iso"})
                report["calls"] += 1; event_calls_used += 1; report["credits"].update(credits or {})
                if err:
                    report["errors"].append(f"{league} ({sport_key}): {err}"); continue
                if data:
                    base = event_by_id.get(event_id)
                    if base is None:
                        events.append(data); event_by_id[event_id] = data
                    else:
                        by_bk = {b.get("key"): b for b in (base.get("bookmakers") or [])}
                        for bk in data.get("bookmakers") or []:
                            if bk.get("key") in by_bk:
                                existing = {m.get("key") for m in (by_bk[bk["key"]].get("markets") or [])}
                                for m in bk.get("markets") or []:
                                    if m.get("key") not in existing:
                                        by_bk[bk["key"]].setdefault("markets", []).append(m)
                            else:
                                base.setdefault("bookmakers", []).append(bk); by_bk[bk.get("key")] = bk
        for rec in league_candidates:
            ev, why = _odds_match_event(rec, events)
            if ev is None:
                report["unmatched"].append((_label(rec), why)); continue
            price, bk_key, full, why = _odds_price_for_pick(rec, ev)
            if price is None:
                report["unmatched"].append((_label(rec), why)); continue
            kick = _parse_iso(rec.get("match_datetime"))
            if mode == "real":
                if kick is None or now >= kick:
                    report["skipped"].append((_label(rec), "partita già iniziata: nessuna quota reale automatica dopo il calcio d'inizio")); continue
                if apply_auto_odds(rec, price, bk_key, fetched_iso, full):
                    report["filled"].append((_label(rec), f"{price:.2f} @ {bk_key} (the-odds-api)"))
                    report["changed"].append(rec)
            else:
                if kick is None or not (now < kick <= now + _dt.timedelta(hours=ODDS_CLOSING_WINDOW_HOURS)):
                    report["skipped"].append((_label(rec), f"fuori finestra chiusura dichiarata ({ODDS_CLOSING_WINDOW_HOURS} ore prima del calcio d'inizio)")); continue
                if apply_auto_closing(rec, price, bk_key, fetched_iso):
                    report["filled"].append((_label(rec), f"chiusura {price:.2f} @ {bk_key} (the-odds-api)"))
                    report["changed"].append(rec)
    return report

def live_resolve_from_results(recs, results):
    """Risolvi automaticamente dai risultati API. Ritorna numero risolti ora."""
    import datetime as _dt
    n = 0
    by_id = {}
    for r in results or []:
        # results: (hid, aid, gh, ga, dt) — non ha fixture id; risolviamo per data+squadre via TEAM_NAMES
        try:
            hn = _canonical_team(_resolve_team_name(r[0])); an = _canonical_team(_resolve_team_name(r[1]))
            by_id[(hn, an)] = r
        except Exception:
            continue
    for rec in recs:
        if rec.get("result") not in ("In attesa", "", None):
            continue
        hn = _canonical_team(rec.get("home", "")); an = _canonical_team(rec.get("away", ""))
        r = by_id.get((hn, an))
        if not r:
            continue
        gh, ga = r[2], r[3]
        won = outcome(rec.get("market_key"), gh, ga)
        rec["result"] = "Vinto" if won else "Perso"
        rec["score"] = f"{gh}-{ga}"
        rec["resolved_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat()
        n += 1
    return n

def live_dashboard_stats(recs):
    """Analisi principale: tutti i pick con quota inserita prima del calcio d'inizio (non tardiva). Secondaria: soli giocati."""
    import math as _m
    def _stats(rows):
        # rows: record con quota in-time e risolti
        n = len(rows); w = sum(1 for r in rows if r.get("result") == "Vinto")
        hit = (100*w/n) if n else None
        prob = (100*sum(float(r.get("prob_cal") or 0) for r in rows)/n) if n else None
        # Profitto: puntata fissa 10, solo con quota
        profit = 0.0; equity = []; cum = 0.0; peak = 0.0; max_dd = 0.0; streak = 0; max_streak = 0
        rows_sorted = sorted(rows, key=lambda r: str(r.get("match_datetime") or ""))
        for r in rows_sorted:
            q = float(r.get("odds_real") or 0)
            if not q:
                continue
            won = r.get("result") == "Vinto"
            pf = LIVE_STAKE*(q-1) if won else -LIVE_STAKE
            profit += pf; cum += pf
            equity.append(cum)
            if cum > peak:
                peak = cum
            dd = peak - cum
            if dd > max_dd:
                max_dd = dd
            if not won:
                streak += 1
                if streak > max_streak:
                    max_streak = streak
            else:
                streak = 0
        roi = (100*profit/(n*LIVE_STAKE)) if n else None
        # CLV
        clvs = []
        beat = 0; clv_n = 0
        for r in rows:
            q = float(r.get("odds_real") or 0); c = float(r.get("closing_odds") or 0)
            if q and c:
                clv = q/c - 1.0
                clvs.append(clv); clv_n += 1
                if q > c:
                    beat += 1
        clv_mean = (100*sum(clvs)/len(clvs)) if clvs else None
        clv_beat = (100*beat/clv_n) if clv_n else None
        return {"n": n, "w": w, "hit_pct": round(hit, 1) if hit is not None else None, "prob_pct": round(prob, 1) if prob is not None else None,
                "profit": round(profit, 2), "roi_pct": round(roi, 1) if roi is not None else None, "drawdown": round(max_dd, 2),
                "max_streak": max_streak, "clv_mean_pct": round(clv_mean, 2) if clv_mean is not None else None,
                "clv_beat_pct": round(clv_beat, 1) if clv_beat is not None else None, "clv_n": clv_n, "clv_beat_n": beat}
    # v7.6: gli esclusi (partita già giocata alla registrazione) non entrano in ROI, CLV né conteggio verso i 100.
    valid = [r for r in recs if r.get("result") != EXCLUDED_RESULT]
    excluded = [r for r in recs if r.get("result") == EXCLUDED_RESULT]
    in_time = [r for r in valid if r.get("odds_real") and not r.get("odds_late")]
    resolved_in_time = [r for r in in_time if r.get("result") in ("Vinto", "Perso")]
    played_in_time = [r for r in resolved_in_time if r.get("played") is True]
    # Breakdown per gruppo (solo risolti in-time): tutti i gruppi, anche a campione vuoto.
    by_group = {}
    for g in ("1X2", "Over/Under", "GG/NG", "Combo"):
        rows_g = [r for r in resolved_in_time if r.get("market_group") == g]
        _sg = _stats(rows_g)
        _sg["n_registered_valid"] = len([r for r in valid if r.get("market_group") == g])
        by_group[g] = _sg
    by_market = {}
    for r in resolved_in_time:
        by_market.setdefault(r.get("market_label"), []).append(r)
    by_market_rows = []
    for lab, rows_m in sorted(by_market.items(), key=lambda kv: -len(kv[1])):
        if len(rows_m) >= 5:
            s = _stats(rows_m)
            by_market_rows.append({"Mercato": lab, "Pick risolti": s["n"], "Hit %": _fmt_pct(s["hit_pct"]), "Prob. media calibrata %": _fmt_pct(s["prob_pct"]), "Profitto €": s["profit"], "ROI %": _fmt_pct(s["roi_pct"]), "CLV medio %": _fmt_pct(s["clv_mean_pct"]), "Batte chiusura": (f"{s.get('clv_beat_n',0)}/{s['clv_n']} ({_fmt_pct(s['clv_beat_pct'])})" if s["clv_n"] else "n/d (0 con chiusura)")})
    # v7.8 breakdown per campionato: denominatori espliciti, tutti i campionati mappati + eventuali altri presenti.
    by_league = {}
    _league_names = list(ODDS_SPORT_KEYS) + sorted({odds_league_name(r.get("league")) for r in valid} - set(ODDS_SPORT_KEYS))
    for lg in _league_names:
        rows_lg_valid = [r for r in valid if odds_league_name(r.get("league")) == lg]
        rows_lg = [r for r in resolved_in_time if odds_league_name(r.get("league")) == lg]
        _sl = _stats(rows_lg)
        _sl["n_registered_valid"] = len(rows_lg_valid)
        _sl["n_with_odds_in_time"] = len([r for r in in_time if odds_league_name(r.get("league")) == lg])
        _sl["n_resolved_total"] = len([r for r in rows_lg_valid if r.get("result") in ("Vinto", "Perso")])
        by_league[lg] = _sl
    _n_auto = len([r for r in valid if r.get("odds_real") and r.get("odds_source") == "the-odds-api"])
    _n_manual = len([r for r in valid if r.get("odds_real") and r.get("odds_source") != "the-odds-api"])
    return {"main": _stats(resolved_in_time), "played_only": _stats(played_in_time), "n_odds_auto": _n_auto, "n_odds_manual": _n_manual,
            "n_registered": len(valid), "n_excluded": len(excluded), "excluded": excluded,
            "n_with_odds_in_time": len(in_time), "n_resolved": len([r for r in valid if r.get("result") in ("Vinto", "Perso")]),
            "n_with_odds_total": len([r for r in valid if r.get("odds_real")]), "by_group": by_group, "by_league": by_league, "by_market": by_market_rows}


# ── SIDEBAR ──
# Session state per calibrazione / registro / quote
if "calib_temps" not in st.session_state:
    st.session_state.calib_temps = None
if "calib_info" not in st.session_state:
    st.session_state.calib_info = ""
if "odds_map" not in st.session_state:
    st.session_state.odds_map = None
if "odds_info" not in st.session_state:
    st.session_state.odds_info = ""
if "picks_log" not in st.session_state:
    st.session_state.picks_log = []
if "live_picks" not in st.session_state:
    st.session_state.live_picks = []
if "live_loaded" not in st.session_state:
    st.session_state.live_loaded = False
if "bt_params" not in st.session_state:
    st.session_state.bt_params = None
if "tune_rows" not in st.session_state:
    st.session_state.tune_rows = None
if "bt_last" not in st.session_state:
    st.session_state.bt_last = None

with st.sidebar:
    st.markdown("### ⚽ Donny")
    st.caption("v7.8 · Dixon-Coles · KL pick · Calibrazione per mercato · TEST DAL VIVO")
    league_name = st.selectbox("Campionato", list(LEAGUES))
    code = LEAGUES[league_name]
    only_picks = st.toggle("Mostra solo partite con pick", value=False)
    precise = st.toggle("🎯 Modalità Precisa", value=True, help="Meno pick ma con soglie più alte. Disattivala per vedere più pick.")
    st.caption("Precisa ON = consigliata.")
    st.warning("⚠️ Under 1.5 escluso da Modalità Precisa (sovrastimato in Tutto v7.2: 34.6% vs 49.8%). In Normale resta disponibile.")
    st.divider()
    st.markdown("### 🎚️ Soglie pick")
    st.caption("Default v6.2: MIN_KL 0.028, MIN_EDGE 0.06. In Precisa: 0.045 / 0.09.")
    min_kl_slider = st.slider("MIN_KL", 0.005, 0.080, 0.028, step=0.001, help="Divergenza KL minima per dare un pick. Più alta = meno pick, più precisi.")
    min_edge_slider = st.slider("MIN_EDGE", 0.02, 0.15, 0.06, step=0.005, help="Vantaggio minimo vs media campionato. Più alto = meno pick.")
    use_sliders = st.toggle("Usa questi slider invece dei default Precisa", value=False)
    st.caption("OFF = con Precisa ON valgono 0.045 / 0.09. ON = valgono gli slider.")
    stake = st.number_input("Puntata fissa backtest / registro (€)", min_value=1.0, max_value=100.0, value=float(STAKE_DEFAULT), step=1.0)
    st.divider()
    st.markdown("### 🧪 Backtest")
    n_test_sel = st.selectbox("Partite backtest", ["60", "120", "240", "380", "Tutto"], index=0, help="Walk-forward: per ogni partita usa solo dati precedenti. 380 = quasi tutta la stagione + precedente.")
    use_odds = st.toggle("Usa quote reali football-data.co.uk", value=True, help="Scarica CSV gratuiti per ROI. Se fallisce, backtest va avanti senza ROI.")
    if st.button("📥 Carica quote reali", use_container_width=True):
        with st.spinner("Scarico CSV quote..."):
            om, info = load_odds_csv_for_league(league_name)
            st.session_state.odds_map = om
            st.session_state.odds_info = info
    if st.session_state.odds_info:
        st.caption(st.session_state.odds_info)
    quoted_only_toggle = st.toggle("Solo mercati con quota reale (1X2 + O/U 2.5)", value=False, help="Se ON, i pick sono solo 1X2 e O/U 2.5, così ROI è sempre calcolabile. Se OFF, Donny sceglie tra tutti i 18 mercati e il ROI parallelo sui mercati con quota è mostrato a parte.")
    run_diag = st.button("🔍 Diagnostica quote", use_container_width=True, help="Mostra quante partite del modello trovano corrispondenza nel CSV quote, 10 non abbinate con nomi esatti, e quanti pick 1X2/O/U 2.5 hanno quota valida.")
    run_bt = st.button("Esegui backtest", use_container_width=True)
    st.divider()
    st.markdown("### 📐 Calibrazione per mercato")
    st.caption("Stima temperature Platt su 120 partite precedenti, applica alle 60 successive. Mai sugli stessi dati.")
    st.caption("Calibrazione: premi qui sotto. Nel backtest è attiva di default (vedi toggle). Per le partite future, premi Calibra per applicarla alle card.")
    use_calibration = st.toggle("Calibrazione per mercato attiva (backtest)", value=True, help="Se ON, il backtest stima le temperature su 120 partite prima del test e le applica al test. Se OFF, usa solo shrink v6.2.")
    run_calib = st.button("Calibra per mercato (per le card future)", use_container_width=True, help="Vedi sezione Backtest dettagliato: stima su 120 partite, applica alle successive.")
    if st.session_state.calib_info:
        st.caption(st.session_state.calib_info)
    st.divider()
    st.markdown("### 🧬 Esperimenti modello")
    st.caption("Decadimento temporale già attivo (XI 0.008). Riposo e forma sono OFF: provali col confronto qui sotto.")
    use_rest = st.toggle("Riposo (giorni dall'ultima partita)", value=USE_REST_DEFAULT)
    use_form = st.toggle("Forma ultime 5 partite", value=USE_FORM_DEFAULT)
    run_compare = st.button("Confronto esperimenti", use_container_width=True, help="Backtest base vs +riposo vs +forma vs entrambi, sullo stesso periodo (120 partite). Se peggiora, lascia OFF.")
    st.divider()
    st.markdown("### 🎯 Taratura soglie")
    st.caption("Prova griglia su train, verifica su test separato. Non applica nulla da sola.")
    run_tune = st.button("Taratura soglie (out-of-sample)", use_container_width=True)
    run_compare_calib = st.button("Confronta calibrazione ON vs OFF", use_container_width=True, help="Stesso periodo, stessa soglia: con e senza calibrazione. La calibrazione deve avvicinare hit% a prob%.")
    if st.button("🔄 Aggiorna dati", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

# ── HERO ──
meta = LEAGUE_META.get(league_name, {"flag": "⚽", "color": "#00d1ff"})
if not AF_KEY:
    st.error("Inserisci FOOTBALL_DATA_KEY nei Secrets (o come variabile d'ambiente).")
    st.stop()

try:
    with st.spinner("Carico i dati del campionato..."):
        results, fixtures, prev_ok, _team_map = load_league(code, AF_KEY)
        # v7.5: aggiorna mappa a ogni run anche su cache hit
        try:
            TEAM_NAMES.update(_team_map or {})
        except Exception:
            pass
except ApiError as e:
    msg = {429: "Limite di richieste raggiunto, riprova tra un minuto.",
           403: "La tua chiave non ha accesso a questo campionato.",
           401: "Chiave API non valida."}.get(e.args[0], "Errore API.")
    st.error(f"{msg} (codice {e.args[0]})")
    st.stop()
except Exception as e:
    st.error(f"Connessione fallita: {e}")
    st.stop()

# Rendi results disponibile per calibrazione in sidebar (hack: salviamo in sessione)
st.session_state["_results_cache"] = results
model = fit_ratings(results, datetime.now(timezone.utc))
if model is None:
    st.warning("Troppe poche partite giocate per stimare il modello.")
    st.stop()
# Gestione pulsante Calibra (dopo aver caricato results)
# La sidebar è già renderizzata, quindi gestiamo qui: se l'utente ha cliccato, il rerun lo intercetta via flag
# In questa versione la calibrazione vera parte dal pulsante nella sezione Backtest dettagliato sotto.

if not prev_ok:
    st.info("Stagione precedente non disponibile col tuo piano: uso solo quella in corso.")

# ── BACKTEST DETTAGLIATO (main, dopo aver caricato results) ──
# Decodifica n_test
_n_map = {"60": 60, "120": 120, "240": 240, "380": 380, "Tutto": max(60, len(results)-60)}
n_test = _n_map.get(n_test_sel, 60)
_eff_min_kl = min_kl_slider if use_sliders else None
_eff_min_edge = min_edge_slider if use_sliders else None
# Soglie effettive mostrate sempre
if precise and not use_sliders:
    _active_kl, _active_edge, _active_label = 0.045, 0.09, "Modalità Precisa"
elif use_sliders:
    _active_kl, _active_edge, _active_label = min_kl_slider, min_edge_slider, "Slider manuali"
elif precise:
    _active_kl, _active_edge, _active_label = 0.045, 0.09, "Modalità Precisa"
else:
    _active_kl, _active_edge, _active_label = 0.028, 0.06, "Normale"
# Rimuovi la riga duplicata sotto se esiste (verrà gestita)
_eff_min_edge = min_edge_slider if use_sliders else None
# Quote: se toggle ON e non ancora caricate, prova a caricarle ora
if use_odds and st.session_state.odds_map is None:
    try:
        _om, _info = load_odds_csv_for_league(league_name)
        st.session_state.odds_map = _om
        st.session_state.odds_info = _info
    except Exception:
        st.session_state.odds_map = None
        st.session_state.odds_info = "Quote non caricate."
odds_map_eff = st.session_state.odds_map if use_odds else None

bt = None
if run_bt:
    with st.spinner(f"Walk-forward su {n_test} partite in corso... (può richiedere 1-2 minuti)"):
        bt = run_backtest(results, n_test=n_test, stake=stake, odds_map=odds_map_eff, min_kl=_eff_min_kl, min_edge=_eff_min_edge, precise=precise, use_rest=use_rest, use_form=use_form, use_calibration=use_calibration, quoted_only=quoted_only_toggle)
        st.session_state.bt_last = bt
        st.session_state.bt_params = {'n_test_sel': n_test_sel, 'n_test': n_test, 'precise': precise, 'quoted_only': quoted_only_toggle, 'use_calibration': use_calibration, 'league': league_name}
elif st.session_state.bt_last is not None:
    bt = st.session_state.bt_last

# v7.5: metriche ROI solo in Backtest dettagliato, non duplicate in sidebar. In sidebar solo un rimando.
if bt is not None:
    with st.sidebar:
        st.caption(f"Backtest pronto: {bt['n_picks']} pick. Vedi Backtest dettagliato qui sotto per log-loss, ROI, copertura e drawdown.")

# Diagnostica quote (dopo results)
if run_diag:
    with st.spinner("Diagnostica join quote..."):
        try:
            _diag = diagnose_odds_join(results, st.session_state.odds_map, fixtures=fixtures)
            st.session_state["diag_last"] = _diag
            # Anche copertura pick per mercati con quota, dal backtest se disponibile
            if bt is not None:
                st.session_state["diag_last"]["quoted_picks_con_quota"] = bt.get("quoted_n", 0)
                st.session_state["diag_last"]["quoted_pick_totali"] = bt.get("quoted_n", 0)
        except Exception as e:
            st.error(f"Diagnostica fallita: {e}")

# Calibrazione vera (dopo results)
if run_calib:
    with st.spinner("Calibrazione: stimo temperature su 120 partite, verifico sulle 60 successive..."):
        try:
            _sorted = sorted(results, key=lambda r: r[4])
            _cal_block = _sorted[-180:-60]  # 120 per stimare
            _test_block = _sorted[-60:]
            # Raccogli campioni per calibrazione: walk-forward sul blocco calibrazione
            _samples = []
            _dates_cal = sorted({r[4].date() for r in _cal_block})
            for _d in _dates_cal:
                _day = [r for r in _cal_block if r[4].date() == _d]
                _cut = min(r[4] for r in _day)
                _train = [r for r in results if r[4] < _cut]
                _m = fit_ratings(_train, _cut, iters=25)
                if _m is None: continue
                for _h,_a,_gh,_ga,_dt in _day:
                    _pr = predict(_m, _h, _a)
                    _samples.append((_pr["m"], _gh, _ga, _m["base"]))
            _temps = fit_temperatures(_samples)
            st.session_state.calib_temps = _temps
            # Mostra le più estreme
            _sorted_t = sorted(_temps.items(), key=lambda kv: kv[1])
            st.session_state.calib_info = f"Calibrato su {len(_samples)} partite. T più basso (sovrastima corretta): {', '.join([f'{k}={v:.2f}' for k,v in _sorted_t[:3]])}. T più alto (sottostima corretta): {', '.join([f'{k}={v:.2f}' for k,v in _sorted_t[-3:]])}."
            st.success(st.session_state.calib_info)
            st.info("Ora le prossime card useranno le probabilità calibrate per mercato. Ricarica la pagina per applicare a tutte le partite.")
        except Exception as e:
            st.error(f"Calibrazione fallita: {e}")

if run_compare_calib:
    with st.spinner("Confronto calibrazione ON vs OFF sullo stesso periodo..."):
        try:
            _bt_on = run_backtest(results, n_test=n_test, stake=stake, odds_map=odds_map_eff, min_kl=_eff_min_kl, min_edge=_eff_min_edge, precise=precise, use_rest=use_rest, use_form=use_form, use_calibration=True, quoted_only=quoted_only_toggle)
            _bt_off = run_backtest(results, n_test=n_test, stake=stake, odds_map=odds_map_eff, min_kl=_eff_min_kl, min_edge=_eff_min_edge, precise=precise, use_rest=use_rest, use_form=use_form, use_calibration=False, quoted_only=quoted_only_toggle)
            st.session_state["calib_compare"] = {"on": _bt_on, "off": _bt_off}
        except Exception as e:
            st.error(f"Confronto calibrazione fallito: {e}")

if run_tune:
    with st.spinner("Taratura: provo 9 combinazioni su train, verifico su test separato..."):
        try:
            _rows = tune_thresholds(results, n_train=120, n_test=60, stake=stake, odds_map=odds_map_eff)
            st.session_state.tune_rows = _rows
        except Exception as e:
            st.error(f"Taratura fallita: {e}")

if run_compare:
    with st.spinner("Confronto esperimenti su 120 partite (base / +riposo / +forma / entrambi)..."):
        try:
            _base = run_backtest(results, n_test=120, stake=stake, odds_map=None, min_kl=_eff_min_kl, min_edge=_eff_min_edge, precise=False, use_rest=False, use_form=False, use_calibration=use_calibration)
            _rest = run_backtest(results, n_test=120, stake=stake, odds_map=None, min_kl=_eff_min_kl, min_edge=_eff_min_edge, precise=False, use_rest=True, use_form=False, use_calibration=use_calibration)
            _form = run_backtest(results, n_test=120, stake=stake, odds_map=None, min_kl=_eff_min_kl, min_edge=_eff_min_edge, precise=False, use_rest=False, use_form=True, use_calibration=use_calibration)
            _both = run_backtest(results, n_test=120, stake=stake, odds_map=None, min_kl=_eff_min_kl, min_edge=_eff_min_edge, precise=False, use_rest=True, use_form=True, use_calibration=use_calibration)
            st.session_state["compare_rows"] = [
                {"Config": "Base (solo decadimento)", "Log-loss": round(_base["logloss_model"],3), "1X2 %": round(100*_base["acc_1x2"],1), "Pick": _base["n_picks"], "Hit%": round(100*_base["hit_rate"],1) if _base["hit_rate"] else None, "Prob%": round(100*_base["avg_prob"],1) if _base["avg_prob"] else None},
                {"Config": "+ Riposo", "Log-loss": round(_rest["logloss_model"],3), "1X2 %": round(100*_rest["acc_1x2"],1), "Pick": _rest["n_picks"], "Hit%": round(100*_rest["hit_rate"],1) if _rest["hit_rate"] else None, "Prob%": round(100*_rest["avg_prob"],1) if _rest["avg_prob"] else None},
                {"Config": "+ Forma 5", "Log-loss": round(_form["logloss_model"],3), "1X2 %": round(100*_form["acc_1x2"],1), "Pick": _form["n_picks"], "Hit%": round(100*_form["hit_rate"],1) if _form["hit_rate"] else None, "Prob%": round(100*_form["avg_prob"],1) if _form["avg_prob"] else None},
                {"Config": "+ Riposo + Forma", "Log-loss": round(_both["logloss_model"],3), "1X2 %": round(100*_both["acc_1x2"],1), "Pick": _both["n_picks"], "Hit%": round(100*_both["hit_rate"],1) if _both["hit_rate"] else None, "Prob%": round(100*_both["avg_prob"],1) if _both["avg_prob"] else None},
            ]
            st.success("Confronto pronto, vedi sezione Backtest dettagliato qui sotto.")
        except Exception as e:
            st.error(f"Confronto fallito: {e}")

# ── KPI + HERO ──
# v7.6: niente partite già giocate in programma, anche con cache vecchia o risultato già noto.
fixtures = filter_future_fixtures(fixtures, results, datetime.now(timezone.utc))
analyzed = []
_temps = st.session_state.calib_temps
for f in fixtures[:12]:
    res = analyze(model, f["hid"], f["aid"], precise=precise, temps=_temps, min_kl_override=_eff_min_kl, min_edge_override=_eff_min_edge, results_hist=results, ref_date=datetime.now(timezone.utc), use_rest=use_rest, use_form=use_form, quoted_only=quoted_only_toggle)
    analyzed.append((f, res))
n_picks = sum(1 for _, r in analyzed if r["pick"])
n_strong = sum(1 for _, r in analyzed if r["pick"] and r["pick"]["strong"])
avg_xg = (sum(r["lh"] + r["la"] for _, r in analyzed) / max(len(analyzed), 1)) if analyzed else 0

st.html(f"""
<div class="hero">
  <div>
    <h1>⚽ Donny <span style="color:#00e676">v7.8</span></h1>
    <p>{meta['flag']} {html.escape(league_name)} · Rating casa/trasferta separati · Pick con divergenza KL · Probabilità calibrate · Boost 1 + Over 1.5</p>
  </div>
  <div class="hero-badge">✦ {n_picks} PICK · {n_strong} FORTI</div>
</div>
""")

with st.expander("📖 Riconciliazione v7.2 → v7.3 → v7.5: perché i pick sono cambiati (leggere prima di confrontare)"):
        st.markdown("""
**Numeri da riconciliare (Serie A, Precisa ON, calibrazione ON, 10 €):**
- v7.2 Tutto: 160 pick, hit 54% vs 52%, 53 pick "1", 26 Under 1.5.
- v7.3 Tutto: 91 pick, hit 57% vs 46%, 3 pick "1", combo dominanti (2+Over 1.5: 45, 1+Over 1.5: 32). Backtest 60 v7.3: 14 pick "2" (assenti in v7.2).

**Cosa è cambiato esattamente:**
1. **Esclusione Under 1.5 da Precisa (intenzionale, v7.3):** spiega solo -26 pick (160 → 134 attesi). Non spiega il resto.
2. **Calibrazione: passaggio base 0.5 → base reale (intenzionale come fix, effetto collaterale non previsto in ampiezza, v7.3):** in v7.2 `fit_temperatures` prevedeva già la calibrazione verso la base, ma i chiamanti in `run_backtest` e nel confronto calibrazione passavano campioni a 3 elementi `(m, gh, ga)` senza base → la funzione usava `b = 0.5` per tutti i mercati. In v7.3 i chiamanti passano `(m, gh, ga, base_reale)`. Le temperature stimate cambiano per ogni mercato, quindi ogni probabilità calibrata cambia, quindi KL / edge cambiano, quindi il mercato vincente per ogni partita cambia. È questo che spiega il grosso del passaggio 134 → 91, il crollo "1" 53 → 3, l'aumento combo e la comparsa di 14 pick "2" nel backtest 60. **Non è stato ripristinato il comportamento v7.2 perché il comportamento v7.2 era il bug (calibrazione verso 0.5 invece che verso la base vera).** La correzione è documentata qui e la probabilità mostrata in tabella è sempre la calibrata.
3. **Finestra dati "Tutto": INVARIATA.** In v7.2 e v7.3 "Tutto" = `max(60, len(results)-60)` partite analizzate, stesso walk-forward (per ogni partita solo dati precedenti). Non è la finestra a spiegare il cambio.
4. **Chiave squadra nei rating storici: INVARIATA.** Sempre ID football-data.org (`hid`/`aid`), mai nome. Il fix ID→nome in v7.3 tocca solo il join quote, non i rating, non la selezione.
5. **Altre modifiche v7.3 che NON cambiano la selezione:** curva equity solo su pick con quota (cambia ROI/DD visualizzati, non i pick), diagnostica separata storiche/future (cambia solo diagnostica).
6. **v7.4:** correzione "2" con shrinkage più forte (alpha max 0.7, vedi sotto), alias Parma + rimozione anni dai canonical (solo join, non selezione), filtro valore de-vig (solo se inserisci quote reali; non cambia i pick Precisa di default).

**Probabilità mostrata:** in tabella "Prob. media % (calibrata)" è la probabilità **calibrata** (stessa usata per KL/edge e selezione). La grezza è visibile solo nelle card future ("grezza X%"). Se hit 57% vs prob 46% in Tutto v7.3, significa che su quei 91 pick la calibrata media era 46% ma hanno vinto il 57%: i pick sono stati sottostimati in media su quel campione, non che la tabella mostri un'altra probabilità. È un segnale di miscalibrazione su quel campione, non un trucco di visualizzazione.
""")
st.caption(f"Soglie attive: MIN_KL {_active_kl:.3f}, MIN_EDGE {_active_edge:.3f} ({_active_label}) · Calibrazione per mercato: {'ON (backtest)' if use_calibration else 'OFF'} · Quote: {'caricate' if st.session_state.odds_map else 'non caricate'}")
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
        badge = f'<span class="pick {cls}">{tag}{html.escape(pk["label"])} · {pk["prob"]*100:.0f}%</span><span class="odds">quota min {pk["fair_odds"]:.2f} · min margine {1.05/pk["prob"]:.2f} · valore non verificabile finche non inserisci quota reale <span class="edge">· edge +{pk["edge"]*100:.0f}pt</span></span>'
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

# ── REGISTRO TEST DAL VIVO v7.5 (deduplicato, modello congelato) ──
# Registra TUTTI i pick Precisa mostrati, senza eccezioni. Stessa chiave = stesso record, aggiornato.
# Carica da Supabase una sola volta per sessione (se configurato), altrimenti usa sessione + avviso.
if not st.session_state.live_loaded:
    st.session_state.live_loaded = True
    if supabase_configured():
        _loaded, _err = supabase_load()
        if _err is None and _loaded:
            st.session_state.live_picks = _loaded
        elif _err:
            st.session_state["live_load_error"] = _err
# v7.6: marca in modo dichiarato e reversibile eventuali pick registrati a partita già giocata.
# Idempotente: al ricaricamento non ricompaiono duplicati né esclusi nuovi; i record validi (es. 2-5 gennaio 2027) non vengono toccati.
_changed_excluded = live_mark_excluded_past(st.session_state.live_picks, results)
if _changed_excluded and supabase_configured():
    for _ex in _changed_excluded:
        supabase_patch_fields(_ex.get("key"), {"result": _ex.get("result"), "manual_note": _ex.get("manual_note")})
if precise:
    _ignored_existing = False
    for f, res in analyzed:
        pk = res.get("pick")
        if pk and f["dt"] > datetime.now(timezone.utc):
            _rec = live_record_from_pick(f, pk, league_name, precise, _active_kl, _active_edge)
            _merged, _is_new = live_upsert_record(st.session_state.live_picks, _rec)
            # v7.7.1: auto-registrazione INSERT-ONLY. Una riga gia' presente in Supabase
            # non viene mai riscritta al caricamento: quota, bookmaker, provenienza,
            # giocato e risoluzione salvati non possono essere azzerati da qui.
            if supabase_configured() and _is_new:
                _inserted, _ins_err = supabase_insert_ignore(_merged)
                if _ins_err:
                    st.session_state["live_load_error"] = f"Auto-registrazione non salvata: {_ins_err}"
                elif not _inserted:
                    _ignored_existing = True
            elif supabase_configured() and not _is_new:
                pass  # esistente in sessione: nessuna scrittura, merge preserva i campi compilati
            # Compat: tieni anche picks_log legacy per non rompere export vecchi
            _lk = _merged["key"]
            if not any(x.get("_key") == _lk for x in st.session_state.picks_log):
                st.session_state.picks_log.append({"_key": _lk, "Data": f["dt"].astimezone(TZ).strftime("%Y-%m-%d %H:%M"), "Campionato": league_name, "Partita": f"{f['home']} vs {f['away']}", "Mercato": pk["label"], "Prob grezza %": round(100*pk.get("prob_raw", pk["prob"]),1), "Prob calibrata %": round(100*pk["prob"],1), "Quota minima": round(pk["fair_odds"],2), "Quota reale": None, "Risultato": "In attesa", "Profitto €": None, "fixture_id": f["id"]})

    if supabase_configured() and _ignored_existing:
        # La riga esisteva gia' in Supabase ma non in sessione: rileggi il registro
        # cosi' dashboard e quote mostrano la fonte vera, non la copia vuota locale.
        _reloaded, _rel_err = supabase_load()
        if _rel_err is None and _reloaded:
            st.session_state.live_picks = _reloaded

# ── BACKTEST DETTAGLIATO (main) ──
if bt is not None:
    st.divider()
    st.markdown("### 🧪 Backtest dettagliato")
    _bp = st.session_state.get("bt_params") or {}
    _bp_lab = _bp.get("n_test_sel", n_test_sel)
    _bp_prec = "Precisa ON" if _bp.get("precise", precise) else "Precisa OFF"
    st.caption(f"Questi numeri si riferiscono al backtest eseguito con: finestra {_bp_lab} (n={bt.get('n_analyzed','?')}), {_bp_prec}, campionato {_bp.get('league', league_name)}. Se hai cambiato la selezione in sidebar senza rieseguire, i numeri NON sono aggiornati: premi Esegui backtest. Partite analizzate: {bt.get('n_analyzed','?')} · Intervallo date: {bt.get('date_min','?')} → {bt.get('date_max','?')} · Tutto = {len(results)-60} partite (tutte meno le ultime 60 usate per calibrazione walk-forward) · Probabilita mostrata: {bt.get('prob_label','calibrata')} · Selezione pick: probabilita CALIBRATA, non grezza.")
    cA, cB, cC, cD = st.columns(4)
    with cA: st.metric("Log-loss 1X2", f"{bt['logloss_model']:.3f}", f"{bt['logloss_model']-bt['logloss_base']:+.3f} vs media", delta_color="inverse")
    with cB: st.metric("1X2 azzeccato", f"{bt['acc_1x2']*100:.0f}%")
    with cC: st.metric(f"Pick vinti ({bt['n_picks']})", f"{bt['hit_rate']*100:.0f}%" if bt['hit_rate'] is not None else "—", f"prob. media {bt['avg_prob']*100:.0f}%" if bt['avg_prob'] is not None else "")
    with cD:
        if bt["roi"] is not None:
            st.metric("ROI (quote reali)", f"{bt['roi']:.1f}%", f"Profitto {bt['profit']:.2f} €")
        else:
            st.metric("ROI", "n/d", "Quote reali non disponibili per questi mercati")
    st.markdown(f"**Soglie attive:** MIN_KL {_active_kl:.3f}, MIN_EDGE {_active_edge:.3f} ({_active_label}) · **Copertura quote:** ROI calcolato su {bt['n_with_odds']} pick su {bt['n_picks']} totali ({bt['odds_coverage']:.0f}% copertura)")
    cDD1, cDD2, cDD3 = st.columns(3)
    with cDD1: st.metric("Drawdown massimo", f"{bt.get('max_drawdown',0):.2f} €", f"{bt.get('max_drawdown_pct',0):.1f}% su capitale 1000 €")
    with cDD2: st.metric("Sconfitte consecutive max", f"{bt.get('max_losing_streak',0)}")
    with cDD3: st.metric("Capitale simulato finale", f"{1000+bt['profit']:.2f} €", f"partenza 1000 €")
    st.caption(f"Puntata fissa {stake:.0f} € a pick. ROI calcolato solo su {bt['n_with_odds']} pick con quota reale in CSV ({bt['odds_coverage']:.0f}% copertura). Altri mercati: profitto non inventato, mostrato come n/d. CLV: non disponibile con football-data.co.uk (serve quota apertura + chiusura Pinnacle).")
    st.dataframe(bt["by_market"], hide_index=True, use_container_width=True)
    # ROI parallelo sui mercati con quota (sempre mostrato, anche se il pick è combo/O45)
    # v7.5: avviso campione piccolo
    if bt.get("n_with_odds", 0) < 30:
        st.warning(f"⚠️ Campione piccolo: ROI non significativo — ROI principale calcolato su soli {bt.get('n_with_odds',0)} pick con quota (<30). Dai più peso alla simulazione parallela qui sotto (n maggiore) e alla tabella sensibilità filtro valore.")
        st.caption("La simulazione parallela è evidenziata perché ha più pick con quota rispetto al ROI principale.")
    # v7.5: tabella sensibilità filtro valore + split-half
    if bt.get("value_sensitivity"):
        st.markdown("#### 🎯 Filtro valore contro quote reali — tabella di sensibilità (simulazione parallela 1X2 + O/U 2.5)")
        st.caption("Edge valore = probabilità calibrata − probabilità implicita de-vig (1X2: normalizza 1/quota dei 3 segni; O/U 2.5: normalizza la coppia). EV = p × quota − 1. L'edge KL NON è edge contro il bookmaker e non viene mai presentato come tale. n pick sempre visibile accanto a ogni ROI. Default proposto edge ≥ 0.05, dichiarato come ipotesi da validare, non come ottimo dimostrato.")
        st.dataframe(bt["value_sensitivity"], hide_index=True, use_container_width=True)
        _sh = bt.get("value_split_half", {}) or {}
        if _sh:
            st.markdown("##### Split-half: scelta soglia su prima metà, valutazione su seconda metà (mai usata per scegliere)")
            st.caption(f"Prima metà cronologica: {_sh.get('half_n','?')} partite per scegliere la soglia (miglior ROI con n≥5 tra 0.03/0.05/0.08). Seconda metà: {_sh.get('second_n','?')} partite mai usate per scegliere. Scegliere la soglia migliore sullo stesso backtest è in-sample: il numero che conta è il ROI OOS qui sotto, non il miglior ROI in-sample.")
            st.caption(f"Soglia scelta in-sample: {_sh.get('chosen_label','?')} · ROI in-sample della soglia scelta: {_sh.get('chosen_in_sample_roi','?')}%")
            if _sh.get("in_sample_rows"):
                st.dataframe(_sh["in_sample_rows"], hide_index=True, use_container_width=True)
            _oos = _sh.get("oos_chosen", {}) or {}
            st.caption(f"Valutazione OOS con soglia scelta ({_sh.get('chosen_label','?')}): n={_oos.get('n','?')}, Hit%={_oos.get('hit_pct','?')}%, ROI={_oos.get('roi_pct','?')}%, Profitto={_oos.get('profit','?')} €, Drawdown={_oos.get('drawdown','?')} €. Se OOS è molto peggio di in-sample, la soglia era overfitting.")
            if _sh.get("oos_all"):
                st.caption("OOS per tutte le soglie (trasparenza):")
                st.dataframe(_sh["oos_all"], hide_index=True, use_container_width=True)
    st.markdown("#### 💶 ROI parallelo — simulazione separata sui mercati con quota (1X2 + O/U 2.5)")
    st.caption("Attenzione: questo è una SIMULAZIONE SEPARATA, non il sottoinsieme dei pick reali. Per ogni partita, se Donny segnala 1X2 / O-U 2.5 come alternativa forte con soglie Precisa, simula una puntata lì. Il ROI principale qui sopra è invece il SOTTOINSIEME dei pick reali con quota (solo pick con quota).")
    if bt.get("quoted_n", 0):
        _q_hit = 100*bt["quoted_hit_rate"] if bt.get("quoted_hit_rate") is not None else 0
        st.caption(f"Se invece di puntare sul pick scelto (combo/O45/...) avessi puntato sui mercati con quota quando Donny li segnalava come pick/alternativa forte: {bt['quoted_n']} pick paralleli, vinti {bt['quoted_w']} ({_q_hit:.1f}%), profitto {bt['quoted_profit']:.2f} €, ROI {bt['quoted_roi']:.1f}%." if bt.get("quoted_roi") is not None else f"Pick paralleli con quota: {bt['quoted_n']}, profitto {bt['quoted_profit']:.2f} €.")
        if bt.get("quoted_equity"):
            import pandas as _pdq
            _eqq = _pdq.DataFrame(bt["quoted_equity"])
            _eqq["date"] = _pdq.to_datetime(_eqq["date"])
            st.line_chart(_eqq.set_index("date")["cum_profit"], height=140)
    else:
        st.caption("Nessun pick parallelo sui mercati con quota in questo periodo: Donny non ha segnalato 1X2 / O-U 2.5 come pick o alternativa forte con soglie Precisa.")
    st.caption(f"Copertura quote — su tutti i pick: ROI calcolato su {bt['n_with_odds']} pick su {bt['n_picks']} totali ({bt['odds_coverage']:.0f}% copertura). Copertura sui soli pick in mercati con quota disponibile (1/X/2, O/U 2.5): {bt.get('quoted_with_odds',0)} su {bt.get('quoted_total_picks',0)} ({bt.get('coverage_quoted_markets',0):.0f}%). ROI = profitto / (n pick con quota x puntata). Profitto, capitale finale, drawdown e streak sono calcolati sulla curva cronologica dei soli pick con quota.")
    if bt.get("equity"):
        import pandas as _pd
        _eq = _pd.DataFrame(bt["equity"])
        _eq["date"] = _pd.to_datetime(_eq["date"])
        st.line_chart(_eq.set_index("date")["cum_profit"], height=180)
        st.caption("Curva del capitale: profitto cumulato a puntata fissa. Se scende molto sotto il picco, guarda Drawdown massimo.")
    st.caption("Se Hit% è molto sotto Prob. media%, il modello è sovrastimato su quei mercati: usa Calibrazione per mercato o alza MIN_KL / MIN_EDGE.")

# Diagnostica quote — mostra solo se richiesta
    # v7.5: statistiche segno "2" per dimensione (bottone: 4 backtest separati, può richiedere 1-2 minuti)
    st.markdown("#### 2️⃣ Statistiche segno \"2\" per dimensione di backtest")
    st.caption("Correzione v7.5: shrinkage più forte per \"2\" (alpha max 0.7 in calibrazione, walk-forward: solo dati precedenti a ogni partita). Se la sovrastima si conferma su campioni più grandi, la correzione resta; non escludiamo \"2\" da Precisa in v7.5 perché la correzione è già applicata e va verificata. Se dopo la correzione lo scarto resta < -10pt su 240/Tutto, in v7.5 escluderemo \"2\" da Precisa con avviso come Under 1.5.")
    if st.button("📊 Calcola statistiche \"2\" per 60 / 120 / 240 / Tutto", key="stats_2_btn"):
        with st.spinner("Calcolo 4 backtest per statistiche \"2\" (può richiedere 1-2 minuti)..."):
            try:
                _rows2 = stats_2_by_size(results, odds_map_eff, stake, precise, use_calibration, _eff_min_kl, _eff_min_edge, use_rest, use_form, quoted_only_toggle)
                st.session_state["stats_2_rows"] = _rows2
            except Exception as e:
                st.error(f"Statistiche 2 fallite: {e}")
    if st.session_state.get("stats_2_rows"):
        st.dataframe(st.session_state["stats_2_rows"], hide_index=True, use_container_width=True)
        st.caption("Come leggere: se Hit% è molto sotto Prob. media% su 240/Tutto (scarto < -10pt), la sovrastima è sistematica, non rumore su 60. In v7.5 la calibrazione per \"2\" è già più conservativa (alpha max 0.7).")
if st.session_state.get("diag_last"):
    st.divider()
    st.markdown("### 🔍 Diagnostica quote — join modello ↔ CSV (v7.5)")
    _d = st.session_state["diag_last"]
    # Compatibilità: v7.2 usava total_model, v7.5 usa total_storiche
    _tot = _d.get("total_storiche", _d.get("total_model", 0))
    _match = _d.get("matched", 0)
    _rate = _d.get("match_rate_pct", 0)
    c1, c2, c3, c4 = st.columns(4)
    with c1: st.metric("Storiche totali", _tot)
    with c2: st.metric("Abbinate nel CSV", _match)
    with c3: st.metric("Tasso sulle storiche", f"{_rate}%")
    with c4: st.metric("ID risolti / non risolti", f"{_d.get('id_resolved','?')} / {_d.get('id_unresolved','?')}")
    st.caption(f"Future escluse dal tasso: {_d.get('n_fixtures_future_escluse',0)} (le future non hanno quote nel CSV e non devono abbassare il tasso). Fallback solo-casa univoco: {_d.get('home_only_count',0)}, fuzzy ≥0.90 univoco: {_d.get('fuzzy_count',0)}.")
    if _rate >= 90:
        st.success("Join OK: ≥90% sulle storiche. Nessun 'id:NNN' tra i nomi.")
    elif _rate >= 70:
        st.warning("Join parziale (70-90%): controlla gli esempi non abbinati qui sotto.")
    else:
        st.error("Join rotto: <70% abbinato. Controlla normalizzazione nomi e formato date negli esempi qui sotto.")
    if _d.get("matched_examples"):
        st.caption("5 esempi di join riusciti — nomi e quote reali:")
        st.dataframe(_d["matched_examples"], hide_index=True, use_container_width=True)
    if _d.get("unmatched_examples"):
        _ut = _d.get("unmatched_total", len(_d.get("unmatched_examples", [])))
        st.caption(f"Prime 10 di {_ut} partite NON abbinate — nomi esatti da entrambe le fonti (mai 'id:NNN'):")
        st.dataframe(_d["unmatched_examples"], hide_index=True, use_container_width=True)
    else:
        st.caption("Nessun esempio non abbinato nei primi 10.")
    if _d.get("unmatched_model_names"):
        st.caption(f"Nomi modello non abbinati (canonical): {', '.join(_d['unmatched_model_names'][:20])}")
    if _d.get("unmatched_csv_names"):
        st.caption(f"Nomi CSV non visti nel modello (canonical, per alias mancanti): {', '.join(_d['unmatched_csv_names'][:20])}")
    st.caption("Come leggere: 'Casa API (esatto)' è il nome da football-data.org (ID→nome via /teams + payload partite + fallback). 'Casa canonical' è dopo normalizzazione. Se canonical API ≠ canonical CSV, la tabella alias va corretta.")

# Confronto calibrazione ON vs OFF
if st.session_state.get("calib_compare"):
    st.divider()
    st.markdown("### 📐 Confronto calibrazione ON vs OFF (stesso periodo, stesse soglie)")
    _cc = st.session_state["calib_compare"]
    _on, _off = _cc["on"], _cc["off"]
    _rows_cc = [
        {"Config": "Calibrazione OFF (solo shrink)", "Log-loss": round(_off["logloss_model"],3), "Pick": _off["n_picks"], "Hit%": round(100*_off["hit_rate"],1) if _off["hit_rate"] is not None else None, "Prob%": round(100*_off["avg_prob"],1) if _off["avg_prob"] is not None else None, "Scarto Hit-Prob": round(100*(_off["hit_rate"]-_off["avg_prob"]),1) if _off["hit_rate"] is not None and _off["avg_prob"] is not None else None, "ROI%": _off["roi"]},
        {"Config": "Calibrazione ON (verso base)", "Log-loss": round(_on["logloss_model"],3), "Pick": _on["n_picks"], "Hit%": round(100*_on["hit_rate"],1) if _on["hit_rate"] is not None else None, "Prob%": round(100*_on["avg_prob"],1) if _on["avg_prob"] is not None else None, "Scarto Hit-Prob": round(100*(_on["hit_rate"]-_on["avg_prob"]),1) if _on["hit_rate"] is not None and _on["avg_prob"] is not None else None, "ROI%": _on["roi"]},
    ]
    st.dataframe(_rows_cc, hide_index=True, use_container_width=True)
    st.caption("La calibrazione è buona se lo scarto Hit-Prob si avvicina a 0 e il log-loss non peggiora. Se con ON lo scarto si allontana, la calibrazione è da disattivare (toggle OFF).")

if st.session_state.get("compare_rows"):
    st.divider()
    st.markdown("### 🧬 Confronto esperimenti (stesso periodo, 120 partite)")
    st.dataframe(st.session_state["compare_rows"], hide_index=True, use_container_width=True)
    st.caption("Se +Riposo o +Forma peggiorano log-loss o allontanano Hit% da Prob%, lasciali OFF. In v7.5 sono OFF di default proprio per questo: li attivi solo se il tuo confronto li promuove.")

if st.session_state.tune_rows:
    st.divider()
    st.markdown("### 🎯 Taratura soglie — verifica out-of-sample")
    st.caption("Griglia provata su 120 partite (train), verificata sulle 60 successive (test). Non applicata in automatico.")
    st.dataframe(st.session_state.tune_rows, hide_index=True, use_container_width=True)
    # Consiglio: miglior ROI test con almeno 15 pick, altrimenti miglior Hit%
    _rows = st.session_state.tune_rows
    _valid = [r for r in _rows if r.get("Pick test (OOS)") and r["Pick test (OOS)"] >= 10 and r.get("ROI% test") is not None]
    if _valid:
        _best = max(_valid, key=lambda r: (r["ROI% test"] or -999))
        st.success(f"Consigliata fuori campione: MIN_KL={_best['MIN_KL']} · MIN_EDGE={_best['MIN_EDGE']} → Pick test {_best['Pick test (OOS)']}, Hit% {_best['Hit% test']}%, ROI% {_best['ROI% test']}%. Non applicata: sposta tu gli slider in sidebar a questi valori se vuoi.")
    else:
        st.info("Nessuna combinazione con abbastanza pick e ROI nel test. Tieni i default v6.2 (0.028 / 0.06).")
    st.caption("Attenzione: con 60 partite di test il campione è piccolo. Una combinazione che vince di poco può essere rumore. Preferisci quella stabile su 120+ partite.")

# ── QUOTA REALE MANUALE + MISTA ──
st.divider()
st.markdown("### 💶 Quota reale + probabilità mista")
st.caption("Per le partite future football-data.co.uk NON ha quote (solo storico). Qui puoi inserire tu la quota reale del bookmaker per un pick e Donny calcola scarto e probabilità mista. Quote 1X2 / Over 2.5 future da fonte gratuita affidabile senza chiave non esistono: l'alternativa è The Odds API (500 chiamate/mese gratis con chiave) o inserimento manuale.")
if analyzed:
    _opts = [f"{f['home']} vs {f['away']} — {r['pick']['label'] if r['pick'] else 'NO BET'}" for f, r in analyzed]
    _sel = st.selectbox("Scegli partita / pick", _opts, key="manual_pick_sel")
    _idx = _opts.index(_sel)
    _f, _r = analyzed[_idx]
    _pk = _r.get("pick")
    if _pk:
        # v7.6: campo vuoto di default, chiave per pick (niente valori ereditati da altri pick), salvataggio bloccato se vuoto o ≤ 1,00.
        _quota_reale = st.number_input(f"Quota reale per {_pk['label']} ({_f['home']} vs {_f['away']})", min_value=0.0, max_value=100.0, value=None, step=0.01, placeholder="Inserisci la quota reale trovata", key=f"manual_odds_{_f['id']}_{_pk['key']}")
        if _quota_reale is None or _quota_reale <= 1.00:
            st.info("Inserisci la quota reale trovata (maggiore di 1,00) per vedere scarto e probabilità mista e per poterla salvare. Il campo parte vuoto apposta.")
        else:
            _p_mercato = 1/_quota_reale
            _gap_pp = (_pk["prob"] - _p_mercato)*100
            _trust = 0.5
            if bt is not None and bt.get("logloss_model") is not None:
                _trust = 0.5 + max(min((bt["logloss_base"]-bt["logloss_model"])/0.4, 0.3), -0.3)
            _p_mista = mixed_prob(_pk["prob"], _p_mercato, _trust)
            c1, c2, c3 = st.columns(3)
            with c1: st.metric("Donny calibrata", f"{_pk['prob']*100:.1f}%", f"grezza {_pk.get('prob_raw', _pk['prob'])*100:.1f}%")
            with c2: st.metric("Mercato implicita (senza margine)", f"{_p_mercato*100:.1f}%", f"Scarto {_gap_pp:+.1f} pt")
            with c3: st.metric("Mista (trust %.2f)" % _trust, f"{_p_mista*100:.1f}%", "vedi GUIDA per formula")
            st.caption(f"Scarto = Donny − mercato. Pick segnalato solo se scarto > MIN_EDGE ({min_edge_slider*100:.0f} pt in slider). Mista = trust × Donny + (1−trust) × mercato. Trust = 0.5 + (logloss_base − logloss_model)/0.4, limitato a [0.2, 0.8]. Se Donny batte la base, trust sale.")
        if st.button("Salva quota reale nel registro test dal vivo", key="save_manual_odds"):
            _err_manual = validate_odds_input(_quota_reale)
            if _err_manual:
                st.error(_err_manual)
            else:
                import datetime as _dt2
                _now2 = _dt2.datetime.now(_dt2.timezone.utc).isoformat()
                for _row in st.session_state.live_picks:
                    if _row.get("key") == f"{_f['id']}_{_pk['key']}":
                        _hist = list(_row.get("odds_history") or [])
                        if _row.get("odds_real") is not None:
                            _hist.append({"quota_precedente": _row.get("odds_real"), "timestamp": _row.get("odds_inserted_at"), "tipo": "quota_reale"})
                        _row["odds_history"] = _hist
                        _full_prev = {k: _row.get(k) for k in ("full_odds_1","full_odds_X","full_odds_2","full_odds_O25","full_odds_U25")}
                        live_compute_odds_fields(_row, _row.get("bookmaker") or "", _quota_reale, None, None, _now2, _f["dt"].astimezone(_dt2.timezone.utc).isoformat())
                        for _k, _v in _full_prev.items():
                            if _v and not _row.get(_k):
                                _row[_k] = _v
                        _recompute_market_fields(_row)
                        _row["odds_source"] = "manual"; _row["odds_bookmaker"] = _row.get("bookmaker") or ""; _row["odds_fetched_at"] = _now2
                        if supabase_configured():
                            _conf, _verr = persist_records_verified([_row], REAL_ODDS_FIELDS + ["odds_history"], verify_fields=REAL_ODDS_FIELDS)
                            if _row.get("key") in _conf:
                                st.session_state["live_flash"] = ("success", "Quota manuale salvata e confermata dalla rilettura Supabase (con timestamp e marcatura tardiva se dopo calcio d'inizio).")
                                _reloaded, _rel_err = supabase_load()
                                if _rel_err is None and _reloaded:
                                    st.session_state.live_picks = _reloaded
                            else:
                                st.session_state["live_flash"] = ("error", "Quota manuale NON confermata in Supabase: " + " | ".join(_verr or ["verifica fallita"]) + " Non dichiararla salvata; controlla policy UPDATE RLS nella GUIDA.")
                        else:
                            st.session_state["live_flash"] = ("error", "Quota solo in sessione (persistenza non configurata): NON salvata. Esporta CSV come backup.")
                        break
        # v7.5: filtro valore dal vivo con de-vig (solo se inserisci quote reali complete)
        st.markdown("#### 🎯 Filtro valore dal vivo (de-vig) — solo se inserisci quote reali complete")
        st.caption("Per 1X2 inserisci le 3 quote; per Over/Under 2.5 inserisci la coppia. Probabilità implicita de-vig: normalizza 1/quota a somma 1. Edge valore = calibrata − implicita de-vig. EV = p × quota − 1. Mostra VALORE solo se edge ≥ 0.03 e calibrata ≥ 0.40. Default proposto edge ≥ 0.05 come ipotesi da validare, non ottimo dimostrato. Se il pick è combo, il valore è non verificabile (nessuna quota CSV).")
        if _pk:
            _pk_key = _pk.get("key")
            if _pk_key in ("1","X","2"):
                _q1 = st.number_input("Quota 1 (reale)", min_value=0.0, max_value=100.0, value=None, step=0.01, placeholder="Vuota finché non la inserisci", key=f"live_q1_{_f['id']}")
                _qx = st.number_input("Quota X (reale)", min_value=0.0, max_value=100.0, value=None, step=0.01, placeholder="Vuota finché non la inserisci", key=f"live_qx_{_f['id']}")
                _q2 = st.number_input("Quota 2 (reale)", min_value=0.0, max_value=100.0, value=None, step=0.01, placeholder="Vuota finché non la inserisci", key=f"live_q2_{_f['id']}")
                _dev = devig_probs([_q1, _qx, _q2]) if all(v is not None and v > 1.00 for v in (_q1, _qx, _q2)) else None
                if not _dev:
                    st.info("Inserisci tutte e tre le quote reali (ciascuna maggiore di 1,00) per il calcolo de-vig. I campi partono vuoti.")
                if _dev:
                    _imp = {"1": _dev[0], "X": _dev[1], "2": _dev[2]}[_pk_key]
                    _qsel = {"1": _q1, "X": _qx, "2": _q2}[_pk_key]
                    _edge_live, _ev_live = _pk["prob"] - _imp, _pk["prob"]*_qsel - 1.0
                    cL1, cL2, cL3 = st.columns(3)
                    with cL1: st.metric("Implicita de-vig", f"{_imp*100:.1f}%")
                    with cL2: st.metric("Edge valore", f"{_edge_live*100:+.1f} pt", f"EV {_ev_live*100:+.1f}%")
                    with cL3: st.metric("Calibrata", f"{_pk['prob']*100:.1f}%")
                    if _edge_live >= 0.03 and _pk["prob"] >= 0.40:
                        st.success(f"✅ VALORE: edge {_edge_live*100:+.1f} pt, EV {_ev_live*100:+.1f}%. Default proposto 0.05: {'soddisfatto' if _edge_live >= 0.05 else 'non soddisfatto (sopra 0.03 ma sotto 0.05)'}")
                    else:
                        st.info(f"Nessun valore con filtro edge ≥ 0.03 e calibrata ≥ 0.40 (edge {_edge_live*100:+.1f} pt, calibrata {_pk['prob']*100:.1f}%).")
            elif _pk_key in ("O25","U25"):
                _qo = st.number_input("Quota Over 2.5 (reale)", min_value=0.0, max_value=100.0, value=None, step=0.01, placeholder="Vuota finché non la inserisci", key=f"live_qo_{_f['id']}")
                _qu = st.number_input("Quota Under 2.5 (reale)", min_value=0.0, max_value=100.0, value=None, step=0.01, placeholder="Vuota finché non la inserisci", key=f"live_qu_{_f['id']}")
                _dev2 = devig_probs([_qo, _qu]) if all(v is not None and v > 1.00 for v in (_qo, _qu)) else None
                if not _dev2:
                    st.info("Inserisci entrambe le quote reali Over/Under 2.5 (ciascuna maggiore di 1,00) per il calcolo de-vig. I campi partono vuoti.")
                if _dev2:
                    _imp2 = _dev2[0] if _pk_key == "O25" else _dev2[1]
                    _qsel2 = _qo if _pk_key == "O25" else _qu
                    _edge2, _ev2 = _pk["prob"] - _imp2, _pk["prob"]*_qsel2 - 1.0
                    cL1, cL2, cL3 = st.columns(3)
                    with cL1: st.metric("Implicita de-vig", f"{_imp2*100:.1f}%")
                    with cL2: st.metric("Edge valore", f"{_edge2*100:+.1f} pt", f"EV {_ev2*100:+.1f}%")
                    with cL3: st.metric("Calibrata", f"{_pk['prob']*100:.1f}%")
                    if _edge2 >= 0.03 and _pk["prob"] >= 0.40:
                        st.success(f"✅ VALORE: edge {_edge2*100:+.1f} pt, EV {_ev2*100:+.1f}%. Default proposto 0.05: {'soddisfatto' if _edge2 >= 0.05 else 'non soddisfatto'}")
                    else:
                        st.info(f"Nessun valore con filtro edge ≥ 0.03 e calibrata ≥ 0.40 (edge {_edge2*100:+.1f} pt, calibrata {_pk['prob']*100:.1f}%).")
            else:
                _mq = min_odds_with_margin(_pk["prob"], 1.05)
                st.info(f"Valore non verificabile (nessuna quota CSV) per mercato combo {_pk['label']}. Quota minima con margine per avere EV con margine 5%: { _mq:.2f} (quota ≥ 1.05 / p, p = {_pk['prob']*100:.1f}%). Quota di pareggio senza margine: {1/_pk['prob']:.2f}. Non presentare mai l'edge KL come edge contro il bookmaker.")
    else:
        st.info("Questa partita è NO BET, nessuna quota da confrontare.")

# ── TEST DAL VIVO v7.5 ──
st.divider()
st.markdown("### 🧪 Test dal vivo (forward test) — modello congelato, app v7.8")
st.caption("Obiettivo dichiarato: almeno 100 pick con quota inserita prima del calcio d'inizio prima di trarre conclusioni sul ROI. Modello, selezione mercati, soglie Precisa (0.045 / 0.090), calibrazione ed esclusione Under 1.5 restano congelati durante il test. Se in futuro cambierà il modello, dovrà partire una nuova coorte di test separata.")
# Avviso persistenza
if supabase_configured():
    st.success("✅ Registro persistente: Supabase configurato. I pick sopravvivono a riavvii e ricaricamenti.")
    if st.session_state.get("live_load_error"):
        st.warning(f"Caricamento da Supabase fallito: {st.session_state.get('live_load_error')}. Uso sessione locale: esporta CSV come backup.")
else:
    st.error("⚠️ REGISTRO NON PERSISTENTE: persistenza non configurata — i dati andranno persi al riavvio / ricaricamento. Configura Supabase nei Secrets (vedi GUIDA v7.8 qui sotto) oppure esporta il CSV dopo ogni sessione e reimportalo all'avvio. L'app NON finge di salvare.")
# Risoluzione automatica dai risultati API
if st.button("🔄 Risolvi pick conclusi dai risultati API", key="resolve_live"):
    _before_res = {r.get("key"): r.get("result") for r in st.session_state.live_picks}
    _n = live_resolve_from_results(st.session_state.live_picks, results)
    _changed_res = [r for r in st.session_state.live_picks if _before_res.get(r.get("key")) != r.get("result")]
    if supabase_configured() and _changed_res:
        _conf, _verr = persist_records_verified(_changed_res, ["result", "score", "resolved_at"])
        if len(_conf) == len(_changed_res):
            st.session_state["live_flash"] = ("success", f"Risolti ora: {_n}, confermati dalla rilettura Supabase. I pick risolti restano nel registro e non vengono riscritti.")
            _reloaded, _rel_err = supabase_load()
            if _rel_err is None and _reloaded:
                st.session_state.live_picks = _reloaded
        else:
            st.session_state["live_flash"] = ("error", f"Risoluzione NON confermata in Supabase per {len(_changed_res) - len(_conf)} pick: " + " | ".join(_verr or ["verifica fallita"]))
    else:
        st.session_state["live_flash"] = ("success", f"Risolti ora: {_n}.")
    st.rerun()
# --- v7.7 Quote automatiche The Odds API (solo su pulsante esplicito) ---
_flash = st.session_state.pop("live_flash", None)
if _flash:
    _fk, _fm = _flash
    (st.success if _fk == "success" else st.error)(_fm)
st.markdown("#### 🤖 Quote automatiche da The Odds API")
st.caption(f"Riferimento fisso dichiarato prima: bookmaker in priorità {', '.join(ODDS_BOOKMAKER_PRIORITY)} (primo che offre l'esito, fallback per esito, mai la quota migliore tra tutti). Regioni {ODDS_REGIONS}, quote decimali. Copertura 5 campionati: " + " · ".join([f"{_lg} → {_sk}" for _lg, _sk in ODDS_SPORT_KEYS.items()]) + f". Una chiamata bulk per campionato con pick vuoti da compilare, mercati aggiuntivi per-evento solo dove servono, limite sicurezza: massimo {ODDS_MAX_EVENT_CALLS_PER_CLICK} chiamate per-evento per clic. Nessuna chiamata automatica al caricamento: solo con i pulsanti qui sotto. Le combo restano da inserire a mano. Le quote automatiche servono a misurare il modello, non garantiscono valore né profitti. Controllo scrivibilita Supabase prima delle chiamate API e compilati dichiarati solo dopo rilettura di verifica da Supabase.")
_odds_key_present = bool(odds_api_key())
if _odds_key_present:
    st.success("Quote automatiche configurate: ODDS_API_KEY presente nei Secrets (chiave non mostrata).")
else:
    st.info("Quote automatiche non configurate: aggiungi ODDS_API_KEY nei Secrets di Streamlit Cloud per attivarle. L'inserimento manuale resta disponibile.")
def _auto_odds_candidate_sample(_mode):
    import datetime as _dtc
    _nowc = _dtc.datetime.now(_dtc.timezone.utc)
    for _r in st.session_state.live_picks:
        if _r.get("result") != "In attesa" or odds_sport_key_for_league(_r.get("league")) is None:
            continue
        if _odds_is_combo(_r) or _odds_needed_api_market(_r.get("market_key")) is None:
            continue
        _kick = _parse_iso(_r.get("match_datetime"))
        if _kick is None:
            continue
        if _mode == "real" and not _r.get("odds_real") and _kick > _nowc:
            return _r
        if _mode == "closing" and not _r.get("closing_odds") and _nowc < _kick <= _nowc + _dtc.timedelta(hours=ODDS_CLOSING_WINDOW_HOURS):
            return _r
    return None

def _run_auto_odds(_mode):
    # v7.7.1: controlli PRIMA di consumare crediti API.
    if supabase_configured():
        _cols_ready = supabase_auto_columns_ready()
        if _cols_ready is False:
            st.session_state["odds_last_report"] = {"mode": _mode, "filled": [], "filled_unconfirmed": [], "unmatched": [], "combo_manual": [], "skipped": [], "credits": {}, "calls": 0,
                "errors": ["Colonne provenienza mancanti in Supabase: nessuna chiamata API fatta, nessun credito consumato, nessuna quota scritta. Esegui lo SQL colonne nella GUIDA, poi riprova."], "show_columns_sql": True}
            st.rerun(); return
        _sample = _auto_odds_candidate_sample(_mode)
        if _sample is not None:
            _wok, _werr = supabase_writable_preflight(_sample, mode=_mode)
            if not _wok:
                st.session_state["odds_last_report"] = {"mode": _mode, "filled": [], "filled_unconfirmed": [], "unmatched": [], "combo_manual": [], "skipped": [], "credits": {}, "calls": 0,
                    "errors": [f"Scrittura Supabase non possibile ({_werr}): nessuna chiamata API fatta, nessun credito consumato. Probabile policy UPDATE RLS mancante per anon: esegui lo SQL policy qui sotto in Supabase, poi riprova."], "show_rls_sql": True}
                st.rerun(); return
    _rep = update_auto_odds(st.session_state.live_picks, mode=_mode)
    _rep["filled_unconfirmed"] = []
    if _rep["changed"] and supabase_configured():
        _fields = REAL_ODDS_FIELDS if _mode == "real" else CLOSING_ODDS_FIELDS
        _confirmed, _save_errors = persist_records_verified(_rep["changed"], _fields)
        # "compilati" = solo righe confermate dalla rilettura Supabase.
        _filled_by_key = {}
        for (_lab, _det), _r in zip(_rep["filled"], _rep["changed"]):
            _filled_by_key[_r.get("key")] = (_lab, _det)
        _rep["filled"] = [_filled_by_key[k] for k in _filled_by_key if k in _confirmed]
        _rep["filled_unconfirmed"] = [_filled_by_key[k] for k in _filled_by_key if k not in _confirmed]
        if _save_errors:
            _rep["errors"] = list(_rep.get("errors") or []) + [
                "Salvataggio Supabase NON confermato per alcune quote: " + " | ".join(sorted(set(_save_errors))),
                f"Crediti The Odds API consumati in questo clic: chiamate {_rep.get('calls', 0)}, rimasti {(_rep.get('credits') or {}).get('remaining', 'n/d')}, usati {(_rep.get('credits') or {}).get('used', 'n/d')}. Le quote non confermate NON sono dichiarate salvate.",
            ]
            _rep["show_rls_sql"] = True
        # Registro e dashboard riletti da Supabase dopo la scrittura.
        _reloaded, _rel_err = supabase_load()
        if _rel_err is None and _reloaded:
            st.session_state.live_picks = _reloaded
        elif _rel_err:
            _rep["errors"] = list(_rep.get("errors") or []) + [f"Rilettura registro da Supabase fallita: {_rel_err}"]
    elif _rep["changed"] and not supabase_configured():
        _rep["filled_unconfirmed"] = list(_rep["filled"]); _rep["filled"] = []
        _rep["errors"] = list(_rep.get("errors") or []) + ["Persistenza non configurata: quote solo in sessione, NON salvate. Esporta CSV come backup."]
    st.session_state["odds_last_report"] = _rep
    st.rerun()
_cOA, _cOB = st.columns(2)
with _cOA:
    if st.button("Aggiorna quote automatiche", key="odds_update_real", disabled=not _odds_key_present):
        _run_auto_odds("real")
    st.caption("Tutti i 5 campionati mappati. Compila solo quote reali vuote di pick validi futuri non-combo, solo prima del calcio d'inizio. Non sovrascrive mai una quota manuale.")
with _cOB:
    if st.button("Registra quote di chiusura", key="odds_update_closing", disabled=not _odds_key_present):
        _run_auto_odds("closing")
    st.caption(f"Tutti i 5 campionati mappati. Compila solo chiusure vuote per partite che iniziano entro le prossime {ODDS_CLOSING_WINDOW_HOURS} ore. Una quota presa giorni prima non è una chiusura.")
_rep_last = st.session_state.get("odds_last_report")
if _rep_last:
    _mode_lab = "quote reali" if _rep_last.get("mode") == "real" else "quote di chiusura"
    _cred = _rep_last.get("credits") or {}
    _cred_txt = f" Crediti The Odds API: rimasti {_cred.get('remaining','n/d')}, usati {_cred.get('used','n/d')}." if _cred else " Crediti: header non presenti nella risposta (o nessuna chiamata necessaria)."
    st.info(f"Ultimo aggiornamento {_mode_lab}: compilati e confermati da rilettura Supabase {len(_rep_last.get('filled',[]))}, non confermati {len(_rep_last.get('filled_unconfirmed',[]))}, non abbinati {len(_rep_last.get('unmatched',[]))}, combo manuali {len(_rep_last.get('combo_manual',[]))}, saltati {len(_rep_last.get('skipped',[]))}, chiamate API {_rep_last.get('calls',0)}.{_cred_txt}")
    for _lab, _det in _rep_last.get("filled", []):
        st.caption(f"✅ Confermato in Supabase — {_lab}: {_det}")
    for _lab, _det in _rep_last.get("filled_unconfirmed", []):
        st.caption(f"❌ NON confermato in Supabase — {_lab}: {_det}. Non dichiararlo salvato.")
    for _lab, _why in _rep_last.get("unmatched", []):
        st.caption(f"⚠️ Non abbinato — {_lab}: {_why}. Campo lasciato vuoto.")
    for _lab, _why in _rep_last.get("combo_manual", []):
        st.caption(f"✏️ {_lab}: {_why}.")
    for _lab, _why in _rep_last.get("skipped", []):
        st.caption(f"⏭️ Saltato — {_lab}: {_why}.")
    for _e in _rep_last.get("errors", []):
        st.error(_e)
    if _rep_last.get("show_columns_sql"):
        st.code(AUTO_ODDS_SQL, language="sql")
    if _rep_last.get("show_rls_sql"):
        st.caption("SQL policy da eseguire una volta in Supabase (SQL Editor), poi riprova:")
        st.code(SUPABASE_RLS_SQL, language="sql")
# Combo senza quota sempre visibili
_combo_pending = [r for r in st.session_state.live_picks if r.get("result") == "In attesa" and _odds_is_combo(r) and not r.get("odds_real")]
if _combo_pending:
    st.caption(f"Combo senza quota ({len(_combo_pending)}, da inserire a mano, non stimate): " + "; ".join([f"{str(r.get('match_datetime',''))[:10]} {odds_league_name(r.get('league'))} · {r.get('home')} vs {r.get('away')} · {r.get('market_label')}" for r in _combo_pending]))

# --- Inserimento / modifica quota per un pick registrato ---
st.markdown("#### ✏️ Inserisci / modifica quota reale e quota di chiusura")
st.caption("Campi editabili per ogni pick registrato: bookmaker, quota reale (anche per combo), quota di chiusura (prima del calcio d'inizio o subito dopo, stesso bookmaker se possibile), quote complete del mercato per de-vig. Timestamp automatico. Quote dopo il calcio d'inizio = marcate TARDIVE ed escluse dall'analisi principale (restano visibili). Modifica dopo il calcio d'inizio: conservata traccia (valore precedente + timestamp) in odds_history.")
_valid_live = [x for x in st.session_state.live_picks if x.get("result") != EXCLUDED_RESULT]
if _valid_live:
    _opts_live = []
    for _r in sorted(_valid_live, key=lambda x: str(x.get("match_datetime") or "")):
        _opts_live.append(f"{str(_r.get('match_datetime',''))[:16]} · {_r.get('home')} vs {_r.get('away')} · {_r.get('market_label')} · {_r.get('result')}")
    _sel_live = st.selectbox("Scegli pick registrato", _opts_live, key="live_pick_sel")
    _idx_live = _opts_live.index(_sel_live)
    _rec_live = sorted(_valid_live, key=lambda x: str(x.get("match_datetime") or ""))[_idx_live]
    # Trova record reale (stesso oggetto) per modifica
    _rec_live = next((x for x in st.session_state.live_picks if x.get("key") == _rec_live.get("key")), _rec_live)
    st.caption(f"Pick: {_rec_live.get('market_label')} · Prob calibrata {float(_rec_live.get('prob_cal') or 0)*100:.1f}% · Quota pareggio { _rec_live.get('fair_odds')} · Quota minima con margine { _rec_live.get('fair_odds_margin')} · Generato {_rec_live.get('generated_at','')[:16]} · {_rec_live.get('app_version')}")
    _cA, _cB = st.columns(2)
    with _cA:
        _bk = st.text_input("Bookmaker", value=str(_rec_live.get("bookmaker") or ""), key=f"live_bookmaker_{_rec_live.get('key')}")
        _qr = st.number_input("Quota reale trovata (anche per combo)", min_value=0.0, max_value=100.0, value=(float(_rec_live["odds_real"]) if _rec_live.get("odds_real") else None), step=0.01, placeholder="Vuota finché non inserisci la quota reale", key=f"live_odds_real_{_rec_live.get('key')}")
        _qc = st.number_input("Quota di chiusura (stesso bookmaker se possibile, vuota = non inserita)", min_value=0.0, max_value=100.0, value=(float(_rec_live["closing_odds"]) if _rec_live.get("closing_odds") else None), step=0.01, placeholder="Vuota finché non inserisci la chiusura", key=f"live_closing_{_rec_live.get('key')}")
        _played = st.selectbox("Giocato sì/no", ["Non indicato", "Sì", "No"], index=0 if _rec_live.get("played") is None else (1 if _rec_live.get("played") is True else 2), key=f"live_played_{_rec_live.get('key')}")
        _reason = st.text_input("Motivo giocato / non giocato (facoltativo)", value=str(_rec_live.get("played_reason") or ""), key=f"live_reason_{_rec_live.get('key')}")
    with _cB:
        st.caption("Quote complete del mercato (facoltative, per de-vig). Per combo lascia vuoto: implicita = 1/quota, dichiarata con aggio.")
        _f1 = st.number_input("Quota 1 completa", min_value=0.0, max_value=100.0, value=(float(_rec_live["full_odds_1"]) if _rec_live.get("full_odds_1") else None), step=0.01, placeholder="Vuota se non inserita", key=f"live_f1_{_rec_live.get('key')}")
        _fx = st.number_input("Quota X completa", min_value=0.0, max_value=100.0, value=(float(_rec_live["full_odds_X"]) if _rec_live.get("full_odds_X") else None), step=0.01, placeholder="Vuota se non inserita", key=f"live_fx_{_rec_live.get('key')}")
        _f2 = st.number_input("Quota 2 completa", min_value=0.0, max_value=100.0, value=(float(_rec_live["full_odds_2"]) if _rec_live.get("full_odds_2") else None), step=0.01, placeholder="Vuota se non inserita", key=f"live_f2_{_rec_live.get('key')}")
        _fo = st.number_input("Quota Over 2.5 completa", min_value=0.0, max_value=100.0, value=(float(_rec_live["full_odds_O25"]) if _rec_live.get("full_odds_O25") else None), step=0.01, placeholder="Vuota se non inserita", key=f"live_fo_{_rec_live.get('key')}")
        _fu = st.number_input("Quota Under 2.5 completa", min_value=0.0, max_value=100.0, value=(float(_rec_live["full_odds_U25"]) if _rec_live.get("full_odds_U25") else None), step=0.01, placeholder="Vuota se non inserita", key=f"live_fu_{_rec_live.get('key')}")
    if st.button("💾 Salva quota / chiusura / giocato", key="save_live_odds"):
      _err_live = validate_odds_input(_qr, _qc, {"1": _f1, "X": _fx, "2": _f2, "Over 2.5": _fo, "Under 2.5": _fu})
      if _err_live:
        st.error(_err_live)
      else:
          import datetime as _dt3
          _now3 = _dt3.datetime.now(_dt3.timezone.utc).isoformat()
          _hist = list(_rec_live.get("odds_history") or [])
          if _rec_live.get("odds_real") is not None and float(_rec_live.get("odds_real") or 0) != float(_qr):
              _hist.append({"quota_precedente": _rec_live.get("odds_real"), "timestamp": _rec_live.get("odds_inserted_at"), "tipo": "quota_reale"})
          if _rec_live.get("closing_odds") is not None and _qc and float(_rec_live.get("closing_odds") or 0) != float(_qc):
              _hist.append({"quota_precedente": _rec_live.get("closing_odds"), "timestamp": _rec_live.get("closing_inserted_at"), "tipo": "chiusura"})
          _rec_live["odds_history"] = _hist
          _full = {}
          if _f1: _full["1"] = _f1
          if _fx: _full["X"] = _fx
          if _f2: _full["2"] = _f2
          if _fo: _full["O25"] = _fo
          if _fu: _full["U25"] = _fu
          _prev_odds_real = _rec_live.get("odds_real"); _prev_closing = _rec_live.get("closing_odds")
          _prev_src = (_rec_live.get("odds_source"), _rec_live.get("odds_bookmaker"), _rec_live.get("odds_fetched_at"))
          _prev_csrc = (_rec_live.get("closing_source"), _rec_live.get("closing_bookmaker"), _rec_live.get("closing_fetched_at"))
          live_compute_odds_fields(_rec_live, _bk, _qr, (_qc if _qc else None), _full, _now3, str(_rec_live.get("match_datetime") or ""))
          # v7.7 provenienza: quota cambiata a mano = manual; quota invariata = conserva fonte originale (anche automatica)
          if _prev_odds_real is not None and float(_prev_odds_real) == float(_qr) and _prev_src[0]:
              _rec_live["odds_source"], _rec_live["odds_bookmaker"], _rec_live["odds_fetched_at"] = _prev_src
          else:
              _rec_live["odds_source"] = "manual"; _rec_live["odds_bookmaker"] = _bk or ""; _rec_live["odds_fetched_at"] = _now3
          if _qc:
              if _prev_closing is not None and float(_prev_closing) == float(_qc) and _prev_csrc[0]:
                  _rec_live["closing_source"], _rec_live["closing_bookmaker"], _rec_live["closing_fetched_at"] = _prev_csrc
              else:
                  _rec_live["closing_source"] = "manual"; _rec_live["closing_bookmaker"] = _bk or ""; _rec_live["closing_fetched_at"] = _now3
          _rec_live["played"] = (True if _played == "Sì" else (False if _played == "No" else None))
          _rec_live["played_reason"] = _reason or ""
          if supabase_configured():
              _mfields = REAL_ODDS_FIELDS + CLOSING_ODDS_FIELDS + ["played", "played_reason", "odds_history"]
              _conf, _verr = persist_records_verified([_rec_live], _mfields, verify_fields=[f for f in _mfields if f != "odds_history"])
              if _rec_live.get("key") in _conf:
                  st.session_state["live_flash"] = ("success", f"Salvato e confermato dalla rilettura Supabase: quota {_qr:.2f}, tardiva={'SÌ' if _rec_live.get('odds_late') else 'NO'}, edge mercato {(_rec_live.get('edge_market') or 0)*100:+.1f} pt, EV {(_rec_live.get('ev') or 0)*100:+.1f}%, supera margine={'SÌ' if _rec_live.get('beats_margin') else 'NO'}. Implicita {'de-vig' if _rec_live.get('implied_devig') else '1/quota (include aggio)'}: {(_rec_live.get('implied_prob') or 0)*100:.1f}%.")
                  _reloaded, _rel_err = supabase_load()
                  if _rel_err is None and _reloaded:
                      st.session_state.live_picks = _reloaded
              else:
                  st.session_state["live_flash"] = ("error", "Salvataggio NON confermato in Supabase: " + " | ".join(_verr or ["verifica fallita"]) + " Non dichiararlo salvato; controlla policy UPDATE RLS nella GUIDA.")
          else:
              st.session_state["live_flash"] = ("error", f"Solo in sessione (persistenza non configurata): quota {_qr:.2f}, NON salvata. Esporta CSV come backup.")
          st.rerun()
    # Correzione manuale risultato
    st.markdown("##### ✏️ Correzione manuale risultato (marcata come tale)")
    _cM1, _cM2, _cM3 = st.columns(3)
    with _cM1:
        _corr = st.selectbox("Risultato corretto", ["Lascia invariato", "Vinto", "Perso"], key=f"live_corr_{_rec_live.get('key')}")
    with _cM2:
        _score_corr = st.text_input("Punteggio corretto (es. 2-1)", value=str(_rec_live.get("score") or ""), key=f"live_score_corr_{_rec_live.get('key')}")
    with _cM3:
        _note_corr = st.text_input("Nota correzione", value="", key=f"live_note_corr_{_rec_live.get('key')}")
    if st.button("Salva correzione manuale", key="save_live_corr"):
        if _corr != "Lascia invariato":
            _rec_live["result"] = _corr
            _rec_live["score"] = _score_corr
            _rec_live["manual_correction"] = True
            _rec_live["manual_note"] = _note_corr or "correzione manuale"
            import datetime as _dt4
            _rec_live["resolved_at"] = _dt4.datetime.now(_dt4.timezone.utc).isoformat()
            if supabase_configured():
                _conf, _verr = persist_records_verified([_rec_live], ["result", "score", "manual_correction", "manual_note", "resolved_at"])
                if _rec_live.get("key") in _conf:
                    st.session_state["live_flash"] = ("success", "Correzione manuale salvata, marcata come tale e confermata dalla rilettura Supabase.")
                    _reloaded, _rel_err = supabase_load()
                    if _rel_err is None and _reloaded:
                        st.session_state.live_picks = _reloaded
                else:
                    st.session_state["live_flash"] = ("error", "Correzione manuale NON confermata in Supabase: " + " | ".join(_verr or ["verifica fallita"]))
            else:
                st.session_state["live_flash"] = ("error", "Correzione solo in sessione (persistenza non configurata): NON salvata.")
            st.rerun()
else:
    st.info("Ancora nessun pick Precisa valido registrato. I pick mostrati nelle card sopra verranno registrati automaticamente (solo con Precisa ON e solo per partite non ancora iniziate).")
# --- Dashboard ---
st.markdown("#### 📊 Dashboard test dal vivo")
if st.session_state.live_picks:
    _st = live_dashboard_stats(st.session_state.live_picks)
    _first = min([str(r.get("generated_at") or "") for r in st.session_state.live_picks if r.get("generated_at")], default="")
    st.caption(f"Data inizio test: {_first[:10] if _first else 'n/d'} (prima generazione registrata; test partito il 24/12/2026 con v7.5, app {LIVE_TEST_VERSION}) · Puntata simulata fissa {LIVE_STAKE:.0f} €")
    if _st.get("n_excluded"):
        _ex_list = "; ".join([f"{str(r.get('match_datetime',''))[:10]} {r.get('home')} vs {r.get('away')} · {r.get('market_label')}" for r in _st.get("excluded", [])])
        st.warning(f"⚠️ {_st['n_excluded']} pick marcati '{EXCLUDED_RESULT}' (registrati a partita già giocata): fuori da ROI, CLV e conteggio verso i 100 pick, ma conservati nel registro qui sotto. Dettaglio: {_ex_list}")
    st.caption(f"Quote reali nel registro valido: automatiche (the-odds-api) {_st.get('n_odds_auto',0)} · manuali/legacy senza fonte {_st.get('n_odds_manual',0)}. Le automatiche contano come le manuali solo se recuperate prima del calcio d'inizio.")
    _m = _st["main"]; _pl = _st["played_only"]
    cD1, cD2, cD3, cD4 = st.columns(4)
    with cD1: st.metric("Pick validi registrati", _st["n_registered"], f"esclusi {_st.get('n_excluded',0)}" if _st.get("n_excluded") else "")
    with cD2: st.metric("Con quota in tempo", _st["n_with_odds_in_time"], f"totale con quota {_st['n_with_odds_total']}")
    with cD3: st.metric("Risolti", _st["n_resolved"])
    with cD4: st.metric("Hit% vs Prob% (principale)", _fmt_pct(_m["hit_pct"]), f"prob {_fmt_pct(_m['prob_pct'])}" if _m["prob_pct"] is not None else "prob n/d")
    cD5, cD6, cD7, cD8 = st.columns(4)
    with cD5: st.metric("Profitto (principale)", f"{_m['profit']:.2f} €")
    with cD6: st.metric("ROI (principale)", _fmt_pct(_m["roi_pct"]))
    with cD7: st.metric("Drawdown max", f"{_m['drawdown']:.2f} €", f"sconfitte consec. {_m['max_streak']}")
    with cD8: st.metric("CLV medio", _fmt_pct(_m["clv_mean_pct"]), f"batte chiusura {_m.get('clv_beat_n',0)}/{_m['clv_n']} ({_fmt_pct(_m['clv_beat_pct'])})" if _m["clv_n"] else "batte chiusura n/d (0 con chiusura)")
    st.caption(f"Secondaria (soli giocati, in-time e risolti): n={_pl['n']}, hit {_fmt_pct(_pl['hit_pct'])}, ROI {_fmt_pct(_pl['roi_pct'])}, profitto {_pl['profit']:.2f} €. Analisi principale = tutti i pick validi con quota in tempo, non solo giocati.")
    # Avvisi campione piccolo
    _nr = _m["n"]
    if _nr < 30:
        st.warning(f"⚠️ Campione piccolo: {_nr} pick risolti con quota in tempo (<30) — NESSUNA CONCLUSIONE POSSIBILE su ROI, hit o CLV.")
    elif _nr < 100:
        st.warning(f"⚠️ Indicazioni preliminari: {_nr} pick risolti con quota in tempo (<100). Obiettivo: almeno 100 pick con quota prima di trarre conclusioni sul ROI.")
    else:
        st.success(f"✅ Campione ≥100 pick risolti con quota in tempo ({_nr}): si può iniziare a leggere ROI e CLV con cautela.")
    st.caption(f"CLV% = quota reale inserita / quota di chiusura − 1. 'Batte la chiusura' = quota reale > quota di chiusura (equivalente a CLV > 0): {_m.get('clv_beat_n',0)}/{_m['clv_n']} pick con chiusura inserita ({_fmt_pct(_m['clv_beat_pct'])}). Denominatore = solo pick validi, risolti, con quota in tempo e chiusura inserita. CLV medio e % che batte la chiusura sono la misura più rapida per capire se c'è vantaggio anche con pochi pick.")
    st.markdown("##### Breakdown per gruppo di mercato (solo pick validi risolti con quota in tempo)")
    st.caption("Gruppi: 1X2, Over/Under, GG/NG (Gol/No Gol), Combo. 'Batte chiusura' = quota reale > quota di chiusura (CLV > 0), denominatore = pick del gruppo con chiusura inserita. Gruppo con meno di 10 pick risolti = campione troppo piccolo: le percentuali sono mostrate solo come conteggio, non come stime affidabili.")
    import pandas as _pd3
    _rows_g = []
    for _g in ("1X2", "Over/Under", "GG/NG", "Combo"):
        _s = _st["by_group"].get(_g, {})
        _rows_g.append({"Gruppo": _g, "Pick validi registrati": _s.get("n_registered_valid", 0), "Pick risolti con quota in tempo (n)": _s.get("n", 0),
                        "Hit %": _fmt_pct(_s.get("hit_pct")), "Prob. media calibrata %": _fmt_pct(_s.get("prob_pct")),
                        "Profitto €": _s.get("profit", 0.0), "ROI %": _fmt_pct(_s.get("roi_pct")), "CLV medio %": _fmt_pct(_s.get("clv_mean_pct")),
                        "Batte chiusura": (f"{_s.get('clv_beat_n',0)}/{_s.get('clv_n',0)} ({_fmt_pct(_s.get('clv_beat_pct'))})" if _s.get("clv_n") else "n/d (0 con chiusura)"),
                        "Campione": ("⚠️ troppo piccolo (<10): percentuali non affidabili" if _s.get("n", 0) < 10 else "ok (≥10)")})
    st.dataframe(_rows_g, hide_index=True, use_container_width=True)
    st.markdown("##### Breakdown per campionato (solo pick validi risolti con quota in tempo per hit/ROI/CLV)")
    st.caption("Denominatori: registrati = pick validi del campionato; con quota in tempo = quota reale non tardiva; risolti con quota in tempo (n) = denominatore di hit%, ROI e profitto; CLV medio denominatore = pick del campionato con chiusura inserita. Campione per lega piccolo (<10 risolti con quota in tempo): percentuali mostrate solo come conteggio, non come stime affidabili. Nessuna promessa di ROI positivo.")
    _rows_lg = []
    for _lg, _s in (_st.get("by_league") or {}).items():
        _rows_lg.append({"Campionato": _lg, "Pick registrati validi": _s.get("n_registered_valid", 0),
                         "Con quota in tempo": _s.get("n_with_odds_in_time", 0),
                         "Risolti con quota in tempo (n)": _s.get("n", 0),
                         "Hit %": _fmt_pct(_s.get("hit_pct")), "Prob. media calibrata %": _fmt_pct(_s.get("prob_pct")),
                         "Profitto €": _s.get("profit", 0.0), "ROI %": _fmt_pct(_s.get("roi_pct")),
                         "CLV medio %": _fmt_pct(_s.get("clv_mean_pct")),
                         "Batte chiusura": (f"{_s.get('clv_beat_n',0)}/{_s.get('clv_n',0)} ({_fmt_pct(_s.get('clv_beat_pct'))})" if _s.get("clv_n") else "n/d (0 con chiusura)"),
                         "Campione": ("⚠️ troppo piccolo (<10): percentuali non affidabili" if _s.get("n", 0) < 10 else "ok (≥10)")})
    st.dataframe(_rows_lg, hide_index=True, use_container_width=True)
    if _st["by_market"]:
        st.markdown("##### Breakdown per singolo mercato (almeno 5 pick risolti)")
        st.dataframe(_st["by_market"], hide_index=True, use_container_width=True)
    # Tabella registro completo
    st.markdown("##### Registro completo (tutti i pick, anche tardivi e senza quota)")
    import pandas as _pd4
    _df_live = _pd4.DataFrame(st.session_state.live_picks)
    # Mostra colonne leggibili, senza history JSON lungo
    _cols = [c for c in ["match_datetime","league","home","away","market_label","market_group","prob_raw","prob_cal","edge_kl","fair_odds","fair_odds_margin","bookmaker","odds_real","odds_source","odds_bookmaker","odds_fetched_at","odds_inserted_at","odds_late","closing_odds","closing_source","closing_bookmaker","closing_fetched_at","implied_prob","implied_devig","edge_market","ev","beats_margin","played","played_reason","result","score","generated_at","app_version"] if c in _df_live.columns]
    st.dataframe(_df_live[_cols], hide_index=True, use_container_width=True)
    st.caption("Quote tardive (odds_late = True) sono escluse dall'analisi principale ma restano visibili qui. Per le combo, implied_prob = 1/quota (include aggio) se non hai inserito quote complete; con quote complete è de-vig.")
    # Export / Import CSV completo
    _csv_live = _pd4.DataFrame(st.session_state.live_picks).to_csv(index=False).encode("utf-8")
    st.download_button("⬇️ Esporta registro test dal vivo (CSV completo)", _csv_live, "donny_live_test_v7.8.csv", "text/csv", use_container_width=True)
    _up_live = st.file_uploader("Importa registro test dal vivo (CSV completo)", type=["csv"], key="upload_live")
    if _up_live is not None:
        try:
            _imp = _pd4.read_csv(_up_live)
            _existing = {x.get("key") for x in st.session_state.live_picks}
            _added = 0
            import json as _js2, ast as _ast
            for _, _r in _imp.iterrows():
                _d = _r.to_dict()
                _k = str(_d.get("key") or f"{_d.get('match_id')}_{_d.get('market_key')}")
                if _k in _existing:
                    continue
                # Normalizza tipi
                for _f in ("prob_raw","prob_cal","edge_kl","fair_odds","fair_odds_margin","odds_real","closing_odds","implied_prob","edge_market","ev"):
                    try:
                        _d[_f] = float(_d[_f]) if _d.get(_f) not in (None, "", "nan") and str(_d.get(_f)) != "nan" else None
                    except Exception:
                        _d[_f] = None
                for _b in ("odds_late","closing_late","implied_devig","beats_margin","manual_correction"):
                    v = _d.get(_b)
                    _d[_b] = (str(v).lower() in ("true","1","yes","vero")) if v not in (None, "", "nan") else False
                for _pl2 in ("played",):
                    v = _d.get(_pl2)
                    _d[_pl2] = (True if str(v).lower() in ("true","1","yes") else (False if str(v).lower() in ("false","0","no") else None))
                # odds_history / settings da stringa JSON se presenti
                for _jf in ("odds_history","settings"):
                    v = _d.get(_jf)
                    if isinstance(v, str):
                        try:
                            _d[_jf] = _js2.loads(v)
                        except Exception:
                            try:
                                _d[_jf] = _ast.literal_eval(v)
                            except Exception:
                                _d[_jf] = []
                _d["key"] = _k
                for _ff in LIVE_FIELDS:
                    if _ff not in _d:
                        _d[_ff] = None
                st.session_state.live_picks.append(_d)
                _existing.add(_k); _added += 1
            if supabase_configured() and _added:
                supabase_upsert_many(st.session_state.live_picks)
            st.success(f"Importati {_added} nuovi record (duplicati per chiave ignorati).")
            st.rerun()
        except Exception as e:
            st.error(f"Import fallito: {e}")
else:
    st.info("Ancora nessun pick nel test dal vivo.")


with st.expander("📖 GUIDA v7.8 — TEST DAL VIVO, persistenza Supabase, come leggere i numeri"):
    st.markdown(
        "**Cosa è cambiato (v6.2 → v7.8)**\n"
        "- **v7.8 (quote automatiche 5 campionati, modello invariato)**: copertura Serie A → soccer_italy_serie_a, Premier League → soccer_epl, La Liga → soccer_spain_la_liga, Bundesliga → soccer_germany_bundesliga, Ligue 1 → soccer_france_ligue_one, per quote reali e chiusure (entro 6 ore). Stesse regole v7.7.1: solo pulsante, regioni eu, priorita pinnacle → bet365 → betfair_ex_eu con fallback per esito, solo campi vuoti futuri non-combo, provenienza salvata, verifica con rilettura Supabase, niente crediti se schema non scrivibile. Una bulk per campionato con pick da compilare, per-evento solo mercati aggiuntivi, tetto 30 per-evento per clic. Dashboard con breakdown per campionato. Combo senza quota (11 nel registro espanso) sempre a mano. Nessuna colonna Supabase nuova: nessuno SQL da eseguire per la v7.8.\n"
        "- **v7.7.1 (fix persistenza quote, modello invariato)**: scrittura quote con PATCH solo campi quota e verifica dopo scrittura (rilettura da Supabase: compilati dichiarati solo se confermati); controllo scrivibilita Supabase prima delle chiamate The Odds API (niente crediti consumati a vuoto); auto-registrazione insert-only (una riga esistente non viene mai riscritta/azzerata al caricamento); fallback bookmaker per esito pinnacle → bet365 → betfair_ex_eu con elenco provati se nessuno offre l'esito. Se la policy UPDATE RLS manca, l'app lo dice e mostra lo SQL policy qui sotto invece di dichiarare successo.\n"
        "- **v7.7 (quote automatiche, modello invariato)**: pulsante Aggiorna quote automatiche da The Odds API (Serie A, regioni eu, bookmaker priorità pinnacle → bet365 → betfair_ex_eu, mai quota migliore) e pulsante separato Registra quote di chiusura (solo entro 6 ore dal calcio d'inizio). Compila solo campi vuoti, mai dopo il fischio per le quote reali, combo sempre a mano. Senza ODDS_API_KEY tutto come v7.6. Test partito il 24/12/2026: record esistenti non azzerati né duplicati.\n"
        "- **v7.6 (correzioni, modello invariato)**: niente partite già giocate tra le partite in programma né nel registro valido (pick registrati dopo il calcio d'inizio marcati Escluso — partita già giocata, fuori da ROI/CLV/conteggio 100); quota reale vuota di default con salvataggio bloccato se vuota o ≤ 1,00; dashboard con breakdown per gruppo, % che batte la chiusura con denominatore e niente None% a campione vuoto; guida Supabase completa qui sotto e supporto chiavi sb_publishable_. Test partito il 24/12/2026 con v7.5: i record esistenti non vengono azzerati né duplicati (stessa tabella, stessa chiave, stessi secrets).\n"
        "- **Backtest con soldi**: se carichi quote reali da football-data.co.uk (CSV gratuiti, senza chiave), il backtest calcola profitto, ROI%, drawdown massimo e curva del capitale a puntata fissa (default 10 €, modificabile). ROI solo dove la quota esiste (1X2 e Over/Under 2.5). Altri mercati: n/d, non inventato.\n"
        "- **Backtest lungo**: scegli 60 / 120 / 240 / 380 / Tutto. Sempre walk-forward: per ogni partita solo dati precedenti.\n"
        "- **Calibrazione per mercato**: Platt a 1 parametro (temperatura T) per mercato. T>1 appiattisce (corregge sovrastima, es. Over 3.5 stimato 50.7% uscito 33.3%), T<1 rende più netta (corregge sottostima, es. 1+Over 1.5 stimato 54.3% uscito 75%). Stimata su 120 partite, applicata alle successive. Nelle card vedi Prob grezza e Prob calibrata.\n"
        "- **Quote di mercato**: per il futuro non esiste fonte gratuita affidabile senza chiave. Donny ti fa inserire la quota reale e mostra: probabilità implicita = 1/quota (senza margine, dichiarato), scarto in punti = Donny − mercato, e probabilità mista = trust × Donny + (1−trust) × mercato. Trust = 0.5 + (logloss_base − logloss_model)/0.4, limitato a [0.2, 0.8]. Se Donny batte la base, trust sale verso 0.8.\n"
        "- **Nuove info modello**: decadimento temporale già attivo. Riposo e forma sono toggle OFF di default: usali solo se il Confronto esperimenti sullo stesso periodo li promuove (log-loss più basso e Hit% più vicina a Prob%). Infortuni/assenze e partite senza posta: non fattibili gratis senza costi/API a pagamento, quindi NON implementati, non inventati.\n"
        "- **Soglie modificabili**: slider MIN_KL e MIN_EDGE in sidebar. Taratura soglie prova 9 combinazioni su train (120) e verifica su test separato (60). Consiglia la migliore fuori campione ma NON la applica: sposta tu gli slider.\n"
        "- **Registro pick**: ogni pick mostrato viene salvato con data, campionato, partita, mercato, prob grezza/calibrata, quota minima, quota reale se inserita, risultato quando risolto. Deduplicato per partita+mercato. Esporta CSV per persistenza: su Streamlit Cloud la sessione si azzera al reboot, quindi esporta e ricarica.\n"
        "\n**Come leggere i nuovi numeri**\n"
        "- **ROI%** = profitto / stake totale, solo con quote reali. Se copertura quote è bassa (<50%), il ROI è su pochi pick, prendilo con cautela.\n"
        "- **Drawdown max** = peggior caduta dal picco della curva capitale. Ti dice quanto potresti scendere prima di risalire.\n"
        "- **Hit% vs Prob%**: se Hit% è molto sotto Prob%, quel mercato è sovrastimato → calibrazione o soglie più alte. Se è sopra, è sottostimato.\n"
        "- **CLV**: non disponibile con football-data.co.uk (serve quota apertura + chiusura Pinnacle). Non mostriamo un CLV finto.\n"
        "\n**Passi per caricare e verificare**\n"
        "1. Scarica lo zip, sostituisci SOLO app.py (e GUIDA se presente) su GitHub in albertodeploy32/donny. Non caricare picks_log.csv: non è nello zip apposta.\n"
        "2. Su Streamlit Cloud: Manage app → Reboot. Verifica in alto: deve dire v7.8.\n"
        "3. In sidebar: Carica quote reali → Esegui backtest 120 → Calibra per mercato → guarda Hit% vs Prob% e ROI.\n"
        "4. Prova Taratura soglie e Confronto esperimenti, ma non applicare nulla senza guardare il test out-of-sample.\n"
        "5. Controlla Storico pick: i pick di oggi devono esserci una sola volta anche se ricarichi.\n"
        "\n**Verifica onesta — numeri prima/dopo**\n"
        "In questa chat non ho connessione a football-data.org né a football-data.co.uk, quindi NON ho potuto eseguire il backtest lungo con dati reali qui. Non ho inventato numeri. I numeri prima/dopo veri li vedi tu nell'app dopo aver caricato la v7.5, sullo stesso periodo: confronta Log-loss, 1X2%, Pick, Hit% vs Prob% e ROI tra v6.2 (senza calibrazione, senza quote) e v7.5 (con calibrazione + quote). Se la calibrazione non migliora Hit% vs Prob% sul test separato, disattivala (basta non premere Calibra). Se Riposo/Forma peggiorano, lasciali OFF."
    )

    st.markdown("**Persistenza Supabase — configurazione completa (allineata a GUIDA_v7.8.md e supabase_live_picks.sql)**")
    st.markdown(
        "- **Secrets Streamlit Cloud** (Manage app → Settings → Secrets), nomi esatti: `SUPABASE_URL` e `SUPABASE_KEY`. Esempio:\n"
        "`SUPABASE_URL = \"https://TUO-PROGETTO.supabase.co\"`\n"
        "`SUPABASE_KEY = \"la-tua-chiave\"`\n"
        "- **Tabella**: `public.live_picks`, chiave primaria `key` (id partita + mercato), stessa chiave di deduplica/upsert. Non cambiare schema né nomi secrets: i record del test partito il 24/12/2026 devono restare.\n"
        "- **Chiave Supabase da usare: anon public** (legacy, inizia con `eyJ`) → header `apikey` + `Authorization: Bearer`. **NON** la service_role/secret: bypassa le policy RLS e non va mai messa nei secrets di questa app, nel codice o su GitHub; l'app la rifiuta. La publishable (`sb_publishable_...`), se la usi, va solo in `apikey`, NON in `Authorization` (non è un JWT).\n"
        "- **Grant API**: nei progetti nuovi le tabelle non sono esposte all'API di default, servono anche `grant usage on schema public` e `grant select, insert, update, delete` sulla tabella a `anon`/`authenticated` (nello SQL qui sotto). Rieseguire lo SQL è sicuro: `create table if not exists` + grant non cancellano i dati.\n"
        "- **Verifica**: banner verde 'Registro persistente: Supabase configurato' nella sezione Test dal vivo. Se vedi l'avviso rosso REGISTRO NON PERSISTENTE, secrets mancanti o errati: l'app non finge di salvare, esporta CSV come backup.\n"
        "- **Passi**: supabase.com → New project (Free, regione EU) → SQL Editor → incolla lo SQL qui sotto → Run → Settings → API → copia Project URL e anon public key (legacy eyJ, mai service_role/secret) → Streamlit Cloud Secrets come sopra → Reboot."
    )
    st.code(
        "create table if not exists public.live_picks (\n"
        "  key text primary key, match_id bigint, match_datetime text, league text,\n"
        "  home text, away text, market_key text, market_label text, market_group text,\n"
        "  prob_raw double precision, prob_cal double precision, edge_kl double precision,\n"
        "  fair_odds double precision, fair_odds_margin double precision,\n"
        "  generated_at text, app_version text, settings jsonb default '{}'::jsonb,\n"
        "  played boolean, played_reason text, bookmaker text,\n"
        "  odds_real double precision, odds_inserted_at text, odds_late boolean default false,\n"
        "  odds_history jsonb default '[]'::jsonb,\n"
        "  closing_odds double precision, closing_inserted_at text, closing_late boolean default false,\n"
        "  full_odds_1 double precision, full_odds_X double precision, full_odds_2 double precision,\n"
        "  full_odds_O25 double precision, full_odds_U25 double precision,\n"
        "  implied_prob double precision, implied_devig boolean, edge_market double precision,\n"
        "  ev double precision, beats_margin boolean,\n"
        "  result text default 'In attesa', score text, resolved_at text,\n"
        "  manual_correction boolean default false, manual_note text\n"
        ");\n"
        "create index if not exists live_picks_match_datetime_idx on public.live_picks (match_datetime);\n"
        "create index if not exists live_picks_market_group_idx on public.live_picks (market_group);\n"
        "grant usage on schema public to anon, authenticated;\n"
        "grant select, insert, update, delete on table public.live_picks to anon, authenticated;\n"
        "alter table public.live_picks enable row level security;\n"
        "drop policy if exists \"anon read live_picks\" on public.live_picks;\n"
        "drop policy if exists \"anon write live_picks\" on public.live_picks;\n"
        "drop policy if exists \"live_picks select anon authenticated\" on public.live_picks;\n"
        "drop policy if exists \"live_picks insert anon authenticated\" on public.live_picks;\n"
        "drop policy if exists \"live_picks update anon authenticated\" on public.live_picks;\n"
        "create policy \"live_picks select anon authenticated\" on public.live_picks for select to anon, authenticated using (true);\n"
        "create policy \"live_picks insert anon authenticated\" on public.live_picks for insert to anon, authenticated with check (true);\n"
        "create policy \"live_picks update anon authenticated\" on public.live_picks for update to anon, authenticated using (true) with check (true);",
        language="sql",
    )

    st.markdown("**Quote automatiche The Odds API (v7.8, 5 campionati) — configurazione**")
    st.markdown(
        "- **Copertura v7.8**: Serie A → `soccer_italy_serie_a` · Premier League → `soccer_epl` · La Liga → `soccer_spain_la_liga` · Bundesliga → `soccer_germany_bundesliga` · Ligue 1 → `soccer_france_ligue_one`. Campionato senza mappatura: pick segnalato non abbinato con motivo esplicito, mai saltato in silenzio.\n"
        "- Crea la chiave gratuita su **the-odds-api.com** (piano gratuito: **500 crediti al mese**; Donny chiama solo su pulsante esplicito, una bulk per campionato con pick vuoti da compilare (mercati h2h/totals solo se necessari), mercati aggiuntivi per-evento solo dove servono, massimo 30 chiamate per-evento per clic, nessun campionato chiamato se non ha pick vuoti).\n"
        "- Streamlit Cloud → Manage app → Settings → Secrets, aggiungi una riga: `ODDS_API_KEY = \"la-tua-chiave\"` (nome piatto, esattamente così). Mai chiave nel codice, su GitHub o in chat.\n"
        "- Senza `ODDS_API_KEY` l'app funziona come v7.6 e mostra: Quote automatiche non configurate. Inserimento manuale sempre disponibile e prioritario: l'automatico compila solo campi vuoti e non sovrascrive mai una quota manuale.\n"
        "- Bookmaker riferimento fisso dichiarato: **pinnacle**, poi **bet365**, poi **betfair_ex_eu**, con fallback per esito (se pinnacle non offre l'esito prova bet365 poi betfair_ex_eu); mai la quota migliore tra tutti. Non abbinati elencati con campionato, partita, mercato e motivo, distinguendo partita non trovata da esito non offerto dai bookmaker provati (elenco). Ogni quota automatica registra fonte the-odds-api, bookmaker e data/ora recupero, ed e dichiarata salvata solo dopo rilettura da Supabase.\n"
        "- Quote reali automatiche solo prima del calcio d'inizio, solo campi vuoti, mai sovrascrivere quote manuali. Chiusura automatica solo con pulsante Registra quote di chiusura, tutti i campionati, solo entro 6 ore dal calcio d'inizio. Combo (11 senza quota nel registro espanso a 43 pick): quota da inserire a mano, mai stimata o moltiplicata.\n"
        "- Crediti rimasti/usati mostrati dopo ogni aggiornamento dagli header x-requests-remaining / x-requests-used, se presenti. Le quote automatiche servono a misurare il modello, non garantiscono valore né profitti.\n"
        "- **Una tantum in Supabase**: esegui lo SQL qui sotto (colonne provenienza, idempotente) in SQL Editor. Se mancano, l'app lo dice, mostra lo SQL e non fa chiamate API per non perdere la provenienza."
    )
    st.code(AUTO_ODDS_SQL, language="sql")
    st.markdown("**Policy RLS Supabase (v7.7.1) — select/insert/update per anon**")
    st.markdown(
        "- Le quote si scrivono con UPDATE (PATCH) sulla riga esistente: serve una policy **update** per il ruolo `anon` (chiave anon public), oltre a select e insert. Senza, Supabase puo rispondere senza aggiornare la riga: da v7.7.1 l'app lo rileva con la rilettura di verifica e mostra errore, mai successo falso.\n"
        "- **Regola verifica dopo scrittura**: dopo quote automatiche, chiusura automatica e salvataggio manuale, l'app rilegge la riga da Supabase e dichiara salvato/compilato solo cio che la rilettura conferma (quota, bookmaker, fonte). Registro e dashboard vengono riletti da Supabase dopo ogni scrittura.\n"
        "- Prima delle chiamate The Odds API l'app controlla colonne e scrivibilita (PATCH no-op di prova): se Supabase non e scrivibile si ferma, nessun credito consumato.\n"
        "- Esegui una volta in Supabase SQL Editor lo SQL qui sotto (idempotente, non cancella dati), poi riprova Aggiorna quote automatiche."
    )
    st.code(SUPABASE_RLS_SQL, language="sql")

st.html('<div class="disclaimer">MODELLO STATISTICO. NESSUNA GARANZIA DI VINCITA. Donny è uno strumento di analisi, non un consiglio di gioco.<br>V7.8 · Dixon-Coles · Rating casa/trasferta separati · KL pick</div>')
