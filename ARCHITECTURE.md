# ARCHITECTURE : DAILY

## 1. Vue d'ensemble

Application locale, mono-utilisateur, trois espaces sur une base SQLite unique :

| Espace | Rôle | Alimenté par |
|---|---|---|
| FEED | Tous les articles collectés (lecteur RSS) | collecte |
| DISCOVER | Articles pertinents (premier filtre éditorial) | évaluation IA : `relevant` |
| DAILY | Briefing matinal en 4 rubriques (second filtre, plus exigeant) | évaluation IA : `daily` |

```
┌────────────── Frontend React (FEED · DISCOVER · DAILY) ──────────────┐
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTP JSON (127.0.0.1 uniquement)
┌───────────────────────────────▼──────────────────────────────────────┐
│ API FastAPI (routes minces, aucune logique métier)                   │
├──────────────────────────────────────────────────────────────────────┤
│ Services : sources · articles · état · sélection · journal · runs    │
├───────────────┬───────────────┬───────────────┬──────────────────────┤
│ collector     │ pipeline      │ ai            │ journal / export     │
│ feedparser    │ normalisation │ LLMProvider   │ Jinja → HTML sans JS │
│ GET condition.│ dédup, préfil.│ → Ollama      │ → dossier iCloud     │
├───────────────┴───────────────┴───────────────┴──────────────────────┤
│ Couche DB (SQLite, WAL, FTS5) : source de vérité                     │
└──────────────────────────────────────────────────────────────────────┘
```

En production locale, FastAPI sert aussi le frontend compilé (une seule commande à lancer). Le serveur de
développement Vite n'est utilisé que pendant le développement.

## 2. Arborescence

```
daily/
├── README.md · ARCHITECTURE.md · CLAUDE.md · pyproject.toml · requirements-dev.txt
├── config/
│   ├── settings.toml            # réglages par défaut (versionné)
│   ├── settings.local.toml      # vos réglages (ignoré par git) : chemin iCloud, modèle...
│   ├── categories.toml          # thèmes → rubriques DAILY
│   ├── sources.toml             # sources initiales (amorçage de la base uniquement)
│   ├── profile.md               # vos centres d'intérêt (injectés dans le prompt)
│   └── prompts/                 # prompts versionnés (phase 4)
├── backend/
│   ├── app/
│   │   ├── core/                # config, timeutil (dates UTC ISO-8601)
│   │   ├── db/                  # connection, migrate, seed, migrations/*.sql
│   │   ├── main.py              # fabrique de l'application FastAPI (create_app)
│   │   ├── api/                 # routes (articles, sources, folders, runs, ai, discover), models, queries, deps
│   │   ├── collector/           # fetch, parse, normalize, store (phase 2)
│   │   ├── pipeline/            # collect, dedup, runs, manager (collecte et/ou évaluation en arrière-plan, annulable)
│   │   ├── ai/                  # provider (LLMProvider + OllamaProvider), evaluator, schemas, prompts, ollama (client), errors
│   │   ├── benchmark/           # échantillon, étiquettes, métriques, rapport (phase 2b, outillage dev)
│   │   ├── selection/           # evaluate (incrémental), prefilter, profile, thresholds, calibration
│   │   ├── journal/             # génération HTML (phase 5)
│   │   └── export/              # iCloud, index des archives (phase 6)
│   └── tests/
├── frontend/                    # React + Vite + TypeScript : src/ (api, hooks, components, lib), tests/, dist/ (compilé, livré)
├── e2e/                         # banc d'essai optionnel : vrais serveurs + navigateur Chromium
├── data/                        # ignoré par git : daily.db, archive/
└── scripts/                     # run, init_db, check_env, check_feeds, collect, evaluate, calibrate, label_articles, benchmark_ollama
```

## 3. Modèle de données

Schéma complet : `backend/app/db/migrations/0001_initial.sql`.

| Table | Rôle |
|---|---|
| `folders`, `sources` | dossiers et flux ; « supprimer » = archiver ; ETag/Last-Modified pour le GET conditionnel |
| `articles` | **une ligne par article** (`url_hash` unique) ; titre/description originaux ; `title_key` (titre normalisé), `image_url` ; `cluster_id`, `dedup_method`, `dedup_score` |
| `article_sources` | liens N-N article ↔ source (un article peut venir de plusieurs flux) |
| `story_clusters` | regroupe les articles d'un même sujet ; le représentant est le plus récent |
| `categories` | thèmes fins → rubrique DAILY (synchronisée depuis `config/categories.toml`) |
| `ai_evaluations` | historique des évaluations (modèle, prompt, scores, `reason`, réponse brute, `is_current`) |
| `article_overrides` | vos décisions manuelles (priment sur l'IA, jamais écrasées) |
| `article_state` | lu/non lu, favoris |
| `daily_issues`, `daily_issue_items` | journaux générés ; instantané figé de chaque numéro |
| `pipeline_runs`, `fetch_logs` | historique des générations et des collectes par flux |
| `editorial_profiles` | centres d'intérêt versionnés injectés dans le prompt |
| `app_settings` | réglages modifiables depuis l'interface |
| `articles_fts` | recherche plein texte (FTS5, insensible aux accents et à la casse) |

Vues : `v_article_representative` (dernier paru par sujet), `v_article_effective` (décision manuelle sinon IA ;
un article DAILY est toujours pertinent).

## 4. Pipeline

1. Collecte RSS (GET conditionnel, timeouts, erreurs par flux sans bloquer les autres)
2. Normalisation (URL canonique sans paramètres de suivi, dates en UTC, texte nettoyé)
3. Déduplication : URL canonique + titre normalisé (phase 2) ; similarité de titres (phase 4)
4. Préfiltre déterministe (dates, langue, contenu manifestement hors sujet)
5. Évaluation Ollama des articles représentants (JSON structuré validé)
6. Calcul de `relevant` et `daily` (scores + seuils) et attribution de la catégorie
7. Enregistrement dans SQLite
8. Génération du numéro DAILY (instantané) puis du HTML
9. Export iCloud et mise à jour de l'index des archives

## 5. Journal de décisions

| Date | Décision |
|---|---|
| 2026-11-22 | Pile validée : Python, FastAPI, feedparser, SQLite, Ollama, React + Vite (TypeScript) |
| 2026-11-22 | **arXiv abandonné** (volume trop élevé pour un modèle local ; préprints rarement « importants ») |
| 2026-11-22 | **Doublons : on garde le dernier paru** ; les autres restent en base, masqués par défaut dans FEED |
| 2026-11-22 | **Langue d'origine conservée** : aucun titre ni extrait traduit ; seule la `reason` est en français |
| 2026-11-22 | Un seul état « lu » partagé entre FEED, DISCOVER et DAILY |
| 2026-11-22 | Journal HTML sans JavaScript (aperçu iOS « Fichiers » peu fiable avec JS), à confirmer sur iPhone en phase 6 |
| 2026-11-22 | Taxonomie : thèmes fins reliés aux 4 rubriques (`config/categories.toml`) |
| 2026-11-22 | Extraction plein texte désactivée par défaut, à la demande pour les cas limites |
| 2026-11-22 | Supprimer une source = l'archiver ; ses articles restent dans FEED |
| 2026-11-22 | Environnement : 16 Go de RAM, Python 3.12 (Homebrew), Node 22, Ollama 0.40, `qwen2.5:7b` pour les premiers tests |
| 2026-11-22 | Projet dans `~/Developer/daily` (pas dans Documents/Bureau, synchronisés par iCloud) |
| 2026-11-22 | Collecte : `httpx` télécharge, `feedparser` analyse ; descriptions nettoyées du HTML (texte intact) ; `image_url` conservée si le flux en fournit une |
| 2026-11-22 | Regroupement par titre exact : ≥ 4 mots et ≤ 72 h d'écart (réglable) ; la similarité de titres arrive en phase 4 |
| 2026-11-22 | `sources.toml` amorce seulement la base ; la gestion des sources se fait ensuite depuis l'interface |
| 2026-11-22 | Phase 2b : modèles candidats `qwen2.5:7b`, `qwen3:8b`, `gemma4:e4b`, téléchargés un par un (disque limité) |
| 2026-11-22 | `pydantic` ajouté : validation stricte des réponses du modèle |
| 2026-11-22 | Descriptions nettoyées (préfixes/suffixes parasites des flux) pour le modèle seulement ; texte affiché inchangé |
| 2026-11-22 | **Modèle retenu : `gemma4:e4b`** (≈ 2 s/article, JSON valide 60/60, pièges 2/2 aux deux échelles) ; qwen2.5:7b écarté (le plus lent, un piège raté en 0-3) ; qwen3:8b gardé en repli |
| 2026-11-22 | Étiquettes de référence trop généreuses (18 « d » sur 60) : révision des « d » avec critère strict, mesure par AUC, scores utilisés plutôt que les booléens du modèle |
| 2026-11-22 | Phase 3 en deux étapes : 3a (API, essayable dans `/docs`) puis 3b (interface). `fastapi` et `uvicorn` ajoutés ; `httpx2` en développement (client de test de Starlette) |
| 2026-11-22 | Phase 3b livrée : frontend sans bibliothèque d'interface ni de routage ; article marqué lu à l'ouverture dans le navigateur ou manuellement ; pages de 50 articles ; raccourcis j/k/m/s/o ; filtre par catégorie reporté à la phase 4 |
| 2026-11-22 | Sécurité locale : écoute 127.0.0.1, contrôle de l'en-tête Host, aucun CORS, JSON obligatoire |
| 2026-11-22 | Interface servie avec une CSP stricte (aucun script ni style en ligne, connexions limitées à l'application, aucune intégration dans une page tierce) ; contenu des flux rendu comme texte |
| 2026-11-22 | Interface livrée compilée (`frontend/dist`) avec `package-lock.json` : `python scripts/run.py` suffit, Node n'est requis que pour la modifier |
| 2026-11-22 | Contrat API ↔ interface vérifié automatiquement (`test_frontend_contract.py`) ; essai de bout en bout dans un vrai navigateur (`e2e/`) |
| 2026-11-22 | Ajout de source : aperçu sans écriture, autodécouverte du flux depuis l'adresse d'un site |
| 2026-11-22 | Phase 4 en deux étapes : 4a moteur (livré), 4b interface DISCOVER. Fenêtre de fraîcheur de 7 jours, plafond de 300 articles par passage, évaluation lancée avec « Actualiser » si Ollama répond, annulation, ≈ 10 min pour ≈ 300 articles |
| 2026-11-22 | Décision par scores et seuils (jamais les booléens du modèle), recalculée sur les évaluations existantes quand un seuil change ; « importance » enregistrée mais non exploitée avant DAILY (phase 5) |
| 2026-11-22 | Péremption d'une évaluation : modèle, prompt (nom + empreinte du texte), profil (versionné en base) ou texte corrigé par la source (`input_hash`) ; un échec n'écrase jamais une bonne évaluation ; abandon après 3 échecs identiques ; coupe-circuit sur pannes techniques consécutives |
| 2026-11-22 | Préfiltre déterministe (quiz, podcast, newsletter, webinaire, offre d'emploi, horoscope, mots croisés, live, morning briefing) : écarte sans supprimer, raison visible, règles modifiables et appliquées dans les deux sens |
| 2026-11-22 | Calibration : le volume DAILY est un plafond, jamais un objectif ; seuil proposé = le plus exigeant entre ce plafond et la qualité mesurée sur les étiquettes (milieu du plateau des meilleurs F1) ; lot 2 d'étiquettes pour vérifier |
| 2026-11-22 | **Piste à valider en phase 4** (tranchée : voir ci-dessus) : seuils DAILY calibrés sur la distribution des scores du flux réel (viser ≈ 10-15 articles/jour selon les plafonds par rubrique), les étiquettes ne servant qu'à vérifier le classement |
| 2026-11-22 | Deux échelles de score comparées (0-10 et 0-3) ; seuils définitifs tirés du benchmark. Jeu de référence : ~60 articles étiquetés par l'utilisateur ; articles piégés pour l'injection |
| 2026-12-05 | Phase 4b livrée : interface DISCOVER (thèmes, historique par jour, source, filtres), filtre par catégorie dans FEED, section « Pourquoi cet article ? » (scores, justification, préfiltre, décisions manuelles, réévaluation), état d'Ollama et « Actualiser » couplé à l'évaluation + annulation ; route `GET /api/categories` ajoutée (source de vérité unique depuis SQLite) |
| 2026-12-05 | Phase 5 livrée : sélection DAILY (plafonds souples, fenêtre de non-répétition `daily_repeat_window_days`, aucun numéro vide créé), instantanés figés (`daily_issues` / `daily_issue_items`), journal HTML autonome sans JS généré en Python standard (`html.escape`, sans nouvelle dépendance) dans `data/archive/` avec `index.html`, API `/api/daily/*`, `scripts/generate_daily.py` et page DAILY (bouton « Récap » ; bouton de collecte renommé « Recherche d'articles ») |
| 2026-12-08 | Phase 6 livrée : export iCloud configurable (`backend/app/export/icloud.py`, copie atomique du numéro et de `index.html` vers `[export] icloud_dir`), export automatique après **Récap**, route `POST /api/daily/issues/{id}/export`, bouton **Exporter iCloud** et script `scripts/export_daily.py` |
| 2026-12-08 | Phase 7 livrée : recherche FTS5 avancée (`"..."`, `-mot`) et filtre sélection IA dans FEED, page Réglages (`#/settings`, `GET`/`PUT /api/settings` vers `config/profile.md` et `config/settings.local.toml`), job quotidien (`scripts/daily_job.py`) et agent `launchd` (`scripts/install_launchd.py`) |
| 2026-12-10 | Correctifs d'audit : protection CSRF (`Origin`/`Sec-Fetch-Site`/`Referer`), garde SSRF (`is_public_url`) et streaming borné dans `fetch_feed`, déduplication par similarité de titres (`SequenceMatcher`), verrou inter-processus partagé (`PipelineFileLock`) + attente réseau au réveil, `scripts/run.py` idempotent, `Cache-Control: no-cache` sur `index.html`, palette Crème & Bleu Pétrole avec bascule clair/obscur |

**Décision ouverte :** sources supplémentaires pour SCIENTIFIC BREAKTHROUGHS et SOMETHING DIFFERENT (aucune source
dédiée à l'archéologie/histoire/culture à ce jour). À trancher plus tard (ajout manuel prévu).

## 6. Sources initiales (à tester en phase 2)

Guardian World · BBC World · Le Monde International · Quanta Magazine · Nature · Physics World ·
APS Physics (`https://feeds.aps.org/rss/recent/physics.xml`) · ScienceDaily.
Chaque flux est testé (`scripts/check_feeds.py`) avant intégration.

## 7. Plan de développement

| Phase | Contenu | Livrable testable |
|---|---|---|
| 1 | Socle : schéma, config, catégories, scripts, tests, documentation | `pytest` passe, base créée, Ollama joignable |
| 2 | Collecte : feedparser, GET conditionnel, normalisation, URL canonique, dédup (URL + titre), journalisation par source, `check_feeds.py` | la base se remplit avec 3-4 sources |
| 2b | Benchmark Ollama : ~100 articles, temps par article, JSON valide, comparaison de 2-3 modèles | rapport de vitesse et de qualité |
| 3 | FEED : API + React (liste, filtres, lu/non lu, favoris, recherche, gestion des sources et dossiers) | lecteur RSS utilisable |
| 4a | Moteur d'évaluation incrémentale : `LLMProvider`, préfiltre, péremption, coupe-circuit, annulation, API (IA, DISCOVER, décisions manuelles), `evaluate.py`, `calibrate.py`, lots d'étiquettes | articles évalués et seuils calibrés sur le flux réel |
| 4b | Interface : page DISCOVER (par thème, historique), filtre par catégorie dans FEED, « Pourquoi cet article ? », décisions manuelles, Actualiser avec évaluation, état d'Ollama | DISCOVER utilisable |
| 5 | DAILY : second filtre, 4 rubriques, instantanés de numéros, HTML sans JS, archives | journal HTML généré et archivé |
| 6 | Export iCloud configurable, index des archives, tests iPhone (aperçu Fichiers, hors ligne) | journal lu sur iPhone Mac éteint |
| 7 | Recherche avancée, profil éditorial, performances, automatisation (launchd, réveil planifié) | lancement quotidien automatique |

## 8. Collecte incrémentale

État suivi **article par article** (pas par horodatage de dernière exécution) : une collecte interrompue reprend sans rien perdre.

| Situation (flux de 100 articles) | Écritures en base |
|---|---|
| Première collecte | 1 018 lignes |
| Même flux, relancé | 4 lignes (journal et état de la source) ; aucun article réécrit |
| 2 nouveaux articles + 1 titre corrigé | 29 lignes (dont l'index de recherche) |
| Serveur avec ETag, flux inchangé | réponse 304 : rien n'est téléchargé ni analysé |

Limites : sans ETag, le flux est relu et chaque entrée comparée (≈ 17 ms pour 100 entrées) ; seules les 100 premières entrées
d'un flux sont lues (`max_articles_per_feed`). Phase 4 : l'évaluation IA suivra la même logique (articles sans évaluation courante,
représentants, récents), avec réévaluation si le modèle, le prompt ou le profil changent, **ou si le titre/la description a été
corrigé** (empreinte du texte évalué à ajouter à `ai_evaluations`).

## 9. Évaluation incrémentale (DISCOVER)

Même principe que la collecte : l'état est suivi **article par article** (jamais par horodatage de dernière exécution), donc une exécution
interrompue (Ctrl+C, panne d'Ollama, arrêt de l'application) reprend exactement où elle s'était arrêtée.

| Un article est évalué si... | Sinon |
|---|---|
| il est récent (fenêtre de fraîcheur), représentant de son sujet, non écarté par le préfiltre | il reste dans FEED, jamais perdu |
| et n'a pas d'évaluation à jour : nouveau, texte corrigé (`input_hash`), modèle / prompt / profil modifié | rien n'est rappelé : zéro appel au modèle |

Modèle de données ajouté (migration 0003) : `ai_evaluations.input_hash`, `pipeline_runs.articles_to_evaluate` et `note`, et la vue
`v_article_effective` v2 (décision manuelle > IA ; « pas pertinent » retire aussi de DAILY ; colonnes `evaluated_at` et
`override_updated_at` pour l'historique des sélections).

Chaîne d'une exécution : collecte (facultative) → préfiltre → seuils → évaluation article par article (progression écrite dans
`pipeline_runs`) → clôture. Après une collecte réussie, une évaluation impossible est une remarque, pas un échec.
