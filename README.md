# DAILY

Agrégateur RSS personnel : **FEED** (tous les articles), **DISCOVER** (articles pertinents),
**DAILY** (briefing matinal). Tout tourne en local ; la sélection éditoriale utilise Ollama.

Documentation : [ARCHITECTURE.md](ARCHITECTURE.md) · Instructions pour Claude Code : [CLAUDE.md](CLAUDE.md)

## Installation

Prérequis : Python 3.12, Node 22, Ollama (application lancée) avec le modèle `qwen2.5:7b`.

```bash
cd ~/Developer/daily
python3.12 -m venv .venv          # une seule fois
source .venv/bin/activate         # à chaque nouveau Terminal
pip install -r requirements-dev.txt

pytest                            # 347 tests : doivent tous passer (ni réseau ni Ollama requis)
python scripts/init_db.py         # crée / met à jour data/daily.db
python scripts/check_env.py       # vérifie l'environnement et teste Ollama
```

## Collecte RSS (phase 2)

```bash
python scripts/check_feeds.py                  # teste les 8 flux de config/sources.toml, sans écrire en base
python scripts/check_feeds.py --url https://exemple.org/feed.xml   # teste un flux de votre choix
python scripts/collect.py                      # collecte les sources actives et enregistre les articles
```

`collect.py` peut être relancé à volonté : un article déjà connu n'est jamais dupliqué, et un flux inchangé
répond « = inchangé » sans rien télécharger de plus.

Inspecter la base (`sqlite3` est préinstallé sur macOS) :

```bash
sqlite3 data/daily.db "SELECT s.name, COUNT(*) FROM article_sources a JOIN sources s ON s.id = a.source_id GROUP BY s.name;"
sqlite3 data/daily.db "SELECT published_at, title FROM articles ORDER BY published_at DESC LIMIT 10;"
sqlite3 data/daily.db "SELECT name, last_status, consecutive_failures FROM sources;"
sqlite3 data/daily.db "SELECT * FROM fetch_logs ORDER BY id DESC LIMIT 10;"
# articles regroupés comme étant le même sujet :
sqlite3 data/daily.db "SELECT cluster_id, published_at, title FROM articles WHERE cluster_id IS NOT NULL ORDER BY cluster_id, published_at;"
```

## Lancer l'application (phase 3)

```bash
python scripts/run.py
```

Le navigateur s'ouvre sur **http://127.0.0.1:8000**. Au premier lancement, la base est créée et les 8 sources initiales
sont ajoutées ; cliquez sur **Recherche d'articles** pour collecter. Arrêt : Ctrl+C. Si le port 8000 est occupé :
`python scripts/run.py --port 8010`.

**Utilisation.** Colonne de gauche : FEED, dossiers et sources avec leurs compteurs de non lus. Au centre : la liste des
articles (recherche, « Non lus », « Favoris », période, « Afficher les doublons »). À droite : le lecteur. Un article est
marqué **lu quand vous l'ouvrez** (bouton « Ouvrir l'article » ou touche `o`) ou à la main : le sélectionner dans la liste
ne le « consomme » pas. L'adresse du navigateur (`#/feed?unread=1&q=...`) mémorise vos filtres : rechargement et bouton
« retour » fonctionnent.

| Touche | Action |
|---|---|
| `j` / `k` | article suivant / précédent (`j` en bas de liste charge la suite) |
| `m` | marquer lu / non lu |
| `s` | ajouter / retirer des favoris |
| `o` | ouvrir l'article original dans un nouvel onglet (et le marquer lu) |
| `/` | aller dans la recherche |

**Gérer les sources** (lien en bas de la colonne de gauche) : ajouter une source en collant l'adresse d'un flux **ou d'un
site** (l'adresse du flux est alors recherchée dans la page), voir l'aperçu, choisir nom, langue et dossier ; renommer,
changer de dossier, désactiver ou archiver. Archiver ne supprime jamais d'article.

La documentation de l'API reste disponible sur http://127.0.0.1:8000/docs. L'application n'écoute que sur 127.0.0.1 et refuse
toute requête dont l'adresse (en-tête Host) est autre.

### Modifier l'interface

L'interface est livrée déjà compilée (`frontend/dist`). Après une modification de `frontend/src` :

```bash
python scripts/build_frontend.py        # npm ci (la première fois) puis npm run build
cd frontend && npm test                 # 96 tests de l'interface (sans serveur ni navigateur)
cd frontend && npm run dev              # développement avec rechargement : http://localhost:5173 (l'API doit tourner)
```

Contrôle complet **optionnel** (vrai navigateur, captures d'écran) : voir `e2e/README.md`.

## DISCOVER : évaluation par l'IA (phase 4a)

Cette étape construit le **moteur** : l'interface DISCOVER arrive en 4b. Prérequis : l'application **Ollama** est lancée (icône
dans la barre de menus) avec le modèle `gemma4:e4b` (`ollama list` pour vérifier).

Si zsh répond `command not found: #` en collant une commande suivie d'un commentaire, exécutez une fois :
`setopt interactive_comments`.

**1. Voir ce qui serait évalué, sans appeler le modèle.**

```bash
python scripts/evaluate.py --dry-run
```

**2. Évaluer les articles des 7 derniers jours** (comptez une dizaine de minutes pour ≈ 300 articles ; Ctrl+C arrête proprement
après l'article en cours, la reprise est automatique).

```bash
python scripts/evaluate.py
```

La commande est **incrémentale** : relancez-la à volonté, elle ne traite que les articles nouveaux, ceux dont la source a corrigé le
titre ou la description, et ceux à refaire parce que le modèle, le prompt (`config/prompts/`) ou votre profil (`config/profile.md`)
ont changé. Les quiz, podcasts, newsletters, etc. sont écartés avant le modèle (liste dans `config/settings.toml`, section
`[prefilter]`) : ils restent visibles dans FEED.

**3. Étiqueter un 2ᵉ lot de 40 articles, AVANT de regarder les choix de l'IA.** Critère strict pour « d » : l'article aurait sa place
dans le briefing d'une journée ordinaire, où il n'y a de la place que pour une dizaine d'articles au total.

```bash
python scripts/label_articles.py --batch 2
```

**4. Régler les seuils.** `calibrate.py` combine le volume réel (combien d'articles par jour passent chaque seuil) et vos étiquettes
(qualité), puis **propose** des valeurs sans rien modifier. L'option `--evaluate-labelled` évalue d'abord vos articles étiquetés
qui ne le sont pas encore (le lot 1 est plus ancien que la fenêtre de 7 jours).

```bash
python scripts/calibrate.py --evaluate-labelled
```

Copiez les valeurs proposées dans `config/settings.local.toml` (section `[selection]`) : elles s'appliquent à toutes les évaluations
existantes au prochain démarrage, sans rappeler le modèle. Le volume de DAILY est un **plafond** (`daily_target_per_day`), jamais un
objectif : aucun nombre minimum d'articles n'est imposé.

**Inspecter les résultats** (en attendant l'interface DISCOVER) :

```bash
sqlite3 -header -column data/daily.db "SELECT e.relevance_score AS pert, e.importance_score AS imp, e.category_key AS categorie, substr(a.title,1,60) AS titre, substr(e.reason,1,60) AS raison FROM ai_evaluations e JOIN articles a ON a.id = e.article_id WHERE e.is_current = 1 AND e.status = 'ok' ORDER BY e.relevance_score DESC, e.importance_score DESC LIMIT 25;"
```

L'API correspondante est visible dans http://127.0.0.1:8000/docs : `GET /api/ai/status` (état d'Ollama et travail en attente),
`GET /api/discover` (articles pertinents), `GET /api/categories` (thèmes), `PUT /api/articles/{id}/override` (décision manuelle, qui prime toujours sur l'IA),
`POST /api/articles/{id}/reevaluate`, `POST /api/runs/evaluate`.

## Interface DISCOVER (phase 4b)

- **DISCOVER** dans la barre latérale (`#/discover`) : articles retenus comme pertinents, filtrables par thème (avec compteurs),
  jour de sélection, source, période, « Non lus », « Favoris » et recherche.
- **FEED** : filtre par catégorie ajouté dans la barre de filtres.
- **Lecteur (« Pourquoi cet article ? »)** : affiche la décision effective, les scores et la justification IA (ou le motif du préfiltre),
  permet de forcer *Pertinent*, *Important (DAILY)*, le thème, de revenir à l'IA ou de relancer une réévaluation.
- **Barre latérale** : indique l'état d'Ollama et les articles en attente ; **Recherche d'articles** collecte puis évalue (annulable en cours de route).

## Journal DAILY (phase 5)

- **DAILY** dans la barre latérale (`#/daily`) : briefing matinal en 4 rubriques (*World*, *Physics & Mathematics*, *Scientific Breakthroughs*, *Something Different*).
- Bouton **Récap** (ou `python scripts/generate_daily.py` ; `--dry-run` pour prévisualiser) : crée un instantané figé du jour (ou une nouvelle révision) et écrit un fichier HTML autonome sans JavaScript dans `data/archive/` (`index.html` pour les archives).
- **Version HTML** : ouvre le journal autonome généré directement depuis l'interface ; l'état lu/favori reste partagé entre FEED, DISCOVER et DAILY.

## Export iCloud & lecture sur iPhone (phase 6)

- Le dossier cible est configuré dans `config/settings.local.toml` (`[export] icloud_dir`).
- Chaque **Récap** (`POST /api/daily/generate` ou `python scripts/generate_daily.py`) copie automatiquement le numéro du jour et `index.html` vers iCloud Drive.
- Sur la page DAILY, le bouton **Exporter iCloud** permet aussi d'exporter manuellement un numéro archivé ; en ligne de commande :
  ```bash
  python scripts/export_daily.py --check   # vérifie le chemin iCloud configuré
  python scripts/export_daily.py           # synchronise tous les numéros + index.html
  ```
- **Test iPhone :** ouvrez l'app **Fichiers** → *iCloud Drive* → *DAILY*, appuyez longuement sur `index.html` (ou le numéro du jour) puis *Télécharger maintenant*, puis testez la lecture et la navigation entre numéros **Mac éteint / mode Avion**.

## Réglages, recherche avancée & automatisation quotidienne (phase 7)

- **Réglages et profil (`#/settings`)** : modifie votre profil éditorial (`config/profile.md`), les seuils DISCOVER/DAILY, les plafonds par rubrique et le dossier iCloud (`config/settings.local.toml`).
- **Recherche avancée (FEED)** : prend en charge les expressions exactes (`"trou noir"`) et exclusions (`-podcast`), plus un filtre par sélection IA (*DISCOVER* / *DAILY*).
- **Automatisation `launchd` :**
  ```bash
  python scripts/daily_job.py                             # test manuel complet (collecte + IA + Récap + iCloud)
  python scripts/install_launchd.py --install --hour 6 --minute 30   # exécution chaque matin à 06h30
  ```
  *Note veille macOS :* `launchd` ne réveille pas un Mac en veille (le job s'exécute alors dès l'ouverture du Mac). Pour réveiller un Mac branché avant le job : `sudo pmset repeat wakeorpoweron MTWRFSU 06:28:00`.

## Choisir le modèle (phase 2b)

Objectif : comparer des modèles Ollama sur VOS articles. Rien n'est écrit dans la base ; tout va dans
`data/benchmark/` (ignoré par git). Prérequis : une collecte faite (`python scripts/collect.py`).

**1. Étiqueter ~60 articles (environ 15 minutes, interruptible).** Lisez `config/profile.md` (votre profil
éditorial, à corriger si besoin), puis :

```bash
python scripts/label_articles.py
```

Pour chaque article, répondez `n` (pas pour moi), `r` (pertinent, pas assez important pour le briefing) ou
`d` (à lire dans le briefing). Soyez sélectif avec `d`. `s` passe, `u` revient en arrière, `q` quitte.
Relancer la même commande reprend là où vous vous êtes arrêté.

**2. Lancer le benchmark, un modèle à la fois.** Branchez le Mac sur secteur et fermez les applications lourdes.
Le premier passage est plus lent (chargement du modèle).

```bash
python scripts/benchmark_ollama.py --model qwen2.5:7b            # scores de 0 à 10
python scripts/benchmark_ollama.py --model qwen2.5:7b --scale 3  # scores sur 4 niveaux (0 à 3)
```

**3. Modèles suivants.** Vérifiez l'espace disque (`df -h /`), téléchargez un modèle, testez-le, puis supprimez
le perdant :

```bash
ollama pull qwen3:8b
python scripts/benchmark_ollama.py --model qwen3:8b
python scripts/benchmark_ollama.py --model qwen3:8b --scale 3
ollama rm qwen2.5:7b          # seulement si un autre modèle est meilleur
```

**4. Réviser vos étiquettes si vous avez été trop généreux.** Un jeu de référence où 30 % des articles sont
« pour le briefing » est bien plus large que l'objectif réel (environ 10 à 15 articles par jour au total) : le F1
mesure alors surtout cet écart. Réexaminez seulement vos « d », avec un critère strict :

```bash
python scripts/label_articles.py --review d      # Entrée = garder ; n / r / d = changer ; q = quitter
python scripts/benchmark_ollama.py --rescore     # recalcule tout, sans réinterroger les modèles
```

Vos étiquettes d'origine sont sauvegardées une fois dans `data/benchmark/labels_before_review.json`. Les
évaluations du modèle sont enregistrées (`records_*.json`) : seuls les passages faits **après** cette mise à jour
peuvent être recalculés, relancez donc une fois `gemma4:e4b` (environ 2 minutes).

**5. Comparer.** `python scripts/benchmark_ollama.py --compare` affiche le tableau (dont l'**AUC**, qui juge la
qualité du CLASSEMENT indépendamment du seuil et de la proportion d'articles « importants ») ; le rapport détaillé
(`data/benchmark/report_<modèle>_s<échelle>.md`) liste notamment les articles sur lesquels le modèle et vous
n'êtes pas d'accord.

## Réglages personnels

Copiez uniquement les valeurs à changer dans `config/settings.local.toml` (ignoré par git), par exemple :

```toml
[ollama]
model = "gemma4:e4b"

[export]
icloud_dir = "~/Library/Mobile Documents/com~apple~CloudDocs/DAILY"
```
