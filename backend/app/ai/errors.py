"""Erreurs communes à tous les fournisseurs de modèle."""


class LLMError(Exception):
    """Le fournisseur de modèle est injoignable, mal configuré ou a échoué techniquement."""
