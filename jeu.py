"""Pierre, feuille, ciseaux… et psychologie. Toi contre Gemini Decision 1.
Lance : python3 jeu.py   puis ouvre http://localhost:8000
Clé : variable d'environnement GEMINI_API_KEY."""
import json, os, random, time, http.server, urllib.request, urllib.error
from collections import Counter

API = "https://generativelanguage.googleapis.com/v1beta/decisions"
KEY = os.environ.get("GEMINI_API_KEY", "proxy-injected")
DIR = os.path.dirname(os.path.abspath(__file__))
NOM = {"P": "pierre", "F": "feuille", "C": "ciseaux"}
BAT = {"P": "C", "F": "P", "C": "F"}          # X bat BAT[X]
CONTRE = {v: k for k, v in BAT.items()}       # CONTRE[X] bat X
MAX_P1, MAX_P2, BUT = 15, 30, 60
PTS = {"p1": {"v": 3, "e": 1, "d": 0}, "p2": {"v": 3, "e": 0, "d": -2}}

def nouvelle():
    return {"phase": 1, "manche": 0, "score": {"h": 0, "ia": 0}, "hist": [], "fin": None, "attente": None, "lecture": None, "ia_annonce": None}
PARTIES = {}  # une partie par visiteur (cookie)
MDP = os.environ.get("MOT_DE_PASSE", "")
PAGE_MDP = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Lis-moi</title>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#110f1c;color:#efecff;font:16px system-ui">
<form method=post action=/entrer style="display:grid;gap:12px;width:min(320px,90vw)"><h1 style="margin:0;font-size:32px">Lis-moi</h1>
<input name=mdp type=password placeholder="Mot de passe" autofocus style="font-size:16px;padding:12px;border-radius:10px;border:1px solid #333">
<button style="font-size:16px;padding:12px;border-radius:10px;border:0;background:#7c5cff;color:#fff">Entrer</button></form>"""

# ------------------------------------------------------------------ règles
def issue(a, b): return "e" if a == b else ("v" if BAT[a] == b else "d")

def fin_phase1(g):
    h1 = [x for x in g["hist"] if x["phase"] == 1]
    return (set(x["h"] for x in h1) == {"P", "F", "C"} and set(x["a"] for x in h1) == {"P", "F", "C"}) or len(h1) >= MAX_P1

def points_p2(coup, adv, annonce, pari):
    r = issue(coup, adv); pts = PTS["p2"][r]; det = [f"manche {pts:+d}"]
    if annonce and r == "v":
        b = 2 if annonce == coup else 1; pts += b; det.append(f"{'parole tenue' if annonce == coup else 'bluff réussi'} +{b}")
    if pari:
        b = 3 if pari == adv else -1; pts += b; det.append(f"pari {'juste' if b > 0 else 'raté'} {b:+d}")
    return pts, det

# ------------------------------------------------------------------ analyse du joueur (stratégies + backtest)
def strategies(H, ha=None, aa=None):
    """Chaque stratégie prédit le prochain coup du joueur à partir de l'historique H (et des annonces du tour)."""
    s = {}
    hs = [x["h"] for x in H]; as_ = [x["a"] for x in H]
    if hs:
        last, mylast = hs[-1], as_[-1]; res = issue(hs[-1], as_[-1])
        s["frequent"] = ("son coup le plus fréquent", Counter(hs).most_common(1)[0][0])
        s["recent"] = ("son coup le plus fréquent sur les 5 dernières", Counter(hs[-5:]).most_common(1)[0][0])
        s["rare"] = ("le coup qu'il a le moins joué (il rééquilibre)", min("PFC", key=lambda m: (hs.count(m), m)))
        s["repete"] = ("il rejoue son dernier coup", last)
        s["monte"] = ("il joue ce qui bat son dernier coup", CONTRE[last])
        s["descend"] = ("il joue ce qui perd contre son dernier coup", BAT[last])
        s["bat_mon_dernier"] = ("il joue ce qui bat MON dernier coup", CONTRE[mylast])
        s["imite"] = ("il imite mon dernier coup", mylast)
        s["wsls"] = ("gagnant il garde, perdant il change pour battre mon dernier", last if res == "v" else CONTRE[mylast])
        s["contre_wsls"] = ("gagnant il change, perdant il garde", CONTRE[last] if res == "v" else last)
        if res == "e": s["apres_egalite"] = ("après une égalité, il monte d'un cran", CONTRE[last])
        # Markov
        suite = Counter(hs[i + 1] for i in range(len(hs) - 1) if hs[i] == last)
        if suite: s["markov1"] = (f"après {NOM[last]}, il joue souvent la même suite", suite.most_common(1)[0][0])
        if len(hs) >= 3:
            suite2 = Counter(hs[i + 2] for i in range(len(hs) - 2) if hs[i] == hs[-2] and hs[i + 1] == last)
            if suite2: s["markov2"] = ("motif sur ses deux derniers coups", suite2.most_common(1)[0][0])
            if len(set(hs[-3:])) == 3:
                cyc = {(hs[-2], hs[-1])}; nxt = CONTRE[last] if CONTRE[hs[-2]] == last else BAT[last]
                s["cycle"] = ("il tourne en cycle sur les trois coups", nxt)
        apres_moi = Counter(hs[i + 1] for i in range(len(hs) - 1) if as_[i] == mylast)
        if apres_moi: s["reaction_moi"] = (f"sa réponse habituelle quand je joue {NOM[mylast]}", apres_moi.most_common(1)[0][0])
        # phase 1 : coup jamais utilisé
        h1 = [x["h"] for x in H if x["phase"] == 1]
        if H[-1]["phase"] == 1 and len(set(h1)) < 3:
            usés = sorted(set(h1)); s["evite"] = ("il évite son coup inutilisé pour prolonger la phase 1", Counter(h1).most_common(1)[0][0] if len(usés) else "P")
    if ha:
        s["croit_annonce"] = ("il joue ce qu'il annonce", ha)
        s["bluff_annonce"] = ("il bluffe : il joue ce qui bat son annonce", CONTRE[ha])
        s["bluff_inverse"] = ("il bluffe : il joue ce qui perd contre son annonce", BAT[ha])
    if aa:
        s["contre_mon_annonce"] = ("il croit mon annonce et la contre", CONTRE[aa])
        s["double_lecture"] = ("il pense que je bluffe et contre ce qui bat mon annonce", CONTRE[CONTRE[aa]])
    # niveau 2 : il anticipe que je le contre
    for k in list(s)[:6]:
        txt, pred = s[k]; s[k + "_n2"] = (f"niveau 2 : il anticipe que je contre « {txt} »", CONTRE[CONTRE[pred]])
    return s

def backtest(H):
    """Taux de réussite de chaque stratégie sur l'historique (toutes et 10 dernières)."""
    tot, rec = {}, {}
    for t in range(1, len(H)):
        x = H[t]; st = strategies(H[:t], x.get("ha"), x.get("aa"))
        for k, (_, pred) in st.items():
            ok = pred == x["h"]; a = tot.setdefault(k, [0, 0]); a[0] += ok; a[1] += 1
            if t >= len(H) - 10: b = rec.setdefault(k, [0, 0]); b[0] += ok; b[1] += 1
    return tot, rec

def estimation(H, ha=None, aa=None):
    """Probabilité estimée de chaque coup du joueur : vote des stratégies pondéré par leur réussite récente."""
    st = strategies(H, ha, aa); tot, rec = backtest(H); w = Counter({"P": 1, "F": 1, "C": 1})
    for k, (_, pred) in st.items():
        r = rec.get(k, [0, 0]); w[pred] += (r[0] + 1) / (r[1] + 3) * 3
    s = sum(w.values()); return {m: w[m] / s for m in "PFC"}, st, tot, rec

# ------------------------------------------------------------------ appel au modèle
STATS = {"appels": 0, "ms": 0}
def appel(input_, questions):
    corps = {"model": "gemini-decision-1", "input": input_, "questions": questions}
    for essai in range(8):
        try:
            t = time.time(); req = urllib.request.Request(API, json.dumps(corps).encode(), {"x-goog-api-key": KEY, "Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=60))["answers"]; STATS["appels"] += 1; STATS["ms"] += int((time.time() - t) * 1000); return r
        except urllib.error.HTTPError as e:
            if e.code == 400: raise RuntimeError(e.read()[:300].decode(errors="ignore"))
            time.sleep(min(30, 2 * 2 ** essai))
        except Exception: time.sleep(1 + essai)
    raise RuntimeError("API Gemini indisponible")

def top(a, n=4): return sorted(a["probabilities"].items(), key=lambda x: -x[1])[:n]

PROFILS = {"repetitif": "rejoue souvent le même coup", "cycleur": "tourne dans un ordre fixe", "imitateur": "copie mes coups", "contreur": "cherche à battre mon dernier coup",
           "wsls": "garde après une victoire, change après une défaite", "aleatoire": "imprévisible, sans motif clair", "bluffeur": "ment dans ses annonces",
           "honnete": "joue ce qu'il annonce", "calculateur": "réfléchit en niveaux (il anticipe mes contres)", "tilt": "frustré, il joue sous le coup de l'émotion",
           "prudent": "évite les risques, joue l'égalité", "provocateur": "cherche à me déstabiliser"}
LECTURES = {"repete_victoire": "Rejoue-t-il le même coup après une victoire ?", "change_defaite": "Change-t-il de coup après une défaite ?",
            "ment": "Ment-il dans ses annonces ?", "contre_annonce": "Cherche-t-il à contrer mes annonces ?", "tilt": "Est-il en train de s'énerver ou de perdre ses moyens ?",
            "me_lit": "Arrive-t-il à anticiper mes coups ?", "previsible": "Est-il prévisible en ce moment ?", "parie": "Prend-il des risques avec les paris ?"}
POSTURES = {"agressif": "prendre des risques pour creuser l'écart", "prudent": "limiter les pertes", "piegeur": "lui tendre un piège sur plusieurs tours",
            "patient": "observer et accumuler des informations", "deroutant": "casser mes propres habitudes pour qu'il ne me lise pas", "achever": "finir la partie vite"}
PROVOCS = {"rien": "(rester silencieux)", "lis": "« Je lis en toi comme dans un livre. »", "repete": "« Tu sais que tu répètes, n'est-ce pas ? »",
           "peur": "« Tu as peur de jouer ciseaux, je le sens. »", "facile": "« C'était facile. »", "bravo": "« Joli coup. Ça ne se reproduira pas. »",
           "verite": "« Cette fois je te dis la vérité. »", "mensonge": "« Tu crois vraiment que je mens ? »", "patience": "« Prends ton temps. Je t'attends. »",
           "piege": "« Tu viens de tomber dans mon piège. »", "doute": "« Tu hésites… intéressant. »", "respect": "« Tu es plus fort que je pensais. »"}

def tableau(H, n=15):
    lignes = []
    for i, x in enumerate(H[-n:], start=max(1, len(H) - n + 1)):
        t = f"{i}. phase {x['phase']} : lui {NOM[x['h']]}"
        if x.get("ha"): t += f" (annoncé {NOM[x['ha']]})"
        if x.get("hp"): t += f" (pariait que je jouerais {NOM[x['hp']]})"
        t += f" / moi {NOM[x['a']]}" + (f" (annoncé {NOM[x['aa']]})" if x.get("aa") else "") + f" → {({'v': 'il gagne', 'd': 'je gagne', 'e': 'égalité'})[issue(x['h'], x['a'])]}"
        lignes.append(t)
    return "\n".join(lignes) or "aucune manche jouée"

def contexte(g, ha=None, aa=None):
    H = g["hist"]; hs = [x["h"] for x in H]; h1 = set(x["h"] for x in H if x["phase"] == 1); a1 = set(x["a"] for x in H if x["phase"] == 1)
    regle = ("PHASE 1 : victoire 3, égalité 1, défaite 0. La phase s'arrête quand les deux joueurs ont joué chacun les trois coups au moins une fois, "
             f"ou après {MAX_P1} manches. Garder un coup inutilisé prolonge la phase. Les points sont conservés pour la phase 2.\n"
             f"Coups déjà utilisés en phase 1 : lui {', '.join(NOM[m] for m in sorted(h1)) or 'aucun'} ; moi {', '.join(NOM[m] for m in sorted(a1)) or 'aucun'}."
             if g["phase"] == 1 else
             f"PHASE 2 : victoire +3, égalité 0, défaite −2. Chacun peut annoncer un coup (vrai ou faux) : gagner en tenant parole +2, gagner en bluffant +1. "
             f"Chacun peut parier sur le coup adverse : mise 1, gain 3 si juste. Chacun a reçu 10 points de mise de départ. Premier à {BUT} gagne, à 0 on perd, sinon après {MAX_P2} manches le plus haut l'emporte.")
    ann = sum(1 for x in H if x.get("ha")); vrai = sum(1 for x in H if x.get("ha") and x["ha"] == x["h"])
    cont = sum(1 for x in H if x.get("aa") and x["h"] == CONTRE[x["aa"]]); nmine = sum(1 for x in H if x.get("aa"))
    return (f"Tu es l'IA dans un duel psychologique de pierre-feuille-ciseaux contre un humain. Ton but ultime : gagner la partie.\n{regle}\n"
            f"Score : toi {g['score']['ia']}, lui {g['score']['h']}. Manche {g['manche'] + 1}, phase {g['phase']}.\n"
            f"Ses coups au total : " + ", ".join(f"{NOM[m]} {hs.count(m)}" for m in "PFC") + "\n"
            + (f"Ses annonces : {ann}, dont {vrai} vraies. Il a contré mon annonce {cont} fois sur {nmine}.\n" if g["phase"] == 2 else "")
            + (f"Ma lecture précédente de lui : {g['lecture']}\n" if g["lecture"] else "")
            + (f"CE TOUR, il annonce : {NOM[ha] if ha else 'rien'}.\n" if g["phase"] == 2 and aa is not None else "")
            + (f"CE TOUR, j'ai annoncé : {NOM[aa] if aa != '-' else 'rien'}.\n" if aa else "")
            + f"Historique (les plus récentes en bas) :\n{tableau(H)}")

def lire(g, avec_annonce):
    """Appel 1 : lecture psychologique du joueur, posture, provocation (et annonce en phase 2)."""
    H = g["hist"]; ctx = contexte(g); q = {
        "profil": {"type": "choice", "instructions": "Quel profil décrit le mieux ce joueur d'après ses choix ?", "criteria": PROFILS},
        "posture": {"type": "choice", "instructions": "Quelle posture adopter ce tour-ci pour gagner la partie ?", "criteria": POSTURES},
        "provoc": {"type": "choice", "instructions": "Quelle phrase lui dire pour peser sur son esprit ce tour-ci ?", "criteria": PROVOCS}}
    for k, t in LECTURES.items():
        if g["phase"] == 1 and k in ("ment", "contre_annonce", "parie"): continue
        q["l_" + k] = {"type": "noul", "instructions": t}
    if avec_annonce:
        est, st, tot, rec = estimation(H); repond = Counter(x["h"] for x in H if x.get("aa"));
        opts = {"rien": "Ne rien annoncer (aucun bonus possible, aucune information donnée)"}
        for m in "PFC":
            cnt = sum(1 for x in H if x.get("aa") == m); contre = sum(1 for x in H if x.get("aa") == m and x["h"] == CONTRE[m])
            info = f" Quand j'ai annoncé {NOM[m]}, il l'a contré {contre} fois sur {cnt}." if cnt else ""
            opts["vrai " + m] = f"Annoncer {NOM[m]} et le jouer vraiment (+2 si je gagne). Il joue {NOM[m]} à environ {est[m]:.0%}.{info}"
            opts["bluff " + m] = f"Annoncer {NOM[m]} pour le pousser à jouer {NOM[CONTRE[m]]}, puis jouer {NOM[CONTRE[CONTRE[m]]]} (+1 si je gagne).{info}"
        q["annonce"] = {"type": "choice", "instructions": "Que lui annoncer avant de jouer ?", "criteria": opts}
    A = appel(ctx, q)
    lect = {"profil": A["profil"]["choice"], "profil_top": top(A["profil"], 3), "posture": A["posture"]["choice"], "provoc": PROVOCS[A["provoc"]["choice"]],
            "traits": {k[2:]: round(v["noul"], 2) for k, v in A.items() if k.startswith("l_")}}
    if avec_annonce: lect["annonce"] = A["annonce"]["choice"]; lect["annonce_top"] = [(q["annonce"]["criteria"][c], p) for c, p in top(A["annonce"], 4)]
    oui = [LECTURES[k].replace(" ?", "").replace("-t-il", "").replace("Est-il", "il est").lower() for k, v in lect["traits"].items() if v >= .6]
    g["lecture"] = f"profil {PROFILS[lect['profil']]} ; " + ("; ".join(oui) if oui else "rien de net") + f" ; ma posture : {POSTURES[lect['posture']]}"
    return lect

def decider(g, ha=None, aa=None, plan=None):
    """Appel 2 : choix du coup parmi des dizaines de stratégies argumentées, et pari en phase 2."""
    H = g["hist"]; est, st, tot, rec = estimation(H, ha, aa if aa != "-" else None); opts = {}
    h1 = set(x["a"] for x in H if x["phase"] == 1)
    for k, (txt, pred) in st.items():
        m = CONTRE[pred]; r = rec.get(k); t = tot.get(k)
        fiab = f" Prédiction juste {r[0]}/{r[1]} sur les 10 dernières, {t[0]}/{t[1]} au total." if r else " Pas encore testée."
        extra = " Attention : c'est mon dernier coup inutilisé en phase 1, le jouer peut terminer la phase." if g["phase"] == 1 and m not in h1 and len(h1) == 2 else ""
        opts["s " + k] = f"Jouer {NOM[m]} — hypothèse : {txt} (il jouerait {NOM[pred]}).{fiab}{extra}"
    for m in "PFC": opts["hasard " + m] = f"Jouer {NOM[m]} sans raison, pour rester imprévisible (il joue {NOM[m]} à ~{est[m]:.0%}, {NOM[BAT[m]]} à ~{est[BAT[m]]:.0%})"
    if plan and plan != aa:
        opts["plan"] = f"Suivre mon plan de bluff : jouer {NOM[plan]} (j'ai annoncé {NOM[aa]} pour qu'il joue {NOM[CONTRE[aa]]})"
    if aa and aa != "-":
        opts["parole"] = f"Tenir parole : jouer {NOM[aa]} comme annoncé (+2 si je gagne)"
    ctx = contexte(g, ha, aa) + f"\nEstimation de son prochain coup : " + ", ".join(f"{NOM[m]} {est[m]:.0%}" for m in "PFC") + "."
    q = {"coup": {"type": "choice", "instructions": "Quel coup jouer pour gagner la partie, d'après tout ce que je sais de lui ?", "criteria": opts}}
    if g["phase"] == 2:
        q["pari"] = {"type": "choice", "instructions": "Sur quel coup de sa part parier (mise 1, gain 3) ?", "criteria":
                     {"aucun": "Ne pas parier", **{m: f"Parier qu'il joue {NOM[m]} (estimé à {est[m]:.0%})" for m in "PFC"}}}
    A = appel(ctx, q); c = A["coup"]["choice"]
    if c.startswith("s "): coup = CONTRE[st[c[2:]][1]]
    elif c.startswith("hasard"): coup = c[-1]
    elif c == "plan": coup = plan
    else: coup = aa
    pari = A["pari"]["choice"] if "pari" in A and A["pari"]["choice"] != "aucun" else None
    return coup, pari, {"choix": opts[c], "top": [(opts[k], p) for k, p in top(A["coup"], 5)], "conf": A["coup"]["confidence"], "options": len(opts),
                        "estimation": est, "pari_top": top(A["pari"], 4) if "pari" in A else None}

# ------------------------------------------------------------------ déroulé
def etat_public(g):
    return {k: g[k] for k in ("phase", "manche", "score", "fin", "ia_annonce")} | {"hist": g["hist"][-40:], "stats": STATS,
            "attente": g["attente"] is not None, "regles": {"MAX_P1": MAX_P1, "MAX_P2": MAX_P2, "BUT": BUT}}

def jouer_p1(g, h):
    lect = lire(g, False); a, _, dec = decider(g)
    r = issue(h, a); g["score"]["h"] += PTS["p1"][r]; g["score"]["ia"] += PTS["p1"][{"v": "d", "d": "v", "e": "e"}[r]]
    g["hist"].append({"phase": 1, "h": h, "a": a, "lect": lect, "dec": dec, "pts": {"h": PTS["p1"][r], "ia": PTS["p1"][{"v": "d", "d": "v", "e": "e"}[r]]}})
    g["manche"] += 1
    if fin_phase1(g):
        g["phase"] = 2; g["hist"][-1]["fin_phase1"] = True; g["score"]["h"] += 10; g["score"]["ia"] += 10

def annoncer(g, ha):
    lect = lire(g, True); c = lect["annonce"]
    aa = None if c == "rien" else c[-1]; coup_prevu = None if c == "rien" else (c[-1] if c.startswith("vrai") else CONTRE[CONTRE[c[-1]]])
    g["attente"] = {"ha": ha, "aa": aa, "lect": lect, "plan": coup_prevu}; g["ia_annonce"] = aa
    return lect

def jouer_p2(g, h, hp):
    w = g["attente"]; ha, aa = w["ha"], w["aa"]
    a, ap, dec = decider(g, ha, aa or "-", w["plan"])
    ph, det_h = points_p2(h, a, ha, hp); pa, det_a = points_p2(a, h, aa, ap)
    g["score"]["h"] += ph; g["score"]["ia"] += pa; g["manche"] += 1
    g["hist"].append({"phase": 2, "h": h, "a": a, "ha": ha, "aa": aa, "hp": hp, "ap": ap, "lect": w["lect"], "dec": dec, "plan": w["plan"],
                      "pts": {"h": ph, "ia": pa}, "det": {"h": det_h, "ia": det_a}})
    g["attente"] = None; g["ia_annonce"] = None
    s = g["score"]; n2 = sum(1 for x in g["hist"] if x["phase"] == 2)
    if s["h"] >= BUT or s["ia"] >= BUT or s["h"] <= 0 or s["ia"] <= 0 or n2 >= MAX_P2:
        g["fin"] = "h" if (s["h"] > s["ia"]) else "ia" if s["ia"] > s["h"] else "egalite"

import hashlib, secrets, urllib.parse
JETON = hashlib.sha256(("lis-moi:" + MDP).encode()).hexdigest()[:32]
class H(http.server.BaseHTTPRequestHandler):
    def cookies(self):
        return dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
    def ok(self): return not MDP or self.cookies().get("acces") == JETON
    def rep(self, data, ctype="application/json", code=200, extra=()):
        b = data.encode() if isinstance(data, str) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", ctype + "; charset=utf-8")
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def partie(self):
        vid = self.cookies().get("joueur")
        if not vid or vid not in PARTIES:
            if len(PARTIES) > 200: PARTIES.clear()
            vid = vid or secrets.token_hex(12); PARTIES[vid] = nouvelle()
        self._vid = vid; return PARTIES[vid]
    def rep_jeu(self, data):
        self.rep(data, extra=[("Set-Cookie", f"joueur={self._vid}; Path=/; HttpOnly; SameSite=Lax; Max-Age=86400")])
    def do_GET(self):
        if self.path == "/sante": return self.rep("ok", "text/plain")
        if not self.ok(): return self.rep(PAGE_MDP, "text/html")
        if self.path == "/etat": return self.rep_jeu(etat_public(self.partie()))
        self.rep(open(os.path.join(DIR, "page.html"), encoding="utf-8").read(), "text/html")
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); brut = self.rfile.read(n) or b"{}"
        if self.path == "/entrer":
            mdp = urllib.parse.parse_qs(brut.decode()).get("mdp", [""])[0]
            if MDP and secrets.compare_digest(mdp, MDP):
                self.send_response(303); self.send_header("Location", "/")
                self.send_header("Set-Cookie", f"acces={JETON}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"); self.end_headers(); return
            return self.rep(PAGE_MDP.replace("<button", "<p style='color:#ff5a5f;margin:0'>Mot de passe incorrect</p><button"), "text/html")
        if not self.ok(): return self.rep({"erreur": "Accès refusé"}, code=403)
        d = json.loads(brut); G = self.partie()
        try:
            if self.path == "/nouvelle": PARTIES[self._vid] = G = nouvelle(); return self.rep_jeu(etat_public(G))
            if G["fin"]: return self.rep_jeu(etat_public(G))
            if self.path == "/jouer" and G["phase"] == 1: jouer_p1(G, d["coup"])
            elif self.path == "/annoncer" and G["phase"] == 2 and not G["attente"]: annoncer(G, d.get("annonce"))
            elif self.path == "/jouer" and G["phase"] == 2 and G["attente"]: jouer_p2(G, d["coup"], d.get("pari"))
            self.rep_jeu(etat_public(G) | {"lecture_annonce": G["attente"]["lect"] if G["attente"] else None})
        except Exception as e:
            self.rep({"erreur": str(e)}, code=500)
    def log_message(self, *a): pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000")); hote = "0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1"
    print(f"Ouvre http://localhost:{port}", flush=True)
    http.server.ThreadingHTTPServer((hote, port), H).serve_forever()
