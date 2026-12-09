# 🛒 Veille bonnes affaires (Suisse)

Webapp personnelle : vous listez vos envies (produit + prix max), l'app scanne 4 fois par jour des sites
suisses (Digitec, Galaxus, Ricardo, Brack, Interdiscount, MediaMarkt, Fnac) et, en option, Amazon via l'API
officielle, puis vous envoie un récapitulatif sur Telegram — jamais deux fois la même offre, sauf si le prix baisse.

Stack : Python 3.12, FastAPI, SQLModel/SQLite, httpx + BeautifulSoup (Playwright en repli), APScheduler (Europe/Zurich), Jinja2 + HTMX + Tailwind.

## ⚠️ À savoir avant de commencer

- **Les parseurs n'ont pas pu être validés contre les vrais sites** lors de la création du projet : Digitec/Galaxus (Akamai) et les autres
  bloquent les IP de datacenter. Les tests utilisent des fixtures *synthétiques* (`tests/fixtures/`).
  **Première chose à faire sur votre machine/serveur** : Paramètres › Sites › « Tester ce site » pour chacun, ou
  `python -m tools.capture digitec "ps5"`. Si un site renvoie 0 résultat, capturez la page avec `--browser`, ajustez la regex de lien
  (`link_re`) ou les clés JSON dans `scrapers/<site>.py`, puis ajoutez un test.
- Les modèles d'URL de recherche sont ceux du cahier des charges (conformes à ce que je connais des sites, non vérifiés en direct) ; modifiables dans l'interface.
- Un site qui répond 403/429/captcha passe « en erreur » dans Paramètres et n'est pas retenté avant 6 h (bouton « Réactiver »). Le scraping peut aller à l'encontre des CGU de certains sites : usage personnel, faible fréquence.
- Protégez l'interface si elle est accessible depuis Internet : `APP_USERNAME` / `APP_PASSWORD` dans `.env` (HTTP Basic), idéalement derrière HTTPS.

## Telegram : créer le bot et récupérer le chat_id

1. Dans Telegram, ouvrez **@BotFather** › `/newbot` › choisissez un nom et un identifiant se terminant par `bot`. Il vous donne le **token** (`123456:ABC-…`).
2. Ouvrez la conversation avec **votre** bot et envoyez-lui n'importe quel message (`/start`).
3. Visitez `https://api.telegram.org/bot<TOKEN>/getUpdates` : cherchez `"chat":{"id":123456789,…}` — c'est le **chat_id**
   (pour un groupe : nombre négatif ; ajoutez le bot au groupe et envoyez un message).
4. Saisissez token et chat_id dans **Paramètres › Telegram** (ou dans `.env`), puis « Envoyer un message test ».

## Lancer en local

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
playwright install chromium        # repli navigateur (optionnel mais recommandé)
cp .env.example .env               # puis éditez-le
uvicorn app.main:app --reload
```
Ouvrez http://127.0.0.1:8000. Tests : `pytest`.

## Lancer avec Docker

```bash
cp .env.example .env && nano .env
docker compose up -d --build
docker compose logs -f
```
La base SQLite est dans `./data` (à sauvegarder). Mise à jour : `git pull && docker compose up -d --build`.

## Déployer sur un VPS ou un Raspberry Pi

1. Installez Docker (`curl -fsSL https://get.docker.com | sh`) puis copiez le projet (git/rsync).
2. Renseignez `.env` (**définissez `APP_PASSWORD`**), `docker compose up -d --build`.
3. Raspberry Pi 64 bits (Pi 4/5) : fonctionne tel quel (image arm64) ; Chromium est lancé à la demande, un seul à la fois. Sur Pi 3/32 bits, mettez `USE_BROWSER_FALLBACK=false`.
4. Accès distant sûr : dans `docker-compose.yml` publiez `127.0.0.1:8000:8000`, puis un reverse proxy HTTPS (Caddy : `veille.exemple.ch { reverse_proxy 127.0.0.1:8000 }`) ou un VPN (Tailscale/WireGuard).
5. L'heure suit Europe/Zurich quel que soit le fuseau du serveur.

## Fonctionnement

- **Correspondance** : prix ≤ prix max, tous les mots du mot-clé dans le titre (casse/accents ignorés, mots entiers), aucun mot exclu. Déduplication par URL normalisée ; renvoi seulement si le prix baisse.
- **Scrapers** : JSON embarqué d'abord (JSON-LD, `__NEXT_DATA__`), puis cartes HTML ; si la page brute n'a aucun produit → Playwright. User-Agent réaliste, 2–5 s entre deux requêtes d'un même site, jamais en parallèle sur un site, 2 essais, une panne n'arrête pas le scan.
- **Ricardo** : « Achat immédiat » vs « Enchère » (prix actuel + date de fin affichés).
- **Liens de recherche** : URL personnalisées (ex. Ricardo filtrée) ; prix max optionnel.
- **Telegram** : un message par scan, groupé envie › site, découpé sous 4096 caractères ; « Rien de nouveau » optionnel. Si Telegram est injoignable, les offres sont renvoyées au scan suivant.

## Activer Amazon

Amazon n'est **jamais scrapé** : seule l'API officielle **Creators API** (remplaçante de PA-API 5) est utilisée, via la bibliothèque `python-amazon-paapi` ≥ 6 (`amazon_creatorsapi`).

1. Inscrivez-vous au programme Partenaires Amazon sur **amazon.de** et/ou **amazon.fr** (il n'existe pas d'Amazon suisse).
2. Dans Associates Central › Creators API, créez vos identifiants : *Credential ID* et *Credential Secret*. Notez votre *Partner tag* (ex. `monsite-21`).
3. Dans `.env` :
   ```
   AMAZON_CREDENTIAL_ID=…
   AMAZON_CREDENTIAL_SECRET=…
   AMAZON_PARTNER_TAG=monsite-21
   AMAZON_MARKETPLACES=amazon.de,amazon.fr
   AMAZON_API_VERSION=2.2   # 2.2 = Europe
   ```
4. Redémarrez, puis Paramètres › Sites › « Tester Amazon ».

⚠️ L'accès complet à l'API peut dépendre des ventes générées via vos liens d'affiliation (Amazon peut restreindre ou suspendre l'accès sans ventes qualifiées). Documentation : https://affiliate-program.amazon.com/creatorsapi/docs/en-us/introduction

Détails : prix EUR convertis en CHF au taux du jour (Frankfurter/BCE, cache 24 h) + **marge d'import** (Paramètres › Sites, défaut 0 %) avant comparaison au prix max ; les notifications montrent les deux prix (« 449.– CHF (≈ 479 € sur amazon.de) ») et utilisent les liens d'affiliation renvoyés par l'API. Une requête par mot-clé et par marketplace ; sur erreur 429, aucun nouvel essai immédiat (réessai au scan suivant). Sans identifiants, le module est désactivé (« Amazon : identifiants manquants »). Seules les offres neuves en stock sont retenues.
> Note : les noms de champs de l'API ont été validés contre les modèles du SDK, mais pas contre l'API réelle (pas d'identifiants à la création).

## Structure

```
app/        config, db, models, seed, matching, fx, telegram, scanner, scheduler, web, main
scrapers/   base, common, http, browser, fetch, generic, galaxus, ricardo, brack, interdiscount, mediamarkt, fnac, amazon
templates/  pages Jinja2 + fragments HTMX
tests/      pytest + fixtures/
tools/      capture.py
```
