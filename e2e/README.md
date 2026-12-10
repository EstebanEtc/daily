# Banc d'essai de bout en bout (optionnel)

Vérifie l'application **telle qu'elle tourne vraiment** : un faux site de presse (3 flux RSS), l'application réelle,
le vrai client TypeScript (test d'intégration) et l'interface pilotée dans un vrai Chromium (bureau clair/sombre, mobile),
avec captures d'écran et détection des erreurs de console (dont les violations de la politique de sécurité).

```bash
pip install playwright && playwright install chromium    # une fois
cd frontend && npm ci && cd ..                            # une fois
python e2e/run_e2e.py
```

Les captures sont écrites dans `data/e2e/`. Ce banc d'essai n'utilise que des bases et des flux jetables.
Il n'est pas lancé par `pytest` : à rejouer avant de livrer une évolution de l'interface.
