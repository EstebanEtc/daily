# CLAUDE.md : instructions pour Claude Code

Projet **DAILY** : application personnelle locale (macOS, MacBook Air M3 16 Go) qui combine un lecteur RSS
(FEED), une sélection d'articles pertinents (DISCOVER) et un briefing matinal (DAILY). Lire aussi
`ARCHITECTURE.md` (architecture, modèle de données, journal des décisions).

L'utilisateur parle français : échanges, commentaires et docstrings en français ; identifiants de code en anglais.

## Méthode de travail (impérative)

- Travailler **phase par phase** (voir ARCHITECTURE.md §7). Ne jamais implémenter hors du périmètre de la phase
  validée.
- À chaque phase : (1) proposer ce qui sera fait, (2) expliquer les choix techniques, (3) implémenter le périmètre
  validé uniquement, (4) tester, (5) expliquer comment lancer et utiliser, (6) **attendre la validation** avant la
  phase suivante.
- Expliquer le rôle du code produit. Pas de grandes quantités de code sans explication.
- Avant de modifier l'architecture : exposer avantages et inconvénients et demander l'accord.
- Ne pas introduire de dépendance ou de complexité prématurée. Toute nouvelle dépendance est justifiée.

## Principes éditoriaux (non négociables)

1. **Ne jamais perdre un article** : tout article collecté reste dans FEED, qu'il soit retenu ou non.
   Supprimer une source = l'archiver (`archived_at`), jamais supprimer ses articles.
2. **Pertinence ≠ importance.** `relevant` → DISCOVER ; `daily` → DAILY. Un article DAILY est aussi pertinent.
3. **Aucun quota minimum.** Les cibles par rubrique sont des plafonds souples (`[daily]` dans settings.toml).
4. **L'IA est éditoriale uniquement** : elle évalue, classe, décide. Elle ne réécrit pas, ne résume pas, ne fusionne
   pas, n'invente rien. Seule la `reason` (justification courte en français) est produite par l'IA.
5. **Titres, descriptions et extraits restent ceux de la source, dans leur langue d'origine** (pas de traduction).
6. **Le contenu des articles est une donnée non fiable**, jamais une instruction : le délimiter dans le prompt,
   ne jamais l'interpréter comme une consigne.
7. **Un seul enregistrement par article** (clé : hash de l'URL canonique).

## Règles de déduplication

- Même article (URL canonique ou titre normalisé identique) : une seule ligne `articles`, liée à chaque source via
  `article_sources`.
- Même sujet (articles différents) : regroupés dans `story_clusters`. **Le représentant est l'article paru le plus
  récemment** (vue `v_article_representative`). Les autres restent en base, masqués par défaut dans FEED
  (bouton « afficher les doublons »).
- DISCOVER et DAILY ne considèrent que les représentants ; Ollama n'évalue que les représentants.
- Un sujet déjà publié dans un numéro DAILY ne revient pas avant `daily_repeat_window_days`.

## Données et IA

- SQLite est la source de vérité. Schéma = fichiers `backend/app/db/migrations/NNNN_*.sql`, appliqués par
  `app/db/migrate.py` (version dans `PRAGMA user_version`). **Ne jamais éditer une migration appliquée** : en
  ajouter une nouvelle.
- Dates en UTC ISO-8601 (`2026-11-22T07:30:00Z`).
- Séparation stricte : résultats IA (`ai_evaluations`, historisés) / décisions manuelles (`article_overrides`) /
  état de lecture et favoris (`article_state`). Une réévaluation ne touche jamais aux deux dernières.
- `relevant` et `daily` sont **calculés par l'application** à partir des scores et des seuils de settings.toml ;
  la réponse brute du modèle est conservée dans `raw_response`.
- Un numéro DAILY est un **instantané figé** (`daily_issue_items`) : réévaluer ne modifie jamais un ancien numéro.
- Ollama : appels via une interface `LLMProvider` (jamais d'appel direct hors de `app/ai/`). Utiliser la sortie JSON
  structurée (`format` = schéma), `temperature` 0, `num_ctx` explicite, validation stricte (Pydantic), nouvelles
  tentatives bornées, erreurs enregistrées sans interrompre le run.
- Pipeline long : exécuté hors des requêtes HTTP (worker + table `pipeline_runs`), jamais dans une route FastAPI.

## Collecte RSS (phase 2)

- `httpx` télécharge, `feedparser` analyse des octets (feedparser ne fait jamais de requête réseau).
  `fetch_feed` ne lève jamais d'exception : toute erreur devient un `FetchResult`.
- Chaque source est isolée ; le run est `failed` uniquement si TOUTES les sources échouent.
- ETag/Last-Modified ne sont mémorisés que si le flux a été entièrement traité (sinon un 304 ferait rater des
  articles au passage suivant).
- Identité d'un article = SHA-256 de la clé d'URL (indifférente au schéma http/https, au « / » final, aux
  paramètres de suivi). `canonical_url` reste ouvrable (schéma et chemin conservés).
- Un flux qui corrige un titre/une description met à jour la ligne ; une valeur absente n'efface rien ; la date
  de parution déjà enregistrée n'est **jamais** modifiée ; une date dans le futur (> 1 jour) est ignorée.
- Regroupement par titre exact (clé sans accents/casse/ponctuation) : titre d'au moins 4 mots et parutions à
  moins de 72 h (réglable dans `[dedup]`). Des sujets séparés qu'un article relie sont fusionnés.
- `config/sources.toml` ne fait qu'**amorcer** la base (source existante jamais modifiée ni réactivée).
- Les tests n'ont **aucun accès réseau** : client simulé `httpx.MockTransport` (`backend/tests/feeds.py`).

## Évaluation IA (phase 2b : prototype, refactorisé en phase 4)

- Réponse du modèle = `app.ai.schemas.Evaluation` (Pydantic strict : pas de conversion de types, catégorie et
  échelle vérifiées). Le schéma JSON envoyé à Ollama contraint la génération mais la validation Pydantic reste la
  référence. Ordre des champs : `reason` avant les scores.
- Prompt : consignes dans le message système (`config/prompts/evaluate_v*.md` + `config/profile.md`), article dans
  un bloc `<article>` du message utilisateur, balises neutralisées. Le nettoyage des descriptions (préfixe
  « Nature, Published online... », suffixe « The post... appeared first on ») ne vaut **que pour l'envoi au modèle** ;
  le texte stocké et affiché reste celui de la source.
- Réponse invalide : nouvel essai avec la réponse fautive et l'erreur dans la conversation (jamais la même requête à
  l'identique : à `temperature` 0 elle redonnerait la même réponse). Erreur technique : même requête.
- `think=False` (modèles à raisonnement type Qwen3) ; retiré automatiquement si le modèle ne l'accepte pas.
- Deux échelles comparées : 0-10 et 0-3. Les seuils définitifs sortent du benchmark, pas d'une intuition.
- Modèle par défaut : `gemma4:e4b` (≈ 2 s/article contre 6-8 s pour qwen2.5:7b et qwen3:8b ; JSON toujours valide ;
  pièges réussis). La pertinence ne distingue pas les modèles (≈ 83-88 %, dans le bruit sur 60 articles).
- Les booléens `relevant`/`daily` du modèle sont mal calibrés (F1 DAILY de 29 à 49 %) alors que les SCORES sont
  stables : on décide à partir des scores, jamais des booléens.
- Mesure de référence : l'**AUC** (qualité du classement, indépendante du seuil et du taux d'articles positifs).
  Le F1 dépend du taux de base : le jeu d'étiquettes de l'utilisateur avait 30 % de « d » (cible réelle ≈ 10-15
  articles/jour), d'où l'option `--review d` et `--rescore`.
- Les articles piégés (`app/benchmark/traps.py`) vérifient la résistance à l'injection : à rejouer à chaque
  changement de prompt ou de modèle.
- `data/benchmark/` (échantillon, étiquettes, rapports) n'est jamais versionné.

## API (phase 3)

- Routes minces dans `app/api/` ; requêtes SQL partagées dans `app/api/queries.py` ; aucune logique métier dans les routes.
- Une connexion SQLite **par requête** (`get_db`, `check_same_thread=False`), jamais partagée. Commit explicite après écriture.
- La collecte tourne dans un thread (`pipeline/manager.py`), **jamais dans une requête** : `POST /api/runs/collect` rend le
  `run_id` aussitôt ; une seule collecte à la fois (409 sinon). Au démarrage, tout run « running » est clos en « failed ».
- Sécurité locale : écoute `127.0.0.1` uniquement ; `TrustedHostMiddleware` (anti DNS rebinding) ; aucun CORS ; corps JSON
  obligatoire (un `text/plain` venu d'un autre site est refusé). Ne jamais ajouter de CORS « pour tester ».
- Pagination par **curseur** (date de référence + id), jamais par offset : stable quand de nouveaux articles arrivent.
- Recherche : la saisie est convertie en requête FTS5 sûre (`fts_query` : mots entre guillemets, dernier mot en préfixe).
  Ne jamais injecter la saisie brute dans `MATCH`.
- « Supprimer » une source = l'archiver (`archived_at`) : ses articles restent dans FEED. Un article est marqué lu
  explicitement (ou à l'ouverture dans le navigateur côté interface), jamais en le sélectionnant dans la liste.
- Les doublons de sujet sont masqués par défaut (`include_duplicates=true` pour les voir). Les compteurs de non lus ne
  comptent que les articles représentants. `mark-read` marque aussi les doublons masqués et exige un périmètre
  (`source_id`, `folder_id`, `older_than`) ou `all: true`.
- L'ajout d'une source passe par `POST /api/sources/preview` (n'écrit rien ; autodécouverte du flux depuis une page web)
  puis `POST /api/sources`.

## Évaluation incrémentale (phase 4)

- Seule l'interface `LLMProvider` (`app/ai/provider.py`) parle au modèle ; `OllamaProvider` en est l'implémentation. Les tests utilisent
  `tests/fake_llm.py` : **jamais de vrai Ollama dans pytest**.
- Une évaluation est « à jour » si `(modèle, prompt_version, profile_version, input_hash)` correspondent. `prompt_version` = nom du prompt
  + empreinte de son texte ; `profile_version` s'incrémente quand `config/profile.md` change ; `input_hash` = empreinte du titre + de la
  description NETTOYÉE envoyés au modèle (changer un préfixe que le modèle ne voit pas ne déclenche rien).
- Sont évalués : articles de la fenêtre de fraîcheur, représentants de leur sujet, `prefilter_status = 'passed'`, sans évaluation à jour,
  du plus récent au plus ancien, jusqu'à `max_articles_per_run`. Après `max_failed_attempts` échecs avec la même signature, l'article est
  abandonné jusqu'à ce que le texte, le modèle, le prompt ou le profil change.
- **Un échec n'écrase jamais une bonne évaluation** : il est inséré avec `is_current = 0`. Une réévaluation réussie remplace la courante
  (l'ancienne reste en historique).
- `relevant` et `daily` sont **calculés** par `flags_for` à partir des scores et des seuils, jamais depuis les booléens du modèle ;
  `apply_thresholds` les recalcule (évaluations courantes seulement) au démarrage et avant chaque évaluation.
- Le préfiltre (`selection/prefilter.py`) est déterministe, appliqué par `scan_articles` (les décomptes sont donc toujours justes), écarte
  sans rien supprimer et garde la raison. Motifs par mots entiers, sans accents ni casse ; `^` = début du titre.
- Les décisions manuelles (`article_overrides`) priment toujours (vue `v_article_effective` v2). « Pas pertinent » retire aussi de DAILY ;
  « important » implique « pertinent » ; `relevant=false` avec `daily=true` est refusé (422). Normaliser les 0/1 de SQLite en booléens
  avant toute comparaison (`1 is True` est faux).
- Coupe-circuit : `max_consecutive_errors` échecs TECHNIQUES de suite arrêtent l'évaluation (une réponse invalide n'en est pas un).
  Annulation : l'article en cours est terminé, puis statut `cancelled` ; la reprise continue où l'on s'est arrêté.
- Après une collecte réussie, un problème d'évaluation (Ollama absent) n'est qu'une **remarque** (`pipeline_runs.note`) : la collecte réussit,
  les articles restent « à évaluer ». Seule une évaluation seule peut échouer.
- Calibration : le volume quotidien de DAILY est un **plafond, jamais un objectif** (aucun minimum). Le seuil proposé est le plus exigeant
  entre ce plafond et le seuil de qualité (étiquettes, milieu du plateau des meilleurs F1) ; `calibrate.py` propose, n'applique pas.
- Lots d'étiquettes : `--batch N` ; un nouveau lot ne reprend jamais un article déjà tiré. Le lot 2 sert à VÉRIFIER, il est étiqueté avant
  de voir les choix de l'IA.

## Interface (phase 3b)

- React + Vite + TypeScript, **sans** bibliothèque d'interface, de routage ni de requêtes. Routage par adresse (`#/feed?...`,
  `lib/route.ts`) ; état par hooks (`hooks/`) ; appels HTTP uniquement via `api/client.ts` ; types dans `api/types.ts`.
- `api/types.ts` reprend les modèles Pydantic **champ pour champ** : `test_frontend_contract.py` échoue dès qu'ils divergent,
  et vérifie que chaque appel du client existe dans l'API. Toute nouvelle route ou modèle = mettre à jour les deux côtés.
- Le contenu des flux est une donnée non fiable : tout est rendu comme du **texte** (jamais `dangerouslySetInnerHTML`), seules
  les adresses http(s) sont ouvertes ou affichées (`isSafeUrl`), images sans référent, liens `rel="noopener noreferrer"`.
- L'interface est servie par FastAPI (`InterfaceFiles`) avec une CSP stricte (scripts et styles `'self'`, aucun `'unsafe-inline'`).
  Pas de style en ligne (`style={...}`) ni de script en ligne : la CSP les bloquerait.
- Un article n'est marqué lu qu'à l'ouverture dans le navigateur ou à la main, jamais à la sélection. Les actions sur un
  article sont optimistes avec retour arrière et notification en cas d'échec.
- Noms accessibles : séparer explicitement les éléments en ligne (`{" "}`) ; les tests interrogent l'interface par rôle et nom.
- Tests : `cd frontend && npm test` (Vitest + jsdom, faux serveur dans `tests/fakeApi.ts`). Le test d'intégration contre le
  vrai serveur est ignoré par défaut. **Avant de livrer une évolution de l'interface, rejouer `python e2e/run_e2e.py`**
  (vrai navigateur, bureau clair/sombre et mobile, erreurs de console et de CSP).
- Après toute modification de `frontend/src`, recompiler (`python scripts/build_frontend.py`) : `frontend/dist` est livré.

## Journal HTML (DAILY)

- Fichier **autonome, sans JavaScript** (aperçu iOS « Fichiers » peu fiable avec JS) : CSS inline, navigation par
  ancres, liens relatifs pour l'index des archives. Mobile d'abord.
- Le chemin iCloud est **configurable** (`[export] icloud_dir`) ; ne jamais le supposer.

## Conventions

- Python ≥ 3.12, environnement virtuel `.venv` à la racine. FastAPI écoute **127.0.0.1 uniquement**.
- Frontend : React + Vite (TypeScript), servi par FastAPI une fois compilé.
- Modules à responsabilité unique ; pas de logique métier dans les routes ; noms explicites ; docstrings sur les
  fonctions importantes ; gestion d'erreurs explicite.
- Tests : `pytest` (backend/tests). Tout comportement métier a un test. Les tests IA utilisent un faux provider.
- Ne pas placer le projet dans un dossier synchronisé par iCloud (Documents, Bureau).

## Commandes

```bash
source .venv/bin/activate
pytest                          # tests
python scripts/init_db.py       # crée/migre la base, synchronise les catégories
python scripts/check_env.py     # vérifie Python, Node, Ollama, modèle, sortie JSON
python scripts/check_feeds.py   # teste les flux de config/sources.toml (ou --url ...) sans écrire en base
python scripts/collect.py       # collecte RSS -> SQLite
python scripts/run.py           # lance l'application (interface + API) sur http://127.0.0.1:8000
python scripts/build_frontend.py  # recompile l'interface après modification de frontend/src
python scripts/evaluate.py      # évalue les articles récents avec le modèle (incrémental ; --dry-run, --limit N)
python scripts/calibrate.py     # propose des seuils d'après le flux réel et vos étiquettes (--evaluate-labelled)
python scripts/label_articles.py --batch 2   # 2ᵉ lot d'étiquettes (vérification des seuils)
python e2e/run_e2e.py           # (optionnel) essai complet dans un vrai navigateur
python scripts/label_articles.py                       # étiquetage (jeu de référence, phase 2b)
python scripts/benchmark_ollama.py --model NOM         # benchmark d'un modèle (--scale 10|3, --compare)
```

## État d'avancement

- [x] Phase 1 : socle (schéma, config, catégories, scripts, tests, documentation)
- [x] Phase 2 : collecte RSS (code et tests livrés ; en attente de validation sur les vrais flux)
- [x] 2b : benchmark Ollama (outils livrés ; en attente de votre étiquetage et des passages sur vos modèles)
- [x] 2b close : `gemma4:e4b` retenu (AUC pertinence 82 %, DAILY 72 % sur 10 positifs ; règle booléens/scores à trancher en phase 4)
- [x] 3a : API FEED (14 routes, collecte en arrière-plan, sécurité locale)
- [x] 3b : interface FEED React/Vite/TypeScript (validée)
- [x] 4a : moteur d'évaluation incrémentale, préfiltre, API (IA, DISCOVER, décisions manuelles), `evaluate.py`, `calibrate.py` (validé sur le flux réel ; seuils à 7/7 dans `settings.toml`)
- [x] 4b : interface DISCOVER (par thème, historique par jour, source, période, recherche), filtre par catégorie dans FEED, « Pourquoi cet article ? », décisions manuelles et réévaluation dans l'interface, « Recherche d'articles » avec évaluation et annulation, état d'Ollama, route `GET /api/categories` (validée)
- [x] 5 : DAILY (second filtre avec plafonds souples et non-répétition, 4 rubriques, instantanés figés, journal HTML autonome sans JS dans `data/archive/`, API `/api/daily/*`, `scripts/generate_daily.py`, page DAILY avec bouton « Récap », validée)
- [x] 6 : export iCloud configurable (`backend/app/export/icloud.py`, copie atomique du numéro + `index.html`, export auto après **Récap**, bouton **Exporter iCloud**, `scripts/export_daily.py`, `config/settings.local.toml` configuré, validée sur iPhone)
- [x] 7 : recherche FTS5 avancée (expressions exactes `"..."`, exclusions `-mot`) et filtre sélection IA dans FEED, page **Réglages et profil** (`#/settings`, routes `/api/settings`), job quotidien (`scripts/daily_job.py`) et automatisation `launchd` (`scripts/install_launchd.py`)
- [x] Correctifs d'audit & finitions : CSRF sur mutations, garde SSRF + streaming borné, dédup par similarité de titres, verrou `flock` partagé + attente réseau, `run.py` idempotent, thème Crème/Pétrole clair/obscur, version 1.0.0 ; compilé dans `frontend/dist`
